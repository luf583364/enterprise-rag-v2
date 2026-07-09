from app.domain.context.resolver import resolve_context
from app.schemas.chat import ChatTurn


def test_new_question_no_history_is_not_rewritten():
    res = resolve_context("新创碳谷生产什么型号的碳纤维？", [])
    assert res.dialogue_act == "new_question"
    assert res.standalone_query == "新创碳谷生产什么型号的碳纤维？"
    assert res.must_retrieve is True
    assert res.must_cite is True
    assert res.inherited_context is None


def test_complete_question_not_rewritten_even_with_history():
    history = [
        ChatTurn(role="user", content="新创碳谷生产什么型号的碳纤维？"),
        ChatTurn(role="assistant", content="新创碳谷生产 T700/T800 系列。"),
    ]
    res = resolve_context("贵州能源生产什么型号的碳纤维？", history)
    assert res.dialogue_act == "new_question"
    assert res.standalone_query == "贵州能源生产什么型号的碳纤维？"
    assert res.inherited_context is None


def test_follow_up_substitutes_entity_keeps_slot_words():
    history = [
        ChatTurn(role="user", content="新创碳谷生产什么型号的碳纤维？"),
        ChatTurn(role="assistant", content="新创碳谷生产 T700/T800 系列。"),
    ]
    res = resolve_context("宝武碳业呢？", history)
    assert res.dialogue_act == "follow_up"
    assert res.standalone_query == "宝武碳业生产什么型号的碳纤维？"
    assert res.entities == {"company": "宝武碳业"}
    assert res.must_retrieve is True
    assert res.must_cite is True


def test_follow_up_without_history_does_not_inherit():
    res = resolve_context("宝武碳业呢？", [])
    assert res.dialogue_act == "clarify"
    assert res.must_retrieve is False


def test_verify_previous_answer():
    history = [ChatTurn(role="user", content="新创碳谷生产什么型号的碳纤维？")]
    res = resolve_context("你确定吗？", history)
    assert res.dialogue_act == "verify_previous_answer"
    assert res.standalone_query == "新创碳谷生产什么型号的碳纤维？"
    assert res.inherited_context == {"previous_query": "新创碳谷生产什么型号的碳纤维？"}


def test_correction_strips_prefix():
    history = [ChatTurn(role="user", content="宝武碳业生产什么型号？")]
    res = resolve_context("不是，我问的是新创碳谷", history)
    assert res.dialogue_act == "correction"
    assert res.standalone_query == "我问的是新创碳谷"


def test_short_ambiguous_query_falls_back_to_clarify():
    res = resolve_context("型号", [])
    assert res.dialogue_act == "clarify"
    assert res.must_retrieve is False
    assert res.must_cite is False


def test_greeting_routes_as_chat_intent_not_clarify():
    res = resolve_context("你好", [])
    assert res.dialogue_act == "new_question"
    assert res.must_retrieve is False
    assert res.must_cite is False


def test_expanded_greeting_routes_as_chat_intent_not_clarify():
    res = resolve_context("在吗", [])
    assert res.dialogue_act == "new_question"
    assert res.standalone_query == "在吗"
    assert res.must_retrieve is False
    assert res.must_cite is False


def test_greeting_variants_with_particles_and_punctuation_are_greetings():
    # 2026-07-07 screenshot case: colloquial variants must not fall into the
    # short-stub clarify fallback.
    for text in ("你好啊", "你在吗?", "你好！", "您好呀", "你在不在", "Hello!", "哈喽～"):
        res = resolve_context(text, [])
        assert res.dialogue_act == "new_question", text
        assert res.must_retrieve is False, text


def test_substantive_sentence_starting_with_greeting_word_is_not_greeting():
    res = resolve_context("在吗这个型号有货吗", [])
    assert res.dialogue_act == "new_question"
    assert res.must_retrieve is True  # full-match anchor keeps real questions retrieving


def test_continue_reuses_last_substantive_user_query():
    history = [
        ChatTurn(role="user", content="某客户4月份的订单量"),
        ChatTurn(role="assistant", content="（查询结果）"),
    ]
    res = resolve_context("继续查啊", history)
    assert res.dialogue_act == "follow_up"
    assert res.standalone_query == "某客户4月份的订单量"
    assert res.inherited_context == {"previous_query": "某客户4月份的订单量"}
    assert res.must_retrieve is True
    assert res.must_cite is True


def test_subjectless_followup_inherits_previous_topic():
    # 2026-07-08 screenshot regression: a terse follow-up must inherit the topic.
    prev = "永成新材生产哪些型号的碳纤维产品，分别是有哪些型号"
    history = [
        ChatTurn(role="user", content=prev),
        ChatTurn(role="assistant", content="永成新材生产 YC7/YC8 系列。"),
    ]
    res = resolve_context("分别有哪些型号", history)
    assert res.dialogue_act == "follow_up"
    assert "永成新材" in res.standalone_query
    assert "分别有哪些型号" in res.standalone_query
    assert res.entities.get("company") == "永成新材"
    assert res.must_retrieve is True
    assert res.must_cite is True
    assert res.inherited_context == {"previous_query": prev}


def test_bare_attribute_questions_inherit_topic():
    prev = "永成新材生产哪些型号的碳纤维产品"
    history = [
        ChatTurn(role="user", content=prev),
        ChatTurn(role="assistant", content="……"),
    ]
    for q in ("有哪些规格", "价格是多少", "分别是什么牌号", "还有哪些"):
        res = resolve_context(q, history)
        assert res.dialogue_act == "follow_up", q
        assert res.must_retrieve is True, q
        assert "永成新材" in res.standalone_query, q


def test_self_contained_question_with_subject_not_inherited():
    # Has its own subject (光威复材) but no production verb — must NOT inherit.
    history = [
        ChatTurn(role="user", content="永成新材生产哪些型号的碳纤维产品"),
        ChatTurn(role="assistant", content="……"),
    ]
    res = resolve_context("光威复材有哪些型号", history)
    assert res.dialogue_act == "new_question"
    assert res.inherited_context is None


def test_new_question_opening_with_you_not_treated_as_followup():
    # Opens with 有 but has no interrogative → genuine new question.
    history = [
        ChatTurn(role="user", content="永成新材生产哪些型号的碳纤维产品"),
        ChatTurn(role="assistant", content="……"),
    ]
    res = resolve_context("有没有关于碳纤维的报告", history)
    assert res.dialogue_act == "new_question"
    assert res.inherited_context is None


def test_subjectless_followup_without_history_does_not_crash():
    res = resolve_context("分别有哪些型号", [])
    assert res.dialogue_act == "new_question"  # 7 chars → plain fallback
    assert res.inherited_context is None
    assert res.must_retrieve is True


def test_subjectless_ne_followup_inherits_topic_not_entity_substitution():
    # "分别有哪些牌号呢" matched _FOLLOWUP_SHORT_RE and produced a garbled query;
    # now it must inherit the prior topic instead.
    prev = "永成新材生产哪些型号的碳纤维产品"
    history = [
        ChatTurn(role="user", content=prev),
        ChatTurn(role="assistant", content="……"),
    ]
    res = resolve_context("分别有哪些牌号呢", history)
    assert res.dialogue_act == "follow_up"
    assert "永成新材" in res.standalone_query
    assert "牌号" in res.standalone_query
    assert res.entities.get("company") != "分别有哪些牌号"  # not spliced as an entity


def test_summary_style_followup_inherits_previous_topic():
    prev = "介绍一下东华能源"
    history = [
        ChatTurn(role="user", content=prev),
        ChatTurn(role="assistant", content="东华能源是一家能源化工企业。"),
    ]

    res = resolve_context("简单介绍一下", history)

    assert res.dialogue_act == "follow_up"
    assert res.standalone_query == "简单介绍一下东华能源"
    assert res.must_retrieve is True
    assert res.must_cite is True
    assert res.inherited_context == {"previous_query": prev}


def test_self_contained_summary_question_is_not_inherited():
    history = [
        ChatTurn(role="user", content="介绍一下东华能源"),
        ChatTurn(role="assistant", content="东华能源是一家能源化工企业。"),
    ]

    res = resolve_context("请简单介绍一下贵州能源", history)

    assert res.dialogue_act == "new_question"
    assert res.standalone_query == "请简单介绍一下贵州能源"
    assert res.inherited_context is None


def test_company_ne_followup_still_substitutes_entity():
    history = [
        ChatTurn(role="user", content="新创碳谷生产什么型号的碳纤维？"),
        ChatTurn(role="assistant", content="新创碳谷生产 T700/T800 系列。"),
    ]
    res = resolve_context("宝武碳业呢？", history)
    assert res.dialogue_act == "follow_up"
    assert res.standalone_query == "宝武碳业生产什么型号的碳纤维？"
    assert res.entities == {"company": "宝武碳业"}
