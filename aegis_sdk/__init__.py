"""Aegis library SDK: wrap any data source, transform or model as a typed black box.

See docs/SDK_CONTRACT.md for the full contract. Quick reference:

    from aegis_sdk import Block, BlockParams, Manifest, Example, Port, PriceFrame, ScoreFrame
    from pydantic import Field

    class TrailingReturn(Block):
        id, version = "trailing_return", "1.0.0"
        manifest = Manifest(summary=..., explanation=..., failure_modes=[...], examples=[...])
        inputs = {"prices": Port(PriceFrame, min_history="lookback + 1")}
        outputs = {"returns": Port(ScoreFrame, unit="fraction")}

        class Params(BlockParams):
            lookback: int = Field(63, ge=5, le=504, description="Trading days.")

        def compute(self, inputs, params, ctx):
            ...

    report = aegis_sdk.check(TrailingReturn)   # or Library().register(TrailingReturn)
    print(report)
"""
from aegis_sdk.context import Context
from aegis_sdk.gates import GATE_ORDER, GateReport, GateResult, Issue, check
from aegis_sdk.hashing import fingerprint
from aegis_sdk.items import Block, Item, Label, Model, Source
from aegis_sdk.library import Library, LibraryError
from aegis_sdk.manifest import Example, Manifest, SourceExample, SourceRequest
from aegis_sdk.params import BlockParams
from aegis_sdk.ports import Port, resolve_min_history
from aegis_sdk.tables import current_rows
from aegis_sdk.types import (
    ALL_TYPES, PRICE_FIELDS, TYPES_BY_NAME, EventStream, MarketSeries, MaskFrame, PortType, PriceFrame,
    Picks, RegimeSeries, ScoreFrame, Table, Weights, describe_types,
)

__version__ = "0.2.0"

__all__ = [
    "Block", "Model", "Source", "Item", "Label",
    "BlockParams", "Manifest", "Example", "SourceExample", "SourceRequest",
    "Port", "resolve_min_history", "Context", "fingerprint",
    "PortType", "PriceFrame", "ScoreFrame", "MaskFrame", "MarketSeries", "RegimeSeries", "EventStream", "Weights", "Table", "Picks",
    "ALL_TYPES", "TYPES_BY_NAME", "PRICE_FIELDS", "describe_types",
    "check", "GateReport", "GateResult", "Issue", "GATE_ORDER",
    "Library", "LibraryError", "current_rows",
]
