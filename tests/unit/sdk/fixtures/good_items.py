"""Well-formed items that must pass every registration gate."""
import hashlib

import numpy as np
import pandas as pd
from pydantic import Field

from aegis_sdk import (
    Block, BlockParams, Example, Label, Manifest, MarketSeries, MaskFrame, Model, Port, PriceFrame,
    RegimeSeries, ScoreFrame, Source, SourceExample, SourceRequest,
)


def price_frame(closes: dict[str, list[float]], start: str = "2023-01-02") -> pd.DataFrame:
    """Small hand-written PriceFrame: close == adj_close."""
    n = len(next(iter(closes.values())))
    dates = pd.bdate_range(start, periods=n)
    close = pd.DataFrame(closes, index=dates)
    close.columns.name = "ticker"
    return pd.concat({"close": close, "adj_close": close}, axis=1, names=["field", "ticker"])


class TrailingReturn(Block):
    id = "trailing_return"
    version = "1.0.0"
    manifest = Manifest(
        summary="Total return over the last N trading days, per ticker.",
        explanation=(
            "Computes adj_close[t] / adj_close[t-N] - 1. The standard momentum input for "
            "cross-sectional ranking: 5-20 days captures reversal, 63-252 captures momentum."
        ),
        failure_modes=["A ticker with a missing bar at t or t-N gets NaN."],
        tags=["momentum", "price"],
        examples=[Example(
            description="5-day return for two tickers",
            inputs={"prices": price_frame({"AAA": [100, 101, 102, 103, 104, 110], "BBB": [50, 49, 48, 47, 46, 45]})},
            params={"lookback": 5},
            expected={"returns": pd.Series({"AAA": 0.10, "BBB": -0.10})},
        )],
    )
    inputs = {"prices": Port(PriceFrame, "Daily bars", min_history="lookback + 1")}
    outputs = {"returns": Port(ScoreFrame, "N-day total return", unit="fraction")}

    class Params(BlockParams):
        lookback: int = Field(63, ge=5, le=504, description="Lookback in trading days.")

    def compute(self, inputs, params, ctx):
        close = inputs["prices"].xs("adj_close", axis=1, level="field")
        ret = close.iloc[-1] / close.iloc[-1 - params.lookback] - 1
        return {"returns": ret.astype(float)}


class TopK(Block):
    id = "top_k"
    version = "1.0.0"
    manifest = Manifest(
        summary="Select the K tickers with the highest score on the evaluation date.",
        explanation=(
            "Ranks the latest row of the score input and marks the top K tickers True. NaN "
            "scores are never selected, so fewer than K tickers can be chosen. Ties break by ticker name."
        ),
        failure_modes=["Fewer than K non-NaN scores selects fewer than K tickers."],
        tags=["ranking", "selection"],
        examples=[Example(
            description="top 1 of three",
            inputs={"scores": pd.DataFrame({"A": [0.1], "B": [0.3], "C": [np.nan]}, index=pd.DatetimeIndex(["2023-01-02"]))},
            params={"k": 1},
            expected={"mask": pd.Series({"A": False, "B": True, "C": False})},
        )],
    )
    inputs = {"scores": Port(ScoreFrame, "Score to rank")}
    outputs = {"mask": Port(MaskFrame, "Selected tickers")}

    class Params(BlockParams):
        k: int = Field(3, ge=1, le=50, description="Number of tickers to select.")

    def compute(self, inputs, params, ctx):
        row = inputs["scores"].iloc[-1]
        ranked = row.dropna().sort_index().sort_values(ascending=False, kind="stable")
        mask = pd.Series(False, index=row.index)
        mask[ranked.index[: params.k]] = True
        return {"mask": mask.astype(bool)}


class TrendRegime(Block):
    id = "trend_regime"
    version = "1.0.0"
    manifest = Manifest(
        summary="Label the market bull or bear by its distance from a moving average.",
        explanation=(
            "Takes a market-level series (e.g. SPY close) and labels each date 'bull' when the "
            "latest value is above its N-day mean, else 'bear'. NaN latest value counts as bear."
        ),
        failure_modes=["A NaN latest value is labeled 'bear'."],
        tags=["regime", "trend"],
        examples=[Example(
            description="above its mean",
            inputs={"series": pd.Series([1.0, 2.0, 3.0], index=pd.bdate_range("2023-01-02", periods=3))},
            params={"window": 3},
            expected={"regime": "bull"},
        )],
    )
    inputs = {"series": Port(MarketSeries, min_history="window")}
    outputs = {"regime": Port(RegimeSeries, categories=("bull", "bear"))}

    class Params(BlockParams):
        window: int = Field(200, ge=2, le=400, description="Moving-average window in rows.")

    def compute(self, inputs, params, ctx):
        s = inputs["series"]
        last, mean = s.iloc[-1], s.iloc[-params.window:].mean()
        return {"regime": "bull" if pd.notna(last) and last > mean else "bear"}


class MeanLabelModel(Model):
    id = "mean_label_model"
    version = "1.0.0"
    label = Label("forward_return", horizon=21)
    manifest = Manifest(
        summary="Predict each ticker's forward return as its historical mean label.",
        explanation=(
            "A baseline Model: fit stores each ticker's mean training label; compute emits it, "
            "shrunk toward zero by a shrinkage factor. Ignores the feature values themselves."
        ),
        failure_modes=["Tickers with no training labels get NaN."],
        cost="ml",
        tags=["baseline", "model"],
        examples=[Example(
            description="no shrinkage",
            inputs={"features": pd.DataFrame({"A": [1.0, 2.0], "B": [3.0, 4.0]}, index=pd.bdate_range("2023-01-02", periods=2))},
            labels=pd.DataFrame({"A": [0.02, 0.04], "B": [-0.01, -0.03]}, index=pd.bdate_range("2023-01-02", periods=2)),
            params={"shrink": 0.0},
            expected={"score": pd.Series({"A": 0.03, "B": -0.02})},
        )],
    )
    inputs = {"features": Port(ScoreFrame)}
    outputs = {"score": Port(ScoreFrame, unit="fraction")}

    class Params(BlockParams):
        shrink: float = Field(0.5, ge=0.0, le=1.0, description="0 keeps the mean, 1 predicts zero.")

    def fit(self, inputs, labels, params, ctx):
        return labels.mean()

    def compute(self, inputs, params, ctx, state):
        tickers = inputs["features"].columns
        return {"score": (state.reindex(tickers) * (1 - params.shrink)).astype(float)}


def _ticker_seed(ticker: str) -> int:
    return int.from_bytes(hashlib.sha256(ticker.encode()).digest()[:4], "big")


class FakePrices(Source):
    id = "fake_prices"
    version = "1.0.0"
    manifest = Manifest(
        summary="Deterministic synthetic daily bars for tests.",
        explanation=(
            "Generates a seeded random walk per ticker over business days. Each bar is "
            "available at 16:00 on its own date. Never use outside tests."
        ),
        failure_modes=["Not real data."],
        tags=["test"],
        examples=[SourceExample(
            description="two tickers, one month",
            request=SourceRequest(tickers=["AAA", "BBB"], start=pd.Timestamp("2023-01-02").date(),
                                  end=pd.Timestamp("2023-01-31").date()),
        )],
    )
    outputs = {"prices": Port(PriceFrame)}

    def load(self, request, params):
        dates = pd.bdate_range(request.start, request.end)
        rows = []
        for t in request.tickers:
            full = pd.bdate_range("2015-01-01", "2030-12-31")
            rng = np.random.default_rng(_ticker_seed(t))
            close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(full)))), index=full)
            for d in dates:
                rows.append({"date": d, "ticker": t, "available_at": d + pd.Timedelta(hours=16),
                             "close": close[d], "adj_close": close[d]})
        return pd.DataFrame(rows)
