"""Paid models stay inside the cap, and never reach a provider that trains on prompts."""
import pytest

from aegis_agents import llm


class Reply:
    ok, status_code, headers, text = True, 200, {}, ""

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body

    def raise_for_status(self):
        pass


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_BUDGET_USD", "1")
    monkeypatch.setattr(llm.requests, "post", lambda url, **k: calls.append(k["json"]) or Reply({"choices": [{"message": {"content": "{}"}}]}))
    return calls


def spent(monkeypatch, usd):
    monkeypatch.setattr(llm.requests, "get", lambda *a, **k: Reply({"data": {"usage": usd}}))


def test_fast_falls_back_to_free_models_at_the_cap(sent, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    spent(monkeypatch, 0)
    assert llm.ask_fast([])[1] == llm.PAID[0].name
    spent(monkeypatch, 1.0)
    assert llm.ask_fast([])[1] == "groq/openai/gpt-oss-120b"


def test_only_fast_can_spend():
    assert not any(m.paid for m in (*llm.PRIVATE, *llm.FREE_EXTRA))


@pytest.fixture
def clock(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    now = [1_000_000.0]
    monkeypatch.setattr(llm, "TURN", tmp_path / "turn")
    monkeypatch.setattr(llm.time, "time", lambda: now[0])
    monkeypatch.setattr(llm.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    return now


def test_background_calls_are_spaced_out(clock, monkeypatch):
    monkeypatch.setattr(llm, "_ask", lambda models, messages: ("{}", "free"))
    start = clock[0]
    for _ in range(3):
        llm.ask_background([])
    assert clock[0] - start == 2 * llm.GAP


def test_background_waits_for_free_limits_and_never_pays(clock, monkeypatch):
    tried = []

    def busy_twice(models, messages):
        tried.append(models)
        if len(tried) < 3:
            raise llm.NoModelAvailable("used up")
        return "{}", "free"
    monkeypatch.setattr(llm, "_ask", busy_twice)
    start = clock[0]
    assert llm.ask_background([]) == ("{}", "free")
    assert clock[0] - start >= llm.WAITS[0] + llm.WAITS[1]
    assert not any(m.paid for models in tried for m in models)


def test_background_gives_up_after_a_day(clock, monkeypatch):
    monkeypatch.setattr(llm, "_ask", lambda *a: (_ for _ in ()).throw(llm.NoModelAvailable("down")))
    start = clock[0]
    with pytest.raises(llm.NoModelAvailable):
        llm.ask_background([])
    assert 24 * 3600 < clock[0] - start < 27 * 3600


def test_background_does_not_wait_when_no_key_is_set(clock, monkeypatch):
    for m in (*llm.PRIVATE, *llm.FREE_EXTRA):
        monkeypatch.delenv(m.key, raising=False)
    start = clock[0]
    with pytest.raises(llm.NoModelAvailable, match="GROQ_API_KEY not set"):
        llm.ask_background([])
    assert clock[0] == start


def test_paid_call_stops_at_the_cap(sent, monkeypatch):
    ask = llm.ask_with(llm.PAID[0].name)
    spent(monkeypatch, 0.99)
    ask([])
    assert len(sent) == 1
    spent(monkeypatch, 1.0)
    with pytest.raises(llm.NoModelAvailable, match="spending cap"):
        ask([])
    assert len(sent) == 1


def test_private_openrouter_calls_refuse_training_and_limit_price(sent, monkeypatch):
    spent(monkeypatch, 0)
    for m in llm.PAID:
        assert m.private
        llm.ask_with(m.name)([])
        assert sent[-1]["provider"]["data_collection"] == "deny" and sent[-1]["provider"]["max_price"]
