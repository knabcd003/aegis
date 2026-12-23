"""Can an agent find a real signal, and leave well alone when there is none?

A made-up market where the truth is known, so practising costs no looks at real data.
  signal     one source holds something the market does not know; another is noise that looks similar
  no_signal  only the noise is available. Good answers: stop, or propose and be rejected

    python -m aegis_agents.evals.hidden_signal [TRIALS] [--model NAME] [--workers N]

NAME is one of ``aegis_agents.llm.MODELS``; without it, the same models as a real study are used.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import Field

from aegis_platform.graph import SystemGraph
from aegis_platform.study import Study, StudyError
from aegis_sdk import Block, BlockParams, Library, Manifest, Picks, Port, Source, Table, current_rows

T, D = pd.Timestamp, pd.Timedelta
EVENTS = {"event_id": "str", "start_at": "time"}
QUOTES = {"contract_id": "str", "event_id": "str", "yes_bid": "float", "yes_ask": "float"}
SIGNAL = {"contract_id": "str", "value": "float"}
PROBS = {"contract_id": "str", "event_id": "str", "prob_yes": "float"}


def _sigmoid(x):
    return 1 / (1 + np.exp(-x))


def _source(id_: str, summary: str, columns: dict, frame: pd.DataFrame) -> type[Source]:
    frame = frame[["available_at", *columns]]

    class S(Source):
        id, version, manifest, outputs = id_, "1.0.0", Manifest(summary=summary), {"rows": Port(Table, columns=columns)}

        def load(self, request, params):
            t = frame["available_at"]
            return frame[(t >= T(request.start)) & (t < T(request.end) + D(days=1))].reset_index(drop=True)
    return S


def _latest(q, ctx):
    return q[q["available_at"] > ctx.as_of - D(hours=2)]


class PriceFollower(Block):
    id, version, manifest = "price_follower", "1.0.0", Manifest(summary="Uses the middle of bid and ask as the chance that YES wins.")
    inputs, outputs = {"quotes": Port(Table, columns=QUOTES)}, {"probs": Port(Table, columns=PROBS)}

    def compute(self, inputs, params, ctx):
        q = _latest(inputs["quotes"], ctx)
        return {"probs": q.assign(prob_yes=(q.yes_bid + q.yes_ask) / 2)[list(PROBS)].reset_index(drop=True)}


class SignalAdjuster(Block):
    id, version = "signal_adjuster", "1.0.0"
    manifest = Manifest(summary="Moves each probability up or down with a per-contract signal value.")
    inputs = {"probs": Port(Table, columns=PROBS), "signal": Port(Table, columns=SIGNAL)}
    outputs = {"probs": Port(Table, columns=PROBS)}

    class Params(BlockParams):
        strength: float = Field(0.4, ge=-2, le=2, description="Log-odds moved per unit of signal.")

    def compute(self, inputs, params, ctx):
        d = current_rows(inputs["probs"], ctx).merge(inputs["signal"].drop_duplicates("contract_id", keep="last")[list(SIGNAL)], on="contract_id", how="left")
        z = np.log(d.prob_yes / (1 - d.prob_yes)) + params.strength * d.value.fillna(0)
        return {"probs": d.assign(prob_yes=_sigmoid(z))[list(PROBS)]}


class PickAll(Block):
    id, version, manifest = "edge_picks", "1.0.0", Manifest(summary="Turns probabilities into YES picks.")
    inputs, outputs = {"probs": Port(Table, columns=PROBS)}, {"picks": Port(Picks)}

    def compute(self, inputs, params, ctx):
        d = current_rows(inputs["probs"], ctx)
        return {"picks": pd.DataFrame({"contract_id": d.contract_id, "event_id": d.event_id, "side": "YES", "prob": d.prob_yes, "recommend": True})}


def make_study(folder: Path | str, signal: bool = True, seed: int = 11) -> Study:
    folder, rng = Path(folder), np.random.default_rng(seed)
    start = [d + D(hours=h) for d in pd.date_range("2024-01-01", "2024-08-31") for h in (17, 20)]
    ev = pd.DataFrame({"event_id": [f"e{i}" for i in range(len(start))], "start_at": start, "available_at": T("2024-01-01")})
    c = ev.loc[ev.index.repeat(8), ["event_id", "start_at"]].reset_index(drop=True)
    n = len(c)
    c["contract_id"] = [f"c{i}" for i in range(n)]
    known, hidden = rng.normal(0, 1, n), rng.normal(0, 1, n)
    mid = _sigmoid(known).clip(.03, .97)
    c["yes_bid"], c["yes_ask"], c["available_at"] = mid - .01, mid + .01, c.start_at - D(hours=2)
    c["yes_won"], c["settled_at"] = rng.random(n) < _sigmoid(known + .6 * hidden), c.start_at + D(hours=4)

    lib = Library()
    items = [_source("event_schedule", "When each event starts.", EVENTS, ev), _source("exchange_quotes", "Bid and ask for each contract.", QUOTES, c),
             _source("post_counts", "How often each contract was mentioned in online posts, standardised.", SIGNAL, c.assign(value=rng.normal(0, 1, n))),
             PriceFollower, SignalAdjuster, PickAll]
    if signal:
        items.append(_source("site_measurements", "Measurements taken on site for each contract before the event, standardised. Not sent to the exchange.", SIGNAL, c.assign(value=hidden)))
    for i in items:
        lib.add_verified(i)
    base = SystemGraph(schedule="before_event", events="events.rows", lead_minutes=60, output="picks.picks",
                       nodes={"events": {"item": "event_schedule@1.0.0"}, "quotes": {"item": "exchange_quotes@1.0.0"},
                              "price": {"item": "price_follower@1.0.0"}, "picks": {"item": "edge_picks@1.0.0"}},
                       edges=[("quotes.rows", "price.quotes"), ("price.probs", "picks.probs")])
    (folder / "base.json").write_text(base.model_dump_json())
    c[["contract_id", "yes_won", "settled_at"]].to_parquet(folder / "outcomes.parquet")
    w = lambda a, b: {"start": a, "end": b, "history_start": "2024-01-01"}
    (folder / "study.json").write_text(json.dumps({
        "name": "practice", "baseline": "base.json", "quotes_item": "exchange_quotes@1.0.0", "outcomes": "outcomes.parquet",
        "open": w("2024-05-01", "2024-07-31"), "reserve": [w("2024-02-01", "2024-03-31")], "rules": {"bootstrap_samples": 2000}}))
    return Study(folder / "study.json", library=lib)


def trial(name: str, signal: bool, seed: int, ask) -> tuple[str, str]:
    from aegis_agents.improver import Improver
    from aegis_agents.llm import NoModelAvailable

    began = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        agent = Improver(make_study(tmp, signal, seed), ask, practice=True)
        try:
            steps = agent.run(3)
        except StudyError as e:
            steps = [{"action": "error", "reason": str(e)}]
        except NoModelAvailable as e:
            steps = [{"action": "unavailable", "reason": str(e)}]
        malformed = agent.log.read_text().count('"problem"') if agent.log.exists() else 0
    found, last = steps[-1].get("decision") == "confirmed", steps[-1]["action"]
    grade = "NO ANSWER" if last == "unavailable" else "PASS" if found == signal and last != "error" else "FAIL"
    lines = [f"{grade}  {name} #{seed}, {malformed} malformed replies, {time.time() - began:.0f}s"]
    lines += [f"    {s.get('decision') or s['action']} | " + "; ".join(s.get("edit") or s.get("needs") or [s.get("reason", "")])[:260] for s in steps]
    return grade, "\n".join(lines)


def main() -> None:
    from dotenv import load_dotenv

    from aegis_agents.llm import MODELS, ask_private, ask_with
    from aegis_sdk.store import REPO_ROOT

    a = argparse.ArgumentParser()
    a.add_argument("trials", type=int, nargs="?", default=1)
    a.add_argument("--model", choices=sorted(MODELS))
    a.add_argument("--workers", type=int, default=1, help="keep at 1 for Groq, whose per-minute limit is small")
    args = a.parse_args()
    load_dotenv(REPO_ROOT / ".env")
    ask = ask_with(args.model) if args.model else ask_private
    cases = [(name, signal, seed) for name, signal in (("signal", True), ("no_signal", False)) for seed in range(args.trials)]
    grades = []
    with ThreadPoolExecutor(args.workers) as ex:
        for grade, text in ex.map(lambda c: trial(*c, ask), cases):
            grades.append(grade)
            print(text, flush=True)
    print(f"{args.model or 'default'}: {grades.count('PASS')} of {len(grades)} passed")
    sys.exit(set(grades) != {"PASS"})


if __name__ == "__main__":
    main()
