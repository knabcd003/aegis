from datetime import date

import numpy as np
import pandas as pd
import pytest

from aegis_platform.executor import run_graph
from aegis_platform.graph import GraphError, SystemGraph, compile_graph
from aegis_platform.settlement import SettlementSettings, score_picks
from aegis_sdk import Block, Example, Library, Manifest, Picks, Port, Source, SourceExample, SourceRequest, Table, check

GAMES = {"event_id": "str", "start_at": "time"}
QUOTES = {"contract_id": "str", "event_id": "str", "yes_bid": "float", "yes_ask": "float"}
T = pd.Timestamp


def games_frame():
    return pd.DataFrame({"event_id": ["g1", "g2", "g3"], "available_at": T("2024-09-01"),
                         "start_at": [T("2024-09-08 17:00"), T("2024-09-08 17:00"), T("2024-09-08 20:25")]})


def quotes_frame():
    rows = [("c1", "g1", "15:00", .40, .44), ("c1", "g1", "16:30", .90, .94), ("c2", "g2", "15:30", .50, .54), ("c3", "g3", "19:00", .20, .24)]
    return pd.DataFrame([dict(contract_id=c, event_id=e, available_at=T(f"2024-09-08 {t}"), yes_bid=b, yes_ask=a) for c, e, t, b, a in rows])


def _source(id_, columns, frame):
    class S(Source):
        id, version = id_, "1.0.0"
        manifest = Manifest(
            summary="Fixed table of rows for tests.", explanation="Returns a small hand-written table. It exists to exercise event systems in tests and nothing else.",
            failure_modes=["Not real data."], tags=["test"],
            examples=[SourceExample(description="all rows", request=SourceRequest([], date(2024, 9, 1), date(2024, 9, 30)))])
        outputs = {"rows": Port(Table, "rows", columns=columns)}

        def load(self, request, params):
            return frame()
    return S


Games, Quotes = _source("test_games", GAMES, games_frame), _source("test_quotes", QUOTES, quotes_frame)


class MidPlus(Block):
    id, version = "mid_plus", "1.0.0"
    manifest = Manifest(
        summary="Prices each contract five points above its latest mid.",
        explanation="Takes the most recent quote per contract, adds 0.05 to the middle price and recommends YES. It exists to exercise event systems in tests.",
        failure_modes=["Not a real model."], tags=["test"],
        examples=[Example(description="one contract", as_of=T("2024-09-08 16:00"), inputs={"quotes": quotes_frame().iloc[:1]},
                          expected={"picks": pd.DataFrame({"contract_id": ["c1"], "event_id": ["g1"], "side": ["YES"], "prob": [.47], "recommend": [True]})})])
    inputs = {"quotes": Port(Table, "quotes", columns=QUOTES)}
    outputs = {"picks": Port(Picks)}

    def compute(self, inputs, params, ctx):
        q = inputs["quotes"].drop_duplicates("contract_id", keep="last")
        return {"picks": pd.DataFrame({"contract_id": q.contract_id, "event_id": q.event_id, "side": "YES",
                                       "prob": (q.yes_bid + q.yes_ask) / 2 + .05, "recommend": True}).reset_index(drop=True)}


def library():
    lib = Library()
    for c in (Games, Quotes, MidPlus):
        lib.add_verified(c)
    return lib


GRAPH = dict(schedule="before_event", events="games.rows", lead_minutes=60,
             nodes={"games": {"item": "test_games@1.0.0"}, "q": {"item": "test_quotes@1.0.0"}, "m": {"item": "mid_plus@1.0.0"}},
             edges=[("q.rows", "m.quotes")], output="m.picks")


@pytest.fixture(scope="module")
def run():
    return run_graph(SystemGraph(**GRAPH), library(), date(2024, 9, 1), date(2024, 9, 30))


SETTLED = pd.DataFrame({"contract_id": ["c1", "c2", "c3"], "yes_won": [True, False, True], "settled_at": T("2024-09-09")})


@pytest.mark.parametrize("cls", [Games, Quotes, MidPlus])
def test_table_items_pass_the_gates(cls):
    report = check(cls)
    assert report.passed, str(report)


def test_decides_before_each_start_and_only_for_due_events(run):
    assert list(run.recommendations) == [T("2024-09-08 16:00"), T("2024-09-08 19:25")]
    first, second = run.recommendations.values()
    assert set(first.event_id) == {"g1", "g2"} and set(second.event_id) == {"g3"}


def test_later_quotes_are_invisible(run):
    first = run.recommendations[T("2024-09-08 16:00")].set_index("contract_id")
    assert first.loc["c1", "prob"] == pytest.approx(.47)  # the 15:00 quote, not 16:30


def test_scoring_by_hand(run):
    r = score_picks(run.recommendations, quotes_frame(), SETTLED)
    led = r.ledger.set_index("contract_id")
    fee = .07 * .44 * .56
    assert led.loc["c1", "price"] == .44 and led.loc["c1", "pnl"] == pytest.approx(1 - .44 - fee)
    assert led.loc["c2", "pnl"] == pytest.approx(-.54 - .07 * .54 * .46)
    assert r.metrics["recommended"] == 3 and r.metrics["events"] == 3
    assert r.metrics["roi"] == pytest.approx(led.pnl.sum() / led.price.sum())


def test_no_side_buys_at_one_minus_bid():
    picks = {T("2024-09-08 16:00"): pd.DataFrame({"contract_id": ["c2"], "event_id": ["g2"], "side": ["NO"], "prob": [.6], "recommend": [True]})}
    led = score_picks(picks, quotes_frame(), SETTLED).ledger.iloc[0]
    assert led.price == pytest.approx(.5) and led.won == 1 and led.market_prob == pytest.approx(.48)


def test_stale_and_unsettled_picks_are_reported_not_scored(run):
    r = score_picks(run.recommendations, quotes_frame(), SETTLED.iloc[:2], SettlementSettings(max_quote_age_hours=.75))
    assert dict(zip(r.unscored.contract_id, r.unscored.reason)) == {"c1": "no_recent_quote", "c3": "not_settled"}


def test_market_priced_model_has_no_accuracy_edge():
    rng = np.random.default_rng(0)
    n, p = 600, rng.uniform(.1, .9, 600)
    t, ids = T("2024-01-02"), [f"c{i}" for i in range(n)]
    picks = {t: pd.DataFrame({"contract_id": ids, "event_id": [f"e{i // 6}" for i in range(n)], "side": "YES", "prob": p, "recommend": True})}
    q = pd.DataFrame({"contract_id": ids, "available_at": t - pd.Timedelta(hours=1), "yes_bid": p - .02, "yes_ask": p + .02})
    s = pd.DataFrame({"contract_id": ids, "yes_won": rng.random(n) < p, "settled_at": t + pd.Timedelta(hours=5)})
    m = score_picks(picks, q, s).metrics
    assert m["log_loss"] == pytest.approx(m["market_log_loss"])
    assert m["claimed_edge"] < 0


def test_graph_errors_for_event_systems():
    def issues(**kw):
        with pytest.raises(GraphError) as e:
            compile_graph(SystemGraph(**{**GRAPH, **kw}), library())
        return str(e.value)
    assert "needs 'events'" in issues(events=None)
    assert "does not go with schedule" in issues(schedule="daily_close")
    assert "needs columns ['contract_id', 'yes_ask', 'yes_bid']" in issues(edges=[("games.rows", "m.quotes")])
