from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.application.conversation.server_memory_service import ServerMemoryService
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.context.query_plan import QueryPlan
from app.domain.context.rag_adapter import RagConversationContextAdapter
from app.domain.context.tool import ConversationContextTool
from app.domain.context.working_memory import WorkingMemorySelection
from app.schemas.chat import ChatRequest, ChatTurn


@pytest.mark.parametrize("pronoun", ["他", "她", "它", "他们", "她们", "它们"])
def test_repeated_pronoun_wording_is_not_a_named_entity_from_an_old_topic(pronoun):
    from app.domain.context.working_memory import select_working_memory

    query = f"{pronoun}还有什么特点？"
    old = [
        ChatTurn(role="user", content=query),
        ChatTurn(role="assistant", content="样本甲的特点。"),
    ]
    latest = [
        ChatTurn(role="user", content="介绍样本乙"),
        ChatTurn(role="assistant", content="样本乙的介绍。"),
    ]
    selection = select_working_memory(query, old + latest)
    assert selection.selected_turns == latest


def test_explicit_company_reference_still_selects_its_named_round():
    from app.domain.context.working_memory import select_working_memory

    company = [
        ChatTurn(role="user", content="东华能源的主营业务"),
        ChatTurn(role="assistant", content="企业业务介绍。"),
    ]
    latest = [
        ChatTurn(role="user", content="介绍样本作品"),
        ChatTurn(role="assistant", content="文学作品介绍。"),
    ]
    assert (
        select_working_memory("东华能源还有什么产品？", company + latest).selected_turns == company
    )


def _settings(mode: str) -> SimpleNamespace:
    return SimpleNamespace(
        flags=SimpleNamespace(
            server_session_memory=True,
            shared_context_tool=True,
            conversation_memory_actions=True,
        ),
        server_session_memory_mode=mode,
        session_memory_max_turns=40,
        session_memory_turn_lease_seconds=300,
    )


def _plan() -> QueryPlan:
    return QueryPlan(
        raw_query="继续",
        action="pass_through",
        relation_type="standalone",
        effective_query="继续",
        history_scope="recent",
    )


def _envelope() -> AgentRunEnvelope:
    return AgentRunEnvelope(
        request_id="request-1",
        session_id="session-1",
        workspace_mode="knowledge",
        raw_query="继续",
    )


def _packet() -> ContextPacket:
    turns = [
        ChatTurn(role="user", content="上一问"),
        ChatTurn(role="assistant", content="上一答"),
    ]
    return ContextPacket(
        context_packet_id="packet-1",
        envelope=_envelope(),
        effective_query="继续",
        query_plan=_plan(),
        selected_turns=turns,
        recent_window=turns,
        selection_mode="recent",
        relevance_reason="conservative_latest_round",
        total_turns=1,
        selected_count=1,
    )


def test_primary_prepare_uses_begin_turn_snapshot_without_second_history_read() -> None:
    history = [ChatTurn(role="user", content="服务端历史")]

    class _Sessions:
        def __init__(self) -> None:
            self.begin_calls = 0

        def begin_turn(self, *_args, **_kwargs):
            self.begin_calls += 1
            return SimpleNamespace(
                context_history=history,
                session_revision=3,
                user_message=SimpleNamespace(message_id="user-message-1"),
                history_messages=(),
                inaccessible_knowledge_messages=2,
            )

        def context_history(self, *_args, **_kwargs):
            raise AssertionError("primary prepare must use the atomic begin_turn snapshot")

    sessions = _Sessions()
    prepared = ServerMemoryService(sessions, _settings("primary")).prepare(
        ChatRequest(
            message="当前问题",
            session_id="session-1",
            client_correlation_id="correlation-1",
            expected_session_revision=2,
            history=[ChatTurn(role="user", content="不可信客户端历史")],
        )
    )

    assert sessions.begin_calls == 1
    assert prepared.request.history == history
    assert prepared.user_revision == 3
    assert prepared.inaccessible_knowledge_messages == 2


def test_shadow_prepare_reads_once_without_writing_or_replacing_client_history() -> None:
    client_history = [ChatTurn(role="user", content="客户端历史")]
    server_history = [ChatTurn(role="user", content="服务端历史")]

    class _Sessions:
        def __init__(self) -> None:
            self.history_calls = 0

        def context_history(self, *_args, **_kwargs):
            self.history_calls += 1
            return server_history

        def turn_state(self, *_args, **_kwargs):
            return SimpleNamespace(session_revision=2)

        def begin_turn(self, *_args, **_kwargs):
            raise AssertionError("shadow prepare must not write a turn")

    sessions = _Sessions()
    prepared = ServerMemoryService(sessions, _settings("shadow")).prepare(
        ChatRequest(message="当前问题", session_id="session-1", history=client_history)
    )

    assert sessions.history_calls == 1
    assert prepared.request.history == client_history
    assert prepared.shadow_history == server_history


def test_context_packet_has_fixed_schema_version_and_selection_reason() -> None:
    packet = _packet()

    assert packet.schema_version == "context-packet.v1"
    assert packet.relevance_reason == "conservative_latest_round"
    with pytest.raises(ValidationError):
        packet.schema_version = "context-packet.v1"
    with pytest.raises(ValidationError):
        ContextPacket.model_validate({**packet.model_dump(), "schema_version": "context-packet.v2"})


def test_context_tool_keeps_latest_five_complete_rounds_in_source_order() -> None:
    history = [
        turn
        for index in range(1, 7)
        for turn in (
            ChatTurn(role="user", content=f"问题 {index}"),
            ChatTurn(role="assistant", content=f"回答 {index}"),
        )
    ]

    def select_all(_query, turns, *, config):
        del config
        return WorkingMemorySelection(
            selected_turns=list(turns),
            total_turns=len(turns) // 2,
            selected_count=len(turns) // 2,
            selection_mode="all",
            relevance_reason="test_all",
            memory_summary="",
            memory_tokens=0,
        )

    packet = ConversationContextTool(memory_selector=select_all).build_packet(
        envelope=_envelope(),
        full_history=history,
        query_plan=_plan(),
    )

    assert packet.recent_window == history[2:]
    assert packet.selected_turns == history[2:]
    assert packet.total_turns == 5


def test_rag_adapter_is_a_pure_context_packet_projection() -> None:
    packet = _packet()

    projected = RagConversationContextAdapter().adapt(packet)

    assert projected.context_packet_id == packet.context_packet_id
    assert projected.effective_query == packet.effective_query
    assert projected.query_plan is packet.query_plan
    assert projected.recent_window is packet.recent_window
    assert projected.selected_turns is packet.selected_turns
