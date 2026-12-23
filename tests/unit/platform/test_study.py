"""A made-up market where the truth is known, so each decision has one right answer."""
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest
from pydantic import Field

from aegis_platform import vault
from aegis_platform.executor import run_graph
from aegis_platform.graph import SystemGraph
from aegis_platform.settlement import SettlementResult
from aegis_platform.study import Study, StudyError
from aegis_sdk import Block, BlockParams, Label, Library, Manifest, Model, Picks, Port, Source, Table, current_rows

T, D = pd.Timestamp, pd.Timedelta
QUOTE = {"contract_id": "str", "event_id": "str", "yes_bid": "float", "yes_ask": "float", "truth": "float"}
GAME = {"event_id": "str", "start_at": "time"}
PROBS = {"contract_id": "str", "event_id": "str", "prob_yes": "float"}
OPEN = T("2024-06-01")


def world():
    """Two events a day all year, 8 contracts each. The market sees the truth through noise."""
    rng = np.random.default_rng(3)
    start = [d + D(hours=h) for d in pd.date_range("2024-01-01", "2024-12-31") for h in (17, 20)]
    ev = pd.DataFrame({"event_id": [f"e{i}" for i in range(len(start))], "start_at": start})
    c = ev.loc[ev.index.repeat(8)].reset_index(drop=True)
    c["contract_id"] = [f"c{i}" for i in range(len(c))]
    z = rng.normal(0, 1, len(c))
    c["truth"] = 1 / (1 + np.exp(-z))
    mid = (1 / (1 + np.exp(-(z + rng.normal(0, .45, len(c)))))).clip(.03, .97)
    c["yes_bid"], c["yes_ask"], c["available_at"] = mid - .01, mid + .01, c.start_at - D(hours=2)
    c["yes_won"], c["settled_at"] = rng.random(len(c)) < c.truth, c.start_at + D(hours=4)
    return ev.assign(available_at=T("2024-01-01")), c


EV, C = world()
OUT = C[["contract_id", "yes_won", "settled_at"]]


def _src(id_, cols, frame):
    class S(Source):
        id, version, manifest, outputs = id_, "1.0.0", Manifest(), {"rows": Port(Table, columns=cols)}

        def load(self, request, params):
            f = frame[["available_at", *cols]]
            return f[(f.available_at >= T(request.start)) & (f.available_at < T(request.end) + D(days=1))].reset_index(drop=True)
    return S


class Guess(Block):
    """mode: truth (real skill), market (none), lucky (skill on open data only)"""
    id, version, manifest = "guess", "1.0.0", Manifest()
    inputs, outputs = {"q": Port(Table, columns=QUOTE)}, {"probs": Port(Table, columns=PROBS)}

    class Params(BlockParams):
        mode: str = "market"
        noise: float = Field(0.0, ge=0, le=5)

    def compute(self, inputs, params, ctx):
        q = inputs["q"]
        q = q[q.available_at > ctx.as_of - D(hours=2)]
        skilled = params.mode == "truth" or (params.mode == "lucky" and ctx.as_of >= OPEN)
        p = q.truth if skilled else (q.yes_bid + q.yes_ask) / 2
        z = np.log(p / (1 - p)) + ctx.rng.normal(0, params.noise + (0.2 if params.mode == "lucky" and not skilled else 0), len(q))
        return {"probs": pd.DataFrame({"contract_id": q.contract_id, "event_id": q.event_id, "prob_yes": 1 / (1 + np.exp(-z))}).reset_index(drop=True)}


class ToPicks(Block):
    id, version, manifest = "to_picks", "1.0.0", Manifest()
    inputs, outputs = {"probs": Port(Table, columns=PROBS)}, {"picks": Port(Picks)}

    def compute(self, inputs, params, ctx):
        d = current_rows(inputs["probs"], ctx)
        return {"picks": pd.DataFrame({"contract_id": d.contract_id, "event_id": d.event_id, "side": "YES", "prob": d.prob_yes, "recommend": True})}


class Counter(Model):
    id, version, manifest, label = "counter", "1.0.0", Manifest(), Label(kind="contract_outcome")
    inputs, outputs = {"probs": Port(Table, columns=PROBS)}, {"probs": Port(Table, columns=PROBS)}
    seen: list = []

    def fit(self, inputs, labels, params, ctx):
        Counter.seen.append((ctx.as_of, labels.settled_at.max(), len(labels)))
        return len(labels)

    def compute(self, inputs, params, ctx, state):
        return {"probs": current_rows(inputs["probs"], ctx)[list(PROBS)]}


LIB = Library()
for item in (_src("t_games", GAME, EV), _src("t_quotes", QUOTE, C), Guess, ToPicks, Counter):
    LIB.add_verified(item)


def system(mode="market", noise=0.0, model=False):
    nodes = {"games": {"item": "t_games@1.0.0"}, "q": {"item": "t_quotes@1.0.0"},
             "g": {"item": "guess@1.0.0", "params": {"mode": mode, "noise": noise}}, "out": {"item": "to_picks@1.0.0"}}
    edges = [("q.rows", "g.q"), ("g.probs", "out.probs")]
    if model:
        nodes["m"], edges = {"item": "counter@1.0.0"}, [edges[0], ("g.probs", "m.probs"), ("m.probs", "out.probs")]
    return SystemGraph(schedule="before_event", events="games.rows", lead_minutes=60, nodes=nodes, edges=edges, output="out.picks")


PASS = "correct horse battery"


@pytest.fixture
def study(tmp_path):
    (tmp_path / "base.json").write_text(system(noise=1.0).model_dump_json())
    sealed = OUT.settled_at >= T("2024-10-01")
    OUT[~sealed].to_parquet(tmp_path / "outcomes.parquet")
    OUT[sealed].to_parquet(tmp_path / "s.parquet")
    vault.init(tmp_path / "vault", PASS)
    vault.seal(tmp_path / "vault", tmp_path / "s.parquet", tmp_path / "sealed.bin")
    w = lambda a, b: {"start": a, "end": b, "history_start": "2024-01-01"}
    (tmp_path / "study.json").write_text(json.dumps({
        "name": "t", "baseline": "base.json", "quotes_item": "t_quotes@1.0.0", "outcomes": "outcomes.parquet", "sealed_outcomes": "sealed.bin",
        "vault": "vault", "open": w("2024-06-01", "2024-07-15"), "reserve": [w("2024-02-01", "2024-03-15")], "exam": [w("2024-10-02", "2024-11-15")],
        "rules": {"bootstrap_samples": 2000}}))
    return Study(tmp_path / "study.json", library=LIB)


H = "This change should make the prices more accurate."


def test_real_skill_is_confirmed_and_passes_the_exam_once(study):
    r = study.test(system("truth"), H)
    assert r["decision"] == "confirmed", r["reason"]
    with pytest.raises(vault.VaultError, match="wrong passphrase"):
        study.exam(r["system_id"], "not the passphrase")
    assert not study.state()["exam_opened"]
    assert study.exam(r["system_id"], PASS)["passed"]
    with pytest.raises(StudyError, match="only be used once"):
        study.exam(r["system_id"], PASS)


def test_luck_on_open_data_fails_the_retest(study):
    r = study.test(system("lucky"), H)
    assert r["decision"] == "failed_retest" and r["open"]["beats_market"] > .8
    assert study.state()["baseline"] == study.ledger.entries()[0]["baseline"]
    with pytest.raises(StudyError, match="cannot take the exam"):
        study.exam(r["system_id"], PASS)


def test_copying_the_market_improves_the_baseline_but_is_no_edge(study):
    r = study.test(system("market"), H)
    assert r["decision"] == "improved" and r["open"]["beats_market"] == 0
    assert study.state()["baseline"] == r["system_id"]


def test_worse_system_is_rejected_and_pass_mark_rises(study):
    assert study.test(system(noise=2.0), H)["decision"] == "rejected"
    study.test(system(noise=3.0), H)
    marks = [x["pass_mark"] for x in study.ledger.entries() if x["kind"] == "registered"]
    assert marks == pytest.approx([.8, .9])
    study.import_history("earlier work", attempts=18, reserve_uses=1, lesson="Nothing worked.")
    assert "passes at 99.0%" in study.brief() and "Nothing worked." in study.brief()


def test_same_system_is_not_tested_twice(study):
    study.test(system(noise=2.0), H)
    with pytest.raises(StudyError, match="already tested: rejected"):
        study.test(system(noise=2.0), "The same thing again, worded differently.")


def test_hypothesis_is_on_record_before_the_run(study, monkeypatch):
    monkeypatch.setattr(study, "_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = study.test(system("truth"), H)
    assert [x["kind"] for x in study.ledger.entries()][-2:] == ["registered", "result"] and r["decision"] == "error"
    assert study.state()["attempts"] == 1


def test_history_and_rules_cannot_be_changed(study):
    study.test(system(noise=2.0), H)
    text = study.ledger.path.read_text()
    study.ledger.path.write_text(text.replace('"rejected"', '"confirmed"'))
    with pytest.raises(StudyError, match="was changed after it was written"):
        study.state()
    study.ledger.path.write_text(text)
    study.path.write_text(study.path.read_text().replace("2000", "3000"))
    with pytest.raises(StudyError, match="fixed"):
        Study(study.path, library=LIB)


def test_study_opened_before_a_setting_existed_still_loads(study):
    e = study.ledger.entries()[0]
    body = {k: v for k, v in e.items() if k != "hash"}
    del body["config"]["fee_rate"]
    study.ledger.path.write_text(json.dumps({**body, "hash": study.ledger._hash(body)}) + "\n")
    Study(study.path, library=LIB)
    study.path.write_text(json.dumps({**json.loads(study.path.read_text()), "fee_rate": 0.0}))
    with pytest.raises(StudyError, match="fee_rate"):
        Study(study.path, library=LIB)


def test_fee_reaches_the_score(study):
    def paid(rate):
        s = study.config.model_copy(update={"fee_rate": rate})
        study.config = s
        return study._run(system("truth"), s.open, study._outcomes())[1].ledger["fee"].sum()
    assert paid(0.0) == 0 < paid(0.07)


def test_baseline_that_prices_nothing_does_not_crash(study):
    a = study._accuracy(study._run(system("truth"), study.config.open, study._outcomes())[1])
    m = study._compare(a, study._accuracy(SettlementResult(pd.DataFrame(), {}, pd.DataFrame(), pd.DataFrame())), "s")
    assert m["compared_on"] == len(a) and m["beats_parent"] > .8


def test_overlapping_windows_are_refused(study):
    study.path.write_text(study.path.read_text().replace("2024-07-15", "2024-10-05"))
    with pytest.raises(ValueError, match="overlap"):
        Study(study.path, library=LIB)


def test_models_only_learn_from_settled_outcomes():
    Counter.seen = []
    r = run_graph(system(model=True), LIB, date(2024, 6, 1), date(2024, 6, 30), history_start=date(2024, 1, 1), outcomes=OUT[OUT.settled_at >= T("2024-06-01 05:00")])
    fits, final = Counter.seen[:-1], Counter.seen[-1]
    assert len(fits) == 5 and all(newest <= as_of for as_of, newest, _ in fits)  # weekly refits
    assert r.states["m"] == final[2]
    assert (r.node_trace.query("node == 'm'").status.iloc[0]) == "warmup"
    Counter.seen = []
    run_graph(system(model=True), LIB, date(2024, 2, 1), date(2024, 2, 5), history_start=date(2024, 1, 1), states=r.states)
    assert not Counter.seen  # frozen


def test_sealed_file_is_unreadable_and_the_original_is_gone(study):
    blob = (study.dir / "sealed.bin").read_bytes()
    assert not (study.dir / "s.parquet").exists() and b"PAR1" not in blob and b"contract_id" not in blob


def test_results_reach_mlflow(study, tmp_path):
    import mlflow
    before = mlflow.get_tracking_uri()
    try:
        study.mlflow_uri = f"sqlite:///{tmp_path / 'm.db'}"
        r = study.test(system("market"), H)
        run = mlflow.search_runs(experiment_names=["study/t"]).iloc[0]
        assert run["tags.decision"] == "improved" and run["tags.hypothesis"] == H
        assert run["metrics.open_beats_parent"] == pytest.approx(r["open"]["beats_parent"])
    finally:
        mlflow.set_tracking_uri(before)
