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
