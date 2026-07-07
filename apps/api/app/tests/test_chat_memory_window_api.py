from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.application.answer_service import AnswerResult
from app.application.container import get_container
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.retrieval.evidence import EvidencePack
from app.main import app
from app.schemas.chat import ChatTurn

client = TestClient(app)


def test_chat_api_prompt_uses_latest_five_effective_rounds_only():
    generator = _CapturingGenerator()
    _enable_chat_api(_container(generator=generator))
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "current plain question",
                "history": [turn.model_dump(mode="json") for turn in _mixed_history()],
                "stream": False,
            },
        )
    finally:
        app.dependency_overrides.clear()

    prompt = generator.prompt

    assert response.status_code == 200
    assert prompt is not None
    assert prompt.count("user: ") == 6
    assert prompt.count("assistant: ") == 5
    for label in ("valid-04", "valid-05", "valid-06", "valid-07", "valid-08"):
        assert f"user: {label} question" in prompt
        assert f"assistant: {label} answer" in prompt
    assert "user: current plain question" in prompt
    assert "valid-03 question" not in prompt
    assert "hello-greeting" not in prompt
    assert "zaima-greeting" not in prompt
    assert "hi-greeting" not in prompt


def test_doc_api_resolves_context_with_windowed_history(monkeypatch):
    from app.application import chat_service

    captured = []
    original_resolve_context = chat_service.resolve_context

    def spy_resolve_context(query, history):
        captured.append(list(history))
        return original_resolve_context(query, history)

    monkeypatch.setattr(chat_service, "resolve_context", spy_resolve_context)
    _enable_chat_api(_container(answer_service=_DocAnswerService()))
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "current document question",
                "kb_id": "kb1",
                "history": [turn.model_dump(mode="json") for turn in _mixed_history()],
                "stream": False,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["route"] == "doc"
    assert len(captured) == 1
    assert [turn.content for turn in captured[0] if turn.role == "user"] == [
        "valid-04 question",
        "valid-05 question",
        "valid-06 question",
        "valid-07 question",
        "valid-08 question",
    ]


def _enable_chat_api(container):
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_settings] = lambda: Settings(
        chat_response_mode="non_stream", _env_file=None
    )
    app.dependency_overrides[get_container] = lambda: container


def _container(*, generator=None, answer_service=None):
    return SimpleNamespace(
        answer_service=answer_service,
        db_service=None,
        observability_sink=None,
        generator=generator or _CapturingGenerator(),
        release_id=None,
        evidence_store=None,
    )


class _CapturingGenerator:
    def __init__(self) -> None:
        self.prompt: str | None = None

    def generate(self, prompt, _evidence):
        self.prompt = prompt
        return "captured"


class _DocAnswerService:
    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        return AnswerResult(answer="empty doc", evidence=EvidencePack(query=query), refused=True)


def _mixed_history():
    entries = [
        _round("valid-01"),
        _round("valid-02"),
        _round("valid-03"),
        _round("hello-greeting", user_text="你好"),
        _round("valid-04"),
        _round("valid-05"),
        _round("zaima-greeting", user_text="在吗"),
        _round("valid-06"),
        _round("valid-07"),
        _round("hi-greeting", user_text="hi"),
        _round("valid-08"),
        _round("hey-greeting", user_text="hey"),
    ]
    return [turn for pair in entries for turn in pair]


def _round(label: str, *, user_text: str | None = None):
    return [
        ChatTurn(role="user", content=user_text or f"{label} question"),
        ChatTurn(role="assistant", content=f"{label} answer"),
    ]
