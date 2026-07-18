import json

import pytest

from app.domain.context.agent import ConversationQueryAgent
from app.domain.context.query_plan import MemoryTarget, QueryPlan, history_recall_plan
from app.domain.context.rewriter import parse_query_plan
from app.schemas.chat import ChatTurn


def test_query_plan_rejects_invalid_action_combinations():
    with pytest.raises(ValueError):
        QueryPlan(
            raw_query="它呢？",
            action="rewrite",
            relation_type="recent_context_followup",
            history_scope="recent",
        )
    with pytest.raises(ValueError):
        QueryPlan(
            raw_query="第一个问题",
            action="memory_read",
            relation_type="history_recall",
            history_scope="full",
            router_required=False,
            execution_mode="conversation_history",
        )
    with pytest.raises(ValueError):
        MemoryTarget(role="user", selector="ordinal")
    with pytest.raises(ValueError):
        QueryPlan(
            raw_query="完整问题",
            action="pass_through",
            relation_type="standalone",
            effective_query="完整问题",
            history_scope="none",
            router_required=False,
        )


@pytest.mark.parametrize(
    ("payload", "expected_relation"),
    [
        (
            {
                "action": "pass_through",
                "relation_type": "standalone",
                "effective_query": "完整问题",
                "history_scope": "none",
                "router_required": True,
                "execution_mode": "normal",
                "memory_target": None,
                "confidence": 0.9,
                "reason_tags": [],
            },
            "standalone",
        ),
        (
            {
                "action": "rewrite",
                "relation_type": "recent_context_followup",
                "effective_query": "日本东丽在建产能有多少",
                "history_scope": "recent",
                "router_required": True,
                "execution_mode": "normal",
                "memory_target": None,
                "confidence": 0.9,
                "reason_tags": [],
            },
            "recent_context_followup",
        ),
        (
            {
                "action": "memory_read",
                "relation_type": "history_recall",
                "effective_query": None,
                "history_scope": "full",
                "router_required": False,
                "execution_mode": "conversation_history",
                "memory_target": {"role": "user", "selector": "first"},
                "confidence": 0.9,
                "reason_tags": [],
            },
            "history_recall",
        ),
        (
            {
                "action": "rewrite",
                "relation_type": "distant_context_followup",
                "effective_query": "最早产品有哪些型号",
                "history_scope": "full",
                "router_required": True,
                "execution_mode": "normal",
                "memory_target": None,
                "confidence": 0.9,
                "reason_tags": [],
            },
            "distant_context_followup",
        ),
        (
            {
                "action": "clarify",
                "relation_type": "ambiguous",
                "effective_query": None,
                "history_scope": "recent",
                "router_required": False,
                "execution_mode": "clarification",
                "memory_target": None,
                "confidence": 0.9,
                "reason_tags": [],
            },
            "ambiguous",
        ),
    ],
)
def test_structured_parser_accepts_all_relation_types(payload, expected_relation):
    plan = parse_query_plan(json.dumps(payload), original="原问题")

    assert plan is not None
    assert plan.relation_type == expected_relation


def test_structured_parser_rejects_bad_json_low_confidence_and_missing_effective_query():
    assert parse_query_plan("not json", original="完整问题") is None
    assert (
        parse_query_plan(
            json.dumps(
                {
                    "action": "pass_through",
                    "relation_type": "standalone",
                    "effective_query": "完整问题",
                    "history_scope": "none",
                    "confidence": 0.59,
                }
            ),
            original="完整问题",
        )
        is None
    )


def test_recent_user_history_recall_bypasses_retrieval_for_ganggang_wording():
    history = [
        ChatTurn(role="user", content="介绍一下东华能源"),
        ChatTurn(role="assistant", content="东华能源是一家能源化工企业。"),
    ]

    plan = history_recall_plan("刚刚我问的什么问题？", history)
    assert plan is not None
    assert plan.action == "memory_read"
    assert plan.memory_target is not None
    assert plan.memory_target.role == "user"
    assert plan.memory_target.selector == "previous"

    agent_plan = ConversationQueryAgent().plan("刚刚我问的什么问题？", history, history)
    assert agent_plan.action == "memory_read"
    assert agent_plan.router_required is False
    assert agent_plan.execution_mode == "conversation_history"
    assert (
        parse_query_plan(
            json.dumps(
                {
                    "action": "pass_through",
                    "relation_type": "standalone",
                    "effective_query": "",
                    "history_scope": "none",
                }
            ),
            original="完整问题",
        )
        is None
    )


def test_recent_user_history_recall_accepts_natural_language_memory_question():
    history = [ChatTurn(role="user", content="介绍一下东华能源")]

    plan = history_recall_plan("你还记得我刚刚问的是什么啊？", history)

    assert plan is not None
    assert plan.action == "memory_read"
    assert plan.conversation_action == "recall_user"
