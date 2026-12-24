"""Real routing, pending, compiler and tool boundary with synthetic data only."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import anyio
import pytest

from app.application.execution.goal_descriptive_analytics_tool import GoalDescriptiveAnalyticsTool
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.domain.context.tool import ConversationContextTool
from app.domain.query_routing.pending_state import PendingRouteResume
from app.domain.query_routing.route_plan import RoutePlanV3, RoutePlanV6
from app.infrastructure.persistence.sqlite_goal_continuation_store import (
    SqliteGoalContinuationStore,
)
from app.tests.test_multi_goal_original_context_store import _Secrets
from app.tests.test_semantic_task_context import runtime, proposal, decision
from app.tests.test_routing_intent_delivery_regression import compile_handoff


def route(
    query,
    *replies,
    task=None,
    decisions=None,
    governed=False,
    expect_clarify=False,
    clarification=False,
    review_operation="single_period",
):
    service, model, _, sessions, envelope, packet = runtime(
        query,
        tasks=[task or proposal(query, "business.descriptive_analysis", output="summary")],
        replies=decisions or [decision() for _ in replies],
    )
    service._goal_routing._analysis_clarification_enabled = clarification
    model.sales_review["operation"] = review_operation
    service._goal_routing._understanding._understander._analysis_clarification_enabled = (
        clarification
    )
    service._goal_routing._compact_date_range_enabled = True
    service._goal_routing._governed_standard_reports_v1_enabled = governed
    service._goal_routing._sales_report_interaction_enabled = governed
    service._goal_routing.attach_data_query_rule_guard(
        lambda *_: None,
        enable_single_lf_projection=True,
        goal_analytics_available=True,
    )
    service._multi_goal_execution_enabled = True
    service._goal_continuation_references = SqliteGoalContinuationStore(
        sessions, _Secrets(), enabled=True
    )
    result = service.plan(packet=packet, envelope=envelope)
    for i, reply in enumerate(replies):
        assert result.status == "clarify", result.reason_codes
        resume = PendingRouteResume(
            pending_route_state_id=result.clarification.pending_route_state_ref,
            resume_token=result.clarification.resume_token,
        )
        rid = f"reply-{i}"
        current = envelope.model_copy(
            update={
                "request_context": envelope.request_context.model_copy(
                    update={"request_id": rid, "trace_id": rid}
                ),
                "query_input": envelope.query_input.model_copy(update={"raw_query": reply}),
            }
        )
        plan = service.prepare_subject_reply(
            envelope=current, continuation=resume, query_rewriter=None
        )
        followup = ConversationContextTool().build_packet(
            envelope=packet.envelope.model_copy(update={"request_id": rid, "raw_query": reply}),
            full_history=[],
            query_plan=plan,
        )
        result = service.plan(envelope=current, packet=followup, continuation=resume)
    if replies:
        assert all("pending-reply-decision.v1" in p for p in model.calls[1:])
    elif len(model.calls) > 1:
        assert clarification and len(model.calls) == 2
        assert model.calls[1].startswith("独立核对本轮销售分析请求")
    if expect_clarify:
        assert result.status == "clarify" and result.clarification, result.reason_codes
        handoff = result.multi_goal_handoff
        assert handoff.route.goals[0].analysis_binding is None
        assert handoff.resolved.goal_resolutions[0].missing_requirements
        return
    handoff = result.multi_goal_handoff
    assert handoff and handoff.route.disposition == "proceed", (
        result.reason_codes,
        result.clarification,
    )
    assert type(handoff.route) is RoutePlanV6
    assert handoff.route.goals[0].standalone_query == query
    return service, handoff


def compile_route(service, handoff):
    compilation = compile_handoff(service, handoff, True)
    return GoalToolExecutionContext(compilation, handoff.route, handoff.grant)


D02 = ("帮我看看近来经营得好不好", "2026 年 9 到 11 月的销售额")
D03 = ("看看 2026 年 9 到 11 月每月销售额",)
D04 = ("看看最近几个月销售额", "2026 年 10 月和 11 月")
D05 = ("2026 年 10 月到 11 月经营情况如何", "只看销售额")
SEPARATE = ("帮我看看近来经营得好不好", "2026 年 9 到 11 月", "只看销售额")


@pytest.mark.parametrize(
    "questions,start", [(D02, 9), (D03, 9), (D04, 10), (D05, 10), (SEPARATE, 9)]
)
def test_plan_and_compiler(questions, start):
    service, handoff = route(*questions)
    (goal,) = handoff.route.goals
    assert goal.analysis_binding.metric_id == "sales_amount_total"
    assert goal.analysis_binding.primary_period.bounds == (date(2026, start, 1), date(2026, 12, 1))
    assert len(compile_route(service, handoff).compilation.plan.nodes) == 1


@pytest.fixture
def provider(monkeypatch, tmp_path):
    from dataclasses import replace
    from app.tests import test_lf_runtime_closure as fixture

    observed = fixture._sales_observation
    monkeypatch.setattr(
        fixture,
        "_sales_observation",
        lambda fingerprint: replace(
            observed(fingerprint),
            max_order_date=datetime(2026, 12, 31, tzinfo=UTC),
            observed_at=datetime(2027, 1, 1, tzinfo=UTC),
        ),
    )
    policy, profiles, bindings, gates, rows = fixture._install_test_policy(
        monkeypatch, tmp_path, source_id="sales_lf_2024_2025"
    )
    monkeypatch.setitem(
        fixture.runtime_module._LF_RUNTIME_POLICIES,
        policy.source_id,
        replace(policy, query_ids=(*policy.query_ids, "sales_actual_payable_by_month")),
    )
    return fixture._provider(profiles=profiles, bindings=bindings, gates=gates, rows=rows, calls=[])


def execute(
    context,
    handoff,
    provider,
    *,
    guard=None,
    index=0,
    expected_failure=None,
    rows=None,
    executor=None,
):
    from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2
    from app.application.orchestration.governed_analytics_chat_primary import (
        request_catalog_for_execution_input,
    )
    from app.tests.test_goal_descriptive_analytics_tool import ExecutionCancellation
    from decimal import Decimal

    now = handoff.grant.issued_at

    def query(compiled, *, cancellation_token):
        start, _ = compiled.params
        if rows is not None:
            return rows(start) if callable(rows) else rows
        return [(str(start)[:7], Decimal("15.23"))]

    return_response = rows is not None or executor is not None
    if executor is None:
        executor = Mock(side_effect=query)
    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=request_catalog_for_execution_input,
        executor=SimpleNamespace(execute=executor),
        runtime_closure_provider=provider,
        clock=lambda: now,
    )
    capture = AsyncMock(wraps=tool.execute_v2)
    adapter = GoalDescriptiveAnalyticsTool(
        SimpleNamespace(execute_v2=capture),
        closure_provider=provider,
        query_access_guard=guard,
        clock=lambda: now,
        compose_chat=True,
    )

    async def run():
        bound = await adapter.bind_request(context, handoff)
        node = context.compilation.plan.nodes[index]
        invocation = SimpleNamespace(node_id=node.node_id, scope=context.scope_for(node.node_id))
        return await bound.tool.execute_goal(invocation, {}, ExecutionCancellation())

    response = anyio.run(run)
    if expected_failure:
        executor.assert_not_called()
        capture.assert_not_awaited()
        assert response.status == "failed" and response.error_code == expected_failure
        return
    if guard:
        executor.assert_not_called()
        capture.assert_not_awaited()
        assert response.status == "denied"
        return
    assert response.status == "ok", response
    binding = handoff.route.goals[index].analysis_binding
    for invocation, executed in zip(capture.await_args_list, executor.call_args_list, strict=True):
        _, ctx, request, _, _ = invocation.args
        spec = request.query_spec
        (compiled,) = executed.args
        assert spec.source_id in ctx.source_ids
        assert spec.metric_ids == (binding.metric_id,)
        assert compiled.query_id == spec.query_id
        assert compiled.params == (
            spec.period_start.isoformat(),
            spec.period_end_exclusive.isoformat(),
        )
    if binding.comparison_period:
        assert capture.await_count == executor.call_count == 2
        assert [
            (call.args[2].query_spec.period_start, call.args[2].query_spec.period_end_exclusive)
            for call in capture.await_args_list
        ] == [binding.primary_period.bounds, binding.comparison_period.bounds]
        return response
    capture.assert_awaited_once()
    executor.assert_called_once()
    if return_response:
        return response
    _, ctx, request, _, _ = capture.await_args.args
    spec = request.query_spec
    assert request.route_plan_ref.artifact_schema_version == "route-plan.v6"
    return dict(
        query_id=spec.query_id,
        version=spec.query_version,
        metric_ids=spec.metric_ids,
        source=spec.source_id,
        entity=spec.entity_id,
        dimensions=spec.dimension_ids,
        grouping=spec.grouping,
        start=spec.period_start,
        end=spec.period_end_exclusive,
        params=request.parameter_bindings.parameters,
        timezone=request.timezone,
        scope=ctx.source_ids,
        unit=response.typed_payload.metrics[0].unit,
        time_role=request.analysis_directive.time_role_ref,
        filters=request.analysis_directive.filter_policy_refs,
        rows=request.row_policy_refs,
        columns=request.field_policy_refs,
    )


def test_equivalent_arguments_no_execution_reparse(monkeypatch, provider):
    routes = [
        route(*questions)
        for questions in (
            D02,
            D03,
            SEPARATE,
            D04,
            D05,
            ("统计2026年10月至11月销售额",),
            ("2026年9月至11月经营怎样", "只看销售额"),
            ("看看经营情况", "2026年10月至11月", "只看销售额"),
        )
    ]
    forbidden = Mock(
        side_effect=AssertionError("execution must not select metrics or periods from text")
    )
    for path in (
        "app.application.execution.goal_descriptive_analytics_tool.resolve_time_expression",
        "app.application.execution.goal_descriptive_analytics_tool.select_lf_analytics_request",
        "app.application.query_routing.analysis_directive_service.select_lf_analytics_request",
        "app.application.data_services.lf_analytics_request.select_lf_metric_intent",
        "app.domain.query_routing.lf_metric_intent.select_lf_metric_intent",
        "app.domain.analytics.time_model.resolve_time_expression",
    ):
        monkeypatch.setattr(path, forbidden)
    requests = [execute(compile_route(service, h), h, provider) for service, h in routes]
    forbidden.assert_not_called()
    assert requests[0] == requests[1] == requests[2] == requests[6]
    assert requests[3] == requests[4] == requests[5] == requests[7]
    for i, request in enumerate(requests):
        assert request["metric_ids"] == ("sales_amount_total",)
        assert request["query_id"] == "sales_amount_total_by_month"
        assert request["start"] == date(2026, 9 if i in {0, 1, 2, 6} else 10, 1)
        assert request["end"] == date(2026, 12, 1)


def test_revocation_prevents_execution(provider):
    service, handoff = route(*D03)
    execute(
        compile_route(service, handoff), handoff, provider, guard=Mock(side_effect=PermissionError)
    )


def test_binding_and_version_cannot_be_stripped_or_downgraded():
    service, handoff = route(*D03)
    plan = handoff.route
    assert RoutePlanV6.model_validate_json(plan.model_dump_json()) == plan
    with pytest.raises(ValueError):
        RoutePlanV6.model_validate(plan.model_dump(exclude={"schema_version"}))
    for key, value in (
        ("metric_id", "not_approved"),
        ("binding_hash", "f" * 64),
        ("metric_id", "sales_order_count"),
    ):
        payload = plan.model_dump(mode="json")
        payload["goals"][0]["analysis_binding"][key] = value
        with pytest.raises(ValueError):
            RoutePlanV6.model_validate(payload)
    payload = plan.model_dump(mode="json")
    payload["goals"][0].pop("analysis_binding")
    with pytest.raises(ValueError):
        RoutePlanV6.model_validate(payload)
    payload["schema_version"] = "route-plan.v3"
    with pytest.raises(ValueError):
        RoutePlanV3.model_validate(payload)


@pytest.mark.parametrize("governed", [False, True])
@pytest.mark.parametrize(
    "query,expected",
    [
        (
            "请在聊天里展示2024年二月销售月报，只列实际应付金额、销售额，每项一行。",
            [
                ("sales_actual_payable_total", "sales_actual_payable_by_month"),
                ("sales_amount_total", "sales_amount_total_by_month"),
            ],
        ),
        (
            "2024-02销售月度报告，只给我销售订单数，直接发在这里。",
            [("sales_order_count", "sales_order_count_by_month")],
        ),
    ],
)
def test_inline_monthly_metrics_use_ordered_approved_bindings(query, expected, governed, provider):
    service, handoff = route(query, governed=governed, clarification=True)
    goals = handoff.route.goals
    assert handoff.resolved.candidate.deliverable_spec.response_mode == "answer_only"
    assert not handoff.resolved.candidate.deliverable_spec.export_formats
    assert [g.analysis_binding.metric_id for g in goals] == [m for m, _ in expected]
    assert all(
        g.goal_type == "business.descriptive_analysis"
        and g.analysis_answer.presentation == "brief"
        and g.analysis_binding.primary_period.bounds == (date(2024, 2, 1), date(2024, 3, 1))
        for g in goals
    )
    context = compile_route(service, handoff)
    assert len(context.compilation.plan.nodes) == len(expected)
    for i, (_, query_id) in enumerate(expected):
        assert execute(context, handoff, provider, index=i)["query_id"] == query_id


def test_inline_monthly_rechecks_the_original_instruction_and_execution_grant(provider):
    from app.domain.agent_run.understanding import MultiGoalUnderstandingError

    query = "2024年8月销售月报只在对话中展示销售额与销售订单数。"
    service, handoff = route(query, clarification=True)
    resolved = handoff.resolved
    for altered in (
        query.replace("8月", "9月"),
        query.replace("销售额与销售订单数", "销售订单数与销售额"),
        query.replace("销售额", "实际应付金额"),
        query.replace("只在对话中展示", "只导出"),
    ):
        envelope = handoff.envelope
        changed = envelope.model_copy(
            update={"query_input": envelope.query_input.model_copy(update={"raw_query": altered})}
        )
        with pytest.raises(MultiGoalUnderstandingError, match="MONTHLY_REPORT_"):
            resolved.validate_sources(altered, envelope=changed)

    guard = Mock(side_effect=PermissionError)
    execute(compile_route(service, handoff), handoff, provider, index=1, guard=guard)
    assert [call.args[1] for call in guard.call_args_list] == [
        ("sales_amount_total",),
        ("sales_order_count",),
    ]


@pytest.mark.parametrize("governed", [False, True])
def test_h4_monthly_binding_preserves_report_and_all_metrics(governed, provider):
    query = "生成2025年6月销售月报，包含实际应付"
    service, handoff = route(query, governed=governed)
    assert handoff.resolved.candidate.task_candidate == (
        "governed_sales_month_report" if governed else "fixed_sales_monthly_report"
    )
    *metrics, report = handoff.route.goals
    assert report.goal_type == "delivery.report_request" and report.analysis_binding is None
    assert report.depends_on_goal_ids == tuple(item.goal_id for item in metrics)
    assert [item.analysis_binding.metric_id for item in metrics] == [
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
    ]
    assert all(
        item.standalone_query == query
        and item.analysis_binding.primary_period.bounds == (date(2025, 6, 1), date(2025, 7, 1))
        for item in metrics
    )
    context = compile_route(service, handoff)
    assert len(context.compilation.plan.nodes) == 3
    tools = [execute(context, handoff, provider, index=i) for i in range(3)]
    assert [item["query_id"] for item in tools] == [
        "sales_order_count_by_month",
        "sales_amount_total_by_month",
        "sales_actual_payable_by_month",
    ]


@pytest.mark.parametrize("phrase", ["营收", "卖了多少钱"])
def test_h5_semantic_metric_for_both_initial_query_and_reply(phrase):
    query = "2025年6月" + phrase
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["constraints"] = [
        dict(
            kind="metric",
            value_candidate="sales_amount_total",
            span=dict(start=query.index(phrase), end=len(query)),
        )
    ]
    direct = route(query, task=task)[1]
    reply = "想了解" + phrase
    continued = route(
        "2025年6月经营情况如何",
        reply,
        decisions=[
            decision(
                metric_id_candidate="sales_amount_total",
                value_span=dict(start=reply.index(phrase), end=len(reply)),
            )
        ],
    )[1]
    for handoff in (direct, continued):
        (goal,) = handoff.route.goals
        assert goal.analysis_binding.metric_id == "sales_amount_total"
        assert goal.analysis_binding.primary_period.bounds == (date(2025, 6, 1), date(2025, 7, 1))
        assert any(ref.kind == "metric" for ref in goal.constraint_refs)


@pytest.mark.parametrize("fault", ["metric", "version", "missing", "rehashed"])
def test_invalid_handoff_never_calls_tool_or_legacy(monkeypatch, fault):
    from dataclasses import replace
    from app.domain.query_routing.hashing import canonical_sha256

    service, handoff = route(*D03)
    context = compile_route(service, handoff)
    route_plan = handoff.route
    (goal,) = route_plan.goals
    binding = goal.analysis_binding
    if fault == "version":
        route_plan = route_plan.model_copy(update={"schema_version": "route-plan.v3"})
    else:
        if fault == "metric":
            binding = binding.model_copy(update={"metric_id": "unknown"})
        elif fault == "missing":
            binding = None
        else:
            binding = binding.model_copy(update={"metric_id": "sales_order_count"})
            binding = binding.model_copy(
                update={
                    "binding_hash": binding.digest(
                        goal.goal_id,
                        goal.requirement_id,
                        binding.model_dump(mode="json", exclude={"binding_hash"}),
                    )
                }
            )
        route_plan = route_plan.model_copy(
            update={"goals": (goal.model_copy(update={"analysis_binding": binding}),)}
        )
    assert canonical_sha256(route_plan) != context.compilation.resolution.route_plan_hash
    provider = Mock()
    tool = SimpleNamespace(execute_v2=AsyncMock())
    selector = Mock(side_effect=AssertionError("unexpected text fallback"))
    monkeypatch.setattr(
        "app.application.execution.goal_descriptive_analytics_tool.select_lf_analytics_request",
        selector,
    )
    adapter = GoalDescriptiveAnalyticsTool(tool, closure_provider=provider)
    with pytest.raises(ValueError):
        anyio.run(adapter.bind_request, context, replace(handoff, route=route_plan))
    selector.assert_not_called()
    provider.resolve.assert_not_called()
    tool.execute_v2.assert_not_awaited()


def test_v3_replay_preserves_original_bytes_and_legacy_dispatch(monkeypatch):
    from dataclasses import replace
    from app.domain.query_routing.hashing import canonical_json, canonical_sha256
    from app.tests.test_goal_descriptive_analytics_tool import _analytics_handoff
    from app.application.execution import goal_descriptive_analytics_tool as module

    handoff, compilation, _ = _analytics_handoff("2025年6月销售额")
    encoded = canonical_json(handoff.route)
    assert "analysis_binding" not in encoded
    plan = RoutePlanV3.model_validate_json(encoded)
    assert (
        canonical_json(plan) == encoded
        and canonical_sha256(plan) == compilation.resolution.route_plan_hash
    )
    selector = Mock(wraps=module.select_lf_analytics_request)
    monkeypatch.setattr(module, "select_lf_analytics_request", selector)
    context = GoalToolExecutionContext(compilation, plan, handoff.grant)
    tool = SimpleNamespace(execute_v2=AsyncMock())
    adapter = GoalDescriptiveAnalyticsTool(
        tool, closure_provider=Mock(), query_access_guard=Mock(side_effect=PermissionError)
    )
    anyio.run(adapter.bind_request, context, replace(handoff, route=plan))
    selector.assert_called_once_with("2025年6月销售额")
    tool.execute_v2.assert_not_awaited()


@pytest.mark.parametrize("query", ["2025年6月与8月销售额", "2025年10月和11月对比销售额"])
def test_unresolved_range_or_baseline_never_becomes_a_total(query):
    route(query, expect_clarify=True)


def test_comparison_preserves_roles_when_baseline_is_later_and_mentioned_first(provider):
    service, handoff = route("与2025年第三季度相比，2025年第一季度的销售额")
    binding = handoff.route.goals[0].analysis_binding
    assert binding.primary_period.bounds == (date(2025, 1, 1), date(2025, 4, 1))
    assert binding.comparison_period.bounds == (date(2025, 7, 1), date(2025, 10, 1))
    assert binding.comparison_direction == "primary_minus_comparison"
    execute(compile_route(service, handoff), handoff, provider)


@pytest.mark.parametrize(
    "stale,code",
    [
        (0, "LF_RUNTIME_SCOPE_PROFILE_VERSION_MISMATCH"),
        (1, "LF_RUNTIME_SCOPE_BINDING_VERSION_MISMATCH"),
    ],
)
def test_stale_runtime_version_prevents_execution(monkeypatch, provider, stale, code):
    from app.application.execution import goal_descriptive_analytics_tool as module

    service, handoff = route(*D03)
    context = compile_route(service, handoff)
    versions = list(module.lf_runtime_versions_for_source("sales_lf_2024_2025"))
    versions[stale] = "superseded.v1"
    monkeypatch.setattr(module, "lf_runtime_versions_for_source", lambda _: tuple(versions))
    execute(context, handoff, provider, expected_failure=code)


@pytest.mark.parametrize(
    "query, primary, baseline, delta",
    [
        ("以2024年八月为基期，比较2024年五月的销售额", "2024-05", "2024-08", -30),
        ("2024年8月和5月的销售额，基准月为5月", "2024-08", "2024-05", 30),
        ("比较2024年12月与2025年1月销售额，1月作为基准", "2024-12", "2025-01", -60),
    ],
)
def test_month_roles_drive_signed_amounts(provider, query, primary, baseline, delta):
    from decimal import Decimal

    amounts = {"2024-05": 90, "2024-08": 120, "2024-12": 40, "2025-01": 100}
    service, handoff = route(query)
    binding = handoff.route.goals[0].analysis_binding
    assert binding.primary_period.start.isoformat() == primary + "-01"
    assert binding.comparison_period.start.isoformat() == baseline + "-01"

    def rows(start):
        key = str(start)[:7]
        return [(key, Decimal(amounts[key]))]

    response = execute(compile_route(service, handoff), handoff, provider, rows=rows)
    metric = response.typed_payload.metrics[0]
    assert (metric.value, metric.previous_value, metric.delta) == (
        amounts[primary],
        amounts[baseline],
        delta,
    )
    assert metric.delta_pct == pytest.approx(delta * 100 / amounts[baseline])


@pytest.mark.parametrize(
    "query",
    [
        "销售额对比，2025年3月和6月，3月为基准，6月也是基期",
        "比较2025年3月和6月的销售额，以9月为基期",
        "比较2024年3月和2025年3月销售额，以3月为基准",
        "比较4月和6月销售额，以6月为基准",
        "对比2024年1月至6月逐月销售额，以1月为基期",
        "对比2024年1月和2月销售额，不要以2月为基准",
        "比较2024年1月和2月销售额，以2月为基准看2月",
    ],
)
def test_month_roles_cannot_be_guessed(query):
    route(query, expect_clarify=True)
