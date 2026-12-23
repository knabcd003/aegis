"""Everything saved about each pipeline, gathered for its dashboard. Read-only.

A pipeline is a study with every system related to it, or a saved system that has no study yet.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Optional

import pandas as pd

from aegis_platform.graph import SystemGraph
from aegis_platform.run_store import Run, RunNotFound, RunStore, _library, _source, describe_nodes, titles, workspace_library, workspaces
from aegis_platform.study import Ledger, StudyConfig


def _words(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


class Pipeline:
    def __init__(self, workspace: Path, name: str, systems: dict[str, SystemGraph], runs: list[Run], study_dir: Optional[Path] = None):
        self.workspace, self.name, self.systems, self.study_dir = workspace, name, systems, study_dir
        self.runs = sorted(runs, key=lambda r: (r.folder / "run.json").stat().st_mtime, reverse=True)
        self.config = StudyConfig.model_validate_json((study_dir / "study.json").read_text()) if study_dir else None
        self.entries = Ledger(study_dir / "ledger.jsonl").entries() if study_dir else []

    # ------------------------------------------------------------ progress

    def _of(self, kind: str) -> list[dict]:
        return [e for e in self.entries if e["kind"] == kind]

    def attempts(self) -> list[dict]:
        """Each tested system, newest first: the idea, the verdict and what was learned."""
        results = {e["system_id"]: e for e in self._of("result")}
        run_of = {r.meta["system_id"]: r.id for r in reversed(self.runs)}
        out = []
        for e in self._of("registered"):
            r = results.get(e["system_id"], {})
            out.append({
                "system_id": e["system_id"], "at": e["at"], "attempt": e["attempt"], "hypothesis": e["hypothesis"], "edit": e["edit"],
                "proposer": e.get("proposer", "user"), "pass_mark": e["pass_mark"], "decision": r.get("decision"), "reason": r.get("reason"),
                "first_test": (r.get("open") or {}).get("beats_market"), "retest": (r.get("reserve") or {}).get("beats_market"),
                "retest_pass_mark": (r.get("reserve") or {}).get("pass_mark"), "picks": r.get("picks") or {},
                "lessons": [x["text"] for x in self._of("lesson") if x["system_id"] == e["system_id"]], "run_id": run_of.get(e["system_id"])})
        return out[::-1]

    def progress(self) -> Optional[dict]:
        if not self.config:
            return None
        tried, exam = self.attempts(), next(iter(self._of("exam_result")), None)
        earlier = self._of("imported")
        n = len(tried) + sum(e["attempts"] for e in earlier)
        used = len(self._of("reserve_opened")) + sum(e["reserve_uses"] for e in earlier)
        windows, today = self.config.exam, date.today()
        sealed = bool(self.config.sealed_outcomes) and (self.study_dir / self.config.sealed_outcomes).exists()
        return {
            "attempts": n, "attempts_before_study": n - len(tried), "next_pass_mark": self.config.rules.pass_mark(n + 1),
            "passed_first": sum(a["retest"] is not None for a in tried), "retests": used, "next_retest_mark": self.config.rules.pass_mark(used + 1),
            "confirmed": sum(a["decision"] == "confirmed" for a in tried),
            "exam": ("passed" if exam["passed"] else "failed") if exam else "used" if self._of("exam_opened") else "none" if not windows
            else "waiting" if max(w.end for w in windows) >= today else "locked" if sealed else "unlocked",
            "exam_needs": self.config.rules.exam_confidence}

    def status(self) -> dict:
        p = self.progress()
        if p is None:
            return {"state": "unstudied", "label": "Not tested yet", "next": "It has no study, so nothing has judged it against a market."}
        if p["exam"] == "passed":
            return {"state": "proven", "label": "Passed its final test", "next": "Its picks beat the market on data nobody had looked at."}
        if p["exam"] in ("failed", "used"):
            return {"state": "failed", "label": "Failed its final test", "next": "The final test can only be used once, so a new idea needs a new study."}
        if p["confirmed"]:
            return {"state": "ready", "label": "Beat the market twice", "next": "Next is the final test, which can only be used once."}
        if not p["attempts"]:
            return {"state": "new", "label": "No attempts yet", "next": f"The first attempt needs {p['next_pass_mark']:.0%} confidence."}
        return {"state": "searching", "label": "No edge found yet", "next": f"The next attempt needs {p['next_pass_mark']:.1%} confidence that it beats the market."}

    def needs_you(self) -> list[str]:
        """Things only the owner can do."""
        p = self.progress()
        if p and p["exam"] == "unlocked":
            return ["Lock away the final test. Its results can still be read by anyone working on this pipeline. It needs a passphrase that only you know."]
        return []

    def activity(self) -> list[dict]:
        idea = {e["system_id"]: e["hypothesis"] for e in self._of("registered")}
        verb = {"confirmed": "Beat the market twice", "improved": "Improved on the previous version", "rejected": "Tested an idea that did not help",
                "failed_retest": "An idea passed its first test but failed the retest", "error": "A test stopped with an error"}
        out = []
        for e in self.entries:
            text, more = {
                "study_opened": lambda: ("Study opened", None),
                "imported": lambda: ("Earlier work recorded", e["lesson"]),
                "stopped": lambda: ("The agent stopped and asked for new data", e["reason"]),
                "result": lambda: (verb.get(e["decision"], e["decision"]), idea.get(e["system_id"])),
                "exam_result": lambda: ("Passed the final test" if e["passed"] else "Failed the final test", None),
            }.get(e["kind"], lambda: (None, None))()
            if text:
                out.append({"at": e["at"], "text": text, "more": more})
        return out[::-1]

    # ------------------------------------------------------------ what the dashboards read

    def _current(self) -> SystemGraph:
        """The version to beat, or for a system without a study, the system itself."""
        if self.entries:
            kept = [e["system_id"] for e in self._of("result") if e["decision"] in ("improved", "confirmed")]
            sid = kept[-1] if kept else self.entries[0]["baseline"]
            if sid in self.systems:
                return self.systems[sid]
        return next(iter(self.systems.values()))

    def summary(self) -> dict:
        g, activity = self._current(), self.activity()
        c = self.config
        times = [a["at"] for a in activity[:1]] + [r.summary()["saved_at"] for r in self.runs[:1]]
        return {
            "id": self.name, "title": (c and c.title) or _words(c.name if c else self.name), "goal": (c and c.goal) or g.description,
            "workspace": self.workspace.name, "status": self.status(), "progress": self.progress(), "needs_you": self.needs_you(),
            "runs": len(self.runs), "systems": len(self.systems), "last_activity": max(times, key=pd.Timestamp) if times else None}

    def detail(self) -> dict:
        g, problems, lib = self._current(), [], None
        try:
            lib = _library(*workspace_library(self.workspace))
        except Exception as e:  # everything else is still readable
            problems.append(f"The library could not be loaded, so descriptions are missing: {e}")
        graph = g.model_dump(mode="json")
        stops, c = self._of("stopped"), self.config
        window = lambda w: {"start": str(w.start), "end": str(w.end)}
        return {
            **self.summary(), "problems": problems, "attempts": self.attempts(), "activity": self.activity(),
            "current": {"system_id": g.system_id, "description": g.description, "graph": {k: v for k, v in graph.items() if k != "nodes"},
                        "nodes": describe_nodes(graph, lib, titles(self.workspace)), "run_id": next((r.id for r in self.runs if r.meta["system_id"] == g.system_id), None)},
            "earlier": [{"name": e["name"], "attempts": e["attempts"], "lesson": e["lesson"]} for e in self._of("imported")],
            "wanted": {"at": stops[-1]["at"], "reason": stops[-1]["reason"], "needs": stops[-1]["needs"]} if stops else None,
            "windows": {"practice": window(c.open), "retest": [window(w) for w in c.reserve], "final": [window(w) for w in c.exam]} if c else None,
            "run_list": [r.summary() for r in self.runs]}

    def data(self) -> list[dict]:
        """How much each data source holds and how recent it is."""
        if not self.config:
            return []  # without a study there is no window to load
        key, now, out = workspace_library(self.workspace), pd.Timestamp.now("UTC").tz_localize(None), []
        lib = _library(*key)
        for name, n in self._current().nodes.items():
            cls = lib.get(n.item)
            if cls.kind != "source":
                continue
            row = {"name": name, "item": n.item, "summary": cls.manifest.summary, "rows": 0, "newest": None, "problem": None}
            try:
                f, _ = _source(*key, n.item, json.dumps(n.params, sort_keys=True), (), str(self.config.open.history_start), str(date.today()))
                times = [f[c][f[c] <= now].max() for c in f.columns if pd.api.types.is_datetime64_any_dtype(f[c])]
                newest = max((t for t in times if pd.notna(t)), default=None)
                row |= {"rows": len(f), "newest": newest.isoformat() if newest is not None else None}
            except Exception as e:
                row["problem"] = f"{type(e).__name__}: {e}"
            out.append(row)
        return out


class PipelineStore:
    def __init__(self, folders: Optional[list[Path]] = None):
        self.folders = folders

    def pipelines(self) -> dict[str, Pipeline]:
        found: list[Pipeline] = []
        all_runs = list(RunStore(self.folders).runs().values())
        for w in self.folders or workspaces():
            runs = [r for r in all_runs if r.workspace == w]
            named = {p: SystemGraph.model_validate_json(p.read_text()) for p in sorted(w.glob("systems/*.json"))}
            graphs = {g.system_id: g for g in [*(SystemGraph.model_validate(r.graph) for r in runs), *named.values()]}
            taken: set[str] = set()
            for path in sorted(w.glob("studies/*/study.json")):
                own = {g.system_id: g for g in (SystemGraph.model_validate_json(p.read_text()) for p in path.parent.glob("systems/*.json"))}
                family = self._related(set(own), {**graphs, **own})
                taken |= family
                found.append(Pipeline(w, path.parent.name, {s: {**graphs, **own}[s] for s in family},
                                      [r for r in runs if r.meta["system_id"] in family], path.parent))
            for sid, g in graphs.items():
                if sid not in taken:
                    name = next((p.stem for p, x in named.items() if x.system_id == sid), sid)
                    found.append(Pipeline(w, name, {sid: g}, [r for r in runs if r.meta["system_id"] == sid]))
        out: dict[str, Pipeline] = {}
        for p in found:
            if p.name in out:
                p.name = f"{p.name}-{p.workspace.name}"
            out[p.name] = p
        return out

    @staticmethod
    def _related(start: set[str], graphs: dict[str, SystemGraph]) -> set[str]:
        """``start`` plus every system linked to it by descent, in either direction."""
        family, grew = set(start), True
        while grew:
            linked = {s for s, g in graphs.items() if g.derived_from in family} | {graphs[s].derived_from for s in family if s in graphs}
            new = {s for s in linked if s in graphs} - family
            family, grew = family | new, bool(new)
        return family & set(graphs)

    def list(self) -> list[dict]:
        rows = [p.summary() for p in self.pipelines().values()]
        return sorted(rows, key=lambda p: pd.Timestamp(p["last_activity"] or "1970-01-01T00:00:00Z"), reverse=True)

    def activity(self, limit: int = 12) -> list[dict]:
        rows = [{**a, "pipeline": p.name, "title": p.summary()["title"]} for p in self.pipelines().values() for a in p.activity()]
        return sorted(rows, key=lambda a: pd.Timestamp(a["at"]), reverse=True)[:limit]

    def get(self, name: str) -> Pipeline:
        try:
            return self.pipelines()[name]
        except KeyError:
            raise RunNotFound(f"no pipeline {name}") from None
