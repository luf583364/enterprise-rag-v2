"""Isolated metric selection through registered routing, pending storage and execution."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.query_routing.semantic_task_context import PendingReplyDecisionV1
from app.tests.test_analysis_proposal import Talk, deliver, no_query
from app.tests.test_multi_goal_route_plan_v6 import compile_route, execute, provider  # noqa: F401
from app.tests.test_semantic_task_context import decision, proposal

LABELS = ("销售额", "实际应付金额")


def menu(labels=LABELS, month="2025年8月", **options):
    query = f"{month}，{'、'.join(labels)}，先列出来让我选一个。"
    return Talk(query, review=False, alternatives=labels, **options)


def spans(query, position=None, name=None):
    return {
        key: {"start": query.index(value), "end": query.index(value) + len(value)}
        for key, value in (("position_span", position), ("value_span", name))
        if value
    }


def choose(talk, query="第二项", position="第二项", name=None, **kw):
    return talk.send(query, "select_metric", **spans(query, position, name), **kw)


def test_deferred_lookup_preserves_the_requested_choice_until_cancelled():
    query = "暂缓读取数据，把2025年4月的实际应付金额与销售额列成选项供我挑一个。"
    talk = Talk(query, review=False, alternatives=LABELS[::-1])
    no_query(talk.first)
    assert "1. 实际应付金额，2. 销售额" in talk.first.clarification.safe_question
    token = talk.resume()
    no_query(talk.send("整个任务取消", "cancel", resume=token))
    no_query(choose(talk, resume=token))


def test_repeat_then_resume_with_empty_message_history(provider):
    talk = menu()
    first = talk.first.clarification
    assert first.metric_choice_ref and not first.proposal_ref
    assert "1. 销售额，2. 实际应付金额" in first.safe_question
    no_query(talk.first)
    repeated = talk.send("好，请查吧", "uncertain")
    no_query(repeated)
    assert repeated.clarification == first
    assert "实际应付金额" in talk.model.calls[-1]
    assert "sales_actual_payable_total" not in talk.model.calls[-1]
    token = talk.resume(repeated)
    result = choose(talk, "财务那边要第二项的应付数据", "第二项", "应付", resume=token)
    handoff = result.multi_goal_handoff
    binding = handoff.route.goals[0].analysis_binding
    assert binding.metric_id == "sales_actual_payable_total" and binding.origin == "explicit"
    assert binding.primary_period.bounds == (date(2025, 8, 1), date(2025, 9, 1))
    delivery = deliver(talk, handoff, [("2025-08", Decimal("13750"))], provider)
    assert "13,750" in delivery.text and delivery.citations
    no_query(choose(talk, resume=token))


@pytest.mark.parametrize(
    "labels,reply,position,name,expected",
    [
        (LABELS, "2", "2", None, "实际应付金额"),
        (LABELS[::-1], "请取第2个", "第2个", None, "销售额"),
        (LABELS[::-1], "实际应付金额", None, "实际应付金额", "实际应付金额"),
        ((*LABELS, "销售订单数"), "第三项", "第三项", None, "销售订单数"),
    ],
)
def test_same_tool_arguments_as_direct_question(provider, labels, reply, position, name, expected):
    talk = menu(labels, "2024年12月")
    chosen = choose(talk, reply, position, name).multi_goal_handoff
    direct = Talk("2024年12月" + expected + "合计多少？", review=False)
    other = direct.first.multi_goal_handoff

    def arguments(dialog, handoff):
        return execute(compile_route(dialog.service, handoff), handoff, provider)

    assert arguments(talk, chosen) == arguments(direct, other)


@pytest.mark.parametrize(
    "text,position,name",
    [
        ("把第二项做成报表", "第二项", None),
        ("第二项同比", "第二项", None),
        ("第二项按地区分组", "第二项", None),
        ("查第二项明细", "第二项", None),
        ("第三项", "第三项", None),
        ("第0个", "第0个", None),
        ("不要第二个", "第二个", None),
        ("第一项，实际应付金额", "第一项", "实际应付金额"),
        ("第一项，财务要的是应付", "第一项", None),
        ("第一项，实际应付金额", "第一项", None),
        ("第二项，销售额", None, "销售额"),
        ("第一个和第二个", "第一个", None),
        ("第二项，改到9月", "第二项", None),
        ("第二项，超过10万元的", "第二项", None),
        ("仅限华北的第二项", "第二项", None),
        ("物流运单数", None, "物流运单数"),
        ("好的", None, "好的"),
    ],
)
def test_ambiguous_or_conflicting_repeats_in_order(text, position, name):
    talk = menu()
    result = choose(talk, text, position, name)
    no_query(result)
    assert result.clarification == talk.first.clarification


@pytest.mark.parametrize(
    "fault",
    [
        "hidden",
        "truncated",
        "swapped",
        "expired",
        "session",
        "actor",
        "version",
        "disabled",
        "revoked",
        "workspace",
        "timezone",
        "auth_session",
    ],
)
def test_stale_or_unverified_choice_cannot_execute(fault):
    talk = menu()
    token = talk.resume(visible=fault != "hidden")
    env = talk.e
    if fault in {"swapped", "truncated"}:
        receipt = token.displayed_metric_choice
        change = {"ref": "0" * 64} if fault == "swapped" else {"question": receipt.question[:-2]}
        token = token.model_copy(
            update={"displayed_metric_choice": receipt.model_copy(update=change)}
        )
    elif fault == "expired":
        talk.service._clock = lambda: talk.first.clarification.expires_at + timedelta(seconds=1)
    elif fault == "revoked":
        talk.guard.side_effect = PermissionError
    elif fault == "disabled":
        talk.router._analysis_clarification_enabled = False
    elif fault == "workspace":
        env = env.model_copy(update={"workspace_preference": "knowledge"})
    elif fault != "hidden":
        part, field, value = {
            "session": ("conversation_context", "conversation_session_id", "other"),
            "actor": ("actor_context", "actor_id", "other"),
            "auth_session": ("actor_context", "auth_session_id", "other"),
            "version": ("runtime_snapshot", "configuration_version", "stale"),
            "timezone": ("query_input", "timezone", "UTC"),
        }[fault]
        env = env.model_copy(update={part: getattr(env, part).model_copy(update={field: value})})
    no_query(choose(talk, resume=token, envelope=env))


def test_no_choice_from_bare_text_no_bypass_from_ordinary_metric_action():
    talk = Talk("2025年8月经营情况如何？", review=False)
    for metric in ("sales_amount_total", "sales_actual_payable_total"):
        result = talk.send(
            "第二项", "supplement", metric_id_candidate=metric, **spans("第二项", name="第二项")
        )
        no_query(result)
        assert result.status == "clarify" and "指标名称" in result.clarification.safe_question
    talk = menu()
    no_query(talk.send("确定", "accept_proposal"))
    no_query(
        talk.send(
            "销售额",
            "supplement",
            metric_id_candidate="sales_amount_total",
            **spans("销售额", name="销售额"),
        )
    )
    no_query(talk.send("算了", "cancel"))
    no_query(choose(talk))


@pytest.mark.parametrize(
    "labels",
    [
        ("销售额", "销售总额"),
        ("销售额", "物流运单数"),
        ("销售额", "陌生指标"),
    ],
)
def test_no_menu_for_duplicate_cross_source_or_unknown_metric(labels):
    talk = menu(labels)
    no_query(talk.first)
    assert not talk.first.clarification or not talk.first.clarification.metric_choice_ref


def test_no_display_for_denied_disabled_or_multiple_months():
    for talk in (menu(denied=True), menu(enabled=False), menu(month="2024年2月到3月")):
        no_query(talk.first)
        assert not talk.first.clarification or not talk.first.clarification.metric_choice_ref


def test_model_cannot_supply_execution_id_or_omit_source():
    for extra in (
        {},
        {"metric_id_candidate": "sales_order_count", "position_span": {"start": 0, "end": 1}},
    ):
        with pytest.raises(ValidationError):
            PendingReplyDecisionV1.model_validate(
                decision("select_metric", target_ordinal=1, **extra)
            )


def test_replies_racing_at_storage_can_only_dispatch_once(monkeypatch, provider):
    talk = menu()
    close = talk.store.mark_terminal
    winners = []

    def race(*args, **kwargs):
        # Both requests read the same open version. Finish the second just before the first CAS.
        monkeypatch.setattr(talk.store, "mark_terminal", close)
        winners.append(choose(talk))
        return close(*args, **kwargs)

    monkeypatch.setattr(talk.store, "mark_terminal", race)
    no_query(choose(talk))
    (winner,) = winners
    handoff = winner.multi_goal_handoff
    args = execute(compile_route(talk.service, handoff), handoff, provider)
    assert args["metric_ids"] == ("sales_actual_payable_total",)
    no_query(choose(talk))


def test_new_question_does_not_inherit_or_restore_menu():
    topic = "换个问题，查一下年假规定"
    talk = menu(extra=[proposal(topic, "knowledge.question_answer", output="answer")])
    result = talk.send(topic, "new_question")
    (goal,) = result.multi_goal_handoff.route.goals
    assert goal.goal_type == "knowledge.question_answer"
    assert not any(ref.kind in {"time", "metric"} for ref in goal.constraint_refs)
    no_query(choose(talk))


def test_menu_revocation_during_semantic_call_blocks_redisplay_and_selection(monkeypatch):
    for affirmative in (True, False):
        talk = menu()
        interpret = talk.router.interpret_pending_reply

        def revoke(*args, **kwargs):
            reply = interpret(*args, **kwargs)
            talk.guard.side_effect = PermissionError
            return reply

        monkeypatch.setattr(talk.router, "interpret_pending_reply", revoke)
        result = choose(talk) if affirmative else talk.send("可以", "uncertain")
        no_query(result)
        assert not result.clarification


def test_credential_is_specific_to_question_order():
    talk = menu()
    foreign = menu(LABELS[::-1]).resume()
    mixed = talk.resume().model_copy(
        update={"displayed_metric_choice": foreign.displayed_metric_choice}
    )
    no_query(choose(talk, resume=mixed))
    with pytest.raises(ValidationError):
        type(mixed).model_validate({**mixed.model_dump(), "selected_option_id": "2"})


def test_menu_candidates_cannot_reorder_or_omit_original_names():
    query = "2025年4月销售额、实际应付金额、销售订单数，先选一项"
    for choices in (LABELS, (*LABELS[::-1], "销售订单数")):
        talk = Talk(query, review=False, alternatives=choices)
        no_query(talk.first)
        assert not talk.first.clarification


def test_expiry_during_permission_check_prevents_reuse():
    talk = menu()
    count = len(talk.model.calls)

    def slow_guard(*_):
        talk.service._clock = lambda: talk.first.clarification.expires_at + timedelta(seconds=1)

    talk.guard.side_effect = slow_guard
    no_query(choose(talk))
    assert len(talk.model.calls) == count


def test_calendar_quantities_are_not_unbound_choices():
    from app.domain.query_routing.lf_metric_intent import has_unbound_position

    assert not has_unbound_position("2025年第二季度的销售额")
    assert not has_unbound_position("最近三个月的订单数量")
    assert has_unbound_position("列表中第二个")
