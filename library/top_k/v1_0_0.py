import numpy as np
import pandas as pd
from pydantic import Field

from aegis_sdk import Block, BlockParams, Example, Manifest, MaskFrame, Port, ScoreFrame


class TopK(Block):
    id = "top_k"
    version = "1.0.0"
    trust = "core"
    manifest = Manifest(
        summary="Select the K tickers with the highest score.",
        explanation=(
            "Ranks the latest row of the score input, highest first, and marks the top K tickers True. Ties go to "
            "the ticker listed first in the universe. To select the lowest scores, negate the score upstream."
        ),
        failure_modes=["NaN scores are never selected, so fewer than K tickers can be chosen."],
        visibility="public",
        tags=["ranking", "selection"],
        examples=[Example(
            description="top 1 of three, one undefined",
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
        chosen = row.dropna().sort_values(ascending=False, kind="stable").index[: params.k]
        return {"mask": pd.Series(row.index.isin(chosen), index=row.index)}
