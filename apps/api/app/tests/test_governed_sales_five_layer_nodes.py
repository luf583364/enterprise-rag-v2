from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    ArtifactIntegrityError,
    RequestScopedArtifactResolver,
)
from app.application.execution.execution_control_context import ExecutionControlContextV2
from app.application.execution.governed_monthly_sales_execution import (
    GovernedMonthlySalesExecutionInputV1,
)
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.application.orchestration.governed_sales_five_layer_nodes import (
    GovernedSalesAnalysisNode,
    GovernedSalesDeliveryNode,
    GovernedSalesEvidenceNode,
    GovernedSalesExecutionNode,
    GovernedSalesSeedIngress,
    _require_analysis_citation_closure,
)
from app.application.orchestration.governed_sales_artifact_codecs import (
    ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
    CONTEXT_PACKET_ARTIFACT_KIND,
    EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
    EXECUTION_INPUT_ARTIFACT_KIND,
    EXECUTION_PLAN_ARTIFACT_KIND,
    QUERY_ENVELOPE_ARTIFACT_KIND,
    ROUTE_PLAN_ARTIFACT_KIND,
    governed_sales_artifact_codecs,
)
from app.application.orchestration.governed_sales_runtime_artifacts import (
    GovernedP0SalesRuntimeArtifactBundleV1,
    build_p0_sales_analytics_catalog,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.delivery_v2 import DeliveryPlanResultV2
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result_v2 import (
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    derive_batch_status_v2,
    summarize_content_v2,
    summarize_failures_v2,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.state_v3 import (
    EXECUTION_PLAN_V1_SCHEMA_VERSION,
    AgentRunStateV3,
    apply_state_patch_v3,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.tests.test_governed_sales_artifact_codecs import _seed_artifacts
from app.tests.test_governed_sales_analysis import _coordinator
from app.tests.test_governed_monthly_sales_execution import _compiled
from app.tests.test_governed_sales_evidence_pipeline import _batch, _run
from app.tests.test_governed_sales_runtime_artifacts import _quality_gate


class _RecordingStore:
    def __init__(self) -> None:
        self.entries: dict[tuple[str, str, int], tuple[str, object, VersionedArtifactRefV1]] = {}
        self.put_log: list[tuple[str, str]] = []
        self.resolve_log: list[tuple[str, str]] = []
        self.fail_kind: str | None = None

    def bind_v3(self, access: ArtifactAccessContextV3):
        return _BoundStore(self, access)


def test_analysis_citation_mismatch_fails_before_delivery() -> None:
    first_input, first_plan, first_batch = _batch()
    first = _run(first_input, first_plan, first_batch)
    coordinator, _ = _coordinator()
    output = coordinator.analyze(
        first.analysis_input,
        produced_at=first.analysis_input.handoff_at,
    )
    other_input = _compiled(
        period_start=date(2022, 7, 1),
        period_end_exclusive=date(2022, 8, 1),
    )
    other_input, other_plan, other_batch = _batch(compiled=other_input)
    other = _run(other_input, other_plan, other_batch)

    with pytest.raises(ValueError, match="citation catalog"):
        _require_analysis_citation_closure(output, other.citation_catalog)


class _BoundStore:
    def __init__(self, store: _RecordingStore, access: ArtifactAccessContextV3) -> None:
        self._store = store
        self._access = access
        self._stage = access.stage

    def put(self, artifact_kind: str, artifact) -> VersionedArtifactRefV1:
        if self._store.fail_kind == artifact_kind:
            raise ArtifactIntegrityError("injected artifact store failure")
        ref = _artifact_ref(artifact, self._access)
        key = (ref.artifact_schema_version, ref.artifact_id, ref.revision)
        previous = self._store.entries.get(key)
        if previous is not None and (previous[0] != artifact_kind or previous[2] != ref):
            raise ArtifactIntegrityError("artifact identity was reused with different content")
        self._store.entries[key] = (artifact_kind, artifact, ref)
        self._store.put_log.append((self._stage, artifact_kind))
        return ref

    def resolve(self, ref, *, expected_kind: str, expected_type):
        key = (ref.artifact_schema_version, ref.artifact_id, ref.revision)
        kind, artifact, stored_ref = self._store.entries[key]
        if ref != stored_ref:
            raise ArtifactIntegrityError("artifact ref/hash mismatch")
        if kind != expected_kind or type(artifact) is not expected_type:
            raise ArtifactIntegrityError("artifact kind/type mismatch")
        self._store.resolve_log.append((self._stage, expected_kind))
        return expected_type.model_validate(artifact.model_dump())


class _RecordingRuntime:
    def __init__(self) -> None:
        self.call_count = 0
        self.cancellations: list[ExecutionCancellation | None] = []

    async def execute_v2(
        self,
        plan,
        context,
        options,
        node_inputs,
        runtime_lineage_ref,
        *,
        cancellation=None,
    ) -> ExecutionResultBatchV2:
        self.call_count += 1
        self.cancellations.append(cancellation)
        execution_input = node_inputs[plan.nodes[0].node_id]
        _, _, base = _batch(compiled=execution_input, plan=plan)
        request_ref = context.control.binding.request_ref
        plan_ref = context.control.binding.plan_ref
        envelope = ToolResultEnvelopeV2.model_validate(
            {
                **base.results[0].model_dump(),
                "idempotency_key": f"{options.idempotency_key}:{plan.nodes[0].node_id}:attempt-1",
                "request_ref": request_ref.model_dump(),
                "plan_ref": plan_ref.model_dump(),
                "node_ref": {
                    **base.results[0].node_ref.model_dump(),
                    "node_id": plan.nodes[0].node_id,
                    "execution_round": options.execution_round,
                    "superstep": options.superstep,
                },
                "runtime_lineage_ref": runtime_lineage_ref.model_dump(),
            }
        )
        return ExecutionResultBatchV2.model_validate(
            {
                **base.model_dump(),
                "batch_id": f"batch:governed-sales:{canonical_sha256(options)[:24]}",
                "idempotency_key": options.idempotency_key,
                "request_ref": request_ref.model_dump(),
                "plan_ref": plan_ref.model_dump(),
                "runtime_lineage_ref": runtime_lineage_ref.model_dump(),
                "execution_round": options.execution_round,
                "superstep": options.superstep,
                "results": (envelope.model_dump(),),
                "budget_usage": {
                    **base.budget_usage.model_dump(),
                    "max_calls": plan.max_calls,
                    "max_elapsed_ms": plan.max_elapsed_ms,
                    "elapsed_ms": min(base.budget_usage.elapsed_ms, plan.max_elapsed_ms),
                },
            }
        )

    async def execute(self, *args, **kwargs):  # pragma: no cover - V1 must not be used
        raise AssertionError("V1 runtime path must not be used")

    def release(self, agent_run_id: str) -> None:  # pragma: no cover - macro runtime owns release
        raise AssertionError(agent_run_id)


class _ToolTimeoutRuntime(_RecordingRuntime):
    async def execute_v2(self, *args, cancellation=None, **kwargs) -> ExecutionResultBatchV2:
        batch = await super().execute_v2(
            *args,
            cancellation=cancellation,
            **kwargs,
        )
        assert cancellation is not None
        cancellation.cancel("TOOL_TIMEOUT")
        return batch


class _TerminalResultRuntime(_RecordingRuntime):
    def __init__(self, status: str, *, cancellation_reason: str | None = None) -> None:
        super().__init__()
        self._status = status
        self._cancellation_reason = cancellation_reason

    async def execute_v2(self, *args, cancellation=None, **kwargs) -> ExecutionResultBatchV2:
        batch = await super().execute_v2(
            *args,
            cancellation=cancellation,
            **kwargs,
        )
        if self._cancellation_reason is not None:
            assert cancellation is not None
            cancellation.cancel(self._cancellation_reason)
        successful = batch.results[0]
        error_code = f"PROVIDER_{self._status.upper()}"
        result = ToolResultEnvelopeV2.model_validate(
            {
                **successful.model_dump(),
                "status": self._status,
                "payload_descriptor": {
                    "payload_kind": successful.payload_descriptor.payload_kind,
                    "storage_mode": "none",
                    "data_classification": (successful.payload_descriptor.data_classification),
                    "item_count": 0,
                    "content_hash": canonical_sha256(None),
                },
                "payload": None,
                "execution_metrics": {
                    **successful.execution_metrics.model_dump(),
                    "cancellation_observed": self._status == "cancelled",
                },
                "error": {
                    "code": error_code,
                    "message_key": f"provider.{self._status}",
                    "retryable": False,
                },
            }
        )
        results = (result,)
        return ExecutionResultBatchV2.model_validate(
            {
                **batch.model_dump(),
                "status": derive_batch_status_v2(results),
                "results": tuple(item.model_dump() for item in results),
                "failure_summary": summarize_failures_v2(results).model_dump(),
                "content_summary": summarize_content_v2(results).model_dump(),
            }
        )


class _NotReadyAnalysis:
    def analyze(self, analysis_input, *, produced_at):
        return AnalysisOutputEnvelopeV2.create(
            analysis_output_id="analysis-output:not-ready",
            revision=1,
            request_ref=analysis_input.request_ref,
            plan_ref=analysis_input.plan_ref,
            scope_grant_ref=analysis_input.scope_grant_ref,
            runtime_ref=analysis_input.runtime_lineage_ref,
            outcome="not_ready",
            reason_codes=("ANALYSIS_EVIDENCE_DELTA_REQUIRED",),
            produced_at=produced_at,
        )


class _NotDeliverable:
    def deliver(self, *args, **kwargs):
        return (
            DeliveryPlanResultV2.create(
                result_id="delivery-result:not-deliverable",
                outcome="not_deliverable",
                reason_codes=("DELIVERY_ANALYSIS_OUTPUT_NOT_READY",),
            ),
            None,
            None,
        )


def _artifact_ref(artifact, access: ArtifactAccessContextV3) -> VersionedArtifactRefV1:
    if isinstance(artifact, QueryEnvelope):
        if (
            artifact.request_context.request_id != access.request_ref.request_id
            or artifact.request_context.trace_id != access.request_ref.trace_id
            or artifact.actor_context.actor_id != access.request_ref.actor_id
            or artifact.workspace_preference != access.request_ref.workspace
            or canonical_sha256(artifact) != access.request_ref.query_envelope_hash
        ):
            raise ArtifactIntegrityError("QueryEnvelope authority/hash mismatch")
        return VersionedArtifactRefV1(
            artifact_id=access.request_ref.request_id,
            artifact_schema_version=artifact.schema_version,
            revision=1,
            artifact_hash=canonical_sha256(artifact),
        )
    if isinstance(artifact, ContextPacket):
        if (
            artifact.context_packet_id != access.request_ref.context_packet_id
            or artifact.envelope.request_id != access.request_ref.request_id
            or artifact.envelope.agent_run_id != access.request_ref.agent_run_id
        ):
            raise ArtifactIntegrityError("ContextPacket authority mismatch")
        return VersionedArtifactRefV1(
            artifact_id=artifact.context_packet_id,
            artifact_schema_version="context-packet.v1",
            revision=access.request_ref.context_packet_revision,
            artifact_hash=canonical_sha256(artifact),
        )
    if isinstance(artifact, RoutePlan):
        return VersionedArtifactRefV1(
            artifact_id=artifact.route_plan_id,
            artifact_schema_version=artifact.schema_version,
            revision=artifact.revision,
            artifact_hash=canonical_sha256(artifact),
        )
    if isinstance(artifact, ExecutionPlan):
        return VersionedArtifactRefV1(
            artifact_id=artifact.execution_id,
            artifact_schema_version=EXECUTION_PLAN_V1_SCHEMA_VERSION,
            revision=artifact.revision,
            artifact_hash=canonical_sha256(artifact),
        )
    if isinstance(artifact, ExecutionResultBatchV2):
        return VersionedArtifactRefV1(
            artifact_id=artifact.batch_id,
            artifact_schema_version=artifact.schema_version,
            revision=artifact.revision,
            artifact_hash=artifact.batch_hash,
        )
    return VersionedArtifactRefV1.model_validate(
        artifact.to_ref().model_dump(mode="python", round_trip=True)
    )


def _seed_case_inputs():
    seed_artifacts, request_ref = _seed_artifacts()
    query_envelope = seed_artifacts[QUERY_ENVELOPE_ARTIFACT_KIND]
    context_packet = seed_artifacts[CONTEXT_PACKET_ARTIFACT_KIND]
    route = seed_artifacts[ROUTE_PLAN_ARTIFACT_KIND]
    directive_decision = seed_artifacts[ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND]
    directive = seed_artifacts[ANALYSIS_DIRECTIVE_ARTIFACT_KIND]
    compiled = seed_artifacts[EXECUTION_INPUT_ARTIFACT_KIND]
    quality_gate = _quality_gate(compiled.data_profile)
    catalog = build_p0_sales_analytics_catalog(
        profile=compiled.data_profile,
        grant=compiled.scope_grant,
    )
    bundle = GovernedP0SalesRuntimeArtifactBundleV1(
        data_profile=compiled.data_profile,
        source_binding=compiled.source_binding,
        scope_grant=compiled.scope_grant,
        row_policy=compiled.row_policy,
        field_policy=compiled.field_policy,
        data_quality_gate=quality_gate,
        resolved_policies=compiled.resolved_policies,
        catalog=catalog,
    )
    access = ArtifactAccessContextV3(
        request_ref=request_ref,
        scope_grant_ref=compiled.scope_grant.to_execution_ref(),
        runtime_lineage_ref=compiled.runtime_lineage,
        stage="execution",
    )
    return (
        request_ref,
        query_envelope,
        context_packet,
        route,
        directive_decision,
        directive,
        bundle,
        access,
    )


def _create_state(*, store: _RecordingStore | None = None):
    (
        request_ref,
        query_envelope,
        context_packet,
        route,
        directive_decision,
        directive,
        bundle,
        access,
    ) = _seed_case_inputs()
    store = store or _RecordingStore()
    state = GovernedSalesSeedIngress().create_state(
        state_id="state:governed-sales-nodes",
        request_ref=request_ref,
        query_envelope=query_envelope,
        context_packet=context_packet,
        route_plan=route,
        directive_decision=directive_decision,
        directive=directive,
        runtime_lineage_ref=access.runtime_lineage_ref,
        profile_ref=bundle.data_profile.to_ref(),
        data_quality_gate_ref=bundle.data_quality_gate.to_ref(),
        runtime_artifacts=bundle,
        artifacts=store.bind_v3(access),
        created_at=bundle.scope_grant.issued_at + timedelta(seconds=1),
    )
    return state, store, bundle


_USE_VALID = object()


def _create_state_from_inputs(
    *,
    query_envelope: QueryEnvelope | object = _USE_VALID,
    context_packet: ContextPacket | object = _USE_VALID,
    store: _RecordingStore | None = None,
) -> AgentRunStateV3:
    (
        request_ref,
        valid_query_envelope,
        valid_context_packet,
        route,
        directive_decision,
        directive,
        bundle,
        access,
    ) = _seed_case_inputs()
    return GovernedSalesSeedIngress().create_state(
        state_id="state:governed-sales-seed-negative",
        request_ref=request_ref,
        query_envelope=(valid_query_envelope if query_envelope is _USE_VALID else query_envelope),  # type: ignore[arg-type]
        context_packet=(valid_context_packet if context_packet is _USE_VALID else context_packet),  # type: ignore[arg-type]
        route_plan=route,
        directive_decision=directive_decision,
        directive=directive,
        runtime_lineage_ref=access.runtime_lineage_ref,
        profile_ref=bundle.data_profile.to_ref(),
        data_quality_gate_ref=bundle.data_quality_gate.to_ref(),
        runtime_artifacts=bundle,
        artifacts=(store or _RecordingStore()).bind_v3(access),
        created_at=bundle.scope_grant.issued_at + timedelta(seconds=1),
    )


def _case():
    return _create_state()


def _bound(store: _RecordingStore, state: AgentRunStateV3, stage: str):
    return store.bind_v3(
        ArtifactAccessContextV3(
            request_ref=state.request_ref,
            scope_grant_ref=state.scope_grant_ref,
            runtime_lineage_ref=state.runtime_lineage_ref,
            stage=stage,
        )
    )


def _delivery_request(state: AgentRunStateV3, bundle) -> DeliveryRequestV1:
    return DeliveryRequestV1(
        delivery_request_id="delivery-request:governed-sales-nodes",
        request_ref=state.request_ref,
        surface="report_preview",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        max_inline_rows=200,
        requested_at=bundle.scope_grant.issued_at + timedelta(seconds=40),
    )


@pytest.mark.anyio
async def test_four_nodes_resume_from_checkpoints_and_freeze_one_closed_delivery() -> None:
    state, store, bundle = _case()
    runtime = _RecordingRuntime()
    cancellation = ExecutionCancellation()

    execution = GovernedSalesExecutionNode(runtime=runtime, runtime_artifacts=bundle)
    patch = await execution.run(
        state,
        _bound(store, state, "execution"),
        cancellation=cancellation,
    )
    assert patch.lifecycle == "executing"
    assert runtime.call_count == 0
    state = apply_state_patch_v3(state, patch)
    assert {
        state.execution_plan_ref.revision,
        state.execution_input_ref.revision,
        state.execution_control_context_ref.revision,
    } == {1}

    # A reconstructed adapter resumes only the executing branch.
    execution = GovernedSalesExecutionNode(runtime=runtime, runtime_artifacts=bundle)
    patch = await execution.run(
        state,
        _bound(store, state, "execution"),
        cancellation=cancellation,
    )
    state = apply_state_patch_v3(state, patch)
    assert state.lifecycle == "execution_ready"
    assert runtime.call_count == 1
    assert runtime.cancellations == [cancellation]

    evidence = GovernedSalesEvidenceNode(
        analysis_budget=AnalysisBudget(
            max_claims=24,
            max_comparison_cells=128,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        )
    )
    state = apply_state_patch_v3(
        state,
        await evidence.run(
            state,
            _bound(store, state, "evidence"),
            cancellation=cancellation,
        ),
    )
    assert state.lifecycle == "evidence_processing"
    state = apply_state_patch_v3(
        state,
        await GovernedSalesEvidenceNode(
            analysis_budget=evidence._analysis_budget,
        ).run(
            state,
            _bound(store, state, "evidence"),
            cancellation=cancellation,
        ),
    )
    assert state.lifecycle == "evidence_ready_limited"
    assert state.next_action.action == "run_analysis_limited"
    assert state.delta_requirement_ref is None

    coordinator, verifier = _coordinator()
    analysis = GovernedSalesAnalysisNode(coordinator=coordinator)
    state = apply_state_patch_v3(
        state,
        await analysis.run(
            state,
            _bound(store, state, "analysis"),
            cancellation=cancellation,
        ),
    )
    assert state.lifecycle == "analyzing"
    state = apply_state_patch_v3(
        state,
        await GovernedSalesAnalysisNode(coordinator=coordinator).run(
            state,
            _bound(store, state, "analysis"),
            cancellation=cancellation,
        ),
    )
    assert state.lifecycle == "analysis_ready_limited"
    assert verifier.call_count == 1

    delivery = GovernedSalesDeliveryNode(
        coordinator=GovernedSalesDeliveryCoordinator(),
        delivery_request=_delivery_request(state, bundle),
    )
    state = apply_state_patch_v3(
        state,
        await delivery.run(
            state,
            _bound(store, state, "delivery"),
            cancellation=cancellation,
        ),
    )
    assert state.lifecycle == "delivery_planning"
    state = apply_state_patch_v3(
        state,
        await GovernedSalesDeliveryNode(
            coordinator=GovernedSalesDeliveryCoordinator(),
            delivery_request=_delivery_request(state, bundle),
        ).run(
            state,
            _bound(store, state, "delivery"),
            cancellation=cancellation,
        ),
    )
    assert state.lifecycle == "delivery_ready_degraded"
    assert state.delivery_plan_ref is not None
    assert state.answer_view_ref is not None
    assert state.report_snapshot_ref is not None
    assert runtime.call_count == 1  # Evidence/Analysis/Delivery performed no source IO.

    report = _bound(store, state, "delivery").resolve(
        state.report_snapshot_ref,
        expected_kind=state.report_snapshot_ref.artifact_schema_version,
        expected_type=type(
            store.entries[
                (
                    state.report_snapshot_ref.artifact_schema_version,
                    state.report_snapshot_ref.artifact_id,
                    state.report_snapshot_ref.revision,
                )
            ][1]
        ),
    )
    assert report.citation_catalog_ref == state.citation_catalog_ref
    assert report.frozen_at == _delivery_request(state, bundle).requested_at


def test_seed_stores_full_routing_artifacts_and_rejects_inexact_profile_or_hash() -> None:
    state, store, bundle = _case()
    assert [kind for _, kind in store.put_log] == [
        QUERY_ENVELOPE_ARTIFACT_KIND,
        CONTEXT_PACKET_ARTIFACT_KIND,
        ROUTE_PLAN_ARTIFACT_KIND,
        ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
        ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
    ]
    forged = state.route_plan_ref.model_copy(update={"artifact_hash": "0" * 64})
    with pytest.raises(ArtifactIntegrityError, match="hash"):
        _bound(store, state, "execution").resolve(
            forged,
            expected_kind=ROUTE_PLAN_ARTIFACT_KIND,
            expected_type=RoutePlan,
        )

    route = _bound(store, state, "execution").resolve(
        state.route_plan_ref,
        expected_kind=ROUTE_PLAN_ARTIFACT_KIND,
        expected_type=RoutePlan,
    )
    sidecar_decision = store.entries[
        (
            state.analysis_directive_decision_ref.artifact_schema_version,
            state.analysis_directive_decision_ref.artifact_id,
            state.analysis_directive_decision_ref.revision,
        )
    ][1]
    sidecar_directive = store.entries[
        (
            state.analysis_directive_ref.artifact_schema_version,
            state.analysis_directive_ref.artifact_id,
            state.analysis_directive_ref.revision,
        )
    ][1]
    (
        request,
        query_envelope,
        context_packet,
        _,
        _,
        _,
        _,
        _,
    ) = _seed_case_inputs()
    with pytest.raises(ValueError, match="DataProfile"):
        GovernedSalesSeedIngress().create_state(
            state_id="state:wrong-profile",
            request_ref=request,
            query_envelope=query_envelope,
            context_packet=context_packet,
            route_plan=route,
            directive_decision=sidecar_decision,
            directive=sidecar_directive,
            runtime_lineage_ref=state.runtime_lineage_ref,
            profile_ref=bundle.data_profile.to_ref().model_copy(update={"artifact_hash": "0" * 64}),
            data_quality_gate_ref=bundle.data_quality_gate.to_ref(),
            runtime_artifacts=bundle,
            artifacts=_bound(store, state, "execution"),
            created_at=bundle.scope_grant.issued_at + timedelta(seconds=1),
        )


def test_seed_rejects_missing_or_foreign_query_and_context_artifacts() -> None:
    _, query_envelope, context_packet, *_ = _seed_case_inputs()
    foreign_query = query_envelope.model_copy(
        update={
            "actor_context": query_envelope.actor_context.model_copy(
                update={"actor_id": "actor:foreign"}
            )
        }
    )
    foreign_context = context_packet.model_copy(update={"context_packet_id": "context:foreign"})

    with pytest.raises(TypeError, match="full QueryEnvelope"):
        _create_state_from_inputs(query_envelope=None)
    with pytest.raises(TypeError, match="full ContextPacket"):
        _create_state_from_inputs(context_packet=None)
    with pytest.raises(ArtifactIntegrityError, match="QueryEnvelope"):
        _create_state_from_inputs(query_envelope=foreign_query)
    with pytest.raises(ArtifactIntegrityError, match="ContextPacket"):
        _create_state_from_inputs(context_packet=foreign_context)


def test_seed_store_failure_never_returns_state_or_stores_routing_artifacts() -> None:
    store = _RecordingStore()
    store.fail_kind = CONTEXT_PACKET_ARTIFACT_KIND

    with pytest.raises(ArtifactIntegrityError, match="store failure"):
        _create_state_from_inputs(store=store)

    assert [kind for _, kind in store.put_log] == [QUERY_ENVELOPE_ARTIFACT_KIND]
    assert not {
        ROUTE_PLAN_ARTIFACT_KIND,
        ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
        ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
    } & {kind for _, kind in store.put_log}


@pytest.mark.anyio
async def test_real_resolver_seed_roundtrip_compile_and_execute_once_with_same_token() -> None:
    (
        request_ref,
        query_envelope,
        context_packet,
        route,
        directive_decision,
        directive,
        bundle,
        access,
    ) = _seed_case_inputs()
    now = bundle.scope_grant.issued_at + timedelta(seconds=1)
    resolver = RequestScopedArtifactResolver(
        governed_sales_artifact_codecs(),
        clock=lambda: now,
    )
    bound = resolver.bind_v3(access)
    state = GovernedSalesSeedIngress().create_state(
        state_id="state:governed-sales-real-resolver",
        request_ref=request_ref,
        query_envelope=query_envelope,
        context_packet=context_packet,
        route_plan=route,
        directive_decision=directive_decision,
        directive=directive,
        runtime_lineage_ref=access.runtime_lineage_ref,
        profile_ref=bundle.data_profile.to_ref(),
        data_quality_gate_ref=bundle.data_quality_gate.to_ref(),
        runtime_artifacts=bundle,
        artifacts=bound,
        created_at=now,
    )

    state = AgentRunStateV3.model_validate_json(state.model_dump_json())
    assert (
        bound.resolve(
            state.query_envelope_ref,
            expected_kind=QUERY_ENVELOPE_ARTIFACT_KIND,
            expected_type=QueryEnvelope,
        )
        == query_envelope
    )
    assert (
        bound.resolve(
            state.context_packet_ref,
            expected_kind=CONTEXT_PACKET_ARTIFACT_KIND,
            expected_type=ContextPacket,
        )
        == context_packet
    )

    runtime = _RecordingRuntime()
    cancellation = ExecutionCancellation()
    execution = GovernedSalesExecutionNode(runtime=runtime, runtime_artifacts=bundle)
    state = apply_state_patch_v3(
        state,
        await execution.run(state, bound, cancellation=cancellation),
    )
    assert state.lifecycle == "executing"
    assert runtime.call_count == 0
    assert (
        bound.resolve(
            state.execution_plan_ref,
            expected_kind=EXECUTION_PLAN_ARTIFACT_KIND,
            expected_type=ExecutionPlan,
        ).revision
        == 1
    )
    assert (
        bound.resolve(
            state.execution_input_ref,
            expected_kind=EXECUTION_INPUT_ARTIFACT_KIND,
            expected_type=GovernedMonthlySalesExecutionInputV1,
        ).to_ref()
        == state.execution_input_ref
    )
    execution_control = bound.resolve(
        state.execution_control_context_ref,
        expected_kind=EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
        expected_type=ExecutionControlContextV2,
    )
    assert execution_control.to_ref() == state.execution_control_context_ref
    assert execution_control.validated_at == state.updated_at

    state = AgentRunStateV3.model_validate_json(state.model_dump_json())
    state = apply_state_patch_v3(
        state,
        await execution.run(state, bound, cancellation=cancellation),
    )
    assert state.lifecycle == "execution_ready"
    assert runtime.call_count == 1
    assert runtime.cancellations == [cancellation]


@pytest.mark.anyio
async def test_analysis_not_ready_without_real_delta_closes_as_refused() -> None:
    state, store, bundle = _case()
    runtime = _RecordingRuntime()
    cancellation = ExecutionCancellation()
    execution = GovernedSalesExecutionNode(runtime=runtime, runtime_artifacts=bundle)
    for _ in range(2):
        state = apply_state_patch_v3(
            state,
            await execution.run(
                state,
                _bound(store, state, "execution"),
                cancellation=cancellation,
            ),
        )
    evidence = GovernedSalesEvidenceNode(
        analysis_budget=AnalysisBudget(
            max_claims=24,
            max_comparison_cells=128,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        )
    )
    for _ in range(2):
        state = apply_state_patch_v3(
            state,
            await evidence.run(
                state,
                _bound(store, state, "evidence"),
                cancellation=cancellation,
            ),
        )
    analysis = GovernedSalesAnalysisNode(coordinator=_NotReadyAnalysis())
    state = apply_state_patch_v3(
        state,
        await analysis.run(
            state,
            _bound(store, state, "analysis"),
            cancellation=cancellation,
        ),
    )
    state = apply_state_patch_v3(
        state,
        await analysis.run(
            state,
            _bound(store, state, "analysis"),
            cancellation=cancellation,
        ),
    )
    assert state.lifecycle == "refused"
    assert state.next_action.reason_code == "ANALYSIS_NOT_READY_NO_BOUNDED_DELTA"
    assert state.delta_requirement_ref is None
    assert state.analysis_output_ref is not None


@pytest.mark.anyio
async def test_delivery_not_deliverable_refuses_without_fake_view_or_report() -> None:
    state, store, bundle = _case()
    runtime = _RecordingRuntime()
    cancellation = ExecutionCancellation()
    nodes = [
        GovernedSalesExecutionNode(runtime=runtime, runtime_artifacts=bundle),
        GovernedSalesEvidenceNode(
            analysis_budget=AnalysisBudget(
                max_claims=24,
                max_comparison_cells=128,
                max_output_tokens=2_048,
                max_duration_ms=5_000,
            )
        ),
    ]
    for node, stage in (
        (nodes[0], "execution"),
        (nodes[0], "execution"),
        (nodes[1], "evidence"),
        (nodes[1], "evidence"),
    ):
        state = apply_state_patch_v3(
            state,
            await node.run(
                state,
                _bound(store, state, stage),
                cancellation=cancellation,
            ),
        )
    coordinator, _ = _coordinator()
    analysis = GovernedSalesAnalysisNode(coordinator=coordinator)
    for _ in range(2):
        state = apply_state_patch_v3(
            state,
            await analysis.run(
                state,
                _bound(store, state, "analysis"),
                cancellation=cancellation,
            ),
        )
    delivery = GovernedSalesDeliveryNode(
        coordinator=_NotDeliverable(),
        delivery_request=_delivery_request(state, bundle),
    )
    for _ in range(2):
        state = apply_state_patch_v3(
            state,
            await delivery.run(
                state,
                _bound(store, state, "delivery"),
                cancellation=cancellation,
            ),
        )
    assert state.lifecycle == "refused"
    assert state.next_action.reason_code == "GOVERNED_SALES_DELIVERY_NOT_DELIVERABLE"
    assert state.delivery_plan_ref is None
    assert state.answer_view_ref is None
    assert state.report_snapshot_ref is None


def test_application_declares_only_exact_non_fallback_artifact_kinds() -> None:
    assert (
        ROUTE_PLAN_ARTIFACT_KIND,
        ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
        ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
        EXECUTION_PLAN_ARTIFACT_KIND,
        EXECUTION_INPUT_ARTIFACT_KIND,
        EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
    ) == (
        "route-plan.v1",
        "analysis-directive-decision.v2",
        "analysis-directive.v2",
        "execution-plan.v1",
        "governed-monthly-sales-execution-input.v1",
        "execution-control-context.v2",
    )


@pytest.mark.anyio
async def test_tool_timeout_is_failed_and_never_continues_to_evidence() -> None:
    state, store, bundle = _case()
    runtime = _ToolTimeoutRuntime()
    cancellation = ExecutionCancellation()
    execution = GovernedSalesExecutionNode(runtime=runtime, runtime_artifacts=bundle)
    state = apply_state_patch_v3(
        state,
        await execution.run(
            state,
            _bound(store, state, "execution"),
            cancellation=cancellation,
        ),
    )
    state = apply_state_patch_v3(
        state,
        await execution.run(
            state,
            _bound(store, state, "execution"),
            cancellation=cancellation,
        ),
    )

    assert cancellation.reason_code == "TOOL_TIMEOUT"
    assert state.lifecycle == "failed"
    assert state.next_action.action == "fail"
    assert state.next_action.reason_code == "GOVERNED_SALES_TOOL_TIMEOUT"
    assert state.safe_errors[0].source_node == "execution"
    assert state.safe_errors[0].code == "GOVERNED_SALES_TOOL_TIMEOUT"
    assert state.evidence_bundle_ref is None
    assert runtime.call_count == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("provider_status", "expected_reason"),
    [
        ("failed", "GOVERNED_SALES_PROVIDER_FAILED"),
        ("cancelled", "GOVERNED_SALES_PROVIDER_CANCELLED"),
    ],
)
async def test_provider_failure_or_cancellation_is_terminal_before_evidence(
    provider_status: str,
    expected_reason: str,
) -> None:
    state, store, bundle = _case()
    runtime = _TerminalResultRuntime(provider_status)
    cancellation = ExecutionCancellation()
    execution = GovernedSalesExecutionNode(runtime=runtime, runtime_artifacts=bundle)
    for _ in range(2):
        state = apply_state_patch_v3(
            state,
            await execution.run(
                state,
                _bound(store, state, "execution"),
                cancellation=cancellation,
            ),
        )

    assert state.lifecycle == "failed"
    assert state.next_action.reason_code == expected_reason
    assert state.safe_errors[0].code == expected_reason
    assert state.evidence_bundle_ref is None
    assert cancellation.reason_code is None
    assert runtime.call_count == 1


@pytest.mark.anyio
async def test_execution_cancelled_is_left_for_the_macro_runtime_to_finalize() -> None:
    state, store, bundle = _case()
    runtime = _TerminalResultRuntime(
        "cancelled",
        cancellation_reason="EXECUTION_CANCELLED",
    )
    cancellation = ExecutionCancellation()
    execution = GovernedSalesExecutionNode(runtime=runtime, runtime_artifacts=bundle)
    state = apply_state_patch_v3(
        state,
        await execution.run(
            state,
            _bound(store, state, "execution"),
            cancellation=cancellation,
        ),
    )

    patch = await execution.run(
        state,
        _bound(store, state, "execution"),
        cancellation=cancellation,
    )

    assert cancellation.reason_code == "EXECUTION_CANCELLED"
    assert patch.lifecycle == "execution_ready"
    assert patch.append_safe_errors == ()
