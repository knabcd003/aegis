"""Kalshi market data: public, read-only, no API key. There is no trading code here.

Contracts that settled a while ago move to separate "historical" endpoints, so both are read.
Docs: https://docs.kalshi.com/getting_started/historical_data
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import pandas as pd
import requests

URL = "https://api.elections.kalshi.com/trade-api/v2"
CACHE = Path(__file__).resolve().parents[3] / "data" / "kalshi"
MINUTES = {"minute": 1, "hour": 60, "day": 1440}
MAX_PERIODS = 5000  # per request
WORKERS = 4
QUOTES = ["contract_id", "event_id", "yes_bid", "yes_ask", "available_at"]


def _utc(value) -> pd.Timestamp:
    return pd.Timestamp(value).tz_convert(None)


def _epoch(t: pd.Timestamp) -> int:
    return int(t.tz_localize("UTC").timestamp())


class KalshiConnector:
    def __init__(self, cache: Optional[Path] = CACHE):
        self.cache = cache

    def _get(self, path: str, **params) -> dict:
        for attempt in range(7):
            r = requests.get(f"{URL}/{path}", params=params, timeout=30)
            if r.status_code != 429 and r.status_code < 500:
                break
            time.sleep(min(0.5 * 2 ** attempt, 10))  # Kalshi sends no retry-after
        r.raise_for_status()
        return r.json()

    def _pages(self, path: str, **params):
        cursor = ""
        while True:
            page = self._get(path, limit=1000, **params, **({"cursor": cursor} if cursor else {}))
            yield page["markets"]
            cursor = page.get("cursor")
            if not cursor:
                return

    def markets(self, series: str, start: pd.Timestamp, end: pd.Timestamp) -> list[dict]:
        """Contracts in a series that could be traded at some point in [start, end)."""
        found = {}
        for page in self._pages("markets", series_ticker=series, min_close_ts=_epoch(start)):
            found |= {m["ticker"]: {**m, "archived": False} for m in page}
        if start < _utc(self._get("historical/cutoff")["market_settled_ts"]):
            for page in self._pages("historical/markets", series_ticker=series):  # latest close first
                found = {m["ticker"]: {**m, "archived": True} for m in page} | found
                if page and max(_utc(m["close_time"]) for m in page) < start:
                    break
        return [m for _, m in sorted(found.items()) if _utc(m["open_time"]) < end and _utc(m["close_time"]) >= start]

    def _candles(self, series: str, m: dict, interval: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
        path = f"historical/markets/{m['ticker']}/candlesticks" if m["archived"] else f"series/{series}/markets/{m['ticker']}/candlesticks"
        step, rows = pd.Timedelta(minutes=MINUTES[interval]), []
        while start < end:
            stop = min(end, start + (MAX_PERIODS - 1) * step)
            for c in self._get(path, start_ts=_epoch(start), end_ts=_epoch(stop), period_interval=MINUTES[interval])["candlesticks"]:
                bid, ask = ((c.get(s) or {}) for s in ("yes_bid", "yes_ask"))
                # the live endpoint says close_dollars, the historical one close
                rows.append((c["end_period_ts"], bid.get("close_dollars", bid.get("close")), ask.get("close_dollars", ask.get("close"))))
            start = stop
        df = pd.DataFrame(rows, columns=["ts", "yes_bid", "yes_ask"]).drop_duplicates("ts")
        return pd.DataFrame({"contract_id": m["ticker"], "event_id": m["event_ticker"], "yes_bid": df.yes_bid.astype(float), "yes_ask": df.yes_ask.astype(float),
                             "available_at": pd.to_datetime(df.ts, unit="s").astype("datetime64[ns]")})[QUOTES].dropna()

    def _quotes(self, series: str, m: dict, interval: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
        opened, closed = _utc(m["open_time"]).floor("min"), _utc(m["close_time"]).ceil("D")
        if m["status"] != "finalized" or self.cache is None:
            return self._candles(series, m, interval, max(start.floor("D"), opened), min(end, closed))
        file = self.cache / interval / series / f"{m['ticker']}.parquet"  # finished contracts never change
        if not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            tmp = file.with_suffix(f".{time.monotonic_ns()}.tmp")
            self._candles(series, m, interval, opened, closed).to_parquet(tmp, index=False)
            tmp.replace(file)
        return pd.read_parquet(file)

    def quotes(self, series: str, start: pd.Timestamp, end: pd.Timestamp, interval: str = "hour") -> pd.DataFrame:
        """Last bid and ask of each period, stamped with the period's end. Times are naive UTC."""
        with ThreadPoolExecutor(WORKERS) as ex:
            frames = [f for f in ex.map(lambda m: self._quotes(series, m, interval, start, end), self.markets(series, start, end)) if len(f)]
        if not frames:
            return pd.DataFrame({c: pd.Series(dtype=t) for c, t in zip(QUOTES, [object, object, float, float, "datetime64[ns]"])})
        df = pd.concat(frames, ignore_index=True)
        df = df[(df.available_at >= start) & (df.available_at < end)]
        return df.sort_values(["available_at", "contract_id"]).reset_index(drop=True)
