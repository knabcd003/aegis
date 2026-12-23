"""Studies: the rules every improvement loop runs under. Agents propose; this code decides.

A study fixes its data windows and pass marks up front. For each proposed system it
  1. refuses one that was already tested,
  2. writes the hypothesis and pass mark to the ledger BEFORE running,
  3. compares it with the current baseline and with the market on open data,
  4. raises the pass mark with every attempt, because luck finds a winner eventually,
  5. retests anything that beats the market on reserve data, automatically, and
  6. opens the sealed data once, for a system that survived all that, with the owner's passphrase.

    python -m aegis_platform.study STUDY.json brief
    python -m aegis_platform.study STUDY.json test SYSTEM.json "hypothesis"
    python -m aegis_platform.study STUDY.json exam SYSTEM_ID
"""
from __future__ import annotations

import fcntl
import getpass
import hashlib
import io
import json
import sys
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from aegis_platform import vault
from aegis_platform.executor import RunResult, run_graph
from aegis_platform.graph import SystemGraph, compile_graph
from aegis_platform.settlement import SettlementResult, SettlementSettings, _log_loss, score_picks
from aegis_sdk import Library, SourceRequest
from aegis_sdk.store import DEFAULT_ROOT, REPO_ROOT, load_library

GENESIS = "0" * 16
WORDING = {"title", "goal"}


class StudyError(RuntimeError):
    pass


class Window(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: date
    end: date
    #: Earliest data the system may use for warmup
    history_start: date


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    #: On attempt k the pass mark is 1 - false_lead_rate / k
    false_lead_rate: float = Field(0.20, gt=0, le=0.5)
    exam_confidence: float = Field(0.95, ge=0.8, lt=1)
    bootstrap_samples: int = Field(10_000, ge=1000)
    refit_days: int = Field(7, ge=1)

    def pass_mark(self, attempt: int) -> float:
        return 1 - self.false_lead_rate / attempt


class StudyConfig(BaseModel):
    """Paths are relative to the study file."""
    model_config = ConfigDict(extra="forbid")
    name: str
    #: Shown to people. These two may be reworded at any time
    title: str = ""
    goal: str = ""
    libraries: list[str] = Field(default_factory=list)
    baseline: str
    #: The platform loads quotes itself, so a system cannot change the prices it is scored on
    quotes_item: str
    outcomes: str
    sealed_outcomes: Optional[str] = None
    vault: Optional[str] = None
    open: Window
    reserve: list[Window]
    exam: list[Window] = Field(default_factory=list)
    rules: Rules = Rules()
    #: Fee per contract is fee_rate * p * (1 - p). Use 0 for a sportsbook, whose margin is already in its odds
    fee_rate: float = Field(0.07, ge=0, le=0.2)

    @model_validator(mode="after")
    def _no_overlap(self):
        spans = sorted((w.start, w.end) for w in [self.open, *self.reserve, *self.exam])
        for (_, a_end), (b_start, _) in zip(spans, spans[1:]):
            if b_start <= a_end:
                raise ValueError(f"study windows overlap around {b_start}")
        return self


class Ledger:
    """Append-only record. Each line carries a hash of the one before it, so edits are detectable."""

    def __init__(self, path: Path):
        self.path = path

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        out, prev = [], GENESIS
        for i, line in enumerate(self.path.read_text().splitlines(), 1):
            e = json.loads(line)
            body = {k: v for k, v in e.items() if k != "hash"}
            if e["prev"] != prev or e["hash"] != self._hash(body):
                raise StudyError(f"{self.path}: line {i} was changed after it was written")
            prev = e["hash"]
            out.append(e)
        return out

    @staticmethod
    def _hash(body: dict) -> str:
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]

    @contextmanager
    def locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path.with_suffix(".lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def append(self, kind: str, **data) -> dict:
        """Call inside ``locked()``."""
        past = self.entries()
        body = json.loads(json.dumps({"kind": kind, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **data,
                                      "prev": past[-1]["hash"] if past else GENESIS}, default=str))
        entry = {**body, "hash": self._hash(body)}
        with open(self.path, "a") as fh:
            fh.write(json.dumps(entry) + "\n")
        return entry


def graph_diff(old: SystemGraph, new: SystemGraph) -> list[str]:
    """The edit that turns one system into another, in words."""
    out = []
    for n in sorted(set(old.nodes) | set(new.nodes)):
        a, b = old.nodes.get(n), new.nodes.get(n)
        if a is None:
            out.append(f"added {n} ({b.item}{' ' + json.dumps(b.params) if b.params else ''})")
        elif b is None:
            out.append(f"removed {n} ({a.item})")
        else:
            if a.item != b.item:
                out.append(f"{n}: {a.item} → {b.item}")
            out += [f"{n}.{k}: {a.params.get(k, 'default')} → {b.params.get(k, 'default')}"
                    for k in sorted(set(a.params) | set(b.params)) if a.params.get(k) != b.params.get(k)]
    kept = set(old.nodes) & set(new.nodes)
    for word, edges in (("connected", set(new.edges) - set(old.edges)), ("disconnected", set(old.edges) - set(new.edges))):
        out += [f"{word} {a} → {b}" for a, b in sorted(edges) if a.split(".")[0] in kept and b.split(".")[0] in kept]
    for f in ("schedule", "events", "lead_minutes", "output", "universe"):
        if getattr(old, f) != getattr(new, f):
            out.append(f"{f}: {getattr(old, f)} → {getattr(new, f)}")
    return out


class Study:
    def __init__(self, path: Path | str, library: Optional[Library] = None, mlflow_uri: Optional[str] = None):
        self.path = Path(path).resolve()
        self.dir = self.path.parent
        self.config = StudyConfig.model_validate_json(self.path.read_text())
        self.library = library or load_library([DEFAULT_ROOT, *(self.dir / p for p in self.config.libraries)])
        self.mlflow_uri = mlflow_uri
        self.ledger = Ledger(self.dir / "ledger.jsonl")
        fixed = self.config.model_dump(mode="json", exclude=WORDING)
        with self.ledger.locked():
            past = self.ledger.entries()
            if not past:
                base = self._load_graph(self.dir / self.config.baseline)
                compile_graph(base, self.library)
                self._store(base)
                self.ledger.append("study_opened", config=fixed, baseline=base.system_id)
            elif (opened := StudyConfig.model_validate(past[0]["config"]).model_dump(mode="json", exclude=WORDING)) != fixed:
                # Settings added since the study opened count as their defaults
                changed = [k for k in fixed if opened[k] != fixed[k]]
                raise StudyError(f"the study's {changed} changed after it started. Rules and data are fixed; start a new study instead")
        self._quotes: dict = {}

    # ------------------------------------------------------------ state, always read from the ledger

    @staticmethod
    def _load_graph(path: Path) -> SystemGraph:
        return SystemGraph.model_validate_json(path.read_text())

    def _store(self, g: SystemGraph) -> None:
        p = self.dir / "systems" / f"{g.system_id}.json"
        p.parent.mkdir(exist_ok=True)
        p.write_text(g.model_dump_json(indent=2) + "\n")

    def system(self, system_id: str) -> SystemGraph:
        p = self.dir / "systems" / f"{system_id}.json"
        if not p.exists():
            raise StudyError(f"no system {system_id} in this study")
        g = self._load_graph(p)
        if g.system_id != system_id:
            raise StudyError(f"{p} was edited; its contents are now system {g.system_id}")
        return g

    def state(self) -> dict:
        e = self.ledger.entries()
        results = [x for x in e if x["kind"] == "result"]
        kept = [x for x in results if x["decision"] in ("improved", "confirmed")]
        return {
            "baseline": kept[-1]["system_id"] if kept else e[0]["baseline"],
            "attempts": sum(x["attempts"] for x in e if x["kind"] == "imported") + sum(x["kind"] == "registered" for x in e),
            "reserve_uses": sum(x["reserve_uses"] for x in e if x["kind"] == "imported") + sum(x["kind"] == "reserve_opened" for x in e),
            "confirmed": [x["system_id"] for x in results if x["decision"] == "confirmed"],
            "exam": next((x for x in e if x["kind"] == "exam_result"), None),
            "exam_opened": any(x["kind"] == "exam_opened" for x in e),
        }

    def import_history(self, name: str, attempts: int, reserve_uses: int, lesson: str) -> None:
        """Count experiments run before this study existed, so earlier tries still raise the pass mark."""
        with self.ledger.locked():
            if not any(x["kind"] == "imported" and x["name"] == name for x in self.ledger.entries()):
                self.ledger.append("imported", name=name, attempts=attempts, reserve_uses=reserve_uses, lesson=lesson)

    def add_lesson(self, system_id: str, text: str) -> None:
        with self.ledger.locked():
            self.ledger.append("lesson", system_id=system_id, text=text)

    # ------------------------------------------------------------ running and comparing

    def _run(self, g: SystemGraph, w: Window, outcomes: pd.DataFrame, states=None) -> tuple[RunResult, SettlementResult]:
        r = run_graph(g, self.library, w.start, w.end, history_start=w.history_start, outcomes=outcomes,
                      refit_days=self.config.rules.refit_days, states=states)
        key = (w.start, w.end)
        if key not in self._quotes:
            self._quotes[key] = self.library.get(self.config.quotes_item)().load(
                SourceRequest([], w.history_start, w.end), self.library.get(self.config.quotes_item).Params())
        return r, score_picks(r.recommendations, self._quotes[key], outcomes, SettlementSettings(fee_rate=self.config.fee_rate))

    @staticmethod
    def _accuracy(s: SettlementResult) -> pd.DataFrame:
        """One row per contract, as the chance that YES wins."""
        if s.ledger.empty:
            empty = pd.DataFrame(columns=["event_id", "p", "mkt", "won"], index=pd.Index([], name="contract_id", dtype=object), dtype=float)
            return empty.astype({"event_id": object})
        d = s.ledger.sort_values("side", ascending=False).drop_duplicates("contract_id").set_index("contract_id")
        no = d["side"] == "NO"
        return pd.DataFrame({"event_id": d["event_id"], "p": d["prob"].where(~no, 1 - d["prob"]),
                             "mkt": d["market_prob"].where(~no, 1 - d["market_prob"]), "won": d["won"].where(~no, 1 - d["won"])})

    def _confidence(self, gain: pd.Series, events: pd.Series, seed: str) -> float:
        """Chance the total gain is above zero, resampling whole events."""
        g = gain.where(gain.abs() > 1e-9, 0.0).groupby(events).sum().to_numpy()  # rounding is not skill
        if not len(g) or not np.any(g):
            return 0.0
        rng = np.random.default_rng(int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16))
        n = self.config.rules.bootstrap_samples
        wins = sum(int((g[rng.integers(0, len(g), (1000, len(g)))].sum(axis=1) > 0).sum()) for _ in range(n // 1000))
        return wins / (n // 1000 * 1000 + 1)  # never exactly 1

    def _compare(self, child: pd.DataFrame, parent: Optional[pd.DataFrame], seed: str) -> dict:
        clip = SettlementSettings().clip
        ll = lambda p, d: pd.Series(_log_loss(p.to_numpy(float), d["won"].to_numpy(float), clip), index=d.index)
        out = {"contracts": len(child), "events": int(child["event_id"].nunique())}
        if len(child):
            mine, market = ll(child["p"], child), ll(child["mkt"], child)
            out |= {"log_loss": float(mine.mean()), "market_log_loss": float(market.mean()),
                    "beats_market": self._confidence(market - mine, child["event_id"], seed)}
        else:
            out["beats_market"] = 0.0
        if parent is not None:
            # A contract one side did not price counts as "no opinion": the market's price
            both = child.combine_first(parent)
            a, b = (x["p"].reindex(both.index).fillna(both["mkt"]) for x in (child, parent))
            mine, theirs = ll(a, both), ll(b, both)
            out |= {"compared_on": len(both), "parent_log_loss": float(theirs.mean()), "child_log_loss": float(mine.mean()),
                    "beats_parent": self._confidence(theirs - mine, both["event_id"], seed + "p")}
        return out

    def _outcomes(self) -> pd.DataFrame:
        return pd.read_parquet(self.dir / self.config.outcomes)

    # ------------------------------------------------------------ the loop

    def check_new(self, graph: SystemGraph) -> None:
        """Raise if this exact system was already tested."""
        past, sid = self.ledger.entries(), graph.system_id
        if sid == past[0]["baseline"] or any(x["kind"] == "registered" and x["system_id"] == sid for x in past):
            old = next((x for x in past if x["kind"] == "result" and x["system_id"] == sid), None)
            raise StudyError(f"system {sid} was already tested" + (f": {old['decision']}, {old['reason']}" if old else ""))

    def record_stop(self, reason: str, needs: list[str], proposer: str) -> None:
        """An agent found nothing worth an attempt and says what would help."""
        with self.ledger.locked():
            self.ledger.append("stopped", reason=reason, needs=needs, proposer=proposer)

    def test(self, graph: SystemGraph, hypothesis: str, proposer: str = "user") -> dict:
        """Register, run, judge and record one proposed system."""
        if len(hypothesis.strip()) < 20:
            raise StudyError("say what you expect to happen and why (20 characters or more)")
        compile_graph(graph, self.library)
        rules, sid = self.config.rules, graph.system_id
        with self.ledger.locked():
            self.check_new(graph)
            st = self.state()
            parent = self.system(st["baseline"])
            graph = graph.model_copy(update={"derived_from": parent.system_id})
            self._store(graph)
            attempt = st["attempts"] + 1
            mark = rules.pass_mark(attempt)
            self.ledger.append("registered", system_id=sid, parent=parent.system_id, hypothesis=hypothesis.strip(),
                               edit=graph_diff(parent, graph), attempt=attempt, pass_mark=mark, proposer=proposer)
        outcomes = self._outcomes()
        try:
            run, scored = self._run(graph, self.config.open, outcomes)
            _, parent_scored = self._run(parent, self.config.open, outcomes)
        except Exception as e:
            return self._finish(sid, "error", f"{type(e).__name__}: {e}", {}, {}, None)
        run.save(self.dir / "runs" / sid)
        scored.ledger.to_parquet(self.dir / "runs" / sid / "ledger.parquet", index=False)
        m = self._compare(self._accuracy(scored), self._accuracy(parent_scored), sid)
        reserve = {}
        if m["beats_market"] >= mark:
            with self.ledger.locked():
                use = self.state()["reserve_uses"] + 1
                self.ledger.append("reserve_opened", system_id=sid, use=use, pass_mark=rules.pass_mark(use))
            parts = [self._accuracy(self._run(graph, w, outcomes, states=run.states)[1]) for w in self.config.reserve]
            reserve = {**self._compare(pd.concat(parts), None, sid + "r"), "pass_mark": rules.pass_mark(use)}
            if reserve["beats_market"] >= reserve["pass_mark"]:
                decision, reason = "confirmed", "beat the market on open data and again on reserve data"
            else:
                decision, reason = "failed_retest", (
                    f"beat the market on open data ({m['beats_market']:.1%}) but not on reserve data "
                    f"({reserve['beats_market']:.1%}, needed {reserve['pass_mark']:.1%})")
        elif m["beats_parent"] >= mark:
            decision, reason = "improved", (f"more accurate than the baseline ({m['beats_parent']:.1%}), but does not beat the market "
                                            f"({m['beats_market']:.1%}, needed {mark:.1%})")
        else:
            decision, reason = "rejected", (f"beats the market with {m['beats_market']:.1%} confidence and the baseline with "
                                            f"{m['beats_parent']:.1%}; attempt {attempt} needed {mark:.1%}")
        return self._finish(sid, decision, reason, m, reserve, scored)

    def _finish(self, sid, decision, reason, open_, reserve, scored) -> dict:
        picks = {k: v for k, v in (scored.metrics if scored else {}).items() if k in ("recommended", "roi", "roi_p05", "roi_p95")}
        with self.ledger.locked():
            entry = self.ledger.append("result", system_id=sid, decision=decision, reason=reason, open=open_, reserve=reserve, picks=picks)
        self._mlflow(entry)
        return entry

    def _mlflow(self, entry: dict) -> None:
        if not self.mlflow_uri:
            return
        import mlflow

        mlflow.set_tracking_uri(self.mlflow_uri)
        name = f"study/{self.config.name}"
        if mlflow.get_experiment_by_name(name) is None:
            mlflow.create_experiment(name, artifact_location=(self.dir / "mlruns").as_uri())
        mlflow.set_experiment(name)
        reg = next(x for x in reversed(self.ledger.entries()) if x["kind"] == "registered" and x["system_id"] == entry["system_id"])
        with mlflow.start_run(run_name=entry["system_id"]):
            mlflow.set_tags({"decision": entry["decision"], "reason": entry["reason"], "hypothesis": reg["hypothesis"],
                             "parent": reg["parent"], "proposer": reg.get("proposer", "user"), "edit": "; ".join(reg["edit"])[:4000]})
            mlflow.log_params({"system_id": entry["system_id"], "attempt": reg["attempt"], "pass_mark": reg["pass_mark"]})
            mlflow.log_metrics({f"{p}_{k}": float(v) for p in ("open", "reserve", "picks") for k, v in entry[p].items()})
            mlflow.log_artifact(str(self.dir / "systems" / f"{entry['system_id']}.json"))
            if (runs := self.dir / "runs" / entry["system_id"]).exists():
                mlflow.log_artifacts(str(runs), "trace")

    def exam(self, system_id: str, passphrase: str) -> dict:
        """The one look at sealed data. Only for a confirmed system, once per study."""
        c, st = self.config, self.state()
        if not (c.exam and c.sealed_outcomes and c.vault):
            raise StudyError("this study has no sealed data")
        if system_id not in st["confirmed"]:
            raise StudyError(f"{system_id} has not beaten the market on both open and reserve data, so it cannot take the exam")
        if not (self.dir / c.sealed_outcomes).exists():
            raise StudyError("the sealed file does not exist yet; create the vault and seal the data first")
        blob = vault.unseal(self.dir / c.vault, self.dir / c.sealed_outcomes, passphrase)  # a wrong passphrase stops here, unspent
        with self.ledger.locked():
            if self.state()["exam_opened"]:
                raise StudyError("the sealed data has already been used; it can only be used once")
            self.ledger.append("exam_opened", system_id=system_id)
        sealed, graph = pd.read_parquet(io.BytesIO(blob)), self.system(system_id)
        states = self._run(graph, c.open, self._outcomes())[0].states
        m = self._compare(pd.concat([self._accuracy(self._run(graph, w, sealed, states=states)[1]) for w in c.exam]), None, system_id + "x")
        with self.ledger.locked():
            return self.ledger.append("exam_result", system_id=system_id, passed=m["beats_market"] >= c.rules.exam_confidence, metrics=m)

    # ------------------------------------------------------------ what an agent reads first

    def brief(self) -> str:
        """Everything an agent needs before proposing: the rules, the baseline and what was already tried."""
        e, st, r = self.ledger.entries(), self.state(), self.config.rules
        reg = {x["system_id"]: x for x in e if x["kind"] == "registered"}
        lessons: dict[str, list[str]] = {}
        for x in e:
            if x["kind"] == "lesson":
                lessons.setdefault(x["system_id"], []).append(x["text"])
        lines = [f"# Study: {self.config.name}", "",
                 f"- Baseline to beat: {st['baseline']}",
                 f"- Attempts so far: {st['attempts']}. The next one passes at {r.pass_mark(st['attempts'] + 1):.1%} confidence.",
                 f"- Reserve data used {st['reserve_uses']} time(s). The next retest passes at {r.pass_mark(st['reserve_uses'] + 1):.1%}.",
                 f"- Sealed data: {'used' if st['exam_opened'] else 'never opened' if self.config.exam else 'none'}.",
                 "- Only beating the market's own price counts as an edge.", "", "## Already tried"]
        lines += [f"- {x['name']} (before this study, {x['attempts']} attempts): {x['lesson']}" for x in e if x["kind"] == "imported"]
        for x in e:
            if x["kind"] == "result":
                h = reg[x["system_id"]]
                lines.append(f"- {x['system_id']} {x['decision'].upper()}: {h['hypothesis']} Edit: {'; '.join(h['edit'])}. Result: {x['reason']}."
                             + "".join(f" Lesson: {t}" for t in lessons.get(x["system_id"], [])))
        stops = [x for x in e if x["kind"] == "stopped"]
        if stops:
            lines += ["", "## New data or components asked for", *(f"- {n}" for n in stops[-1]["needs"])]
        return "\n".join(lines)


def main(argv: list[str]) -> None:
    if len(argv) < 2 or argv[1] not in ("brief", "test", "exam"):
        sys.exit(__doc__)
    try:
        study = Study(argv[0], mlflow_uri=f"sqlite:///{REPO_ROOT / 'mlflow.db'}")
        if argv[1] == "brief":
            print(study.brief())
        elif argv[1] == "test":
            print(json.dumps(study.test(Study._load_graph(Path(argv[2])), argv[3]), indent=2))
        else:
            print(json.dumps(study.exam(argv[2], getpass.getpass("Vault passphrase: ")), indent=2))
    except (StudyError, vault.VaultError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
