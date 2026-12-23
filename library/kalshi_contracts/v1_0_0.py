import pandas as pd
from pydantic import Field

from aegis_sdk import BlockParams, Manifest, Port, Source, SourceExample, SourceRequest, Table

COLUMNS = {"contract_id": "str", "event_id": "str", "title": "str", "strike_type": "str", "floor_strike": "float", "cap_strike": "float"}


class KalshiContracts(Source):
    id = "kalshi_contracts"
    version = "1.0.0"
    trust = "core"
    manifest = Manifest(
        summary="What each Kalshi contract in a series asks, and the line it is about.",
        explanation=(
            "One row per contract, available from the moment it opened for trading. strike_type says how to read the line: "
            "'greater' uses floor_strike, 'less' uses cap_strike and 'between' uses both. Join to kalshi_quotes on contract_id. "
            "Set series to a Kalshi series ticker. Needs no key."
        ),
        failure_modes=[
            "Results and closing times are left out on purpose, because they were not known in advance.",
            "Contracts that opened before the requested start are missing, so start early enough.",
            "Titles are as Kalshi shows them now; later wording changes are not tracked.",
            "Strikes are empty for contracts that are not about a number.",
        ],
        visibility="public",
        tags=["kalshi", "contracts", "prediction market"],
        examples=[SourceExample(
            description="New York temperature contracts opened over two days",
            request=SourceRequest([], pd.Timestamp("2026-10-05").date(), pd.Timestamp("2026-10-06").date()),
        )],
    )
    outputs = {"rows": Port(Table, "Contracts", columns=COLUMNS)}

    class Params(BlockParams):
        series: str = Field("KXHIGHNY", pattern=r"^[A-Z0-9]+$", description="Kalshi series ticker.")

    def load(self, request, params):
        from engines.data_ingestion.connectors.kalshi_connector import KalshiConnector

        start, end = pd.Timestamp(request.start), pd.Timestamp(request.end) + pd.Timedelta(days=1)
        rows = [{"contract_id": m["ticker"], "event_id": m["event_ticker"], "title": m.get("title") or "", "strike_type": m.get("strike_type") or "",
                 "floor_strike": m.get("floor_strike"), "cap_strike": m.get("cap_strike"), "available_at": pd.Timestamp(m["open_time"]).tz_convert(None)}
                for m in KalshiConnector().markets(params.series, start, end)]
        df = pd.DataFrame(rows, columns=[*COLUMNS, "available_at"])
        df = df.astype({"floor_strike": float, "cap_strike": float, "available_at": "datetime64[ns]"})
        return df[(df.available_at >= start) & (df.available_at < end)].sort_values(["available_at", "contract_id"]).reset_index(drop=True)
