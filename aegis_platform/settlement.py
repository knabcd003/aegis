"""Settlement scoring engine: scores ``Picks`` on contracts that pay $1 or $0. Places no bets.

The platform looks up quotes and outcomes itself, so a system cannot misreport its entry
price or see a result. Accuracy is measured on every priced contract, returns only on
recommended ones, and uncertainty by resampling whole events, because contracts on the same
event win and lose together.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

QUOTE_COLUMNS = ("contract_id", "available_at", "yes_bid", "yes_ask")
SETTLEMENT_COLUMNS = ("contract_id", "yes_won", "settled_at")


@dataclass(frozen=True)
class SettlementSettings:
    #: Fee per contract is fee_rate * p * (1 - p). An approximation: ignores per-order rounding.
    fee_rate: float = 0.07
    max_quote_age_hours: float = 6.0
    bootstrap_samples: int = 2000
    clip: float = 1e-3


@dataclass
class SettlementResult:
    #: One row per priced contract side, with quote, outcome, and P&L if it was recommended
    ledger: pd.DataFrame
    metrics: dict
    calibration: pd.DataFrame
    #: Picks that could not be scored, with the reason
    unscored: pd.DataFrame


def _log_loss(p, y, clip):
    p = np.clip(p, clip, 1 - clip)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def score_picks(recommendations: dict[pd.Timestamp, pd.DataFrame], quotes: pd.DataFrame, settlements: pd.DataFrame,
                settings: SettlementSettings = SettlementSettings(), seed: int = 0) -> SettlementResult:
    for name, df, cols in (("quotes", quotes, QUOTE_COLUMNS), ("settlements", settlements, SETTLEMENT_COLUMNS)):
        missing = sorted(set(cols) - set(df.columns))
        if missing:
            raise ValueError(f"{name} is missing columns {missing}")
    if settlements["contract_id"].duplicated().any():
        raise ValueError("settlements has a contract twice")
    parts = [p.assign(as_of=t) for t, p in recommendations.items() if len(p)]
    if not parts:
        return SettlementResult(pd.DataFrame(), {"priced": 0, "recommended": 0}, pd.DataFrame(), pd.DataFrame())
    picks = pd.concat(parts, ignore_index=True)
    # Merge keys must share a resolution
    picks["as_of"] = picks["as_of"].astype("datetime64[ns]")
    q = quotes[list(QUOTE_COLUMNS)].dropna().rename(columns={"available_at": "quoted_at"})
    q["quoted_at"] = q["quoted_at"].astype("datetime64[ns]")
    df = pd.merge_asof(picks.sort_values("as_of", kind="stable"), q.sort_values("quoted_at", kind="stable"),
                       left_on="as_of", right_on="quoted_at", by="contract_id",
                       tolerance=pd.Timedelta(hours=settings.max_quote_age_hours))
    df = df.merge(settlements[list(SETTLEMENT_COLUMNS)], on="contract_id", how="left")

    yes = df["side"] == "YES"
    df["price"] = np.where(yes, df["yes_ask"], 1 - df["yes_bid"])
    mid = (df["yes_bid"] + df["yes_ask"]) / 2
    df["market_prob"] = np.where(yes, mid, 1 - mid)
    reason = np.select(
        [df["quoted_at"].isna(), df["yes_won"].isna(), df["settled_at"] <= df["as_of"], ~df["price"].between(0, 1, inclusive="neither")],
        ["no_recent_quote", "not_settled", "already_settled", "no_tradable_price"], default="")
    unscored = df[reason != ""].assign(reason=reason[reason != ""])
    df = df[reason == ""].copy()
    if df.empty:
        return SettlementResult(df, {"priced": 0, "recommended": 0, "unscored": len(unscored)}, pd.DataFrame(), unscored)
    won = df["yes_won"].astype(float)
    df["won"] = np.where(df["side"] == "YES", won, 1 - won)
    df["fee"] = settings.fee_rate * df["price"] * (1 - df["price"])
    df["claimed_edge"] = df["prob"] - df["price"] - df["fee"]
    df["pnl"] = np.where(df["recommend"], df["won"] - df["price"] - df["fee"], np.nan)

    rng = np.random.default_rng(seed)
    # Accuracy: one row per contract, so pricing both sides does not double-count it
    acc = df.sort_values("side", ascending=False).drop_duplicates(["as_of", "contract_id"])
    ll, ll_mkt = (_log_loss(acc[c].to_numpy(), acc["won"].to_numpy(), settings.clip) for c in ("prob", "market_prob"))
    gain = pd.Series(ll_mkt - ll).groupby(acc["event_id"].to_numpy()).sum().to_numpy()

    def resample(n):
        return rng.integers(0, n, (settings.bootstrap_samples, n))

    metrics = {
        "priced": len(acc), "events": len(gain), "unscored": len(unscored),
        "log_loss": float(ll.mean()), "market_log_loss": float(ll_mkt.mean()),
        "brier": float(((acc["prob"] - acc["won"]) ** 2).mean()),
        "market_brier": float(((acc["market_prob"] - acc["won"]) ** 2).mean()),
        "p_more_accurate_than_market": float((gain[resample(len(gain))].sum(axis=1) > 0).mean()),
        "recommended": int(df["recommend"].sum()),
    }
    bets = df[df["recommend"]]
    if len(bets):
        g = bets.groupby("event_id").agg(pnl=("pnl", "sum"), cost=("price", "sum")).to_numpy()
        idx = resample(len(g))
        roi = g[idx, 0].sum(axis=1) / g[idx, 1].sum(axis=1)
        metrics |= {
            "win_rate": float(bets["won"].mean()), "avg_price": float(bets["price"].mean()),
            "claimed_edge": float(bets["claimed_edge"].mean()), "realized_edge": float(bets["pnl"].mean()),
            "roi": float(bets["pnl"].sum() / bets["price"].sum()),
            "roi_p05": float(np.percentile(roi, 5)), "roi_p95": float(np.percentile(roi, 95)),
            "p_profitable": float((roi > 0).mean()),
        }
    cal = acc.assign(bucket=pd.cut(acc["prob"], np.linspace(0, 1, 11), include_lowest=True)).groupby("bucket", observed=True).agg(
        n=("won", "size"), predicted=("prob", "mean"), market=("market_prob", "mean"), actual=("won", "mean")).reset_index()
    return SettlementResult(df.reset_index(drop=True), metrics, cal, unscored.reset_index(drop=True))
