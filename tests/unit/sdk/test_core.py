"""Port types, ports, params, context, fingerprints and the library."""
import json

import numpy as np
import pandas as pd
import pytest
from pydantic import Field, ValidationError

from aegis_sdk import (
    BlockParams, Context, Library, LibraryError, MarketSeries, MaskFrame, Port, PriceFrame, RegimeSeries,
    ScoreFrame, Weights, describe_types, fingerprint, resolve_min_history,
)
from tests.unit.sdk.fixtures import bad_items as b
from tests.unit.sdk.fixtures import good_items as g

U = ["A", "B", "C"]


# ---------------------------------------------------------------- types

def test_score_row_rules():
    assert ScoreFrame.check_row(pd.Series({"A": 1.0, "B": np.nan}), U) == []
    assert ScoreFrame.check_row(pd.Series({"A": np.inf}), U)
    assert ScoreFrame.check_row(pd.Series({"Z": 1.0}), U)          # outside universe
    assert ScoreFrame.check_row(pd.Series({"A": True}), U)         # bool is not a score
    assert ScoreFrame.check_row([1.0], U)                          # not a Series


def test_mask_and_weights_rows():
    assert MaskFrame.check_row(pd.Series({"A": True, "B": False}), U) == []
    assert MaskFrame.check_row(pd.Series({"A": 1.0}), U)
    assert Weights.check_row(pd.Series({"A": 0.5, "B": 0.5}), U) == []
    assert Weights.check_row(pd.Series({"A": 0.34, "B": 0.34, "C": 0.34}), U) == []  # gross is a platform check
    assert Weights.check_row(pd.Series({"A": -0.1}), U)
    assert Weights.check_row(pd.Series({"A": np.nan}), U)


def test_market_and_regime_rows():
    assert MarketSeries.check_row(1.5, U) == []
    assert MarketSeries.check_row(float("nan"), U) == []
    assert MarketSeries.check_row(True, U)
    assert MarketSeries.check_row(float("inf"), U)
    port = Port(RegimeSeries, categories=("bull", "bear"))
    assert RegimeSeries.check_row("bull", U, port) == []
    assert RegimeSeries.check_row("sideways", U, port)


def test_price_history_shape():
    assert PriceFrame.check_history(g.price_frame({"A": [1, 2], "B": [3, 4]}), U) == []
    flat = pd.DataFrame({"A": [1.0]}, index=pd.bdate_range("2023-01-02", periods=1))
    assert PriceFrame.check_history(flat, U)
    assert not PriceFrame.emittable and PriceFrame.check_row(pd.Series(dtype=float), U)


def test_type_vocabulary_is_describable():
    names = [t["name"] for t in describe_types()]
    assert names == ["PriceFrame", "ScoreFrame", "MaskFrame", "MarketSeries", "RegimeSeries", "EventStream", "Weights", "Table", "Picks"]
    json.dumps(describe_types())


# ---------------------------------------------------------------- ports / params

class _P(BlockParams):
    lookback: int = Field(63, ge=5, le=504, description="x")
    fast: int = Field(20, ge=1, le=100, description="x")


def test_min_history_expressions():
    p = _P()
    assert resolve_min_history(10, p) == 10
    assert resolve_min_history("lookback + 1", p) == 64
    assert resolve_min_history("max(lookback, fast) * 2", p) == 126
    for bad in ("lookbak + 1", "__import__('os')", "lookback / 2", "0", True, 1.5):
        with pytest.raises(ValueError):
            resolve_min_history(bad, p)


def test_params_forbid_unknown_keys_and_are_frozen():
    with pytest.raises(ValidationError):
        _P(lookbak=10)
    with pytest.raises(ValidationError):
        _P(lookback=1000)
    p = _P()
    with pytest.raises(ValidationError):
        p.lookback = 10
    assert dict(p) == {"lookback": 63, "fast": 20}


# ---------------------------------------------------------------- context / fingerprint

def test_context_rng_is_seeded_per_run_node_date():
    a = Context("2023-06-30", "run", "node").rng.random(3)
    assert np.array_equal(a, Context("2023-06-30", "run", "node").rng.random(3))
    assert not np.array_equal(a, Context("2023-07-03", "run", "node").rng.random(3))
    assert not np.array_equal(a, Context("2023-06-30", "run", "other").rng.random(3))


def test_context_llm_unavailable_by_default_and_notes():
    ctx = Context("2023-06-30", "run", "node")
    with pytest.raises(RuntimeError):
        ctx.llm
    with pytest.raises(AttributeError):
        ctx.as_of = pd.Timestamp("2024-01-01")
    ctx.note("nan_tickers", 3)
    ctx.note("obj", object())
    assert ctx.notes["nan_tickers"] == 3 and isinstance(ctx.notes["obj"], str)


def test_fingerprint():
    s = pd.Series({"A": 1.0, "B": np.nan})
    assert fingerprint(s) == fingerprint(s.copy())
    assert fingerprint(s) != fingerprint(pd.Series({"A": 1.0, "B": 0.0}))
    assert fingerprint(float("nan")) == fingerprint(float("nan"))
    assert fingerprint({"b": 1, "a": 2}) == fingerprint({"a": 2, "b": 1})
    df = g.price_frame({"A": [1, 2]})
    assert fingerprint(df) != fingerprint(df.rename(columns={"A": "B"}, level="ticker"))


# ---------------------------------------------------------------- library

@pytest.fixture
def lib():
    lib = Library()
    for cls in (g.TrailingReturn, g.TopK, g.TrendRegime, g.MeanLabelModel, g.FakePrices):
        assert lib.register(cls).passed
    return lib


def test_failed_item_is_not_registered(lib):
    report = lib.register(b.ReadsClock)
    assert not report.passed and "reads_clock" not in lib


def test_version_cannot_be_reused_by_another_class(lib):
    class Imposter(g.TrailingReturn):
        pass
    report = lib.register(Imposter)
    assert not report.passed and "version_taken" in report.issue_codes()
    assert lib.register(g.TrailingReturn).passed  # re-registering the same class is fine


def test_get_latest_and_exact(lib):
    class TrailingReturnV2(g.TrailingReturn):
        version = "1.10.0"
    assert lib.register(TrailingReturnV2).passed
    assert lib.get("trailing_return") is TrailingReturnV2      # 1.10.0 > 1.0.0 numerically
    assert lib.get("trailing_return@1.0.0") is g.TrailingReturn
    with pytest.raises(LibraryError):
        lib.get("nope")


def test_search(lib):
    assert lib.search("momentum")[0]["key"] == "trailing_return@1.0.0"
    assert {h["key"] for h in lib.search(output_type="MaskFrame")} == {"top_k@1.0.0"}
    assert {h["key"] for h in lib.search(input_type="PriceFrame")} == {"trailing_return@1.0.0"}
    assert {h["key"] for h in lib.search(kind="source")} == {"fake_prices@1.0.0"}
    assert {h["key"] for h in lib.search(cost="ml")} == {"mean_label_model@1.0.0"}
    assert lib.search("zzzz") == []


def test_describe_is_json_and_complete(lib):
    d = lib.describe("trailing_return")
    json.dumps(d)
    assert d["inputs"]["prices"] == {"type": "PriceFrame", "description": "Daily bars",
                                     "min_history": "lookback + 1", "min_history_at_defaults": 64}
    assert d["params"]["properties"]["lookback"]["minimum"] == 5
    assert d["failure_modes"] and d["examples"] == ["5-day return for two tickers"]
    assert len(lib.catalog()) == 5
