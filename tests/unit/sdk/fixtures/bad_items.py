"""Items that each break one rule. Every class here must fail registration for a specific reason."""
import datetime

import numpy as np
import pandas as pd
from pydantic import Field

from aegis_sdk import Block, BlockParams, Example, Manifest, Port, PriceFrame, ScoreFrame, Source, SourceExample, SourceRequest

from tests.unit.sdk.fixtures.good_items import FakePrices, TrailingReturn, price_frame

_SCORES = pd.DataFrame({"A": [1.0, 2.0], "B": [3.0, 4.0]}, index=pd.bdate_range("2023-01-02", periods=2))


def _manifest(**kw) -> Manifest:
    base = dict(
        summary="A test block that breaks exactly one rule.",
        explanation="Used by the SDK gate tests to check that each registration gate catches its rule.",
        failure_modes=["Intentionally broken."],
        examples=[Example(description="identity", inputs={"scores": _SCORES},
                          expected={"out": pd.Series({"A": 2.0, "B": 4.0})})],
    )
    base.update(kw)
    return Manifest(**base)


class _Identity(Block):
    """Passes every gate; subclasses break one thing."""
    id = "identity_score"
    version = "1.0.0"
    manifest = _manifest()
    inputs = {"scores": Port(ScoreFrame)}
    outputs = {"out": Port(ScoreFrame)}

    def compute(self, inputs, params, ctx):
        return {"out": inputs["scores"].iloc[-1].astype(float)}


class IdentityScore(_Identity):
    pass


class NoManifest(_Identity):
    id = "no_manifest"
    manifest = None


class BadIdAndVersion(_Identity):
    id = "Bad-Id"
    version = "v1"


class UnboundedParams(_Identity):
    id = "unbounded_params"

    class Params(BlockParams):
        window: int = 20
        scale: float = Field(1.0, ge=0.0, description="Only a lower bound.")


class WeakManifest(_Identity):
    id = "weak_manifest"
    manifest = _manifest(summary="short", explanation="too short", failure_modes=[], examples=[])


class ReadsClock(_Identity):
    id = "reads_clock"

    def compute(self, inputs, params, ctx):
        today = datetime.date.today()
        return {"out": inputs["scores"].iloc[-1].astype(float) * (today.year > 0)}


class GlobalRng(_Identity):
    id = "global_rng"

    def compute(self, inputs, params, ctx):
        row = inputs["scores"].iloc[-1].astype(float)
        return {"out": row + np.random.normal(0, 1e-12, len(row))}


def _helper_with_clock():
    return datetime.datetime.now()


class HelperReadsClock(_Identity):
    id = "helper_reads_clock"

    def compute(self, inputs, params, ctx):
        _helper_with_clock()
        return super().compute(inputs, params, ctx)


class RaisesOnNan(_Identity):
    id = "raises_on_nan"

    def compute(self, inputs, params, ctx):
        row = inputs["scores"].iloc[-1]
        if row.isna().any():
            raise ValueError("NaN in input")
        return {"out": row.astype(float)}


class MutatesInput(_Identity):
    id = "mutates_input"

    def compute(self, inputs, params, ctx):
        df = inputs["scores"]
        df.iloc[-1] = 0.0
        return {"out": df.iloc[-1].astype(float)}


class EmitsInf(_Identity):
    id = "emits_inf"

    def compute(self, inputs, params, ctx):
        return {"out": inputs["scores"].iloc[-1].astype(float) / 0.0}


class WrongOutputs(_Identity):
    id = "wrong_outputs"

    def compute(self, inputs, params, ctx):
        return {"other": inputs["scores"].iloc[-1]}


class HiddenState(_Identity):
    id = "hidden_state"
    calls = 0

    def compute(self, inputs, params, ctx):
        type(self).calls += 1
        return {"out": inputs["scores"].iloc[-1].astype(float) + type(self).calls}


class WrongExample(_Identity):
    id = "wrong_example"
    manifest = _manifest(examples=[Example(description="expects the wrong value", inputs={"scores": _SCORES},
                                           expected={"out": pd.Series({"A": 99.0, "B": 4.0})})])


class FailsAtUpperBound(TrailingReturn):
    """min_history uses the bound but compute reads one row too far back at large lookbacks."""
    id = "fails_at_upper_bound"

    def compute(self, inputs, params, ctx):
        close = inputs["prices"].xs("adj_close", axis=1, level="field")
        back = params.lookback + (2 if params.lookback > 400 else 0)
        return {"returns": (close.iloc[-1] / close.iloc[-1 - back] - 1).astype(float)}


class EmitsPrices(_Identity):
    id = "emits_prices"
    outputs = {"out": Port(PriceFrame)}


class CoreOutsideLibrary(_Identity):
    id = "core_outside_library"
    trust = "core"


class RestatingSource(FakePrices):
    """Back-adjusts history using the last price in the request: later requests rewrite the past."""
    id = "restating_source"

    def load(self, request, params):
        df = super().load(request, params)
        last = df.groupby("ticker")["close"].transform("last")
        df["adj_close"] = df["close"] / last
        return df


class EarlySource(FakePrices):
    id = "early_source"

    def load(self, request, params):
        df = super().load(request, params)
        df["available_at"] = df["date"] - pd.Timedelta(days=1)
        return df


class SourceWithInputs(FakePrices):
    id = "source_with_inputs"
    inputs = {"x": Port(ScoreFrame)}
