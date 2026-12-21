"""Isolated development acceptance. Synthetic, fixed semantic candidates only."""

import inspect
import time
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import anyio
import pytest
from app.application.conversation import chat_service as chat
from app.application.evidence import goal_business_evidence as evidence
from app.application.orchestration.orchestration_runtime import GoalExecutionOutcomeV1
from app.infrastructure.persistence.sqlite_goal_continuation_store import (
    SqliteGoalContinuationStore,
)
from app.schemas.chat import ChatRequest
from app.tests.test_analysis_proposal import Talk, deliver
from app.tests.test_multi_goal_original_context_store import _Secrets
from app.tests.test_multi_goal_route_plan_v6 import (  # noqa: F401
    compile_route,
    execute,
    provider,
)
from app.tests.test_multi_goal_slot_continuation import _reply
from app.tests.test_routing_intent_delivery_regression import compile_handoff
from app.tests.test_semantic_task_context import decision, proposal, runtime

D08 = "对比 2026 年 10 月和 11 月，以 11 月为基准看 10 月"
D09 = "帮我查这笔订单的销售总额和单价"
D10 = "只根据附件总结销售情况，别查系统"
D12 = "看 2026 年 11 月销售额，再解释为什么下降"


def plan(q, candidate):
    s, model, _, sessions, e, p = runtime(
        q, tasks=[candidate, candidate], replies=[decision()]
    )
    router = s._goal_routing
    router._analysis_clarification_enabled = True
    router._understanding._understander._analysis_clarification_enabled = True
    router._compact_date_range_enabled = True
    router.attach_data_query_rule_guard(
        Mock(), enable_single_lf_projection=True, goal_analytics_available=True
    )
    s._multi_goal_execution_enabled = True
    s._goal_continuation_references = SqliteGoalContinuationStore(
        sessions, _Secrets(), enabled=True
    )
    result = s.plan(packet=p, envelope=e)
    print("input", q, "model calls", len(model.calls))
    record(s, result)
    return s, e, p, result


def record(service, result):
    h = result.multi_goal_handoff
    print(
        "status",
        result.status,
        result.reason_codes,
        result.clarification
        and (
            result.clarification.safe_question,
            result.clarification.missing_requirements,
        ),
    )
    if h:
        print(
            "disposition",
            h.route.disposition,
            "goals",
            [(g.goal_type, g.standalone_query) for g in h.route.goals],
            "unmapped",
            [(u.ordinal, u.safe_reason_code) for u in h.route.unmapped_requirements],
        )
        for local in h.resolved.goal_resolutions:
            print(
                "slots",
                local.time_scope,
                local.comparison_period,
                local.comparison_direction,
                local.metric_id,
                local.missing_requirements,
            )
        compilation = compile_handoff(service, h, True)
        print("nodes", compilation.plan and [n.node_id for n in compilation.plan.nodes])
        if result.status == "clarify":
            assert not compilation.plan or not compilation.plan.nodes


def test_d08(provider):  # noqa: F811
    task = proposal(D08, "business.comparison", output="comparison")
    phrase = "以 11 月为基准看 10 月"
    task["requirements"][0]["constraints"] = [
        dict(
            kind="comparison_basis",
            value_candidate=phrase,
            span=dict(start=D08.index(phrase), end=len(D08)),
        )
    ]
    s, e, p, r = plan(D08, task)
    assert r.status == "clarify" and "objective" in r.clarification.missing_requirements
    # No default metric. Probe preservation with a separate, explicit metric reply.
    reply = _reply(s, e, p, r, request_id="d08-followup", text="销售额")
    record(s, reply)
    h = reply.multi_goal_handoff
    if not h or h.route.disposition != "proceed":
        msg = reply.clarification.safe_question if reply.clarification else ""
        assert (
            "11" in msg
            and "10" in msg
            and any(w in msg for w in ("暂不支持", "无法", "不支持"))
        ), msg
        return
    b = h.route.goals[0].analysis_binding
    assert b.primary_period.bounds == (date(2026, 10, 1), date(2026, 11, 1))
    assert b.comparison_period.bounds == (date(2026, 11, 1), date(2026, 12, 1))
    assert b.comparison_direction == "primary_minus_comparison"
    execute(compile_route(s, h), h, provider)


def test_d09():
    # Use the standard order registration, not the brand-only range fixture.
    s, e, p, r = plan(D09, proposal(D09))
    assert r.status == "clarify"
    assert (
        "标识" in r.clarification.safe_question
        or "订单号" in r.clarification.safe_question
    )
    (g,) = r.multi_goal_handoff.route.goals
    assert g.goal_type == "business.order.lookup" and not g.analysis_binding


def test_d10_selected():
    from app.tests.test_p6_attachment_single_goal_recovery import REF, _case

    routing, _, store, _, e, p = _case(query=D10, full=True, targeted=True)
    routing._semantic_task_context_enabled = True
    r = routing.route(packet=p, envelope=e)
    print(D10, r.status, r.reason_codes, [g.goal_type for g in r.goals])
    assert r.status == "proceed" and r.grant.attachment_refs == (REF,)
    assert [g.goal_type for g in r.goals] == ["knowledge.attachment_full_text_analysis"]
    assert store.calls == [(REF, "user-1", "session-1")]


def test_d10_missing():
    s, e, p, r = plan(
        D10, proposal(D10, None, reason="CAPABILITY_NOT_AVAILABLE", output="summary")
    )
    assert not e.requested_resources.attachment_refs
    from app.application.conversation.chat_service import (
        _goal_stage_terminal_message,
        validate_unmapped_rejection,
    )

    msg = (
        r.clarification.safe_question
        if r.clarification
        else _goal_stage_terminal_message(
            validate_unmapped_rejection(r.plan, packet=p, envelope=e),
            "NO_EXECUTABLE_GOAL",
        )
    )
    print("terminal", msg)
    assert not r.analysis_directive_v2
    assert (
        not r.multi_goal_handoff or r.multi_goal_handoff.route.disposition == "clarify"
    )
    assert "附件" in msg and ("上传" in msg or "选择" in msg)


@pytest.mark.parametrize("case", ["D12", "single", "D01"])
def test_chat_delivery(case, provider, monkeypatch):  # noqa: F811
    capture = Mock(wraps=evidence.build_goal_business_evidence)
    monkeypatch.setattr(evidence, "build_goal_business_evidence", capture)
    if case == "D01":
        talk = Talk()
        result = talk.send()
        service = talk.service
        rows = [
            (f"2026-{i:02d}", Decimal(n) * 10000)
            for i, n in enumerate((100, 120, 108), 9)
        ]
    else:
        q = D12 if case == "D12" else D12.split("，")[0]
        task = proposal(q, "business.descriptive_analysis", output="summary")
        if case == "D12":
            cut = D12.index("再解释")
            task["requirements"][0]["span"]["end"] = cut
            task["requirements"].append(
                dict(
                    goal_type=None,
                    span=dict(start=cut, end=len(D12)),
                    depends_on=[1],
                    unmapped_reason="UNREGISTERED_GOAL",
                )
            )
        service, _, _, result = plan(q, task)
        rows = [("2026-11", Decimal("731000"))]
    h = result.multi_goal_handoff
    verified = deliver(SimpleNamespace(service=service), h, rows, provider)
    assert verified.outcome == "ready" and verified.citations
    if case == "D12":
        assert len(h.route.goals) == 1 and len(h.route.unmapped_requirements) == 1
        assert h.route.unmapped_requirements[0].ordinal == 2
        b = h.route.goals[0].analysis_binding
        assert b.metric_id == "sales_amount_total" and not b.comparison_period
        assert b.primary_period.bounds == (date(2026, 11, 1), date(2026, 12, 1))
    print("business stage", case, verified.outcome)
    _, compilation, batch, *_ = capture.call_args.args
    outcome = GoalExecutionOutcomeV1(compilation, batch)
    runtime = SimpleNamespace(
        execute_goal_handoff=AsyncMock(return_value=outcome), release=Mock()
    )

    class FixedTime(chat.datetime):
        @classmethod
        def now(cls, tz=None):
            return h.grant.issued_at + timedelta(seconds=5)

    monkeypatch.setattr(chat, "datetime", FixedTime)
    fn = chat._stream_multi_goal_handoff
    params = {k: None for k in inspect.signature(fn).parameters}
    params.update(
        request=ChatRequest(message=h.envelope.query_input.raw_query),
        request_id=h.grant.request_id,
        release_id=h.grant.release_id,
        query_envelope=h.envelope,
        route_planning=result,
        route_plan_service=service,
        request_started=time.monotonic(),
        sink=Mock(),
        goal_database_query_access_factory=Mock(),
        goal_orchestration_runtime=runtime,
        goal_report_delivery_enabled=False,
    )

    async def run():
        return [evt async for evt in fn(**params)]

    events = anyio.run(run)
    runtime.execute_goal_handoff.assert_awaited_once()
    text = "".join(evt.content for evt in events if evt.type == "answer_delta")
    print(
        "stream",
        case,
        [(evt.route, evt.reason) for evt in events if evt.type == "route"],
        text,
    )
    assert not any(
        evt.type == "route" and evt.reason == "MULTI_GOAL_DELIVERY_FAILED"
        for evt in events
    ), text
    if case == "D01":
        assert all(w in text for w in ("先升后降", "12 万元", "10%", "8%"))
    else:
        assert "731,000" in text
        if case == "D12":
            assert not any(
                word in text
                for word in ("由于", "导致", "因为", "环比下降", "同比下降")
            )
            assert any(w in text for w in ("未就绪", "不足", "无法", "未能", "不支持"))
