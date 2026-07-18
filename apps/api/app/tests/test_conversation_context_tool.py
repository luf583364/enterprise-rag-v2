from app.domain.agent_run.models import AgentRunEnvelope
from app.domain.context.query_plan import QueryPlan, history_recall_plan
from app.domain.context.tool import ConversationContextTool
from app.domain.context.working_memory import WorkingMemorySelection
from app.schemas.chat import ChatTurn


class _RecordingAgent:
    def __init__(self, plan: QueryPlan) -> None:
        self.plan_result = plan
        self.calls: list[tuple[str, list[ChatTurn], list[ChatTurn], list[ChatTurn]]] = []

    def plan(
        self,
        query: str,
        full_history: list[ChatTurn],
        recent_memory: list[ChatTurn],
        resolver_memory: list[ChatTurn],
    ) -> QueryPlan:
        self.calls.append((query, full_history, recent_memory, resolver_memory))
        return self.plan_result


def test_build_packet_delegates_window_selector_and_query_agent_once() -> None:
    history = [
        ChatTurn(role="user", content="日本东丽主要生产哪些产品"),
        ChatTurn(role="assistant", content="日本东丽生产 T300。"),
    ]
    calls: list[str] = []
    selection = WorkingMemorySelection(
        selected_turns=history,
        total_turns=1,
        selected_count=1,
        selection_mode="recent",
        relevance_reason="conservative_latest_round",
        memory_summary="日本东丽主要生产哪些产品 日本东丽生产 T300。",
        memory_tokens=12,
    )
    plan = QueryPlan(
        raw_query="它的产能呢",
        action="rewrite",
        relation_type="recent_context_followup",
        effective_query="日本东丽的产能是多少",
        history_scope="recent",
    )
    agent = _RecordingAgent(plan)
    tool = ConversationContextTool(
        window_selector=lambda turns, *, max_rounds: calls.append("window") or turns,
        memory_selector=lambda query, turns, *, config: calls.append("memory") or selection,
        query_agent=agent,
        memory_config={"max_effective_turns": 5},
    )
    envelope = AgentRunEnvelope(
        agent_run_id="run-1",
        request_id="request-1",
        session_id="session-1",
        workspace_mode="knowledge",
        raw_query="它的产能呢",
        release_id="release-1",
        model_version=None,
    )

    packet = tool.build_packet(envelope=envelope, full_history=history)

    assert calls == ["window", "memory"]
    assert len(agent.calls) == 1
    assert packet.context_packet_id
    assert packet.effective_query == "日本东丽的产能是多少"
    assert packet.selected_turns == history
    assert packet.recent_window == history
    assert packet.selection_mode == "recent"
    assert packet.memory_tokens == 12


def test_history_recall_packet_only_carries_a_read_plan() -> None:
    history = [
        ChatTurn(role="user", content="第一个问题是什么"),
        ChatTurn(role="assistant", content="测试"),
    ]
    plan = history_recall_plan("我第一个问题是什么", history)
    assert plan is not None
    tool = ConversationContextTool(
        window_selector=lambda turns, *, max_rounds: turns,
        memory_selector=lambda query, turns, *, config: WorkingMemorySelection(
            turns, 1, 1, "recent", "test", "test", 2
        ),
        query_agent=_RecordingAgent(plan),
    )
    envelope = AgentRunEnvelope(
        agent_run_id="run-2",
        request_id="request-2",
        session_id="session-2",
        workspace_mode="knowledge",
        raw_query="我第一个问题是什么",
        release_id="release-1",
        model_version=None,
    )

    packet = tool.build_packet(envelope=envelope, full_history=history)

    assert packet.mode == "history_recall"
    assert packet.query_plan.execution_mode == "conversation_history"
