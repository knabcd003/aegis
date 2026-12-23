"""The run page must show exactly what a step saw: nothing newer, and nothing that changed since."""
import json

import pandas as pd
import pytest

from aegis_platform import run_store
from aegis_platform.executor import run_graph
from aegis_platform.run_store import RunNotFound, RunStore
from aegis_platform.settlement import score_picks
from tests.unit.platform import test_study as world

T = pd.Timestamp


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(run_store, "_library", lambda *a: world.LIB)
    run_store._source.cache_clear()
    r = run_graph(world.system("truth"), world.LIB, T("2024-06-01").date(), T("2024-06-05").date(), history_start=T("2024-01-01").date())
    out = r.save(tmp_path / "runs" / r.system_id)
    score_picks(r.recommendations, r.sources["q"], world.OUT).ledger.to_parquet(out / "ledger.parquet")
    store = RunStore([tmp_path])
    return store.get(store.list()[0]["id"])


def test_detail_lists_steps_connections_and_result(run):
    d = run.detail()
    assert {n["name"]: n["kind"] for n in d["nodes"]} == {"games": "source", "q": "source", "g": "block", "out": "block"}
    assert len(d["moments"]) == 10 and d["edge_counts"]["g.probs"]["moments"] == 10
    assert d["metrics"]["priced"] == 80 and json.dumps(d, allow_nan=False)


def test_step_output_is_what_was_sent_at_that_time(run):
    at = run.detail()["moments"][3]
    c = run.connection("g.probs", at)
    assert c["total"] == 8 and c["note"] is None and "as_of" not in [x["name"] for x in c["columns"]]
    assert {r["event_id"] for r in c["rows"]} == set(world.EV[world.EV.start_at == T(at) + pd.Timedelta(hours=1)].event_id)


def test_source_data_stops_at_the_decision_time(run):
    at = run.detail()["moments"][0]
    c = run.connection("q.rows", at, limit=500)
    seen = [T(r["available_at"]) for r in c["rows"]]
    assert seen and max(seen) <= T(at) and seen == sorted(seen, reverse=True)
    assert c["total"] < run.connection("q.rows", run.detail()["moments"][-1])["total"]


def test_changed_source_data_is_flagged(run):
    assert run.connection("q.rows")["note"] is None
    run.meta["source_fingerprints"]["q"] = "something else"
    assert "changed since this run" in run.connection("q.rows")["note"]


def test_search_and_paging(run):
    all_ = run.connection("g.probs", limit=500)
    want = all_["rows"][5]["contract_id"]
    found = run.connection("g.probs", search=want.upper())
    assert found["matched"] >= 1 and found["rows"][0]["contract_id"] == want and found["total"] == all_["total"]
    assert run.connection("g.probs", offset=5, limit=1)["rows"] == [all_["rows"][5]]


@pytest.mark.parametrize("ref", ["nope.rows", "q.nope", "../../x.rows", "g.../../run"])
def test_unknown_connections_are_refused(run, ref):
    with pytest.raises(RunNotFound):
        run.connection(ref)


def test_unknown_run_is_refused(run, tmp_path):
    with pytest.raises(RunNotFound):
        RunStore([tmp_path]).get("../../etc")


def test_run_without_decisions_still_opens(tmp_path, monkeypatch):
    monkeypatch.setattr(run_store, "_library", lambda *a: world.LIB)
    day = T("2025-06-01").date()  # after the last event
    run_graph(world.system("truth"), world.LIB, day, day).save(tmp_path / "runs" / "empty")
    store = RunStore([tmp_path])
    r = store.get(store.list()[0]["id"])
    assert r.detail()["moments"] == [] and r.picks()["total"] == 0
    with pytest.raises(LookupError, match="no decisions"):
        r.connection("g.probs")


def test_inside_shows_every_step_at_one_moment(run):
    at = run.detail()["moments"][3]
    d = run.inside(at)
    assert set(d["steps"]) == {"games", "q", "g", "out"} and d["following"] is None and json.dumps(d, allow_nan=False)
    assert d["steps"]["g"]["status"] == "ok" and d["steps"]["q"]["status"] == "data"
    look = d["steps"]["g"]["outputs"][0]
    assert look["total"] == run.connection("g.probs", at)["total"] and look["rows"] == run.connection("g.probs", at, limit=3)["rows"]


def test_step_has_its_inputs_history_and_code(run):
    at = run.detail()["moments"][3]
    s = run.step("g", at)
    assert [h["rows"] for h in s["history"]] == [8] * 10 and s["inputs"] and "class " in s["code"]
    chance = next(c for c in s["outputs"][0]["columns"] if c["name"] == "prob_yes")
    assert sum(chance["bars"]) == 8 and chance["low"] <= chance["middle"] <= chance["high"]
    seen = [h["rows"] for h in run.step("q", at)["history"]]
    assert seen == sorted(seen) and seen[3] == run.connection("q.rows", at)["total"]  # nothing newer than each moment
    with pytest.raises(RunNotFound):
        run.step("nope")


KEYS = [("contract_id", {"c1", "c2"}), ("player_id", {"p1"}), ("event_id", {"e1"}), ("team", {"KC"})]


@pytest.mark.parametrize("columns,kept", [
    ({"contract_id": ["c1", "c3"], "event_id": ["e1", "e1"]}, [0]),  # the contract decides, not the shared game
    ({"player_id": ["p2", "p1"], "team": ["KC", "KC"]}, [1]),  # a team mate is not the player
    ({"receiver_id": ["p1", "p9"], "event_id": ["e7", "e1"]}, [0]),  # same id under another name
    ({"event_id": ["e1", "e1", "e2"], "team": ["KC", "LV", "KC"]}, [0]),  # one side of one game
    ({"weather": ["rain"]}, []),
])
def test_following_keeps_only_what_is_about_it(columns, kept):
    rows = pd.DataFrame(columns)
    assert list(run_store._only(rows, KEYS).index) == kept
    assert len(run_store._only(rows, None)) == len(rows)


def test_picks_include_outcomes(run):
    p = run.picks()
    assert p["total"] == 80 and {"won", "pnl", "cost"} <= set(p["rows"][0])


def test_api_returns_404_not_500(monkeypatch, run, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.routers import runs
    monkeypatch.setattr(runs, "store", RunStore([tmp_path]))
    app = FastAPI()
    app.include_router(runs.router, prefix="/api/runs")
    c = TestClient(app)
    assert c.get("/api/runs").json()[0]["id"] == run.id
    assert c.get(f"/api/runs/{run.id}/connections/g.probs").json()["total"] == 8
    assert c.get(f"/api/runs/{run.id}/inside").status_code == 200 and c.get(f"/api/runs/{run.id}/inside/g").json()["name"] == "g"
    assert c.get(f"/api/runs/{run.id}/inside/nope").status_code == 404 and c.get(f"/api/runs/{run.id}/inside?at=garbage").status_code == 422
    assert c.get("/api/runs/nope").status_code == 404 and c.get(f"/api/runs/{run.id}/connections/nope.x").status_code == 404
    assert c.get(f"/api/runs/{run.id}/connections/g.probs?at=garbage").status_code == 422
