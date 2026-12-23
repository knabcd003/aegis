"""The server answers questions; only the chat can write, and only for our own page."""
import pytest
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app, base_url="http://localhost")
OURS = {"Origin": "http://localhost:5173"}


def test_health():
    assert client.get("/api/health").json() == {"status": "online"}


def test_only_the_chat_can_write():
    writes = {(p, m) for p, methods in client.get("/openapi.json").json()["paths"].items() for m in methods if m != "get"}
    assert writes == {("/api/chats", "post"), ("/api/chats/{chat_id}/messages", "post"), ("/api/chats/{chat_id}/drafts/{draft_id}/test", "post")}


@pytest.mark.parametrize("path", ["", "/000000000000/messages", "/000000000000/drafts/x/test"])
def test_other_websites_cannot_use_the_chat(path):
    for headers in ({}, {"Origin": "https://example.com"}, {"Origin": "null"}):
        assert client.post("/api/chats" + path, json={"text": "hi"}, headers=headers).status_code == 403
    assert client.get("/api/health", headers={"Host": "example.com"}).status_code == 400


def test_bad_messages_are_refused():
    for body in ({"text": ""}, {"text": "   "}, {"text": "x" * 5000}, {"text": "hi", "tool": "x"}):
        assert client.post("/api/chats", json=body, headers=OURS).status_code == 422
    assert client.post("/api/chats/000000000000/messages", json={"text": "hi"}, headers=OURS).status_code == 404


def test_unknown_run_and_pipeline_are_not_found():
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/pipelines/nope").status_code == 404


def test_connections_never_show_a_key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "secret-value")
    body = client.get("/api/pipelines/-/connections")
    assert body.status_code == 200 and "secret-value" not in body.text
