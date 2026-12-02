"""Order execution rules in SimulationLoop._execute_pending_orders.

Regression tests for the late-fill bug: BUYs queued ahead of same-day SELLs failed the
cash check and sat in the queue with no expiry, filling days later at stale prices.
"""
from datetime import date

import pandas as pd
import pytest

from config.manager import ConfigManager
from engines.simulation.loop import SimulationLoop

DAY = date(2023, 3, 6)
NEXT_DAY = date(2023, 3, 7)


def _prices(**opens):
    """price_cache with one bar per ticker on DAY at the given open."""
    return {
        t: pd.DataFrame({"date": [DAY.isoformat()], "open": [o], "close": [o]})
        for t, o in opens.items()
    }


@pytest.fixture
def loop(mocker):
    for name in ("YFinanceConnector", "EarningsRevisionTracker", "InsiderActivityMonitor", "MacroOverlay"):
        mocker.patch(f"engines.simulation.loop.{name}")
    lp = SimulationLoop(ConfigManager.load("config/templates/tech_breakout_v1.json"))
    lp.cash = 0.0
    return lp


def _order(ticker, action, shares, price=100.0):
    return {"ticker": ticker, "action": action, "shares": shares,
            "signal_date": DAY, "signal_price": price}


def test_sell_fills_before_buy_even_when_queued_after(loop):
    loop.positions["OLD"] = 100
    trades = []
    # BUY queued first: under the old code it failed the cash check and was carried forward.
    pending = [_order("NEW", "BUY", 90), _order("OLD", "SELL", 100)]

    left = loop._execute_pending_orders(pending, DAY, _prices(NEW=100.0, OLD=100.0), trades)

    assert left == []
    assert [t["action"] for t in trades] == ["SELL", "BUY"]
    assert all(t["fill_date"] == DAY for t in trades)
    assert loop.positions["NEW"] == 90 and loop.positions["OLD"] == 0


def test_buy_larger_than_cash_is_resized_not_deferred(loop):
    loop.cash = 5_000.0
    trades = []

    left = loop._execute_pending_orders([_order("NEW", "BUY", 100)], DAY, _prices(NEW=100.0), trades)

    assert left == []
    assert len(trades) == 1
    assert trades[0]["requested_shares"] == 100
    assert 0 < trades[0]["shares"] < 50
    assert loop.cash >= 0.0


def test_unfillable_buy_is_cancelled_not_carried_forward(loop):
    trades = []
    left = loop._execute_pending_orders([_order("NEW", "BUY", 10)], DAY, _prices(NEW=100.0), trades)

    assert left == [] and trades == []
    assert loop.cancelled_orders[-1]["cancel_reason"] == "insufficient_cash"


def test_buy_without_open_price_is_cancelled(loop):
    loop.cash = 1e6
    left = loop._execute_pending_orders([_order("NEW", "BUY", 10)], NEXT_DAY, _prices(NEW=100.0), [])

    assert left == []
    assert loop.cancelled_orders[-1]["cancel_reason"] == "no_open_price"


def test_sell_without_open_price_stays_pending(loop):
    loop.positions["OLD"] = 10
    sell = _order("OLD", "SELL", 10)

    left = loop._execute_pending_orders([sell], NEXT_DAY, _prices(OLD=100.0), [])

    assert left == [sell]
    assert loop.positions["OLD"] == 10
