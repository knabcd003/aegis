import copy
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from aegis_platform.executor import run_graph
from aegis_platform.graph import GraphError, SystemGraph, compile_graph
from aegis_platform.portfolio import score_weights
from aegis_sdk.store import load_library

ROOT = Path(__file__).resolve().parents[3]
LIB = load_library([ROOT / "library"])
BASE = {
    "universe": ["AAA", "BBB", "CCC"], "schedule": "daily_close",
    "nodes": {"px": {"item": "yfinance_prices@1.0.0"},
              "ret": {"item": "trailing_return@1.0.0", "params": {"lookback": 5, "min_periods": 5}},
              "top": {"item": "top_k@1.0.0", "params": {"k": 1}},
              "wts": {"item": "equal_weight@1.0.0", "params": {"per_position": 0.5}}},
    "edges": [["px.prices", "ret.prices"], ["ret.returns", "top.scores"], ["top.mask", "wts.mask"]],
    "output": "wts.weights",
}


def graph(**changes):
    g = copy.deepcopy(BASE)
    for path, value in changes.items():
        *parents, last = path.split("__")
        d = g
        for p in parents:
            d = d[p]
        d[last] = value
    return SystemGraph.model_validate(g)


def bars(n=30, seed=0):
    rng, dates = np.random.default_rng(seed), pd.bdate_range("2024-01-01", periods=n)
    return pd.concat([pd.DataFrame({"date": dates, "ticker": t, "available_at": dates + pd.Timedelta(hours=16),
                                    "open": p, "close": p}) for t in BASE["universe"]
                      for p in [100 * np.exp(np.cumsum(rng.normal(0, .02, n)))]], ignore_index=True)


def run(df, g=None):
    return run_graph(g or graph(), LIB, date(2024, 1, 1), date(2024, 12, 31), sources={"px": df})


@pytest.mark.parametrize("changes, message", [
    ({"nodes__top__params": {"k": 0}}, "param 'k'"),
    ({"nodes__top__item": "top_k"}, "pin a version"),
    ({"nodes__top__item": "nope@1.0.0"}, "no item nope@1.0.0"),
    ({"edges": [["px.prices", "ret.prices"], ["px.prices", "top.scores"], ["top.mask", "wts.mask"]]}, "PriceFrame cannot feed ScoreFrame"),
    ({"edges": [["px.prices", "ret.prices"], ["top.mask", "wts.mask"]]}, "inputs ['scores'] are not connected"),
    ({"output": "top.mask"}, "a system must output one of"),
    ({"schedule": "whenever"}, "unknown schedule"),
])
def test_bad_graphs_are_explained(changes, message):
    with pytest.raises(GraphError) as e:
        compile_graph(graph(**changes), LIB)
    assert message in str(e.value)


def test_system_id_ignores_description_and_edge_order():
    a, b = graph(), graph(description="renamed", edges=BASE["edges"][::-1])
    assert a.system_id == b.system_id != graph(nodes__top__params={"k": 2}).system_id


def test_future_data_cannot_change_past_rows():
    df = bars()
    cut = df.date.unique()[19]
    changed = df.copy()
    changed.loc[changed.date > cut, ["open", "close"]] *= 3
    a, b = run(df), run(changed)
    for edge in a.edges:
        pd.testing.assert_frame_equal(a.edges[edge].loc[:cut], b.edges[edge].loc[:cut])
    assert not a.edges["ret.returns"].equals(b.edges["ret.returns"])


def test_restated_bar_is_only_visible_once_published():
    df = bars()
    day, later = df.date.unique()[10], df.date.unique()[15]
    fix = df[(df.date == day) & (df.ticker == "AAA")].assign(close=1.0, available_at=pd.Timestamp(later) + pd.Timedelta(hours=9))
    a, b = run(df).edges["ret.returns"], run(pd.concat([df, fix], ignore_index=True)).edges["ret.returns"]
    before = a.index < later
    pd.testing.assert_frame_equal(a[before], b[before])
    assert b.loc[later, "AAA"] != a.loc[later, "AAA"]  # 5 days after the restated bar


def test_runs_are_reproducible_and_fully_traced(tmp_path):
    a, b = run(bars()), run(bars())
    assert list(a.edge_trace.fingerprint) == list(b.edge_trace.fingerprint)
    assert set(a.edge_trace.edge) == {"ret.returns", "top.mask", "wts.weights"}
    assert (a.node_trace.query("node == 'ret'").status.iloc[:5] == "warmup").all()
    out = a.save(tmp_path / "trace")
    assert pd.read_parquet(out / "rows__wts.weights.parquet").equals(a.edges["wts.weights"])


def test_over_allocation_is_recorded_and_scaled():
    df = bars()
    r = run(df, graph(nodes__top__params={"k": 3}))
    s = score_weights(r.recommendations, df, r.days, BASE["universe"])
    assert s.gross_breaches[0]["gross"] == pytest.approx(1.5)


def test_catalog_is_current():
    import json
    from aegis_sdk.store import _file_hash, _sdk_hash, item_files
    cat = json.loads((ROOT / "library/catalog.json").read_text())
    assert cat["sdk_hash"] == _sdk_hash(), "run: python -m aegis_sdk.store"
    assert {i["file_hash"] for i in cat["items"]} == {_file_hash(p) for p in item_files(ROOT / "library")}
