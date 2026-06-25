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
    assert body["status"] == "ok"
    assert "version" in body


def test_readyz_reports_flags():
    r = client.get("/readyz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ready"
    assert "chat_api" in body["flags"]


def test_sse_serializer_shape():
    block = sse(StartEvent(request_id="r1", session_id="s1", timestamp="2026-06-25T00:00:00Z"))
    assert block.startswith("event: start\n")
    assert block.endswith("\n\n")
    assert '"request_id": "r1"' in block

    delta = sse(AnswerDeltaEvent(content="hi"))
    assert delta.startswith("event: answer_delta\n")

    done = sse(DoneEvent(request_id="r1", latency_ms=12))
    assert "event: done" in done
