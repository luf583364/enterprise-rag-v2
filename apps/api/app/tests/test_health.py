from fastapi.testclient import TestClient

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


def test_health_alias_is_the_same_minimal_public_contract():
    assert client.get("/health").json() == client.get("/healthz").json()


def test_readyz_does_not_expose_feature_flags_or_environment():
    r = client.get("/readyz")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"status", "version", "checks"}
    assert body["status"] == "ready"
    assert body["checks"] == {"config": True}


def test_sse_serializer_shape():
    block = sse(StartEvent(request_id="r1", session_id="s1", timestamp="2026-06-25T00:00:00Z"))
    assert block.startswith("event: start\n")
    assert block.endswith("\n\n")
    assert '"request_id": "r1"' in block

    delta = sse(AnswerDeltaEvent(content="hi"))
    assert delta.startswith("event: answer_delta\n")

    done = sse(DoneEvent(request_id="r1", latency_ms=12))
    assert "event: done" in done
