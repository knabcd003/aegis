"""Portfolio scoring engine: simulates following a system's ``Weights`` recommendations.

Nothing is ordered anywhere. Execution rules match SimulationLoop as fixed in 0a59a1b3:
fill at the next session's open, SELLs before BUYs, resize BUYs to cash, cancel unfillable
BUYs, keep unfillable SELLs pending.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


@dataclass(frozen=True)
class PortfolioSettings:
    capital: float = 100_000.0
    half_spread: float = 0.001           # 10 bps per side
    impact_per_10k: float = 0.0005       # 5 bps per $10k notional
    min_hold_days: int = 5
    max_gross: float = 1.0
    rebalance_policy: str = "enter_exit_only"


@dataclass
class PortfolioResult:
    nav: pd.Series
    trades: list[dict] = field(default_factory=list)
    cancelled: list[dict] = field(default_factory=list)
    #: Days a recommendation exceeded max_gross and was scaled down
    gross_breaches: list[dict] = field(default_factory=list)


def score_weights(recommendations: dict[pd.Timestamp, pd.Series], prices: pd.DataFrame, days: list[pd.Timestamp],
                  universe: list[str], settings: PortfolioSettings = PortfolioSettings()) -> PortfolioResult:
    """``prices`` is a Source's long frame with date, ticker, open and close."""
    if settings.rebalance_policy != "enter_exit_only":
        raise NotImplementedError(f"rebalance_policy '{settings.rebalance_policy}' is not implemented yet")
    s = settings
    open_ = prices.set_index(["date", "ticker"])["open"].to_dict()
    close = prices.set_index(["date", "ticker"])["close"].to_dict()

    def quote(book, day, ticker) -> float:
        p = book.get((day, ticker), 0.0)
        return float(p) if p == p else 0.0

    def slippage(price, shares) -> float:
        return price * s.half_spread + price * (s.impact_per_10k * (shares * price / 10000.0))

    cash, positions, entered = s.capital, {}, {}
    pending: list[dict] = []
    nav, result = {}, PortfolioResult(nav=pd.Series(dtype=float))

    for day in days:
        waiting = []
        for o in sorted(pending, key=lambda o: o["action"] != "SELL"):
            t, shares, px = o["ticker"], o["shares"], quote(open_, day, o["ticker"])
            if px <= 0:
                if o["action"] == "SELL":
                    waiting.append(o)
                else:
                    result.cancelled.append({**o, "cancel_date": day, "cancel_reason": "no_open_price"})
                continue
            slip = slippage(px, shares)
            if o["action"] == "BUY":
                if (px + slip) * shares > cash:
                    shares = int(cash // (px + slip))
                    if shares <= 0:
                        result.cancelled.append({**o, "cancel_date": day, "cancel_reason": "insufficient_cash"})
                        continue
                    o = {**o, "requested_shares": o["shares"], "shares": shares}
                    slip = slippage(px, shares)
                fill = px + slip
                cash -= fill * shares
                positions[t] = positions.get(t, 0) + shares
                entered[t] = day
            else:
                fill = px - slip
                positions[t] -= shares
                cash += fill * shares
                entered.pop(t, None)
            result.trades.append({**o, "fill_price": fill, "fill_date": day, "slippage_drag_usd": slip * shares})
        pending = waiting

        value = cash
        for t, sh in positions.items():
            if sh > 0:
                value += sh * quote(close, day, t)
        nav[day] = value

        if day not in recommendations:
            continue
        w = recommendations[day].reindex(universe).fillna(0.0)
        gross = float(w.sum())
        if gross > s.max_gross + 1e-9:
            result.gross_breaches.append({"day": day, "gross": gross, "max_gross": s.max_gross})
            w = w * (s.max_gross / gross)
        busy = {o["ticker"] for o in pending}
        for t in universe:
            px, held = quote(close, day, t), positions.get(t, 0)
            if px <= 0 or t in busy:
                continue
            order = {"ticker": t, "signal_date": day, "signal_price": px}
            if w[t] > 0 and held == 0:
                shares = int(w[t] * value / px)
                if shares > 0:
                    pending.append({**order, "action": "BUY", "shares": shares})
            elif w[t] == 0 and held > 0 and (day - entered[t]).days >= s.min_hold_days:
                pending.append({**order, "action": "SELL", "shares": held})
    result.nav = pd.Series(nav, name="nav")
    return result
