from fastapi.testclient import TestClient

from app.core.flags import require_flag
from app.main import app

client = TestClient(app)


def test_chat_disabled_by_default_returns_503():
    response = client.post("/api/chat", json={"message": "你好", "stream": False})
    assert response.status_code == 503


def test_chat_stream_enabled_returns_sse_events_in_order():
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    try:
        response = client.post(
            "/api/chat",
            json={"message": "新创碳谷生产什么型号的碳纤维？", "stream": True},
        )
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
        response = client.post(
            "/api/chat",
            json={"message": "新创碳谷生产什么型号的碳纤维？", "stream": False},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["route"] == "chat"
        assert body["answer"]
    finally:
        app.dependency_overrides.clear()
