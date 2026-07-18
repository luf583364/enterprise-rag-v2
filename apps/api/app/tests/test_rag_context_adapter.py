from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.context.query_plan import QueryPlan
from app.domain.context.rag_adapter import RagConversationContextAdapter
from app.schemas.chat import ChatTurn


def test_rag_adapter_exposes_precomputed_context_without_reselection() -> None:
    turns = [
        ChatTurn(role="user", content="日本东丽主要生产哪些产品"),
        ChatTurn(role="assistant", content="日本东丽生产 T300。"),
    ]
    packet = ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="request-1",
            session_id="session-1",
            workspace_mode="knowledge",
            raw_query="它的产能呢",
            release_id="release-1",
            model_version=None,
        ),
        effective_query="日本东丽的产能是多少",
        query_plan=QueryPlan(
            raw_query="它的产能呢",
            action="rewrite",
            relation_type="recent_context_followup",
            effective_query="日本东丽的产能是多少",
            history_scope="recent",
        ),
        selected_turns=turns,
        recent_window=turns,
        memory_summary="日本东丽主要生产哪些产品 日本东丽生产 T300。",
        selection_mode="recent",
        relevance_reason="conservative_latest_round",
        total_turns=1,
        selected_count=1,
        memory_tokens=12,
        mode="normal",
    )

    context = RagConversationContextAdapter().adapt(packet)

    assert context.context_packet_id == "context-1"
    assert context.effective_query == "日本东丽的产能是多少"
    assert context.query_plan is packet.query_plan
    assert context.recent_window is packet.recent_window
    assert context.selected_turns is packet.selected_turns
