"""Synthetic histories for generated contract tests.

Given a port type, build a plausible history so an item can be exercised without
real data: normal, with NaN holes, a single ticker, and the minimum declared history.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

from aegis_sdk.types import (
    EventStream, MarketSeries, MaskFrame, PortType, PriceFrame, RegimeSeries, ScoreFrame, Weights,
)

SYNTH_AS_OF = pd.Timestamp("2023-06-30")
SYNTH_TICKERS = ("XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY")

CASES = ("normal", "nan_holes", "single_ticker", "min_history")


def synth_dates(n_rows: int, as_of: pd.Timestamp = SYNTH_AS_OF) -> pd.DatetimeIndex:
    return pd.bdate_range(end=as_of, periods=n_rows)


def _nan_holes(df: pd.DataFrame, rng: np.random.Generator, frac: float = 0.05) -> pd.DataFrame:
    out = df.copy()
    holes = rng.random(out.shape) < frac
    out = out.mask(holes)
    out.iloc[-10:, -1] = np.nan  # last ticker missing for the last 10 rows
    return out


def synth_history(
    ptype: type[PortType],
    dates: pd.DatetimeIndex,
    tickers: tuple[str, ...],
    rng: np.random.Generator,
    case: str = "normal",
    categories: Optional[tuple[str, ...]] = None,
):
    n, k = len(dates), len(tickers)
    holes = case == "nan_holes"

    if ptype is PriceFrame:
        rets = rng.normal(0.0003, 0.012, size=(n, k))
        close = 100 * np.exp(np.cumsum(rets, axis=0))
        open_ = close * (1 + rng.normal(0, 0.003, size=(n, k)))
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, size=(n, k))))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, size=(n, k))))
        volume = rng.integers(1e5, 1e7, size=(n, k)).astype(float)
        fields = {"open": open_, "high": high, "low": low, "close": close, "adj_close": close, "volume": volume}
        hole_mask = (rng.random((n, k)) < 0.05) if holes else np.zeros((n, k), dtype=bool)
        if holes:
            hole_mask[-10:, -1] = True
        frames = []
        for name, arr in fields.items():
            arr = np.where(hole_mask, np.nan, arr)
            frames.append(pd.DataFrame(arr, index=dates, columns=pd.Index(tickers, name="ticker")))
        df = pd.concat(frames, axis=1, keys=list(fields), names=["field", "ticker"])
        return df

    if ptype is ScoreFrame:
        df = pd.DataFrame(rng.normal(0, 1, size=(n, k)), index=dates, columns=list(tickers))
        return _nan_holes(df, rng) if holes else df

    if ptype is MaskFrame:
        return pd.DataFrame(rng.random((n, k)) < 0.4, index=dates, columns=list(tickers))

    if ptype is Weights:
        w = rng.dirichlet(np.ones(k), size=n) * 0.95
        return pd.DataFrame(w, index=dates, columns=list(tickers))

    if ptype is MarketSeries:
        s = pd.Series(np.cumsum(rng.normal(0, 1, size=n)), index=dates)
        if holes:
            s[rng.random(n) < 0.05] = np.nan
        return s

    if ptype is RegimeSeries:
        cats = list(categories or ("a", "b"))
        return pd.Series(rng.choice(cats, size=n), index=dates)

    if ptype is EventStream:
        m = max(1, n // 2)
        when = dates[rng.integers(0, n, size=m)] + pd.to_timedelta(rng.integers(0, 24 * 60, size=m), unit="min")
        df = pd.DataFrame({
            "available_at": when,
            "ticker": rng.choice(list(tickers), size=m),
            "value": rng.normal(0, 1, size=m),
            "text": ["synthetic event"] * m,
        }).sort_values("available_at", kind="stable").reset_index(drop=True)
        return df

    raise ValueError(f"no synthesizer for {ptype.name}")


def synth_labels(dates: pd.DatetimeIndex, tickers: tuple[str, ...], rng: np.random.Generator) -> pd.DataFrame:
    return pd.DataFrame(rng.normal(0, 0.03, size=(len(dates), len(tickers))), index=dates, columns=list(tickers))
