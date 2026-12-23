import pandas as pd

from aegis_sdk import Manifest, Port, PriceFrame, Source, SourceExample, SourceRequest


class YFinancePrices(Source):
    id = "yfinance_prices"
    version = "1.0.0"
    trust = "core"
    manifest = Manifest(
        summary="Daily open/high/low/close/volume bars from Yahoo Finance, cached on disk.",
        explanation=(
            "Returns one bar per ticker per trading day, available at 16:00 on its own date. Prices are "
            "adjusted for splits but not dividends, so returns exclude dividends. The first download of a "
            "ticker is cached permanently in data/ledger, which keeps past runs reproducible."
        ),
        failure_modes=[
            "Only dates in the cached download are returned; a later request does not extend the cache.",
            "Tickers Yahoo does not know are missing from the output.",
            "Delisted tickers are usually missing, so fixed universes carry survivorship bias.",
        ],
        visibility="public",
        tags=["prices", "equities", "etf"],
        examples=[SourceExample(
            description="one sector ETF, early 2019",
            request=SourceRequest(tickers=["XLK"], start=pd.Timestamp("2019-01-02").date(), end=pd.Timestamp("2019-02-28").date()),
        )],
    )
    outputs = {"prices": Port(PriceFrame, "Daily bars", unit="USD")}

    def load(self, request, params):
        from engines.data_ingestion.connectors.yfinance_connector import YFinanceConnector

        connector, frames = YFinanceConnector(), []
        for ticker in request.tickers:
            df = connector.get_prices(ticker, days=(request.end - request.start).days + 100, as_of_date=request.end)
            if df is not None and len(df):
                frames.append(df.assign(ticker=ticker, date=pd.to_datetime(df["date"])))
        cols = ["date", "ticker", "available_at", "open", "high", "low", "close", "volume"]
        if not frames:
            return pd.DataFrame({c: pd.Series(dtype="datetime64[ns]" if c in ("date", "available_at") else object if c == "ticker" else float) for c in cols})
        out = pd.concat(frames, ignore_index=True)
        out = out[out["date"] >= pd.Timestamp(request.start)]
        out["available_at"] = out["date"] + pd.Timedelta(hours=16)
        return out[cols].reset_index(drop=True)
