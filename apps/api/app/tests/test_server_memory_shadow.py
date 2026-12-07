from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.auth import resolve_role
from app.api.chat import resolve_chat_memory_principal
from app.application.bootstrap.container import get_container
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.context.memory_comparison import compare_memory_packets
from app.domain.context.query_plan import QueryPlan
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_session_message_store import (
    SqliteSessionMessageStore,
)
from app.main import app
from app.schemas.chat import ChatTurn

from app.tests.test_server_memory_primary import (
    _CapturingGenerator,
    _enable_memory_flags,
    _principal,
)

client = TestClient(app)


def _packet(packet_id: str, turns: list[ChatTurn]) -> ContextPacket:
    return ContextPacket(
        context_packet_id=packet_id,
        envelope=AgentRunEnvelope(
            request_id="request-1",
            session_id="session-1",
            workspace_mode="knowledge",
            raw_query="继续介绍",
        ),
        effective_query="继续介绍",
        query_plan=QueryPlan(
            raw_query="继续介绍",
            action="pass_through",
            relation_type="standalone",
            effective_query="继续介绍",
            history_scope="none",
        ),
        selected_turns=turns,
        recent_window=turns,
        selection_mode="recent",
        relevance_reason="conservative_latest_round",
        total_turns=len(turns) // 2,
        selected_count=len(turns) // 2,
        memory_tokens=12,
    )


def test_shadow_comparison_matches_equivalent_packets_without_raw_content() -> None:
    turns = [
        ChatTurn(role="user", content="介绍产品 T300"),
        ChatTurn(role="assistant", content="T300 是碳纤维产品"),
    ]

    comparison = compare_memory_packets(_packet("client", turns), _packet("server", turns))

    assert comparison.status == "match"
    assert comparison.reason_codes == []
    assert comparison.client.selected_hash == comparison.server.selected_hash
    serialized = str(comparison.model_dump(mode="json"))
    assert "介绍产品" not in serialized
    assert "碳纤维产品" not in serialized


def test_shadow_comparison_reports_typed_count_and_content_mismatches() -> None:
    client = _packet(
        "client",
        [
            ChatTurn(role="user", content="介绍产品 T300"),
            ChatTurn(role="assistant", content="客户端答案"),
        ],
    )
    server = _packet(
        "server",
        [
            ChatTurn(role="user", content="介绍产品 T300"),
            ChatTurn(role="assistant", content="服务端答案"),
            ChatTurn(role="user", content="继续"),
            ChatTurn(role="assistant", content="补充"),
        ],
    )

    comparison = compare_memory_packets(client, server)

    assert comparison.status == "mismatch"
    assert "selected_count_mismatch" in comparison.reason_codes
    assert "selected_hash_mismatch" in comparison.reason_codes


def test_shadow_chat_api_keeps_client_history_authoritative_and_logs_safe_mismatch(
    tmp_path: Path, monkeypatch
) -> None:
    _enable_memory_flags(monkeypatch)
    engine = make_engine(f"sqlite:///{(tmp_path / 'shadow-api.db').as_posix()}")
    init_db(engine)
    store = SqliteSessionMessageStore(make_session_factory(engine))
    sessions = SessionMessageService(store, owned_mode=True, actor_id="actor-a")
    sessions.create_session(session_type="qa", title="QA", session_id="session-1")
    sessions.append_message("session-1", role="user", content="SERVER HISTORY")
    sessions.append_message("session-1", role="assistant", content="SERVER ANSWER")
    sink = JsonlSink(tmp_path / "logs")
    generator = _CapturingGenerator()
    settings = Settings(server_session_memory_mode="shadow", _env_file=None)
    container = SimpleNamespace(
        session_message_store=store,
        answer_service=None,
        db_service=None,
        observability_sink=sink,
        generator=generator,
        release_id=None,
        evidence_store=None,
        badcase_store=None,
    )

    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[resolve_chat_memory_principal] = lambda: _principal("actor-a")
    app.dependency_overrides[resolve_role] = lambda: "analyst"
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "current question",
                "session_id": "session-1",
                "history": [
                    {"role": "user", "content": "CLIENT HISTORY"},
                    {"role": "assistant", "content": "CLIENT ANSWER"},
                ],
                "stream": False,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert "CLIENT HISTORY" in (generator.prompt or "")
    assert "SERVER HISTORY" not in (generator.prompt or "")
    assert len(sessions.list_messages("session-1")) == 2
    memory_span = next(item for item in sink.read_spans() if item.name == "chat.memory")
    assert memory_span.attributes["server_memory_status"] == "mismatch"
    assert "CLIENT HISTORY" not in str(memory_span.attributes)
    assert "SERVER HISTORY" not in str(memory_span.attributes)
