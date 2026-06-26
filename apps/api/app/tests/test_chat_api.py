from fastapi.testclient import TestClient
from fastapi import HTTPException, status

from app.core.flags import require_flag
from app.main import app

client = TestClient(app)


def test_chat_disabled_returns_503_when_flag_is_off():
    def _disabled() -> None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="feature disabled: FF_V2_CHAT_API",
        )

    app.dependency_overrides[require_flag("chat_api")] = _disabled
    try:
        response = client.post("/api/chat", json={"message": "hello", "stream": False})
        assert response.status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_chat_stream_enabled_returns_sse_events_in_order():
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    try:
        response = client.post("/api/chat", json={"message": "complete question", "stream": True})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = response.text
        assert body.index("event: start") < body.index("event: done")
        assert "event: answer_delta" in body
    finally:
        app.dependency_overrides.clear()


def test_chat_non_stream_enabled_returns_json_response():
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    try:
        response = client.post("/api/chat", json={"message": "complete question", "stream": False})
        assert response.status_code == 200
        body = response.json()
        assert body["route"] == "chat"
        assert body["answer"]
    finally:
        app.dependency_overrides.clear()
