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


def test_real_studies_fall_back_to_free_models_at_the_cap(sent, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    spent(monkeypatch, 0)
    assert llm.ask_private([])[1] == llm.PAID[0].name
    spent(monkeypatch, 1.0)
    assert llm.ask_private([])[1] == "groq/openai/gpt-oss-120b"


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
