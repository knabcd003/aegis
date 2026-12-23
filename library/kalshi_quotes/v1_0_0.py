from typing import Literal

import pandas as pd
from pydantic import Field

from aegis_sdk import BlockParams, Manifest, Port, Source, SourceExample, SourceRequest, Table


class KalshiQuotes(Source):
    id = "kalshi_quotes"
    version = "1.0.0"
    trust = "core"
    manifest = Manifest(
        summary="Bid and ask over time for every Kalshi contract in a series.",
        explanation=(
            "Set series to a Kalshi series ticker, such as KXHIGHNY for New York's daily high temperature. Gives the last bid "
            "and ask of each hour (or minute, or day) in dollars, available when that period ends. YES costs yes_ask; NO costs "
            "1 - yes_bid. The middle of the two is the market's probability. Downloads live from Kalshi and needs no key; "
            "finished contracts are kept in data/kalshi."
        ),
        failure_modes=[
            "Periods Kalshi has no quote for are missing, so the latest row can be old.",
            "A bid of 0 with an ask of 1 means nobody is quoting.",
            "Order sizes are not included, so large positions may not fill at these prices.",
            "Each contract needs its own download the first time, so a big series over a long period is slow.",
            "Daily quotes hide everything that happened within the day.",
        ],
        visibility="public",
        tags=["kalshi", "quotes", "prices", "contracts", "prediction market"],
        examples=[SourceExample(
            description="New York temperature contracts over two days",
            request=SourceRequest([], pd.Timestamp("2026-10-05").date(), pd.Timestamp("2026-10-06").date()),
        )],
    )
    outputs = {"rows": Port(Table, "Quotes", columns={"contract_id": "str", "event_id": "str", "yes_bid": "float", "yes_ask": "float"})}

    class Params(BlockParams):
        series: str = Field("KXHIGHNY", pattern=r"^[A-Z0-9]+$", description="Kalshi series ticker.")
        interval: Literal["minute", "hour", "day"] = Field("hour", description="Time between quotes.")

    def load(self, request, params):
        from engines.data_ingestion.connectors.kalshi_connector import KalshiConnector

        end = pd.Timestamp(request.end) + pd.Timedelta(days=1)
        return KalshiConnector().quotes(params.series, pd.Timestamp(request.start), end, params.interval)
