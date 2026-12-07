from fastapi.testclient import TestClient

from app import __version__
from app.main import app
from app.schemas.events import (
    AnswerDeltaEvent,
    DoneEvent,
    StartEvent,
    sse,
)

client = TestClient(app)


def test_healthz_ok():
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"status", "version"}
    assert body["status"] == "ok"
    assert body["version"] == __version__ != "0.0.0"


def test_health_alias_is_the_same_minimal_public_contract():
    assert client.get("/health").json() == client.get("/healthz").json()


def test_readyz_does_not_expose_feature_flags_or_environment(monkeypatch):
    monkeypatch.setattr("app.api.health.get_container", lambda: object())
    r = client.get("/readyz")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"status", "version", "checks"}
    assert body["status"] == "ready"
    assert body["checks"] == {"config": True, "runtime": True}


def test_readyz_rejects_broken_runtime_while_liveness_stays_available(monkeypatch):
    def unavailable():
        raise RuntimeError("private-path password=private")

    monkeypatch.setattr("app.api.health.get_container", unavailable)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert response.json()["checks"] == {"config": True, "runtime": False}
    assert "private" not in response.text
    assert client.get("/healthz").status_code == 200


def test_sse_serializer_shape():
    block = sse(StartEvent(request_id="r1", session_id="s1", timestamp="2026-06-25T00:00:00Z"))
    assert block.startswith("event: start\n")
    assert block.endswith("\n\n")
    assert '"request_id": "r1"' in block

    delta = sse(AnswerDeltaEvent(content="hi"))
    assert delta.startswith("event: answer_delta\n")

    done = sse(DoneEvent(request_id="r1", latency_ms=12))
    assert "event: done" in done
