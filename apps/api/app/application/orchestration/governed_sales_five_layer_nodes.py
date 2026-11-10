"""Five-layer node adapters for the governed P0 monthly-sales chain.

The adapters only coordinate already-approved contracts.  They do not own a
scheduler, resolver store, database connection, retry loop, citation mapping,
or presentation model.  Every full artifact is stored before its checkpoint
reference is returned.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timedelta

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.query_routing.analysis_directive_service import (
    validate_analysis_directive_v2_sidecar,
)
from app.application.orchestration.artifact_resolver import BoundArtifactResolverV3
from app.application.execution.execution_control_context import (
    ExecutionControlContextV2,
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.orchestration.five_layer_runtime import is_owner_run_cancellation_reason
from app.application.execution.governed_monthly_sales_execution import (
    GovernedMonthlySalesExecutionInputV1,
)
from app.application.analysis.governed_sales_analysis import GovernedSalesAnalysisCoordinator
from app.application.orchestration.governed_sales_artifact_codecs import (
    ANALYSIS_INPUT_ARTIFACT_KIND,
    ANALYSIS_OUTPUT_ARTIFACT_KIND,
    ANSWER_VIEW_ARTIFACT_KIND,
    CITATION_CATALOG_ARTIFACT_KIND,
    CONTEXT_PACKET_ARTIFACT_KIND,
    DELIVERY_PLAN_ARTIFACT_KIND,
    EVIDENCE_BUNDLE_ARTIFACT_KIND,
    EXECUTION_BATCH_ARTIFACT_KIND,
    EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
    EXECUTION_INPUT_ARTIFACT_KIND,
    EXECUTION_PLAN_ARTIFACT_KIND,
    QUERY_ENVELOPE_ARTIFACT_KIND,
    REPORT_SNAPSHOT_ARTIFACT_KIND,
    ROUTE_PLAN_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
)
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.application.evidence.governed_sales_evidence_pipeline import (
    build_governed_sales_evidence_pipeline,
)
from app.application.execution.governed_sales_execution_plan import (
    compile_governed_sales_execution_plan,
    route_time_scope_to_execution_bounds,
)
from app.application.orchestration.governed_sales_runtime_artifacts import (
    GovernedP0SalesRuntimeArtifactBundleV1,
)
from app.application.orchestration.orchestration_runtime import (
    ExecutionRunOptions,
    OrchestrationRuntimeV2,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.evidence_v2 import EvidenceCitationCatalogV2
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import AgentRunNextActionV2, SafeRunErrorV2
from app.domain.agent_run.state_v3 import (
    EXECUTION_PLAN_V1_SCHEMA_VERSION,
    AgentRunStatePatchV3,
    AgentRunStateV3,
)
from app.domain.agent_run.versioned_refs import (
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateRefV1
from app.domain.db.catalog import P0_SALES_MONTHLY_QUERY_ID
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveDecisionV2,
    AnalysisDirectiveV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION, QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan


class GovernedSalesSeedIngress:
    """Validate the exact Routing/control closure and create ``route_ready`` state."""

    def create_state(
        self,
        *,
        state_id: str,
        request_ref: RequestRef,
        query_envelope: QueryEnvelope,
        context_packet: ContextPacket,
        route_plan: RoutePlan,
        directive_decision: AnalysisDirectiveDecisionV2,
        directive: AnalysisDirectiveV2,
        runtime_lineage_ref: RuntimeLineageRefV1,
        profile_ref: VersionedArtifactRefV1,
        data_quality_gate_ref: SalesLogisticsDataQualityGateRefV1,
        runtime_artifacts: GovernedP0SalesRuntimeArtifactBundleV1,
        artifacts: BoundArtifactResolverV3,
        created_at: datetime,
    ) -> AgentRunStateV3:
        _require_aware(created_at, "seed created_at")
        if type(query_envelope) is not QueryEnvelope:
            raise TypeError("seed requires one full QueryEnvelope artifact")
        if type(context_packet) is not ContextPacket:
            raise TypeError("seed requires one full ContextPacket artifact")
        query_envelope_ref = artifacts.put(
            QUERY_ENVELOPE_ARTIFACT_KIND,
            query_envelope,
        )
        context_packet_ref = artifacts.put(
            CONTEXT_PACKET_ARTIFACT_KIND,
            context_packet,
        )
        _require_ref(
            query_envelope_ref,
            VersionedArtifactRefV1(
                artifact_id=request_ref.request_id,
                artifact_schema_version=QUERY_ENVELOPE_SCHEMA_VERSION,
                revision=1,
                artifact_hash=canonical_sha256(query_envelope),
            ),
            "QueryEnvelope",
        )
        _require_ref(
            context_packet_ref,
            VersionedArtifactRefV1(
                artifact_id=request_ref.context_packet_id,
                artifact_schema_version=CONTEXT_PACKET_ARTIFACT_KIND,
                revision=request_ref.context_packet_revision,
                artifact_hash=canonical_sha256(context_packet),
            ),
            "ContextPacket",
        )
        validate_analysis_directive_v2_sidecar(route_plan, directive_decision, directive)
        grant = runtime_artifacts.scope_grant
        if route_plan.disposition != "proceed" or directive_decision.outcome != "ready":
            raise ValueError("governed sales seed requires a ready Routing result")
        if (
            route_plan.request_ref.request_id != request_ref.request_id
            or route_plan.request_ref.trace_id != request_ref.trace_id
            or route_plan.request_ref.query_envelope_hash != request_ref.query_envelope_hash
            or route_plan.request_ref.context_packet_id != request_ref.context_packet_id
            or route_plan.request_ref.context_packet_revision != request_ref.context_packet_revision
        ):
            raise ValueError("seed RoutePlan request does not match the AgentRun request")
        if (
            grant.request_id != request_ref.request_id
            or grant.trace_id != request_ref.trace_id
            or grant.actor_id != request_ref.actor_id
            or grant.workspace != request_ref.workspace
            or route_plan.scope.authorized_scope_grant_ref != grant.to_ref()
        ):
            raise ValueError("seed ScopeGrant does not exactly close the Routing request")
        if not grant.issued_at <= created_at < grant.expires_at:
            raise ValueError("seed requires an active exact ScopeGrant")
        if query_envelope_ref.artifact_hash != request_ref.query_envelope_hash:
            raise ValueError("seed QueryEnvelope ref does not match request_ref")
        if runtime_artifacts.data_profile.to_ref() != profile_ref:
            raise ValueError("seed requires the exact DataProfile ref")
        if runtime_artifacts.data_quality_gate.to_ref() != data_quality_gate_ref:
            raise ValueError("seed requires the exact data-quality gate ref")
        if (
            runtime_lineage_ref.runtime_data_profile_refs != (profile_ref,)
            or runtime_lineage_ref.source_binding_versions
            != (runtime_artifacts.source_binding.binding_version,)
            or runtime_lineage_ref.capability_registry_version != grant.capability_registry_version
        ):
            raise ValueError("seed RuntimeLineage does not close profile/source/grant")

        route_ref = artifacts.put(ROUTE_PLAN_ARTIFACT_KIND, route_plan)
        decision_ref = artifacts.put(
            ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
            directive_decision,
        )
        directive_ref = artifacts.put(ANALYSIS_DIRECTIVE_ARTIFACT_KIND, directive)
        _require_ref(route_ref, _route_plan_ref(route_plan), "RoutePlan")
        _require_ref(decision_ref, _base_ref(directive_decision.to_ref()), "Directive decision")
        _require_ref(directive_ref, _base_ref(directive.to_ref()), "Directive")

        item = runtime_artifacts.catalog.resolve_analytics(P0_SALES_MONTHLY_QUERY_ID)
        return AgentRunStateV3(
            state_id=state_id,
            agent_run_id=request_ref.agent_run_id,
            revision=1,
            lifecycle="route_ready",
            request_ref=request_ref,
            query_envelope_ref=query_envelope_ref,
            context_packet_ref=context_packet_ref,
            route_plan_ref=route_ref,
            analysis_directive_decision_ref=decision_ref,
            analysis_directive_ref=directive_ref,
            scope_grant_ref=grant.to_execution_ref(),
            runtime_lineage_ref=runtime_lineage_ref,
            budget_state=ExecutionBudgetState(
                max_calls=1,
                used_calls=0,
                max_elapsed_ms=item.budget.timeout_ms,
                elapsed_ms=0,
            ),
            next_action=_next(
                "execute_plan", "GOVERNED_SALES_ROUTE_READY", route_plan.route_plan_id
            ),
            reason_codes=("GOVERNED_SALES_ROUTE_READY",),
            created_at=created_at,
            updated_at=created_at,
        )


class GovernedSalesExecutionNode:
    """Compile once in ``route_ready`` and execute once in ``executing``."""

    node_id = "execution"

    def __init__(
        self,
        *,
        runtime: OrchestrationRuntimeV2,
        runtime_artifacts: GovernedP0SalesRuntimeArtifactBundleV1,
    ) -> None:
        self._runtime = runtime
        self._runtime_artifacts = runtime_artifacts

    async def run(
        self,
        state: AgentRunStateV3,
        artifacts: BoundArtifactResolverV3,
        *,
        cancellation: ExecutionCancellation,
    ) -> AgentRunStatePatchV3:
        if state.lifecycle == "route_ready":
            return self._compile(state, artifacts)
        if state.lifecycle != "executing":
            raise ValueError("governed sales Execution node requires route_ready or executing")
        return await self._execute(state, artifacts, cancellation=cancellation)

    def _compile(
        self,
        state: AgentRunStateV3,
        artifacts: BoundArtifactResolverV3,
    ) -> AgentRunStatePatchV3:
        route = _resolve(artifacts, state.route_plan_ref, ROUTE_PLAN_ARTIFACT_KIND, RoutePlan)
        decision = _resolve(
            artifacts,
            state.analysis_directive_decision_ref,
            ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
            AnalysisDirectiveDecisionV2,
        )
        directive = _resolve(
            artifacts,
            state.analysis_directive_ref,
            ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
            AnalysisDirectiveV2,
        )
        _require_execution_bundle(state, self._runtime_artifacts)
        time_scope = route.scope.scope_intent.time_scope
        if time_scope is None:
            raise ValueError("governed sales RoutePlan requires an exact time scope")
        period_start, period_end_exclusive = route_time_scope_to_execution_bounds(
            time_scope,
            anchor_date=self._runtime_artifacts.source_reference_date,
        )
        identity = canonical_sha256(
            {
                "state_id": state.state_id,
                "route_plan_ref": state.route_plan_ref.model_dump(mode="json"),
                "directive_ref": state.analysis_directive_ref.model_dump(mode="json"),
                "runtime_lineage_hash": state.runtime_lineage_ref.lineage_hash,
            }
        )
        execution_input = self._runtime_artifacts.build_monthly_execution_input(
            execution_input_id=f"execution-input:governed-sales:{identity[:24]}",
            analysis_directive=directive,
            runtime_lineage=state.runtime_lineage_ref,
            period_start=period_start,
            period_end_exclusive=period_end_exclusive,
        )
        plan = compile_governed_sales_execution_plan(
            route_plan=route,
            directive_decision=decision,
            directive=directive,
            execution_input=execution_input,
            query_spec=execution_input.query_spec,
            catalog=self._runtime_artifacts.catalog,
            anchor_date=self._runtime_artifacts.source_reference_date,
        )
        binding = bind_execution_plan_v2(
            plan,
            binding_id=f"execution-binding:governed-sales:{identity[:24]}",
            grant=self._runtime_artifacts.scope_grant,
            request_ref=state.request_ref,
            runtime_ref=state.runtime_lineage_ref,
            query_spec=execution_input.query_spec,
            data_profiles=(self._runtime_artifacts.data_profile,),
            source_bindings=(self._runtime_artifacts.source_binding,),
            row_policies=(self._runtime_artifacts.row_policy,),
            field_policies=(self._runtime_artifacts.field_policy,),
            route_plan_id=route.route_plan_id,
            route_plan_revision=route.revision,
            route_plan_hash=canonical_sha256(route),
        )
        control = build_execution_control_context_v2(
            plan,
            context_id=f"execution-context:governed-sales:{identity[:24]}",
            binding=binding,
            grant=self._runtime_artifacts.scope_grant,
            query_spec=execution_input.query_spec,
            data_profiles=(self._runtime_artifacts.data_profile,),
            source_bindings=(self._runtime_artifacts.source_binding,),
            row_policies=(self._runtime_artifacts.row_policy,),
            field_policies=(self._runtime_artifacts.field_policy,),
            validated_at=state.updated_at,
        )

        plan_ref = artifacts.put(EXECUTION_PLAN_ARTIFACT_KIND, plan)
        input_ref = artifacts.put(EXECUTION_INPUT_ARTIFACT_KIND, execution_input)
        control_ref = artifacts.put(EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND, control)
        _require_ref(plan_ref, _execution_plan_ref(plan), "ExecutionPlan")
        _require_ref(input_ref, execution_input.to_ref(), "Execution input")
        _require_ref(control_ref, control.to_ref(), "Execution control context")
        return AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=_patch_key(state, self.node_id, "compiled"),
            lifecycle="executing",
            execution_plan_ref=plan_ref,
            execution_input_ref=input_ref,
            execution_control_context_ref=control_ref,
            next_action=_next("execute_plan", "GOVERNED_SALES_EXECUTION_BOUND", plan.execution_id),
            append_reason_codes=("GOVERNED_SALES_EXECUTION_BOUND",),
            updated_at=state.updated_at,
        )

    async def _execute(
        self,
        state: AgentRunStateV3,
        artifacts: BoundArtifactResolverV3,
        *,
        cancellation: ExecutionCancellation,
    ) -> AgentRunStatePatchV3:
        plan = _resolve(
            artifacts,
            state.execution_plan_ref,
            EXECUTION_PLAN_ARTIFACT_KIND,
            ExecutionPlan,
        )
        execution_input = _resolve(
            artifacts,
            state.execution_input_ref,
            EXECUTION_INPUT_ARTIFACT_KIND,
            GovernedMonthlySalesExecutionInputV1,
        )
        control = _resolve(
            artifacts,
            state.execution_control_context_ref,
            EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
            ExecutionControlContextV2,
        )
        if plan != control.plan or execution_input.runtime_lineage != state.runtime_lineage_ref:
            raise ValueError("Execution checkpoint artifacts do not share one closure")
        parameters = {
            item.parameter_name: item.value
            for item in execution_input.parameter_bindings.parameters
        }
        period_start = parameters["period_start"]
        period_end_exclusive = parameters["period_end_exclusive"]
        if not isinstance(period_start, date) or not isinstance(period_end_exclusive, date):
            raise ValueError("Execution parameters must be calendar dates")
        tool_context = ToolExecutionContextV2(
            control=control,
            effective_query=execution_input.analysis_directive.resolved_query,
            source_ids=tuple(sorted(execution_input.scope_grant.authorized_source_ids)),
            entity_refs=tuple(sorted(execution_input.scope_grant.authorized_entity_ids)),
            period_start=period_start,
            period_end=period_end_exclusive - timedelta(days=1),
        )
        options = ExecutionRunOptions(
            idempotency_key=(
                f"governed-sales:{state.agent_run_id}:"
                f"round-{state.control_state.execution_round}:"
                f"step-{state.control_state.superstep}:"
                f"{state.execution_plan_ref.artifact_hash[:16]}"
            ),
            expected_plan_revision=plan.revision,
            execution_round=state.control_state.execution_round,
            superstep=state.control_state.superstep,
        )
        node_inputs: Mapping[str, GovernedMonthlySalesExecutionInputV1] = {
            node.node_id: execution_input for node in plan.nodes
        }
        batch = await self._runtime.execute_v2(
            plan,
            tool_context,
            options,
            node_inputs,
            state.runtime_lineage_ref,
            cancellation=cancellation,
        )
        if (
            batch.request_ref != state.request_ref
            or batch.plan_ref != control.binding.plan_ref
            or batch.scope_grant_ref != state.scope_grant_ref
            or batch.runtime_lineage_ref != state.runtime_lineage_ref
            or batch.idempotency_key != options.idempotency_key
        ):
            raise ValueError("Execution batch does not match the bound node invocation")
        batch_ref = artifacts.put(EXECUTION_BATCH_ARTIFACT_KIND, batch)
        _require_ref(batch_ref, _execution_batch_ref(batch), "Execution batch")
        successful = sum(item.status == "ok" for item in batch.results)
        owner_cancelled = is_owner_run_cancellation_reason(cancellation.reason_code)
        failure_reason = None
        if cancellation.reason_code == "TOOL_TIMEOUT" or batch.failure_summary.timed_out > 0:
            failure_reason = "GOVERNED_SALES_TOOL_TIMEOUT"
        elif batch.failure_summary.failed > 0:
            failure_reason = "GOVERNED_SALES_PROVIDER_FAILED"
        elif batch.failure_summary.cancelled > 0 and not owner_cancelled:
            failure_reason = "GOVERNED_SALES_PROVIDER_CANCELLED"
        elif successful != 1 and not owner_cancelled:
            failure_reason = "GOVERNED_SALES_SUCCESS_COUNT_INVALID"
        if failure_reason is not None:
            return _execution_failed_patch(
                state,
                batch=batch,
                batch_ref=batch_ref,
                reason=failure_reason,
            )
        usage = batch.budget_usage
        return AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=_patch_key(state, self.node_id, "executed"),
            lifecycle="execution_ready",
            append_execution_batch_refs=(batch_ref,),
            budget_state=ExecutionBudgetState(
                max_calls=usage.max_calls,
                used_calls=usage.used_calls,
                max_elapsed_ms=usage.max_elapsed_ms,
                elapsed_ms=usage.elapsed_ms,
            ),
            next_action=_next("process_evidence", "GOVERNED_SALES_EXECUTION_READY", batch.batch_id),
            append_reason_codes=("GOVERNED_SALES_EXECUTION_READY",),
            updated_at=max(state.updated_at, batch.completed_at),
        )


class GovernedSalesEvidenceNode:
    """Normalize one frozen Execution batch through the existing Evidence pipeline."""

    node_id = "evidence"

    def __init__(self, *, analysis_budget: AnalysisBudget) -> None:
        self._analysis_budget = AnalysisBudget.model_validate(analysis_budget.model_dump())

    async def run(
        self,
        state: AgentRunStateV3,
        artifacts: BoundArtifactResolverV3,
        *,
        cancellation: ExecutionCancellation,
    ) -> AgentRunStatePatchV3:
        del cancellation
        if state.lifecycle == "execution_ready":
            return AgentRunStatePatchV3(
                agent_run_id=state.agent_run_id,
                expected_revision=state.revision,
                source_node=self.node_id,
                idempotency_key=_patch_key(state, self.node_id, "started"),
                lifecycle="evidence_processing",
                next_action=_next(
                    "process_evidence",
                    "GOVERNED_SALES_EVIDENCE_PROCESSING",
                    state.execution_batch_refs[-1].artifact_id,
                ),
                append_reason_codes=("GOVERNED_SALES_EVIDENCE_PROCESSING",),
                updated_at=state.updated_at,
            )
        if state.lifecycle != "evidence_processing":
            raise ValueError("governed sales Evidence node requires an Execution-ready state")
        plan = _resolve(
            artifacts,
            state.execution_plan_ref,
            EXECUTION_PLAN_ARTIFACT_KIND,
            ExecutionPlan,
        )
        execution_input = _resolve(
            artifacts,
            state.execution_input_ref,
            EXECUTION_INPUT_ARTIFACT_KIND,
            GovernedMonthlySalesExecutionInputV1,
        )
        directive = _resolve(
            artifacts,
            state.analysis_directive_ref,
            ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
            AnalysisDirectiveV2,
        )
        batch = _resolve(
            artifacts,
            state.execution_batch_refs[-1],
            EXECUTION_BATCH_ARTIFACT_KIND,
            ExecutionResultBatchV2,
        )
        coordinated_at = max(
            state.updated_at,
            batch.completed_at + timedelta(microseconds=1),
        )
        result = build_governed_sales_evidence_pipeline(
            pipeline_id=(
                "pipeline:governed-sales:"
                f"{canonical_sha256(state.execution_batch_refs[-1].model_dump(mode='json'))[:24]}"
            ),
            execution_batch=batch,
            execution_input=execution_input,
            execution_plan=plan,
            analysis_directive=directive,
            analysis_budget=self._analysis_budget,
            coordinated_at=coordinated_at,
        )
        if result.sufficiency_decision.outcome not in {"sufficient", "stop_with_limitations"}:
            return _terminal_patch(
                state,
                node_id=self.node_id,
                reason="EVIDENCE_BOUNDED_DELTA_UNAVAILABLE",
                updated_at=coordinated_at,
            )
        bundle_ref = artifacts.put(EVIDENCE_BUNDLE_ARTIFACT_KIND, result.evidence_bundle)
        catalog_ref = artifacts.put(CITATION_CATALOG_ARTIFACT_KIND, result.citation_catalog)
        input_ref = artifacts.put(ANALYSIS_INPUT_ARTIFACT_KIND, result.analysis_input)
        _require_ref(bundle_ref, result.evidence_bundle.to_ref(), "Evidence bundle")
        _require_ref(catalog_ref, result.citation_catalog.to_ref(), "Citation catalog")
        _require_ref(input_ref, result.analysis_input.to_ref(), "Analysis input")
        limited = result.analysis_input.handoff_mode == "limited"
        reason = (
            "GOVERNED_SALES_EVIDENCE_READY_LIMITED" if limited else "GOVERNED_SALES_EVIDENCE_READY"
        )
        return AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=_patch_key(state, self.node_id, "ready"),
            lifecycle="evidence_ready_limited" if limited else "evidence_ready",
            evidence_bundle_ref=bundle_ref,
            citation_catalog_ref=catalog_ref,
            analysis_input_ref=input_ref,
            next_action=_next(
                "run_analysis_limited" if limited else "run_analysis",
                reason,
                result.analysis_input.analysis_input_id,
            ),
            append_reason_codes=(reason,),
            updated_at=coordinated_at,
        )


class GovernedSalesAnalysisNode:
    """Verify Evidence through the existing governed Analysis coordinator."""

    node_id = "analysis"

    def __init__(self, *, coordinator: GovernedSalesAnalysisCoordinator) -> None:
        self._coordinator = coordinator

    async def run(
        self,
        state: AgentRunStateV3,
        artifacts: BoundArtifactResolverV3,
        *,
        cancellation: ExecutionCancellation,
    ) -> AgentRunStatePatchV3:
        del cancellation
        if state.lifecycle in {"evidence_ready", "evidence_ready_limited"}:
            limited = state.lifecycle == "evidence_ready_limited"
            return AgentRunStatePatchV3(
                agent_run_id=state.agent_run_id,
                expected_revision=state.revision,
                source_node=self.node_id,
                idempotency_key=_patch_key(state, self.node_id, "started"),
                lifecycle="analyzing",
                next_action=_next(
                    "run_analysis_limited" if limited else "run_analysis",
                    "GOVERNED_SALES_ANALYSIS_RUNNING",
                    state.analysis_input_ref.artifact_id,
                ),
                append_reason_codes=("GOVERNED_SALES_ANALYSIS_RUNNING",),
                updated_at=state.updated_at,
            )
        if state.lifecycle != "analyzing":
            raise ValueError("governed sales Analysis node requires an Evidence-ready state")
        analysis_input = _resolve(
            artifacts,
            state.analysis_input_ref,
            ANALYSIS_INPUT_ARTIFACT_KIND,
            AnalysisInputV2,
        )
        produced_at = max(state.updated_at, analysis_input.handoff_at)
        output = self._coordinator.analyze(analysis_input, produced_at=produced_at)
        if output.outcome in {"deliverable", "deliverable_with_limitations"}:
            catalog = _resolve(
                artifacts,
                state.citation_catalog_ref,
                CITATION_CATALOG_ARTIFACT_KIND,
                EvidenceCitationCatalogV2,
            )
            _require_analysis_citation_closure(output, catalog)
        output_ref = artifacts.put(ANALYSIS_OUTPUT_ARTIFACT_KIND, output)
        _require_ref(output_ref, _base_ref(output.to_ref()), "Analysis output")
        if output.outcome == "not_ready":
            return _terminal_patch(
                state,
                node_id=self.node_id,
                reason="ANALYSIS_NOT_READY_NO_BOUNDED_DELTA",
                updated_at=produced_at,
                analysis_output_ref=output_ref,
            )
        if output.outcome == "refused":
            return _terminal_patch(
                state,
                node_id=self.node_id,
                reason="GOVERNED_SALES_ANALYSIS_REFUSED",
                updated_at=produced_at,
                analysis_output_ref=output_ref,
            )
        limited = output.outcome == "deliverable_with_limitations"
        reason = (
            "GOVERNED_SALES_ANALYSIS_READY_LIMITED" if limited else "GOVERNED_SALES_ANALYSIS_READY"
        )
        return AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=_patch_key(state, self.node_id, "ready"),
            lifecycle="analysis_ready_limited" if limited else "analysis_ready",
            analysis_output_ref=output_ref,
            next_action=_next(
                "plan_delivery_limited" if limited else "plan_delivery",
                reason,
                output.analysis_output_id,
            ),
            append_reason_codes=(reason,),
            updated_at=produced_at,
        )


def _require_analysis_citation_closure(
    output: AnalysisOutputEnvelopeV2,
    catalog: EvidenceCitationCatalogV2,
) -> None:
    snapshot = output.verified_snapshot
    if snapshot is None or output.verified_snapshot_ref != snapshot.to_ref():
        raise ValueError("deliverable Analysis output requires its verified Snapshot")
    if catalog.bundle_ref != snapshot.analysis_input.evidence_bundle_ref:
        raise ValueError("Analysis citation catalog does not match verified Evidence")
    evidence_ids = {item.evidence_id for item in snapshot.analysis_input.evidence.items}
    if {item.evidence_id for item in catalog.citations} != evidence_ids:
        raise ValueError("Analysis citation catalog does not close every Evidence ID")


class GovernedSalesDeliveryNode:
    """Freeze existing Analysis/citation content through the Delivery coordinator."""

    node_id = "delivery"

    def __init__(
        self,
        *,
        coordinator: GovernedSalesDeliveryCoordinator,
        delivery_request: DeliveryRequestV1,
    ) -> None:
        self._coordinator = coordinator
        self._delivery_request = DeliveryRequestV1.model_validate(delivery_request.model_dump())

    async def run(
        self,
        state: AgentRunStateV3,
        artifacts: BoundArtifactResolverV3,
        *,
        cancellation: ExecutionCancellation,
    ) -> AgentRunStatePatchV3:
        del cancellation
        if self._delivery_request.request_ref != state.request_ref:
            raise ValueError("Delivery request does not match the AgentRun request")
        if state.lifecycle in {"analysis_ready", "analysis_ready_limited"}:
            limited = state.lifecycle == "analysis_ready_limited"
            return AgentRunStatePatchV3(
                agent_run_id=state.agent_run_id,
                expected_revision=state.revision,
                source_node=self.node_id,
                idempotency_key=_patch_key(state, self.node_id, "started"),
                lifecycle="delivery_planning",
                next_action=_next(
                    "plan_delivery_limited" if limited else "plan_delivery",
                    "GOVERNED_SALES_DELIVERY_PLANNING",
                    state.analysis_output_ref.artifact_id,
                ),
                append_reason_codes=("GOVERNED_SALES_DELIVERY_PLANNING",),
                updated_at=state.updated_at,
            )
        if state.lifecycle != "delivery_planning":
            raise ValueError("governed sales Delivery node requires an Analysis-ready state")
        output = _resolve(
            artifacts,
            state.analysis_output_ref,
            ANALYSIS_OUTPUT_ARTIFACT_KIND,
            AnalysisOutputEnvelopeV2,
        )
        catalog = _resolve(
            artifacts,
            state.citation_catalog_ref,
            CITATION_CATALOG_ARTIFACT_KIND,
            EvidenceCitationCatalogV2,
        )
        directive = _resolve(
            artifacts,
            state.analysis_directive_ref,
            ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
            AnalysisDirectiveV2,
        )
        frozen_at = max(
            state.updated_at,
            output.produced_at,
            self._delivery_request.requested_at,
        )
        result, answer, report = self._coordinator.deliver(
            output,
            delivery_request=self._delivery_request,
            citation_catalog=catalog,
            analysis_directive=directive,
            frozen_at=frozen_at,
        )
        if result.outcome in {"not_deliverable", "refused"}:
            return _terminal_patch(
                state,
                node_id=self.node_id,
                reason=(
                    "GOVERNED_SALES_DELIVERY_NOT_DELIVERABLE"
                    if result.outcome == "not_deliverable"
                    else "GOVERNED_SALES_DELIVERY_REFUSED"
                ),
                updated_at=frozen_at,
            )
        if result.plan is None or answer is None or report is None:
            raise ValueError("deliverable Delivery result requires plan, view, and report")
        plan_ref = artifacts.put(DELIVERY_PLAN_ARTIFACT_KIND, result.plan)
        answer_ref = artifacts.put(ANSWER_VIEW_ARTIFACT_KIND, answer)
        report_ref = artifacts.put(REPORT_SNAPSHOT_ARTIFACT_KIND, report)
        _require_ref(plan_ref, _base_ref(result.plan.to_ref()), "Delivery plan")
        _require_ref(answer_ref, _base_ref(answer.to_ref()), "Answer view")
        _require_ref(report_ref, report.to_ref(), "Report snapshot")
        degraded = result.outcome == "planned_degraded"
        reason = (
            "GOVERNED_SALES_DELIVERY_READY_DEGRADED"
            if degraded
            else "GOVERNED_SALES_DELIVERY_READY"
        )
        return AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=_patch_key(state, self.node_id, "ready"),
            lifecycle="delivery_ready_degraded" if degraded else "delivery_ready",
            delivery_plan_ref=plan_ref,
            answer_view_ref=answer_ref,
            report_snapshot_ref=report_ref,
            next_action=_next("persist_delivery", reason, report.report_snapshot_id),
            append_reason_codes=(reason,),
            updated_at=frozen_at,
        )


def _resolve(artifacts, ref, kind: str, expected_type):
    if ref is None:
        raise ValueError(f"required {kind} checkpoint ref is missing")
    return artifacts.resolve(ref, expected_kind=kind, expected_type=expected_type)


def _require_execution_bundle(
    state: AgentRunStateV3,
    bundle: GovernedP0SalesRuntimeArtifactBundleV1,
) -> None:
    grant_ref = bundle.scope_grant.to_execution_ref()
    if state.scope_grant_ref != grant_ref:
        raise ValueError("Execution bundle ScopeGrant does not match state")
    if (
        state.runtime_lineage_ref.runtime_data_profile_refs != (bundle.data_profile.to_ref(),)
        or state.runtime_lineage_ref.source_binding_versions
        != (bundle.source_binding.binding_version,)
        or state.runtime_lineage_ref.capability_registry_version
        != bundle.scope_grant.capability_registry_version
    ):
        raise ValueError("Execution bundle does not match RuntimeLineage")


def _route_plan_ref(route_plan: RoutePlan) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=route_plan.route_plan_id,
        artifact_schema_version=route_plan.schema_version,
        revision=route_plan.revision,
        artifact_hash=canonical_sha256(route_plan),
    )


def _execution_plan_ref(plan: ExecutionPlan) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=plan.execution_id,
        artifact_schema_version=EXECUTION_PLAN_V1_SCHEMA_VERSION,
        revision=plan.revision,
        artifact_hash=canonical_sha256(plan),
    )


def _execution_batch_ref(batch: ExecutionResultBatchV2) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=batch.batch_id,
        artifact_schema_version=batch.schema_version,
        revision=batch.revision,
        artifact_hash=batch.batch_hash,
    )


def _base_ref(ref: VersionedArtifactRefV1) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1.model_validate(ref.model_dump(mode="python", round_trip=True))


def _require_ref(
    actual: VersionedArtifactRefV1,
    expected: VersionedArtifactRefV1,
    label: str,
) -> None:
    if _base_ref(actual) != _base_ref(expected):
        raise ValueError(f"stored {label} ref does not match its full artifact")


def _next(action: str, reason: str, target_ref: str | None = None) -> AgentRunNextActionV2:
    return AgentRunNextActionV2(action=action, reason_code=reason, target_ref=target_ref)


def _patch_key(state: AgentRunStateV3, node_id: str, phase: str) -> str:
    return f"{state.state_id}:{state.revision}:{node_id}:{phase}"


def _terminal_patch(
    state: AgentRunStateV3,
    *,
    node_id: str,
    reason: str,
    updated_at: datetime,
    analysis_output_ref: VersionedArtifactRefV1 | None = None,
) -> AgentRunStatePatchV3:
    return AgentRunStatePatchV3(
        agent_run_id=state.agent_run_id,
        expected_revision=state.revision,
        source_node=node_id,
        idempotency_key=_patch_key(state, node_id, "refused"),
        lifecycle="refused",
        analysis_output_ref=analysis_output_ref,
        next_action=_next("refuse", reason),
        append_reason_codes=(reason,),
        updated_at=updated_at,
    )


def _execution_failed_patch(
    state: AgentRunStateV3,
    *,
    batch: ExecutionResultBatchV2,
    batch_ref: VersionedArtifactRefV1,
    reason: str,
) -> AgentRunStatePatchV3:
    usage = batch.budget_usage
    return AgentRunStatePatchV3(
        agent_run_id=state.agent_run_id,
        expected_revision=state.revision,
        source_node="execution",
        idempotency_key=_patch_key(state, "execution", reason.lower()),
        lifecycle="failed",
        append_execution_batch_refs=(batch_ref,),
        budget_state=ExecutionBudgetState(
            max_calls=usage.max_calls,
            used_calls=usage.used_calls,
            max_elapsed_ms=usage.max_elapsed_ms,
            elapsed_ms=usage.elapsed_ms,
        ),
        next_action=_next("fail", reason, batch.batch_id),
        append_reason_codes=(reason,),
        append_safe_errors=(
            SafeRunErrorV2(
                error_id=f"error:{state.state_id}:{reason.lower()}",
                code=reason,
                source_node="execution",
                retryable=False,
            ),
        ),
        updated_at=max(state.updated_at, batch.completed_at),
    )


def _require_aware(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")


__all__ = [
    "ANALYSIS_DIRECTIVE_ARTIFACT_KIND",
    "ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND",
    "EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND",
    "EXECUTION_INPUT_ARTIFACT_KIND",
    "EXECUTION_PLAN_ARTIFACT_KIND",
    "ROUTE_PLAN_ARTIFACT_KIND",
    "GovernedSalesAnalysisNode",
    "GovernedSalesDeliveryNode",
    "GovernedSalesEvidenceNode",
    "GovernedSalesExecutionNode",
    "GovernedSalesSeedIngress",
]
