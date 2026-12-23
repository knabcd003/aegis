"""Acceptance test (SDK contract §14): the sector rotation graph reproduces MLflow run 7247d8b… exactly."""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from aegis_platform.executor import run_graph
from aegis_platform.graph import SystemGraph
from aegis_platform.portfolio import PortfolioSettings, score_weights
from aegis_sdk.store import load_library

ROOT = Path(__file__).resolve().parents[3]
REF = ROOT / "mlruns/1/7247d8b39c15487b8a7333af1b6eeda4/artifacts"
GRAPH = SystemGraph.model_validate_json((ROOT / "systems/sector_rotation.json").read_text())

pytestmark = pytest.mark.skipif(
    not (REF / "portfolio_nav.csv").exists() or not list((ROOT / "data/ledger/prices").glob("XLK_*.parquet")),
    reason="reference run artifacts or cached prices are not on this machine")


@pytest.fixture(scope="module")
def run():
    return run_graph(GRAPH, load_library([ROOT / "library"]), date(2019, 1, 1), date(2023, 12, 31), history_start=date(2018, 1, 1))


@pytest.fixture(scope="module")
def scored(run):
    return score_weights(run.recommendations, run.sources["px"], run.days, GRAPH.universe, PortfolioSettings(max_gross=1.02))


def test_nav_matches_every_day(scored):
    ref = pd.read_csv(REF / "portfolio_nav.csv", parse_dates=["date"]).set_index("date")["nav"]
    assert list(scored.nav.index) == list(ref.index)
    pd.testing.assert_series_equal(scored.nav, ref, check_names=False, check_index_type=False, check_freq=False, rtol=1e-12)


def test_trades_match(scored):
    ref = pd.read_json(REF / "paired_trade_log.jsonl", lines=True)
    sells = [t for t in scored.trades if t["action"] == "SELL"]
    key = lambda t, d, s, p: (t, pd.Timestamp(d).date().isoformat(), int(s), round(p, 8))
    got = sorted(key(t["ticker"], t["fill_date"], t["shares"], t["fill_price"]) for t in sells)
    want = sorted(key(r.ticker, r.exit_date, r.shares, r.exit_price) for r in ref.itertuples())
    assert len(want) == 196
    assert set(got) <= set(want) and len(got) >= len(want) - 3  # positions still open at the end are closed in the log only
    assert not scored.gross_breaches


def test_default_settings_expose_the_over_allocation(run):
    r = score_weights(run.recommendations, run.sources["px"], run.days, GRAPH.universe)
    assert len(r.gross_breaches) == len(run.recommendations)
    assert run.edge_trace.query("edge == 'wts.weights'")["sum"].max() == pytest.approx(1.02)
