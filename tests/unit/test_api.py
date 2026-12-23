"""The server only answers questions about pipelines and runs."""
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_health():
    assert client.get("/api/health").json() == {"status": "online"}


def test_nothing_can_be_changed_through_the_server():
    assert all(set(methods) <= {"get"} for methods in client.get("/openapi.json").json()["paths"].values())


def test_unknown_run_and_pipeline_are_not_found():
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/pipelines/nope").status_code == 404


def test_connections_never_show_a_key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "secret-value")
    body = client.get("/api/pipelines/-/connections")
    assert body.status_code == 200 and "secret-value" not in body.text
