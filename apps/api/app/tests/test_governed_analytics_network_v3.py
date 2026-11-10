"""Network-bound chat retains its original authority through the LF runtime."""

import asyncio
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    ArtifactIntegrityError,
    RequestScopedArtifactResolver,
)
from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimary,
    request_catalog_for_execution_input,
)
from app.application.orchestration.governed_analytics_five_layer_nodes_v4 import (
    GovernedAnalyticsAnalysisNodeV4,
    GovernedAnalyticsDeliveryNodeV4,
    GovernedAnalyticsEvidenceNodeV4,
    GovernedAnalyticsExecutionNodeV4,
)
from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2
from app.application.orchestration.governed_sales_artifact_codecs import (
    governed_analytics_artifact_codecs,
)
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.application.analysis.analytics_explanation import AnalyticsExplanationService
from app.tests.test_analytics_explanation import Completion
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.state_v3 import AgentRunStateV3
from app.domain.agent_run.state_v4 import AgentRunStateV4
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelopeV3
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_five_layer_runtime_v3 import _route_ready_state
from app.tests.test_governed_analytics_execution_v2 import _fixture
from app.tests.test_governed_sales_analysis import _coordinator
from app.tests.test_v2_lf_sales_projection import (
    NOW,
    _candidate,
    _envelope,
    _packet,
    _registries,
    _routing,
)


def _network_envelope(query):
    base = _envelope(query)
    context = ResolvedNetworkContextV1(
        schema_version="resolved-network-context.v1",
        request_id=base.request_context.request_id,
        trace_id=base.request_context.trace_id,
        actor_id=base.actor_context.actor_id,
        auth_session_id=base.actor_context.auth_session_id,
        authorization_revision=base.actor_context.authorization_revision,
        workspace_id="workspace",
        conversation_session_id=base.conversation_context.conversation_session_id,
        network_binding_revision=1,
        answer_method="cloud",
        recipient_set_hash="a" * 64,
        release_id=base.runtime_snapshot.release_id,
        data_profile_version=base.runtime_snapshot.data_profile_version,
        source_binding_version=base.runtime_snapshot.source_binding_version,
        model_access_release_id="model-release",
        network_policy_revision=1,
    )
    return QueryEnvelopeV3(**base.model_dump(exclude={"schema_version"}), network_context=context)


@pytest.mark.parametrize("network", [False, True])
@pytest.mark.parametrize(
    "query,query_id,months",
    [
        ("我想要看一下，2025年的全年的销售额情况", "sales_amount_total_by_month", 12),
        ("统计2025年1月销售订单数", "sales_order_count_by_month", 1),
        ("统计2025年1月实际应付总额", "sales_actual_payable_by_month", 1),
        ("统计2025年1月物流运单数", "shipment_count_by_outbound_month", 1),
    ],
)
def test_chat_reaches_verified_answer_with_original_network_binding(
    monkeypatch, network, query, query_id, months
):
    _, closure, *_ = _fixture(monkeypatch, query_id)
    envelope = _network_envelope(query) if network else _envelope(query)
    packet = _packet(query)
    routing = _routing(_candidate(query), logistics=True)
    planner = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(_registries()[0]),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
    )
    planned = planner.plan(packet=packet, envelope=envelope)
    assert planned.plan.disposition == "proceed"
    calls = []
    bindings = []
    values = tuple(Decimal(month) for month in range(1, months + 1))

    class Sql:
        def execute(self, query, *, cancellation_token=None):
            calls.append(query)
            assert cancellation_token is not None
            return [[f"2025-{month:02d}", value] for month, value in enumerate(values, 1)]

    provider = SimpleNamespace(resolve=lambda **kwargs: closure)
    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=request_catalog_for_execution_input,
        executor=Sql(),
        runtime_closure_provider=provider,
        clock=lambda: NOW,
        query_access_guard=lambda value: bindings.append(value.query_envelope_ref),
    )
    artifacts = RequestScopedArtifactResolver(
        governed_analytics_artifact_codecs(), clock=lambda: NOW
    )
    coordinator, _ = _coordinator()
    explanation_port = Completion()
    runtime = CurrentFiveLayerRuntime(
        nodes=(),
        artifacts=artifacts,
        clock=lambda: NOW,
        nodes_v4=(
            GovernedAnalyticsExecutionNodeV4(
                runtime=CurrentOrchestrationRuntime(
                    PlanExecutor([], tools_v2=[tool], clock=lambda: NOW)
                )
            ),
            GovernedAnalyticsEvidenceNodeV4(
                analysis_budget=AnalysisBudget(
                    max_claims=24,
                    max_comparison_cells=128,
                    max_output_tokens=2048,
                    max_duration_ms=5000,
                )
            ),
            GovernedAnalyticsAnalysisNodeV4(
                coordinator=coordinator,
                monthly_summary_enabled=True,
                explanation_service=AnalyticsExplanationService(explanation_port)
                if network
                else None,
            ),
            GovernedAnalyticsDeliveryNodeV4(
                coordinator=GovernedSalesDeliveryCoordinator(),
                delivery_request_factory=lambda state: DeliveryRequestV1(
                    delivery_request_id="delivery-network-test",
                    request_ref=state.request_ref,
                    surface="chat",
                    format="view_model",
                    detail_level="standard",
                    locale="zh-CN",
                    timezone="Asia/Shanghai",
                    requested_at=state.updated_at,
                ),
            ),
        ),
        artifacts_v4=artifacts,
    )
    primary = GovernedAnalyticsChatPrimary(
        runtime=runtime, artifacts=artifacts, closure_provider=provider, clock=lambda: NOW
    )
    answer = asyncio.run(
        primary.run(
            query_envelope=envelope,
            context_packet=packet,
            route_plan=planned.plan,
            grant=planned.grant,
        )
    )
    assert len(calls) == 1
    assert bindings
    assert all(ref.artifact_schema_version == envelope.schema_version for ref in bindings)
    assert all(ref.artifact_hash == canonical_sha256(envelope) for ref in bindings)
    table = next(block for block in answer.blocks if block.kind == "data_table")
    assert len(table.rows) == months
    assert answer.status in {"complete", "partial"}
    serialized = answer.model_dump_json()
    assert "recipient_set_hash" not in serialized
    assert "model-release" not in serialized
    metrics = next(block for block in answer.blocks if block.kind == "metric_grid")
    assert metrics.items[0].value == sum(values)
    assert len(explanation_port.calls) == (2 if network and query_id.startswith("sales_") else 0)


def test_v3_codec_round_trip_and_network_tampering_fail_closed():
    envelope = _network_envelope("统计2025年1月销售额")
    state = _route_ready_state()
    request = state.request_ref.model_copy(
        update={
            "request_id": envelope.request_context.request_id,
            "trace_id": envelope.request_context.trace_id,
            "actor_id": envelope.actor_context.actor_id,
            "query_envelope_hash": canonical_sha256(envelope),
            "workspace": "business",
        }
    )
    access = ArtifactAccessContextV3(
        request_ref=request,
        scope_grant_ref=state.scope_grant_ref,
        runtime_lineage_ref=state.runtime_lineage_ref,
        stage="execution",
    )
    resolver = RequestScopedArtifactResolver(
        governed_analytics_artifact_codecs(), clock=lambda: state.updated_at
    )
    bound = resolver.bind_v3(access)
    ref = bound.put(envelope.schema_version, envelope)
    assert (
        bound.resolve(ref, expected_kind=envelope.schema_version, expected_type=QueryEnvelopeV3)
        == envelope
    )
    changed = QueryEnvelopeV3.model_validate(
        {
            **envelope.model_dump(),
            "network_context": {
                **envelope.network_context.model_dump(),
                "recipient_set_hash": "b" * 64,
            },
        }
    )
    with pytest.raises(ArtifactIntegrityError):
        bound.put(changed.schema_version, changed)


@pytest.mark.parametrize("schema", ["query-envelope.v2", "query-envelope.v3", "query-envelope.v99"])
def test_only_current_state_accepts_network_v3_and_hash_stays_exact(schema):
    state = _route_ready_state().model_dump()
    state["query_envelope_ref"]["artifact_schema_version"] = schema
    with pytest.raises(ValidationError):
        AgentRunStateV3.model_validate(state)
    state["schema_version"] = "agent-run-state.v4"
    if schema == "query-envelope.v3":
        assert (
            AgentRunStateV4.model_validate(state).query_envelope_ref.artifact_schema_version
            == schema
        )
        state["query_envelope_ref"]["artifact_hash"] = "e" * 64
    with pytest.raises(ValidationError):
        AgentRunStateV4.model_validate(state)
