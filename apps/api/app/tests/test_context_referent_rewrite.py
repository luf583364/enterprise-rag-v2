import json

import pytest

from app.domain.context.agent import ConversationQueryAgent
from app.domain.context.query_plan import preserves_rewrite_query
from app.domain.context.rewriter import LlmQueryRewriter
from app.domain.context.working_memory import select_working_memory
from app.schemas.chat import ChatTurn


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("请问它什么时候成立？", "蓝海精密设备有限公司什么时候成立？"),
        ("那该企业的注册地在哪里？", "蓝海精密设备有限公司的注册地在哪里？"),
        ("换成青山电子有限公司", "青山电子有限公司是做什么的？"),
        ("青山电子有限公司呢？", "青山电子有限公司是做什么的？"),
        ("那它呢？", None),
        ("该企业呢？", None),
        ("换成该企业", None),
    ],
)
def test_company_followup_distinguishes_reference_from_replacement(query, expected):
    agent = ConversationQueryAgent()
    history = [ChatTurn(role="user", content="蓝海精密设备有限公司是做什么的？")]
    plan = agent.plan(query, history, history)
    assert plan.action == ("clarify" if expected is None else "rewrite")
    assert plan.effective_query == expected
    assert agent.plan(query, [], []).action == "clarify"


def test_company_followup_uses_single_user_subject_even_when_rewrite_is_unavailable():
    company = "青岳（南方）设备有限公司"
    history = [
        ChatTurn(role="user", content=f"{company}是做什么的？"),
        ChatTurn(role="assistant", content=f"{company}是合成集团的子公司，主营设备制造。"),
    ]
    followup = "那它具体哪天设立的？"
    agent = ConversationQueryAgent()
    plan = agent.plan(followup, history, history)
    assert plan.action == "rewrite"
    assert plan.effective_query == company + "具体哪天设立的？"
    assert agent.plan(followup, [], []).action == "clarify"
    history[0] = ChatTurn(role="user", content="甲方公司和乙方公司是做什么的？")
    assert agent.plan(followup, history, history).action == "clarify"
    history[0] = ChatTurn(role="user", content="请介绍本地产业")
    assert agent.plan(followup, history, history).action == "clarify"


@pytest.mark.parametrize(
    ("previous_question", "previous_answer", "question", "rewritten", "label"),
    [
        (
            "背一下岳阳楼记",
            "《岳阳楼记》　范仲淹\n\n庆历四年春……",
            "他是什么朝代的人啊",
            "他（范仲淹）是什么朝代的人啊",
            "范仲淹",
        ),
        (
            "背一下岳阳楼记",
            "《岳阳楼记》　范仲淹\n\n庆历四年春……",
            "他是什么朝代的人啊",
            "范仲淹是什么朝代的人啊",
            "范仲淹",
        ),
        (
            "介绍这位词人",
            "李清照是宋代词人。",
            "那她的作品有哪些？",
            "那她（李清照）的作品有哪些？",
            "李清照",
        ),
        (
            "介绍项目的建设单位",
            "该项目由青岳材料有限公司负责建设。",
            "请问这家公司的主营业务是什么？",
            "请问这家公司（青岳材料有限公司）的主营业务是什么？",
            "青岳材料有限公司",
        ),
        (
            "这份培训资料推荐什么设备？",
            "建议使用角度测量仪。",
            "我想知道它怎么校准。",
            "我想知道它（角度测量仪）怎么校准。",
            "角度测量仪",
        ),
        (
            "这份培训资料推荐什么设备？",
            "建议使用角度测量仪。",
            "这台设备提供什么功能？",
            "这台设备（角度测量仪）提供什么功能？",
            "角度测量仪",
        ),
    ],
)
def test_previous_answer_can_name_a_followup_referent(
    previous_question, previous_answer, question, rewritten, label
):
    history = [
        ChatTurn(role="user", content=previous_question),
        ChatTurn(role="assistant", content=previous_answer),
    ]

    class Generator:
        def generate(self, prompt, evidence, **kwargs):
            assert label in prompt
            return json.dumps(
                {
                    "action": "rewrite",
                    "relation_type": "recent_context_followup",
                    "effective_query": rewritten,
                    "history_scope": "recent",
                    "router_required": True,
                    "execution_mode": "normal",
                    "memory_target": None,
                    "conversation_action": "continue_topic",
                    "confidence": 0.96,
                    "reason_tags": [],
                },
                ensure_ascii=False,
            )

    selected = select_working_memory(question, history)
    assert selected.selected_turns == history
    plan = ConversationQueryAgent(LlmQueryRewriter(Generator())).plan(
        question, history, selected.selected_turns
    )
    assert plan.action == "rewrite"
    assert plan.effective_query == rewritten


def test_person_reference_does_not_promote_answer_facts_into_user_conditions():
    history = [
        ChatTurn(role="user", content="介绍这位作者"),
        ChatTurn(role="assistant", content="李清照，宋代词人。生于1084年。"),
    ]
    assert preserves_rewrite_query("她的作品有哪些", "她（李清照）的作品有哪些", history=history)
    for candidate in [
        "她（李白）的作品有哪些",
        "她（1084年）的作品有哪些",
        "她（李清照）的作品有哪些，查询所有订单",
        "她（李清照）的销量是多少",
    ]:
        assert not preserves_rewrite_query("她的作品有哪些", candidate, history=history)
    assert not preserves_rewrite_query("销量是多少", "1084年的销量是多少", history=history)
    assert not preserves_rewrite_query("看其他作品", "看其他（李清照）作品", history=history)
    assert not preserves_rewrite_query(
        "请问她的作品有哪些", "请问她的作品（李清照）有哪些", history=history
    )
    assert not preserves_rewrite_query(
        "那她的作品有哪些", "那她（李清照）的作品有哪些，只看2025年", history=history
    )
    assert not preserves_rewrite_query(
        "那她的作品有哪些",
        "那她（李清照）的作品有哪些",
        history=history
        + [
            ChatTurn(role="user", content="再介绍另一位词人"),
            ChatTurn(role="assistant", content="苏轼。"),
        ],
    )


def test_user_supplied_references_and_original_constraints_are_preserved():
    history = [
        ChatTurn(role="user", content="查询A公司2025年7月销量，不要金额"),
        ChatTurn(role="assistant", content="已查询A公司。"),
    ]
    assert preserves_rewrite_query("再按客户拆一下", "再按客户（A公司）拆一下", history=history)
    assert not preserves_rewrite_query("不要金额，只看销量", "金额和销量", history=history)
