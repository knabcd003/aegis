import numpy as np
import pandas as pd
from pydantic import Field

from aegis_sdk import Block, BlockParams, Example, Manifest, Port, PriceFrame, ScoreFrame


def _bars(closes):
    df = pd.DataFrame(closes, index=pd.bdate_range("2023-01-02", periods=len(next(iter(closes.values())))))
    df.columns.name = "ticker"
    return pd.concat({"close": df}, axis=1, names=["field", "ticker"])


class TrailingReturn(Block):
    id = "trailing_return"
    version = "1.0.0"
    trust = "core"
    manifest = Manifest(
        summary="Price return over the last N trading days, per ticker.",
        explanation=(
            "Computes close[t] / close[t-N] - 1 from each ticker's own bars. Common momentum input for ranking: "
            "20 days or fewer tends to capture reversal, 63 to 252 captures momentum. When a ticker has fewer than "
            "N+1 bars but at least min_periods+1, the return since its first bar is used instead."
        ),
        failure_modes=[
            "Tickers with fewer than min_periods+1 bars get NaN.",
            "With min_periods below lookback, early returns cover different spans and are not comparable to later ones.",
            "Dividends are excluded because it reads close, not adjusted close.",
        ],
        visibility="public",
        tags=["momentum", "price", "return"],
        examples=[Example(
            description="5-day return for two tickers",
            inputs={"prices": _bars({"AAA": [100., 101, 102, 103, 104, 110], "BBB": [50., 49, 48, 47, 46, 45]})},
            params={"lookback": 5, "min_periods": 5},
            expected={"returns": pd.Series({"AAA": 0.10, "BBB": -0.10})},
        )],
    )
    inputs = {"prices": Port(PriceFrame, "Daily bars with close", min_history="min(lookback, min_periods) + 1")}
    outputs = {"returns": Port(ScoreFrame, "N-day price return", unit="fraction")}

    class Params(BlockParams):
        lookback: int = Field(62, ge=1, le=504, description="Lookback in trading days.")
        min_periods: int = Field(62, ge=1, le=504, description="Fewest past days accepted for a ticker with short history.")

    def compute(self, inputs, params, ctx):
        close = inputs["prices"].xs("close", axis=1, level="field")
        out = {}
        for ticker in close.columns:
            bars = close[ticker].dropna().to_numpy()
            n = min(params.lookback, len(bars) - 1)
            ok = n >= min(params.lookback, params.min_periods) and bars[-1 - n] > 0
            out[ticker] = (bars[-1] - bars[-1 - n]) / bars[-1 - n] if ok else np.nan
        return {"returns": pd.Series(out, dtype=float)}
