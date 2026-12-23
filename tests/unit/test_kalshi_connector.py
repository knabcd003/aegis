"""The Kalshi connector against a scripted API. No network."""
import pandas as pd
import pytest

from engines.data_ingestion.connectors import kalshi_connector as kc

T = pd.Timestamp


def market(ticker, opened, closed, status="finalized"):
    return {"ticker": ticker, "event_ticker": "E", "open_time": f"{opened}T00:00:00Z", "close_time": f"{closed}T00:00:00Z", "status": status}


def candle(t, bid, ask, key):
    return {"end_period_ts": kc._epoch(T(t)), "yes_bid": {key: bid}, "yes_ask": {key: ask}}


class Api:
    def __init__(self):
        self.calls, self.fail = [], []
        self.live, self.old = [market("NEW", "2026-11-10", "2026-11-12")], [[market("OLD", "2026-10-01", "2026-10-03")]]

    def get(self, url, params, timeout):
        path = url.removeprefix(kc.URL + "/")
        self.calls.append((path, params))
        status = self.fail.pop(0) if self.fail else 200
        if path == "historical/cutoff":
            body = {"market_settled_ts": "2026-11-05T00:00:00Z"}
        elif path == "markets":
            body = {"markets": self.live, "cursor": ""}
        elif path == "historical/markets":
            i = int(params.get("cursor", 0))
            body = {"markets": self.old[i], "cursor": str(i + 1) if i + 1 < len(self.old) else ""}
        elif path.startswith("historical/"):
            body = {"candlesticks": [candle("2026-10-01 05:00", "0.4000", "0.4200", "close"), candle("2026-10-02 05:00", None, "0.5", "close")]}
        else:
            body = {"candlesticks": [candle("2026-11-10 05:00", "0.1000", "0.1200", "close_dollars")]}

        class R:
            status_code = status

            def raise_for_status(self):
                if status >= 400:
                    raise kc.requests.HTTPError(str(status))

            def json(self):
                return body
        return R()


@pytest.fixture
def api(monkeypatch):
    a = Api()
    monkeypatch.setattr(kc.requests, "get", a.get)
    monkeypatch.setattr(kc.time, "sleep", lambda s: None)
    return a


def test_live_and_archived_contracts_are_combined(api, tmp_path):
    q = kc.KalshiConnector(tmp_path).quotes("S", T("2026-10-01"), T("2026-11-30"))
    assert q[["contract_id", "yes_bid", "yes_ask"]].values.tolist() == [["OLD", .40, .42], ["NEW", .10, .12]]  # the row without a bid is dropped
    assert q.available_at.tolist() == [T("2026-10-01 05:00"), T("2026-11-10 05:00")]


def test_only_quotes_inside_the_window_are_returned(api, tmp_path):
    assert kc.KalshiConnector(tmp_path).quotes("S", T("2026-10-02"), T("2026-10-03")).empty


def test_the_archive_is_skipped_for_recent_dates_and_not_read_past_the_start(api):
    k = kc.KalshiConnector(None)
    k.markets("S", T("2026-11-10"), T("2026-11-30"))
    assert not any(p == "historical/markets" for p, _ in api.calls)
    api.old = [[market("A", "2026-10-01", "2026-10-03")], [market("B", "2026-01-01", "2026-01-02")], [market("C", "2025-01-01", "2025-01-02")]]
    assert [m["ticker"] for m in k.markets("S", T("2026-10-01"), T("2026-10-05"))] == ["A"]
    assert sum(p == "historical/markets" for p, _ in api.calls) == 2


def test_finished_contracts_are_downloaded_once_and_open_ones_every_time(api, tmp_path):
    api.live.append(market("OPEN", "2026-11-10", "2026-12-30", "active"))
    for _ in range(2):
        kc.KalshiConnector(tmp_path).quotes("S", T("2026-11-10"), T("2026-11-30"))
    got = [p.split("/")[3] for p, _ in api.calls if p.endswith("candlesticks")]
    assert got.count("NEW") == 1 and got.count("OPEN") == 2


def test_long_minute_downloads_are_split_to_fit_the_limit(api):
    m = {**market("NEW", "2026-11-01", "2026-11-11"), "archived": False}
    kc.KalshiConnector(None)._candles("S", m, "minute", T("2026-11-01"), T("2026-11-11"))
    spans = [(p["end_ts"] - p["start_ts"]) / 60 for path, p in api.calls]
    assert len(spans) == 3 and max(spans) < kc.MAX_PERIODS and sum(spans) == 10 * 1440


def test_busy_replies_are_retried_and_real_errors_are_raised(api):
    api.fail = [429, 503]
    assert kc.KalshiConnector(None)._get("markets")["markets"]
    api.fail = [404]
    with pytest.raises(kc.requests.HTTPError):
        kc.KalshiConnector(None)._get("markets")
