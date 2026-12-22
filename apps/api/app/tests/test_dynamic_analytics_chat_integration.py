"""One natural-language request through native wiring; fake HTTP is not model acceptance."""

import asyncio
from types import SimpleNamespace

import pytest

from app.application.orchestration.artifact_resolver import (
    ArtifactNotFound,
    RequestScopedArtifactResolver,
)
from app.application.bootstrap.container import (
    _build_governed_dynamic_loop,
    _require_dynamic_planning_request,
)
from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.execution.execution_planning_model_sources import (
    ExecutionPlanningModelScope,
    ExecutionPlanningRequestBinding,
    current_execution_planning_request_binding,
    current_execution_planning_scope,
    execution_planning_request_binding,
)
from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimary,
    _query_envelope_ref,
)
from app.application.orchestration.governed_analytics_five_layer_nodes_v4 import (
    GovernedAnalyticsEvidenceNodeV4,
    GovernedAnalyticsExecutionNodeV4,
)
from app.application.orchestration.governed_sales_artifact_codecs import (
    context_packet_artifact_revision,
    governed_analytics_artifact_codecs,
)
from app.application.query_routing.route_plan_service import RoutePlanService
from app.application.execution.synthetic_planning_producer import (
    BuiltinSyntheticSalesProducer,
    synthetic_planning_artifact_codecs,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.execution_loop import ExecutionLoopReceiptV1, SafeToolObservationV1
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelopeV3
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.infrastructure.llm.model_runtime_scope import published_model_scope
from app.tests import test_goal_routing_service as routing_fixture
from app.tests.test_dynamic_analysis_model_loop import ResultDrivenFakeClient
from app.tests.test_execution_planning_model_runtime import _runtime
from app.tests.test_governed_analytics_execution_v2 import _fixture
from app.tests.test_network_mode_context import configured as shared_configured
from app.tests.test_network_mode_context import harness as shared_harness
from app.tests.test_synthetic_planning_audit import _capture
from app.tests.test_v2_lf_sales_projection import _candidate, _registries, _routing

configured = shared_configured
harness = shared_harness


def test_one_chat_request_runs_dynamic_planner_then_rejects_synthetic_evidence(
    configured,
    monkeypatch,
):
    client = ResultDrivenFakeClient()
    model = _runtime(configured, monkeypatch, observed=False, client=client)
    clock, context = model.synthetic.clock, model.runtime.context
    monkeypatch.setattr(routing_fixture, "NOW", clock())
    query = "分析2025年全年的销售额情况"
    base = routing_fixture._envelope(query)
    envelope = QueryEnvelopeV3(
        **(
            base.model_dump(exclude={"schema_version"})
            | {
                "request_context": base.request_context.model_copy(
                    update={
                        "request_id": context.request_id,
                        "trace_id": context.trace_id,
                        "received_at": clock(),
                    }
                ),
                "actor_context": base.actor_context.model_copy(
                    update={
                        "actor_id": context.actor_id,
                        "auth_session_id": context.auth_session_id,
                        "authorization_revision": context.authorization_revision,
                    }
                ),
                "conversation_context": base.conversation_context.model_copy(
                    update={
                        "conversation_session_id": context.conversation_session_id,
                    }
                ),
                "runtime_snapshot": configured.runtime,
                "network_context": context,
            }
        )
    )
    packet = routing_fixture._packet(query)
    packet = packet.model_copy(
        update={
            "envelope": packet.envelope.model_copy(
                update={
                    "request_id": context.request_id,
                    "session_id": context.conversation_session_id,
                    "release_id": context.release_id,
                }
            )
        }
    )
    planner = RoutePlanService(
        goal_routing=_routing(_candidate(query)),
        validator=RoutePlanValidator(_registries()[0]),
        clarification=None,
        pending_enabled=False,
        clock=clock,
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
    )
    planned = planner.plan(packet=packet, envelope=envelope)
    assert planned.plan.disposition == "proceed"
    _, closure, *_ = _fixture(monkeypatch, "sales_amount_total_by_month")
    artifacts = RequestScopedArtifactResolver(
        (*governed_analytics_artifact_codecs(), *synthetic_planning_artifact_codecs()),
        clock=clock,
    )
    admitted, sources, loops, completed, oracle_calls, purposes = [], [], [], [], [], []

    def authorize():
        configured.network.resolve_context(
            configured.current,
            configured.auth.session_id,
            configured.runtime,
            session_id=context.conversation_session_id,
            request_id=context.request_id,
            trace_id=context.trace_id,
            contract_version="network-policy.v1",
            answer_method=context.answer_method,
            expected_binding_revision=context.network_binding_revision,
        )

    def scope_factory(root, anchor, bound):
        assert root.execution_input_id != model.synthetic.root_input.execution_input_id
        assert root.query_envelope_ref == _query_envelope_ref(envelope)
        assert root.scope_grant == planned.grant
        producer = BuiltinSyntheticSalesProducer(bound, anchor, scenario="drop", clock=clock)
        scope = ExecutionPlanningModelScope(
            producer=producer,
            root_input=root,
            context=context,
            max_call_seconds=30,
            now=clock,
        )
        sources.append(SimpleNamespace(root=root, anchor=anchor, artifacts=bound, scope=scope))
        return scope

    route_request = planned.plan.request_ref
    request_ref = RequestRef(
        request_id=route_request.request_id,
        trace_id=route_request.trace_id,
        agent_run_id=packet.envelope.agent_run_id,
        actor_id=envelope.actor_context.actor_id,
        workspace=planned.grant.workspace,
        query_envelope_hash=route_request.query_envelope_hash,
        context_packet_id=route_request.context_packet_id,
        context_packet_revision=context_packet_artifact_revision(
            route_request.context_packet_revision
        ),
    )
    binding = ExecutionPlanningRequestBinding(
        request_ref=request_ref,
        query_envelope_ref=_query_envelope_ref(envelope),
        scope_grant_ref=planned.grant.to_execution_ref(),
        context=context,
        scope_factory=scope_factory,
        authorize=authorize,
        now=clock,
    )

    async def oracle_bomb(*args, **kwargs):
        oracle_calls.append((args, kwargs))
        raise AssertionError("the original Oracle runtime must never run")

    def factory(**kwargs):
        loop = _build_governed_dynamic_loop(**kwargs)
        assert loop._budget is loop._planner._budget is kwargs["budget"]
        loops.append(loop)
        original_run = loop.run

        async def record(*, cancellation):
            outcome = await original_run(cancellation=cancellation)
            bound = kwargs["artifacts"]
            batches = tuple(
                bound.resolve(
                    step.batch_ref,
                    expected_kind="execution-result-batch.v2",
                    expected_type=ExecutionResultBatchV2,
                )
                for step in outcome.receipt.steps
            )
            observations = tuple(
                bound.resolve(
                    VersionedArtifactRefV1.model_validate(item["observation_ref"]),
                    expected_kind="safe-tool-observation.v1",
                    expected_type=SafeToolObservationV1,
                )
                for item in client.inputs[-1]["observations"]
            )
            completed.append((outcome, batches, observations))
            return outcome

        monkeypatch.setattr(loop, "run", record)
        return loop

    def admission(**kwargs):
        admitted.append(kwargs)
        return _require_dynamic_planning_request(**kwargs)

    def resolve(purpose, evidence):
        purposes.append(purpose)
        assert purpose == "analysis_planning" and evidence is None
        return model.runtime.resolve(purpose, evidence)

    runtime = CurrentFiveLayerRuntime(
        nodes=(),
        artifacts=artifacts,
        artifacts_v4=artifacts,
        clock=clock,
        nodes_v4=(
            GovernedAnalyticsExecutionNodeV4(
                runtime=SimpleNamespace(execute_v2=oracle_bomb),
                clock=clock,
                dynamic_execution_enabled=True,
                dynamic_loop_factory=factory,
            ),
            GovernedAnalyticsEvidenceNodeV4(
                analysis_budget=AnalysisBudget(
                    max_claims=24,
                    max_comparison_cells=128,
                    max_output_tokens=2048,
                    max_duration_ms=5000,
                )
            ),
        ),
    )
    primary = GovernedAnalyticsChatPrimary(
        runtime=runtime,
        artifacts=artifacts,
        clock=clock,
        closure_provider=SimpleNamespace(resolve=lambda **kwargs: closure),
        dynamic_execution_enabled=True,
        dynamic_request_admission=admission,
    )
    captured = _capture(configured, monkeypatch)
    with execution_planning_request_binding(binding), published_model_scope(resolve):
        # Execution rejects NA during source sealing, before it can become formal Evidence.
        with pytest.raises(ValueError, match="watermark must be known"):
            asyncio.run(
                primary.run(
                    query_envelope=envelope,
                    context_packet=packet,
                    route_plan=planned.plan,
                    grant=planned.grant,
                )
            )

    assert len(admitted) == len(sources) == len(loops) == len(completed) == 1
    outcome, batches, observations = completed[0]
    assert outcome.receipt.stop_reason == "completed"
    assert len(batches) == outcome.receipt.budget.execution.total_calls == 2
    assert sum(batch.budget_usage.used_calls for batch in batches) == 2
    assert outcome.receipt.budget.model_steps_used == len(client.calls) == 3
    assert purposes == ["analysis_planning"] * 3
    assert [len(value["observations"]) for value in client.inputs] == [0, 1, 2]
    assert [batch.results[0].payload.observations[0].period_start.month for batch in batches] == [
        10,
        9,
    ]
    for batch, observation in zip(batches, observations, strict=True):
        result = batch.results[0]
        assert result.freshness.status == "not_applicable"
        assert observation.result_ref == result.to_ref()
        assert batch.request_ref == request_ref
        assert batch.scope_grant_ref == binding.scope_grant_ref
        assert batch.runtime_lineage_ref == sources[0].root.runtime_lineage
    assert sources[0].anchor.request_ref.query_envelope_hash == canonical_sha256(envelope)
    assert len(captured) == 6 and all(decision.outcome == "allow" for _, decision in captured)
    assert all(
        call.context == context
        and call.synthetic_planning.input.request_ref_hash == canonical_sha256(request_ref)
        and call.synthetic_planning.input.scope_grant_hash
        == canonical_sha256(binding.scope_grant_ref)
        for call, _ in captured
    )
    assert oracle_calls == [] and configured.source_reads == 0
    with pytest.raises(ArtifactNotFound):
        sources[0].artifacts.resolve(
            outcome.receipt_ref,
            expected_kind="execution-loop-receipt.v1",
            expected_type=ExecutionLoopReceiptV1,
        )
    assert current_execution_planning_request_binding() is None
    assert current_execution_planning_scope() is None
