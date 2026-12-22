"""Unit and seam tests for unified descriptive analytics in multi-goal & time normalization."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import anyio
import pytest

from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.execution.goal_descriptive_analytics_tool import GoalDescriptiveAnalyticsTool
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import AggregateMetric, AggregateMetricsPayload
from app.domain.agent_run.execution_result_v2 import (
    AnalyticsDataViewPayloadV1,
    AnalyticsObservationV1,
    AnalyticsSemanticClosureV1,
)
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.domain.agent_run.goal_execution_plan import (
    GoalCompilationDecisionV1,
    GoalExecutionPlanCompilationV1,
    GoalNodeScopeBindingV1,
)
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.time_model import complete_time_expression, resolve_time_expression
from app.domain.query_routing.hashing import canonical_sha256


def test_time_model_supports_two_digit_years_and_relative_comparisons() -> None:
    ref = date(2026, 12, 7)
    r1 = resolve_time_expression(
        "东华能源24年的销售额有多少啊",
        reference_date=ref,
        compact_same_year_ranges=True,
        relative_periods=True,
    )
    assert r1.time_range is not None
    assert (r1.time_range.start, r1.time_range.end) == (date(2024, 1, 1), date(2024, 12, 31))

    r2 = resolve_time_expression(
        "24年", reference_date=ref, compact_same_year_ranges=True, relative_periods=True
    )
    assert r2.time_range is not None
    assert (r2.time_range.start, r2.time_range.end) == (date(2024, 1, 1), date(2024, 12, 31))

    r3 = resolve_time_expression(
        "24年上半年", reference_date=ref, compact_same_year_ranges=True, relative_periods=True
    )
    assert r3.time_range is not None
    assert (r3.time_range.start, r3.time_range.end) == (date(2024, 1, 1), date(2024, 6, 30))

    r4 = resolve_time_expression(
        "24年Q1", reference_date=ref, compact_same_year_ranges=True, relative_periods=True
    )
    assert r4.time_range is not None
    assert (r4.time_range.start, r4.time_range.end) == (date(2024, 1, 1), date(2024, 3, 31))

    r5 = resolve_time_expression(
        "去年和前年销售额对比",
        reference_date=ref,
        compact_same_year_ranges=True,
        relative_periods=True,
    )
    assert r5.time_range is not None and r5.comparison_time_range is not None
    assert (r5.time_range.start, r5.time_range.end) == (date(2025, 1, 1), date(2025, 12, 31))
    assert (r5.comparison_time_range.start, r5.comparison_time_range.end) == (
        date(2024, 1, 1),
        date(2024, 12, 31),
    )

    r6 = resolve_time_expression(
        "24年和25年销售额对比",
        reference_date=ref,
        compact_same_year_ranges=True,
        relative_periods=True,
    )
    assert r6.time_range is not None and r6.comparison_time_range is not None
    assert (r6.time_range.start, r6.time_range.end) == (date(2025, 1, 1), date(2025, 12, 31))
    assert (r6.comparison_time_range.start, r6.comparison_time_range.end) == (
        date(2024, 1, 1),
        date(2024, 12, 31),
    )

    # Duration expressions should not be misread as 2-digit calendar years (近12年 -> 2015..2026, not 2012年).
    r7 = resolve_time_expression(
        "近12年销售额", reference_date=ref, compact_same_year_ranges=True, relative_periods=True
    )
    assert r7.time_range is not None
    assert (r7.time_range.start, r7.time_range.end) == (date(2015, 1, 1), date(2026, 12, 7))

    assert complete_time_expression("3月销售额", "24年") == "2024年3月"


def test_goal_descriptive_analytics_tool_denies_when_rule_guard_rejects() -> None:
    tool_v2 = SimpleNamespace(execute_v2=AsyncMock())
    closure_provider = SimpleNamespace()

    def deny_guard(_envelope, _metrics):
        raise PermissionError("FORBIDDEN")

    adapter = GoalDescriptiveAnalyticsTool(
        tool_v2,
        closure_provider=closure_provider,
        query_access_guard=deny_guard,
    )
    goal = SimpleNamespace(
        goal_id="goal-1",
        requirement_id="req-1",
        ordinal=1,
        goal_type="business.descriptive_analysis",
        standalone_query="2024年销售额",
        time_scope=None,
    )
    scope = SimpleNamespace(
        goal_id="goal-1",
        requirement_id="req-1",
        goal_grant=SimpleNamespace(authorized_source_ids=("sales_lf_2024_2025",)),
        content_hash="a" * 64,
    )
    node = SimpleNamespace(node_id="node-1", tool_name="descriptive_analytics")
    context = SimpleNamespace(
        compilation=SimpleNamespace(plan=SimpleNamespace(nodes=(node,))),
        scope_for=lambda _nid: scope,
    )
    handoff = SimpleNamespace(
        route=SimpleNamespace(goals=(goal,)),
        envelope=SimpleNamespace(
            request_context=SimpleNamespace(request_id="req-1"),
            runtime_snapshot=SimpleNamespace(release_id="rel-1"),
            query_input=SimpleNamespace(timezone="Asia/Shanghai"),
            schema_version="query-envelope.v3",
        ),
        packet=SimpleNamespace(context_packet_id="pkt-1"),
        grant=SimpleNamespace(
            request_id="req-1",
            trace_id="req-1",
            actor_id="user-1",
            capability_registry_version="cap-v1",
            row_policy_refs=(),
            field_policy_refs=(),
            authorized_entity_ids=(),
        ),
    )

    async def _run() -> None:
        binding = await adapter.bind_request(context, handoff)
        invocation = SimpleNamespace(
            node_id="node-1",
            goal_id="goal-1",
            requirement_id="req-1",
            scope=scope,
            query="2024年销售额",
        )
        response = await binding.tool.execute_goal(invocation, {}, ExecutionCancellation())
        assert response.status == "denied"
        assert response.error_code == "DATA_QUERY_RULE_FORBIDDEN"
        tool_v2.execute_v2.assert_not_awaited()

    anyio.run(_run)


def _analytics_handoff(query="24年和25年销售额对比", *, now=None, confirmed_period=None):
    from datetime import timedelta
    from app.application.query_routing.multi_goal_route_plan_validator import goal_constraint_refs
    from app.domain.query_routing.hashing import resolved_slot_ref
    from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
    from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket, QueryPlan
    from app.domain.agent_run.resolver import (
        GoalUnderstandingCandidateV2,
        ResolvedGoalV1,
        ResolvedGoalsV1,
        SourceBindingReference,
        UnderstandingCandidateV2,
    )
    from app.domain.agent_run.understanding import (
        DeliverableSpec,
        IntentFamily,
        RequirementSpanV1,
    )
    from app.domain.query_routing.query_envelope import (
        ActorContext,
        ConversationContext,
        DeliveryPreference,
        QueryEnvelope,
        QueryInput,
        ReplayPolicy,
        RequestContext,
        RequestedResources,
        RuntimeSnapshot,
    )
    from app.domain.query_routing.route_plan import (
        GoalSpecV2,
        PolicySummary,
        QueryResolution,
        RequestRef,
        RoutePlanLineage,
        RoutePlanV3,
        RouteScopeV3,
        ScopeIntent,
    )
    from app.domain.query_routing.scope_grant import (
        AuthorizedScopeGrantV3,
        GoalScopeGrantV1,
    )
    from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1

    now = now or datetime(2026, 12, 7, 8, 0, tzinfo=UTC)
    span = RequirementSpanV1(start=0, end=len(query), text_sha256=canonical_sha256(query))
    envelope = QueryEnvelope(
        request_context=RequestContext(
            request_id="req-1",
            trace_id="req-1",
            root_span_id="span-1",
            received_at=now,
        ),
        actor_context=ActorContext(
            actor_id="admin-1",
            role="admin",
            auth_session_id="auth-sess-1",
            identity_version="v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="sess-1",
            message_store_revision=0,
        ),
        query_input=QueryInput(raw_query=query, locale="zh-CN", timezone="Asia/Shanghai"),
        workspace_preference="auto",
        requested_resources=RequestedResources(selection_mode="auto"),
        delivery_preference=DeliveryPreference(mode="answer", stream=True),
        runtime_snapshot=RuntimeSnapshot(
            release_id="rel-1",
            configuration_version="cfg-1",
            capability_registry_version="cap-v1",
            standard_business_model_version="sbm-1",
            data_profile_version="dp-1",
            source_binding_version="sb-1",
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=False,
        ),
    )
    from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket, QueryPlan

    packet = ContextPacket(
        context_packet_id="pkt-1",
        envelope=AgentRunEnvelope(
            request_id="req-1",
            agent_run_id="req-1",
            session_id="sess-1",
            workspace_mode="business",
            raw_query=query,
            release_id="rel-1",
        ),
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            effective_query=query,
            action="pass_through",
            history_scope="none",
            relation_type="standalone",
        ),
    )
    goal_id = "goal:cmp1"
    req_id = "req:cmp1"
    goal_type = "business.comparison" if "对比" in query else "business.descriptive_analysis"
    output = "comparison" if "对比" in query else "summary"
    cand = GoalUnderstandingCandidateV2(
        candidate_id="cmp-1",
        ordinal=1,
        goal_type=goal_type,
        objective=query,
        standalone_query=query,
        requirement_span=span,
        output_intent=output,
        confidence=0.95,
    )
    local = ResolvedGoalV1(
        candidate_id="cmp-1",
        source_binding=SourceBindingReference(binding_id="sales_lf_2024_2025", status="enabled"),
        time_scope=confirmed_period,
        resolved_slot_refs=(
            (
                resolved_slot_ref(
                    "time_scope",
                    f"{confirmed_period.start.isoformat()}:{confirmed_period.end.isoformat()}",
                ),
            )
            if confirmed_period is not None
            else ()
        ),
    )
    resolved = ResolvedGoalsV1(
        candidate=UnderstandingCandidateV2(
            workspace_candidate="business",
            task_candidate=goal_type,
            intent_families=(
                IntentFamily.COMPARATIVE_ANALYSIS
                if output == "comparison"
                else IntentFamily.DESCRIPTIVE_ANALYSIS,
            ),
            confidence=0.95,
            deliverable_spec=DeliverableSpec(response_mode="answer_only"),
            goal_candidates=(cand,),
        ),
        goal_resolutions=(local,),
    )
    goal_grant = GoalScopeGrantV1(
        goal_id=goal_id,
        goal_type=goal_type,
        outcome="authorized",
        authorized_capability_ids=("descriptive_analytics",),
        authorized_source_ids=("sales_lf_2024_2025",),
        row_policy_refs=("row-policy:admin-smoke-v1",),
        field_policy_refs=("field-policy:admin-smoke-v1",),
        authorized_entity_ids=(),
    )
    grant = AuthorizedScopeGrantV3(
        grant_id="grant-1",
        request_id="req-1",
        trace_id="req-1",
        actor_id="admin-1",
        role="admin",
        release_id="rel-1",
        workspace="business",
        scope_outcome="full",
        query_envelope_hash=canonical_sha256(envelope),
        data_profile_version="dp-1",
        source_binding_version="sb-1",
        capability_registry_version="cap-v1",
        goal_registry_version="2026-09-17.1",
        requested_goal_types=(goal_type,),
        authorized_goal_types=(goal_type,),
        authorized_capability_ids=("descriptive_analytics",),
        authorized_source_ids=("sales_lf_2024_2025",),
        row_policy_refs=goal_grant.row_policy_refs,
        field_policy_refs=goal_grant.field_policy_refs,
        authorized_entity_ids=(),
        goal_grants=(goal_grant,),
        issued_at=now,
        expires_at=now + timedelta(minutes=10),
    )
    route = RoutePlanV3(
        route_plan_id="rp-1",
        revision=1,
        request_ref=RequestRef(
            request_id="req-1",
            trace_id="req-1",
            query_envelope_hash=canonical_sha256(envelope),
            context_packet_id="pkt-1",
            context_packet_revision=0,
        ),
        query_resolution=QueryResolution(
            effective_query=query,
            dialogue_act="request_information",
            conversation_action="new_query",
            relation_type="standalone",
        ),
        disposition="proceed",
        scope=RouteScopeV3(
            scope_intent=ScopeIntent(
                requested_resource_refs=envelope.requested_resources,
                derivation="llm_candidate",
            ),
            authorized_scope_grant_ref=grant.to_route_ref_v3(),
            scope_outcome="full",
        ),
        goals=(
            GoalSpecV2(
                goal_id=goal_id,
                requirement_id=req_id,
                ordinal=1,
                domain="business",
                goal_type=goal_type,
                objective=query,
                standalone_query=query,
                requirement_span_ref=span.model_dump(),
                constraint_refs=goal_constraint_refs(local, requirement_id=req_id),
                output_intent=output,
                confidence=0.95,
            ),
        ),
        lineage=RoutePlanLineage(),
        delivery_intent=envelope.delivery_preference,
        policy_summary=PolicySummary(
            semantic_confidence=0.95,
            goal_registry_version="2026-09-17.1",
            slot_schema_version="slot-schema.v1",
            policy_snapshot_version=envelope.runtime_snapshot.configuration_version,
        ),
    )
    handoff = MultiGoalRouteHandoffV1(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids={"cmp-1": goal_id},
    )
    node_id = "node:goal:1"
    node = ExecutionNode(
        node_id=node_id,
        tool_name="descriptive_analytics",
        capability_id="descriptive_analytics",
        inputs={"query": query},
        requirement_ids=[req_id],
        source_ids=["sales_lf_2024_2025"],
    )
    plan = ExecutionPlan(
        execution_id="exec-1",
        shape="single",
        nodes=[node],
        dependencies={node_id: []},
        approved_capabilities=["descriptive_analytics"],
        required_evidence_ids=[req_id],
        max_calls=1,
        max_elapsed_ms=15000,
    )
    from app.domain.agent_run.goal_execution_resolution import (
        GoalCapabilityBindingV1,
        GoalExecutionResolutionV2,
    )

    resolution = GoalExecutionResolutionV2.build(
        request_id="req-1",
        trace_id="req-1",
        actor_id="admin-1",
        route_plan_id="rp-1",
        route_plan_revision=1,
        route_plan_hash=canonical_sha256(route),
        release_id="rel-1",
        grant_id="grant-1",
        grant_hash=grant.grant_hash,
        capability_registry_version="cap-v1",
        bindings=(
            GoalCapabilityBindingV1(
                goal_id=goal_id,
                requirement_id=req_id,
                ordinal=1,
                goal_type=goal_type,
                goal_grant_hash=canonical_sha256(goal_grant),
                capability_ids=("descriptive_analytics",),
                disposition="candidate",
            ),
        ),
    )
    node_scope = GoalNodeScopeBindingV1.build(
        node_id=node_id,
        goal_id=goal_id,
        requirement_id=req_id,
        capability_id="descriptive_analytics",
        output_type="aggregate_metrics.v1",
        request_id="req-1",
        actor_id="admin-1",
        release_id="rel-1",
        route_plan_hash=resolution.route_plan_hash,
        resolution_hash=resolution.content_hash,
        parent_grant_id="grant-1",
        parent_grant_hash=grant.grant_hash,
        goal_grant=goal_grant,
        goal_grant_hash=canonical_sha256(goal_grant),
        expires_at=grant.expires_at,
    )
    compilation = GoalExecutionPlanCompilationV1.build(
        resolution=resolution,
        plan=plan,
        node_scopes=(node_scope,),
        result_inputs=(),
        decisions=(
            GoalCompilationDecisionV1(
                goal_id=goal_id,
                requirement_id=req_id,
                ordinal=1,
                disposition="scheduled",
                node_id=node_id,
            ),
        ),
    )
    return handoff, compilation, node


@pytest.mark.parametrize(
    "query,expected",
    [
        ("24年和25年销售额对比", "ok"),
        ("2024年销售额", "ok"),
        ("2019年销售额", "LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE"),
    ],
)
def test_analytics_node_binds_exact_authority_and_checks_coverage(
    monkeypatch, tmp_path, query, expected
):
    from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2
    from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
    from app.application.orchestration.governed_analytics_chat_primary import (
        request_catalog_for_execution_input,
    )
    from app.tests.test_lf_runtime_closure import _install_test_policy, _provider

    handoff, compilation, node = _analytics_handoff(query)
    now = handoff.grant.issued_at
    context = GoalToolExecutionContext(compilation, handoff.route, handoff.grant)
    calls = []
    _, profiles, bindings, gates, rows = _install_test_policy(
        monkeypatch, tmp_path, source_id="sales_lf_2024_2025"
    )
    provider = _provider(profiles=profiles, bindings=bindings, gates=gates, rows=rows, calls=calls)
    from app.application.data_services.lf_runtime_closure import LfRuntimeClosureError

    with pytest.raises(
        LfRuntimeClosureError, match="LF_RUNTIME_SCOPE_CONTRACT_INVALID"
    ) as original:
        provider.resolve(
            query_id="sales_amount_total_by_month",
            scope_grant=handoff.grant,
            request_id=context.request_id,
            now=now,
        )
    assert {"schema_version", "grant_version", "goal_grants"}.issubset(
        {e["loc"][0] for e in original.value.__cause__.errors()}
    )
    assert calls == []

    def execute(compiled, *, cancellation_token):
        start, _end = compiled.params
        return [(str(start)[:7], Decimal("17.50"))]

    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=request_catalog_for_execution_input,
        executor=SimpleNamespace(execute=execute),
        runtime_closure_provider=provider,
        clock=lambda: now,
    )
    adapter = GoalDescriptiveAnalyticsTool(tool, closure_provider=provider, clock=lambda: now)

    async def run():
        binding = await adapter.bind_request(context, handoff)
        from app.application.execution.plan_executor import PlanExecutor
        from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
        from app.application.conversation.chat_service import _goal_terminal_status_message

        executor = PlanExecutor(
            (), goal_tools=(adapter,), goal_execution_enabled=True, clock=lambda: now
        )
        batch = await executor.execute_goals(context, bound_tools=(binding.tool,))
        (response,) = batch.results
        if expected == "ok":
            assert response.status == "ok", response.error_code
            assert "period_coverage" not in response.model_dump(mode="json")
            assert response.typed_payload.metrics[0].value == 17.5
            assert response.typed_payload.metrics[0].previous_value == (
                17.5 if "对比" in query else None
            )
            assert calls == ["sales_lf_2024_2025"]
        else:
            assert response.error_code == expected
            assert calls == []
            status = build_goal_evidence_status_batch(
                handoff.route, compilation, batch, handoff.grant, assessed_at=now
            )
            assert status.entries[0].period_coverage == response.period_coverage
            message = _goal_terminal_status_message(status)
            assert "2019年01月至2019年12月" in message
            assert "2024年01月至2025年12月" in message
            with pytest.raises(ValueError, match="only a governed analytics"):
                GoalToolResultV1.build(
                    **{
                        **response.model_dump(exclude={"content_hash"}),
                        "capability_id": "knowledge_search",
                    }
                )
            with pytest.raises(ValueError, match="content hash mismatch"):
                GoalToolResultV1.model_validate(
                    {
                        **response.model_dump(),
                        "period_coverage": None,
                    }
                )

    anyio.run(run)


def test_aggregate_metrics_evidence_analysis_delivery_roundtrip() -> None:
    from datetime import timedelta

    handoff, compilation, node = _analytics_handoff()
    route, grant = handoff.route, handoff.grant
    now = grant.issued_at
    node_id, node_scope = node.node_id, compilation.node_scopes[0]
    goal_id, req_id = node_scope.goal_id, node_scope.requirement_id
    payload = AggregateMetricsPayload(
        metrics=(
            AggregateMetric(
                metric_id="sales_amount_total",
                value=1250000.0,
                unit="元",
                previous_value=1000000.0,
                delta=250000.0,
                delta_pct=25.0,
            ),
            AggregateMetric(metric_id="sales_amount_total@2025-01", value=1250000.0, unit="元"),
        ),
        source_query_refs=("sales_amount_total_by_month",),
        row_count=1,
    )
    tool_result = GoalToolResultV1.build(
        node_id=node_id,
        goal_id=goal_id,
        requirement_id=req_id,
        request_id="req-1",
        trace_id="req-1",
        actor_id="admin-1",
        release_id="rel-1",
        parent_grant_hash=grant.grant_hash,
        node_scope_hash=node_scope.content_hash,
        capability_id="descriptive_analytics",
        tool_name="descriptive_analytics",
        status="ok",
        typed_payload=payload,
        source_versions={"data_profile": "dp-1", "source_binding": "sb-1"},
        started_at=now,
        completed_at=now + timedelta(seconds=1),
        duration_ms=1000,
    )
    batch = GoalExecutionBatchV1.build(
        request_id="req-1",
        trace_id="req-1",
        actor_id="admin-1",
        release_id="rel-1",
        parent_grant_hash=grant.grant_hash,
        compilation_hash=compilation.content_hash,
        disposition="completed",
        results=(tool_result,),
        used_calls=1,
        elapsed_ms=1000,
        max_calls=1,
        max_elapsed_ms=15000,
        max_parallel_nodes=1,
    )
    evidence = build_goal_business_evidence(
        handoff,
        compilation,
        batch,
        None,
        assessed_at=now + timedelta(seconds=2),
    )
    analysis = analyze_goal_business(
        evidence,
        route,
        grant,
        analyzed_at=now + timedelta(seconds=3),
    )
    delivery = project_goal_business(
        analysis,
        grant,
        projected_at=now + timedelta(seconds=4),
    )
    assert "1,250,000.00 元" in delivery.text or "1,250,000 元" in delivery.text
    assert "1,000,000" in delivery.text
    assert "+25.00%" in delivery.text
    assert len(delivery.citations) == 2


@pytest.mark.parametrize("confirmed", [False, True], ids=["missing", "confirmed-reference"])
def test_h1_no_goal_date_has_a_specific_binding_error(confirmed, caplog):
    from unittest.mock import Mock

    from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
    from app.domain.query_routing.route_plan import GoalSpecV2

    # A resolved time reference alone is not an executable period.
    period = resolve_time_expression("2025年6月", reference_date=date(2026, 12, 18)).time_range
    assert period is not None
    handoff, compilation, node = _analytics_handoff(
        "统计销售额", confirmed_period=period if confirmed else None
    )
    (goal,) = handoff.route.goals
    assert isinstance(goal, GoalSpecV2)
    assert [ref.kind for ref in goal.constraint_refs] == (["time"] if confirmed else [])
    context = GoalToolExecutionContext(compilation, handoff.route, handoff.grant)
    provider = Mock()
    tool = SimpleNamespace(execute_v2=AsyncMock())
    adapter = GoalDescriptiveAnalyticsTool(
        tool, closure_provider=provider, clock=lambda: handoff.grant.issued_at
    )

    async def run():
        binding = await adapter.bind_request(context, handoff)
        invocation = SimpleNamespace(node_id=node.node_id, scope=context.scope_for(node.node_id))
        return await binding.tool.execute_goal(invocation, {}, ExecutionCancellation())

    response = anyio.run(run)
    provider.resolve.assert_not_called()
    tool.execute_v2.assert_not_awaited()
    assert response.status == "failed"
    assert response.error_code == "LF_ANALYTICS_TIME_SCOPE_MISSING"
    assert not any(r.exc_info and issubclass(r.exc_info[0], AttributeError) for r in caplog.records)
