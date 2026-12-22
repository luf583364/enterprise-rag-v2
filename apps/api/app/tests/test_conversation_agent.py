from types import SimpleNamespace

import pytest

from app.domain.context.agent import ConversationQueryAgent
from app.domain.context.query_plan import MemoryTarget, QueryPlan
from app.domain.network_policy.errors import EgressPolicyDenied
from app.schemas.chat import ChatTurn


@pytest.mark.parametrize("query", ["把这个处理一下。", "请帮我将那个处理下", "将这些操作一下。"])
def test_unbound_action_clarifies_without_model_call(query):
    plan = ConversationQueryAgent().plan(query, [], [])
    assert plan.action == "clarify"


@pytest.mark.parametrize(
    "query", ["把这个词翻译成英文：苹果", "请介绍这个季度的含义", "把这个表格的日期改成2025年"]
)
def test_action_with_explicit_subject_does_not_trigger_unbound_action_rule(query):
    plan = ConversationQueryAgent.explicit_context_plan(query, [])
    assert plan is None or plan.rule_hit != "ambiguous_pronoun"


class _Planner:
    def __init__(self, plan: QueryPlan | None | Exception) -> None:
        self.plan_result = plan
        self.calls = 0

    def plan(self, query: str, history: list[ChatTurn]) -> QueryPlan | None:
        self.calls += 1
        if isinstance(self.plan_result, Exception):
            raise self.plan_result
        return self.plan_result


def _history() -> list[ChatTurn]:
    return [
        ChatTurn(role="user", content="介绍一下日本东丽"),
        ChatTurn(role="assistant", content="日本东丽生产碳纤维。"),
    ]


@pytest.mark.parametrize(
    "query", ["那你告诉我，公司的请假制度是什么样的", "另外，样本公司的退货政策是什么？"]
)
def test_conversational_connector_keeps_a_new_subject_independent(query):
    old = [ChatTurn(role="user", content="它是什么牌号的")]
    planner = _Planner(AssertionError("explicit subject should not call the rewrite model"))
    plan = ConversationQueryAgent(planner).plan(query, old, old)
    assert plan.action == "pass_through"
    assert plan.effective_query == query
    assert planner.calls == 0


def test_conversational_connector_preserves_a_referenced_order():
    old = [ChatTurn(role="user", content="订单 RD12345678")]
    plan = ConversationQueryAgent().plan("那这笔订单的牌号是什么？", old, old)
    assert plan.action == "rewrite"
    assert "RD12345678" in plan.effective_query


@pytest.mark.parametrize(
    "query", ["他是谁", "它的作者是谁啊？介绍一下他的生平", "它的生产基地在哪里？"]
)
def test_recent_planner_consumes_the_same_selected_memory_as_the_resolver(query):
    selected = [
        ChatTurn(role="user", content="介绍一下样本作品甲"),
        ChatTurn(role="assistant", content="这是一篇文学作品。"),
    ]
    window = _history() + selected
    calls = []

    def planner(text, history):
        calls.append((text, history))
        return None

    ConversationQueryAgent(SimpleNamespace(plan=planner)).plan(query, window, window, selected)
    assert calls == [(query, selected)]


def test_explicitly_empty_selected_memory_does_not_restore_old_topics_for_the_model():
    calls = []
    agent = ConversationQueryAgent(
        SimpleNamespace(plan=lambda query, history: calls.append(history))
    )
    agent.plan("介绍一下另一篇公开作品", _history(), _history(), [])
    assert calls == [[]]


def test_agent_rules_cover_standalone_recent_recall_and_ambiguous():
    agent = ConversationQueryAgent()

    standalone = agent.plan("东华能源的退货政策是什么？", [], [])
    recent = agent.plan("宝武碳业呢？", _history(), _history())
    recall = agent.plan("我第一个问题是什么？", _history(), _history())
    ambiguous = agent.plan("它呢？", _history(), _history())

    assert (standalone.relation_type, standalone.action, standalone.rule_hit) == (
        "standalone",
        "pass_through",
        "resolver_standalone",
    )
    assert (recent.relation_type, recent.action) == ("recent_context_followup", "rewrite")
    assert (recall.relation_type, recall.action, recall.history_scope) == (
        "history_recall",
        "memory_read",
        "full",
    )
    assert (ambiguous.relation_type, ambiguous.action) == ("ambiguous", "clarify")


def test_agent_uses_one_structured_llm_verdict_for_distant_followup():
    verdict = QueryPlan(
        raw_query="placeholder",
        action="rewrite",
        relation_type="distant_context_followup",
        effective_query="早期产品有哪些型号",
        history_scope="full",
        confidence=0.9,
        reason_tags=["llm_called"],
    )
    planner = _Planner(verdict)
    history = [ChatTurn(role="user", content="早期产品的生产条件是什么？"), *_history() * 3]

    plan = ConversationQueryAgent(planner).plan(
        "我最开始问的那个产品有哪些型号", history, history[-2:]
    )

    assert planner.calls == 1
    assert plan.relation_type == "distant_context_followup"
    assert plan.effective_query == "早期产品有哪些型号"


@pytest.mark.parametrize("insertion", ["未提到的公司", "不要查询"])
def test_model_rewrite_cannot_invent_or_apply_a_historical_instruction_as_subject(insertion):
    query = "它的作者是谁？"
    history = [ChatTurn(role="user", content="介绍样本作品，先不要查询。")]
    plan = QueryPlan(
        raw_query=query,
        action="rewrite",
        relation_type="recent_context_followup",
        effective_query=insertion + "的作者是谁？",
        history_scope="recent",
        confidence=0.99,
    )
    assert ConversationQueryAgent(_Planner(plan)).plan(query, history, history).action == "clarify"


def test_agent_llm_failure_keeps_complete_question_but_clarifies_pronoun_and_db_slot_wins():
    planner = _Planner(RuntimeError("timeout"))
    agent = ConversationQueryAgent(planner)

    complete = agent.plan("东华能源的退货政策是什么？", _history(), _history())
    pronoun = agent.plan("它的产能是多少？", _history(), _history())
    db_slot = agent.plan("查询订单 RD1731801090025 的状态", _history(), _history())
    db_intent = agent.plan("订单详情", _history(), _history())

    assert complete.action == "pass_through"
    assert complete.rule_hit == "llm_fallback_standalone"
    assert complete.reason_tags == ["llm_called", "llm_failed"]
    assert pronoun.action == "clarify"
    assert db_slot.action == "pass_through"
    assert db_slot.rule_hit == "valid_db_slot"
    assert db_intent.action == "pass_through"
    assert db_intent.rule_hit == "db_intent"
    assert planner.calls == 2


@pytest.mark.parametrize("method", ["plan", "rewrite"])
@pytest.mark.parametrize("denied", [True, False])
def test_agent_preserves_policy_denial_but_keeps_provider_failure_fallback(method, denied):
    error = EgressPolicyDenied("egress_source_denied") if denied else TimeoutError("timeout")
    calls = []

    def fail(query, history):
        calls.append((query, history))
        raise error

    agent = ConversationQueryAgent(SimpleNamespace(**{method: fail}))
    query = "东华能源的退货政策是什么？"
    if denied:
        with pytest.raises(EgressPolicyDenied) as caught:
            agent.plan(query, _history(), _history())
        assert caught.value is error
    else:
        plan = agent.plan(query, _history(), _history())
        assert plan.action == "pass_through"
        assert plan.effective_query == query
        assert plan.rule_hit == "llm_fallback_standalone"
        assert plan.reason_tags == ["llm_called", "llm_failed"]
    assert calls == [(query, _history())]


def test_agent_accepts_memory_read_verdict_only_when_contract_is_valid():
    verdict = QueryPlan(
        raw_query="placeholder",
        action="memory_read",
        relation_type="history_recall",
        history_scope="full",
        router_required=False,
        execution_mode="conversation_history",
        memory_target=MemoryTarget(role="user", selector="first"),
        confidence=0.9,
        reason_tags=["llm_called"],
    )
    plan = ConversationQueryAgent(_Planner(verdict)).plan("请回忆之前内容", _history(), _history())

    assert plan.action == "memory_read"


def test_agent_uses_the_transcript_for_verification_and_correction_feedback():
    history = _history()
    agent = ConversationQueryAgent()

    verify = agent.plan("你答的准确吗？", history, history)
    correction = agent.plan("答案不正确", history, history)

    assert verify.conversation_action == "verify_previous_answer"
    assert verify.effective_query == "介绍一下日本东丽"
    assert correction.conversation_action == "correct_previous_answer"
    assert correction.effective_query == "介绍一下日本东丽"
    assert correction.action == "rewrite"


def test_agent_preserves_verification_intent_when_no_user_question_can_be_replayed():
    history = [ChatTurn(role="assistant", content="上一轮结论")]

    plan = ConversationQueryAgent().plan("你确定吗？", history, history)

    assert plan.action == "clarify"
    assert plan.conversation_action == "clarify"
    assert plan.rule_hit == "feedback_without_previous_question"
    assert "verify_previous_answer" in plan.reason_tags


def test_agent_binds_llm_feedback_to_the_previous_user_question():
    verdict = QueryPlan(
        raw_query="placeholder",
        action="rewrite",
        relation_type="recent_context_followup",
        effective_query="模型不能决定这段文本",
        history_scope="recent",
        conversation_action="correct_previous_answer",
        confidence=0.9,
    )

    plan = ConversationQueryAgent(_Planner(verdict)).plan("这个答案不对", _history(), _history())

    assert plan.conversation_action == "correct_previous_answer"
    assert plan.effective_query == "介绍一下日本东丽"
    assert "correct_previous_answer" in plan.reason_tags


def test_agent_resolves_governed_business_reference_from_previous_turn() -> None:
    history = [
        ChatTurn(role="user", content="查询订单RD3601803140042"),
        ChatTurn(role="assistant", content="查到 1 条记录。"),
    ]

    plan = ConversationQueryAgent().plan(
        "查询订单并解释该产品对应的技术标准",
        history,
        history,
    )

    assert plan.action == "rewrite"
    assert plan.conversation_action == "continue_topic"
    assert plan.rule_hit == "resolver_context"
    assert "RD3601803140042" in plan.effective_query
    assert "解释该产品对应的技术标准" in plan.effective_query
