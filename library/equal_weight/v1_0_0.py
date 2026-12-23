import pandas as pd
from pydantic import Field

from aegis_sdk import Block, BlockParams, Example, Manifest, MaskFrame, Port, Weights


class EqualWeight(Block):
    id = "equal_weight"
    version = "1.0.0"
    trust = "core"
    manifest = Manifest(
        summary="Give every selected ticker the same fixed weight.",
        explanation=(
            "Each ticker marked True gets per_position of the portfolio and the rest get 0. The weight does not "
            "depend on how many tickers are selected; anything left over stays in cash."
        ),
        failure_modes=["Selecting more than 1 / per_position tickers allocates over 100%; the platform records and scales that."],
        visibility="public",
        tags=["sizing", "portfolio"],
        examples=[Example(
            description="two of three selected",
            inputs={"mask": pd.DataFrame({"A": [True], "B": [False], "C": [True]}, index=pd.DatetimeIndex(["2023-01-02"]))},
            params={"per_position": 0.25},
            expected={"weights": pd.Series({"A": 0.25, "B": 0.0, "C": 0.25})},
        )],
    )
    inputs = {"mask": Port(MaskFrame, "Selected tickers")}
    outputs = {"weights": Port(Weights, "Target weights", unit="fraction of NAV")}

    class Params(BlockParams):
        per_position: float = Field(0.33, gt=0, le=1, description="Weight for each selected ticker.")

    def compute(self, inputs, params, ctx):
        return {"weights": inputs["mask"].iloc[-1].astype(float) * params.per_position}
