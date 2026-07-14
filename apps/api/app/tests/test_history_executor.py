from app.domain.context.history_executor import ConversationHistoryExecutor
from app.domain.context.query_plan import MemoryTarget, QueryPlan
from app.schemas.chat import ChatTurn


def _plan(target: MemoryTarget) -> QueryPlan:
    return QueryPlan(
        raw_query="历史问题",
        action="memory_read",
        relation_type="history_recall",
        history_scope="full",
        router_required=False,
        execution_mode="conversation_history",
        memory_target=target,
    )


def test_executor_selects_first_previous_and_ordinal_by_role():
    history = [
        ChatTurn(role="user", content="第一个问题"),
        ChatTurn(role="assistant", content="第一个回答"),
        ChatTurn(role="user", content="第二个问题"),
        ChatTurn(role="assistant", content="第二个回答"),
    ]
    executor = ConversationHistoryExecutor()

    assert "第一个问题" in executor.execute(
        plan=_plan(MemoryTarget(role="user", selector="first")),
        full_history=history,
        current_query="历史问题",
    )
    assert "第二个回答" in executor.execute(
        plan=_plan(MemoryTarget(role="assistant", selector="previous")),
        full_history=history,
        current_query="历史问题",
    )
    assert "第二个问题" in executor.execute(
        plan=_plan(MemoryTarget(role="user", selector="ordinal", ordinal=2)),
        full_history=history,
        current_query="历史问题",
    )


def test_executor_excludes_current_tail_message_and_quotes_assistant_truncation():
    history = [
        ChatTurn(role="user", content="真正的上一个问题"),
        ChatTurn(role="assistant", content="回答" * 801),
        ChatTurn(role="user", content="上个问题我问了什么？"),
    ]
    executor = ConversationHistoryExecutor()

    previous = executor.execute(
        plan=_plan(MemoryTarget(role="user", selector="previous")),
        full_history=history,
        current_query="上个问题我问了什么？",
    )
    assistant = executor.execute(
        plan=_plan(MemoryTarget(role="assistant", selector="previous")),
        full_history=history,
        current_query="上个问题我问了什么？",
    )

    assert "真正的上一个问题" in previous
    assert "上个问题我问了什么？" not in previous
    assert "仅展示前 800 字" in assistant


def test_executor_latest_matching_and_not_found_are_deterministic():
    executor = ConversationHistoryExecutor()
    history = [
        ChatTurn(role="user", content="东华能源的产能"),
        ChatTurn(role="user", content="东华能源的产品"),
    ]
    assert "产品" in executor.execute(
        plan=_plan(MemoryTarget(role="user", selector="latest_matching", semantic_hint="产品")),
        full_history=history,
        current_query="历史问题",
    )
    assert (
        executor.execute(
            plan=_plan(MemoryTarget(role="user", selector="ordinal", ordinal=3)),
            full_history=history,
            current_query="历史问题",
        )
        == "当前会话中没有找到对应的历史消息。"
    )
