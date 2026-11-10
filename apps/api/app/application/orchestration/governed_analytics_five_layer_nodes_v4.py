"""V4 adapters for governed LF analytics and the bounded optional Execution loop.

These adapters reuse the existing execution runtime and Evidence, Analysis,
and Delivery coordinators.  They only move exact artifact references through
the shared AgentRun lifecycle; persistence and transport effects are outside
this module.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.orchestration.artifact_resolver import BoundArtifactResolverV3
from app.application.execution.execution_control_context import (
    ExecutionControlContextV2,
    build_execution_control_context_v2,
)
from app.application.orchestration.dynamic_analysis_execution_loop import (
    DynamicAnalysisExecutionLoopV1,
)
from app.application.execution.execution_loop_budget import ExecutionLoopBudgetV1
from app.application.evidence.execution_loop_evidence import build_execution_loop_evidence_input_v1
from app.application.evidence.execution_loop_evidence_pipeline import (
    build_execution_loop_evidence_pipeline_v3,
)
from app.application.orchestration.five_layer_runtime import is_owner_run_cancellation_reason
from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.execution.governed_analytics_execution_v2 import (
    dynamic_analytics_execution_budget,
    dynamic_analytics_query_eligible,
)
from app.application.analysis.governed_sales_analysis import GovernedSalesAnalysisCoordinator
from app.application.analysis.analytics_explanation import AnalyticsExplanationService
from app.application.orchestration.current_five_layer_runtime import FiveLayerCancellationRequested
from app.application.orchestration.governed_sales_artifact_codecs import (
    ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
    ANALYSIS_INPUT_ARTIFACT_KIND,
    ANALYSIS_OUTPUT_ARTIFACT_KIND,
    ANSWER_VIEW_ARTIFACT_KIND,
    CITATION_CATALOG_ARTIFACT_KIND,
    DELIVERY_PLAN_ARTIFACT_KIND,
    EVIDENCE_BUNDLE_ARTIFACT_KIND,
    EXECUTION_BATCH_ARTIFACT_KIND,
    EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
    EXECUTION_PLAN_ARTIFACT_KIND,
    REPORT_SNAPSHOT_ARTIFACT_KIND,
)
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.application.evidence.governed_sales_evidence_pipeline import (
    build_governed_sales_evidence_pipeline,
)
from app.application.orchestration.orchestration_runtime import (
    ExecutionRunOptions,
    OrchestrationRuntimeV2,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2
from app.domain.agent_run.analysis_input_v3 import AnalysisInputV3
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.evidence_v2 import EvidenceCitationCatalogV2
from app.domain.agent_run.evidence_v3 import EvidenceCitationCatalogV3
from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionLoopReceiptV1,
    ExecutionPlanningErrorV1,
)
from app.domain.agent_run.execution_loop_evidence import ExecutionLoopEvidenceInputV1
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.planning import MAX_EXECUTION_CALLS
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import AgentRunNextActionV2, SafeRunErrorV2
from app.domain.agent_run.state_v4 import AgentRunStatePatchV4, AgentRunStateV4
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.monthly_summary import SALES_METRICS
from app.domain.db.catalog import LF_ACCEPTANCE_QUERY_IDS
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2


class GovernedAnalyticsExecutionNodeV4:
    """Keep one root closure, using its fixed plan or a request-bound dynamic loop."""

    node_id = "execution"

    def __init__(
        self,
        *,
        runtime: OrchestrationRuntimeV2,
        dynamic_execution_enabled: bool = False,
        dynamic_loop_factory: Callable[..., DynamicAnalysisExecutionLoopV1] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._runtime = runtime
        self._dynamic_execution_enabled = dynamic_execution_enabled
        self._dynamic_loop_factory = dynamic_loop_factory
        self._clock = clock or (lambda: datetime.now(UTC))

    async def run(
        self,
        state: AgentRunStateV4,
        artifacts: BoundArtifactResolverV3,
        *,
        cancellation: ExecutionCancellation,
    ) -> AgentRunStatePatchV4:
        if state.lifecycle == "route_ready":
            plan, execution_input, control = _execution_closure(state, artifacts)
            if (
                plan != control.plan
                or execution_input.query_spec.query_id not in LF_ACCEPTANCE_QUERY_IDS
            ):
                raise ValueError("V4 Execution checkpoint does not close one fixed LF query")
            return AgentRunStatePatchV4(
                agent_run_id=state.agent_run_id,
                expected_revision=state.revision,
                source_node=self.node_id,
                idempotency_key=_patch_key(state, self.node_id, "bound"),
                lifecycle="executing",
                next_action=_next(
                    "execute_plan", "GOVERNED_ANALYTICS_EXECUTION_BOUND", plan.execution_id
                ),
                append_reason_codes=("GOVERNED_ANALYTICS_EXECUTION_BOUND",),
                updated_at=state.updated_at,
            )
        if state.lifecycle != "executing":
            raise ValueError("governed analytics Execution requires route_ready or executing")
        plan, execution_input, control = _execution_closure(state, artifacts)
        if self._dynamic_execution_enabled and dynamic_analytics_query_eligible(
            state.query_envelope_ref.artifact_schema_version,
            execution_input.query_spec.query_id,
            is_report=(
                execution_input.report_window is not None
                or "report" in execution_input.analysis_directive.requested_output_shapes
            ),
        ):
            return await self._run_dynamic(
                state, artifacts, plan, execution_input, control, cancellation
            )
        parameters = {
            item.parameter_name: item.value
            for item in execution_input.parameter_bindings.parameters
        }
        period_start = parameters.get("period_start")
        period_end_exclusive = parameters.get("period_end_exclusive")
        if not isinstance(period_start, date) or not isinstance(period_end_exclusive, date):
            raise ValueError("LF Execution parameters must be calendar dates")
        tool_context = ToolExecutionContextV2(
            control=control,
            effective_query=execution_input.analysis_directive.resolved_query,
            source_ids=(execution_input.query_spec.source_id,),
            entity_refs=execution_input.resolved_policies.entity_ids,
            period_start=period_start,
            period_end=period_end_exclusive - timedelta(days=1),
        )
        options = ExecutionRunOptions(
            idempotency_key=(
                f"governed-analytics:{state.agent_run_id}:"
                f"round-{state.control_state.execution_round}:"
                f"step-{state.control_state.superstep}:"
                f"{state.execution_plan_ref.artifact_hash[:16]}"
            ),
            expected_plan_revision=plan.revision,
            execution_round=state.control_state.execution_round,
            superstep=state.control_state.superstep,
        )
        node_inputs: Mapping[str, GovernedAnalyticsExecutionInputV2] = {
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
            raise ValueError("LF Execution batch does not match its bound invocation")
        batch_ref = artifacts.put(EXECUTION_BATCH_ARTIFACT_KIND, batch)
        _require_ref(batch_ref, _execution_batch_ref(batch), "Execution batch")
        owner_cancelled = is_owner_run_cancellation_reason(cancellation.reason_code)
        reason = None
        if cancellation.reason_code == "TOOL_TIMEOUT" or batch.failure_summary.timed_out:
            reason = "GOVERNED_ANALYTICS_TOOL_TIMEOUT"
        elif batch.failure_summary.failed:
            reason = "GOVERNED_ANALYTICS_PROVIDER_FAILED"
        elif batch.failure_summary.cancelled and not owner_cancelled:
            reason = "GOVERNED_ANALYTICS_PROVIDER_CANCELLED"
        elif sum(item.status == "ok" for item in batch.results) != 1 and not owner_cancelled:
            reason = "GOVERNED_ANALYTICS_SUCCESS_COUNT_INVALID"
        if reason is not None:
            return _execution_failed(state, batch, batch_ref, reason)
        usage = batch.budget_usage
        return AgentRunStatePatchV4(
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
            next_action=_next(
                "process_evidence", "GOVERNED_ANALYTICS_EXECUTION_READY", batch.batch_id
            ),
            append_reason_codes=("GOVERNED_ANALYTICS_EXECUTION_READY",),
            updated_at=max(state.updated_at, batch.completed_at),
        )

    async def _run_dynamic(self, state, artifacts, plan, root_input, control, cancellation):
        rebuilt_control = build_execution_control_context_v2(
            plan,
            context_id=control.context_id,
            binding=control.binding,
            grant=root_input.scope_grant,
            query_spec=root_input.query_spec,
            data_profiles=(root_input.data_profile,),
            source_bindings=(root_input.source_binding,),
            row_policies=root_input.row_policy_refs,
            field_policies=root_input.field_policy_refs,
            validated_at=control.validated_at,
        )
        if rebuilt_control != control:
            raise ValueError("dynamic root input must retain its original complete control closure")
        limits = dynamic_analytics_execution_budget(plan)
        seed = state.budget_state
        if (
            seed.max_calls != limits.max_calls
            or seed.max_elapsed_ms != limits.max_elapsed_ms
            or seed.used_calls != 0
            or seed.elapsed_ms != 0
        ):
            raise ValueError("dynamic execution requires its original server budget seed")
        grant = root_input.scope_grant
        deadlines = [
            state.created_at + timedelta(milliseconds=limits.max_elapsed_ms),
            grant.expires_at,
        ]
        if grant.authorization_revalidate_at is not None:
            deadlines.append(grant.authorization_revalidate_at)
        anchor = ExecutionLoopAnchorV1(
            artifact_id=f"execution-loop-anchor:{state.agent_run_id}",
            request_ref=state.request_ref,
            root_plan_ref=control.binding.plan_ref,
            directive_ref=root_input.analysis_directive.to_ref(),
            scope_grant_ref=state.scope_grant_ref,
            runtime_lineage_ref=state.runtime_lineage_ref,
            execution_budget=limits,
            max_model_steps=min(MAX_EXECUTION_CALLS, limits.max_calls + 1),
            max_parallel_tools=1,
            max_evidence_replans=0,
            started_at=state.created_at,
            deadline_at=min(deadlines),
        )
        anchor = ExecutionLoopAnchorV1.model_validate(anchor.model_dump())
        budget = ExecutionLoopBudgetV1(anchor, cancellation=cancellation, clock=self._clock)
        if self._dynamic_loop_factory is None:
            return self._dynamic_terminal(
                state, budget, "failed", "GOVERNED_ANALYTICS_DYNAMIC_PLANNER_UNAVAILABLE"
            )
        try:
            loop = self._dynamic_loop_factory(
                anchor=anchor,
                root_input=root_input,
                artifacts=artifacts,
                budget=budget,
                runtime=self._runtime,
                cancellation=cancellation,
            )
        except PermissionError:
            if is_owner_run_cancellation_reason(cancellation.reason_code):
                return self._dynamic_terminal(
                    state, budget, "cancelled", cancellation.reason_code, cancellation=cancellation
                )
            return self._dynamic_terminal(
                state, budget, "refused", "GOVERNED_ANALYTICS_DYNAMIC_SOURCE_DENIED"
            )
        except ExecutionPlanningErrorV1 as exc:
            if is_owner_run_cancellation_reason(cancellation.reason_code):
                return self._dynamic_terminal(
                    state, budget, "cancelled", cancellation.reason_code, cancellation=cancellation
                )
            reasons = {
                "DYNAMIC_PLANNER_REQUEST_BINDING_REQUIRED": "GOVERNED_ANALYTICS_DYNAMIC_PLANNER_UNAVAILABLE",
                "DYNAMIC_PLANNER_REQUEST_BINDING_INVALID": "GOVERNED_ANALYTICS_DYNAMIC_BINDING_INVALID",
                "DYNAMIC_PLANNER_UNAVAILABLE": "GOVERNED_ANALYTICS_DYNAMIC_PLANNER_UNAVAILABLE",
                "DYNAMIC_PLANNER_BUDGET_EXHAUSTED": "GOVERNED_ANALYTICS_DYNAMIC_BUDGET_EXHAUSTED",
                "DYNAMIC_PLANNER_CANCELLED": "GOVERNED_ANALYTICS_PROVIDER_CANCELLED",
            }
            if exc.code not in reasons:
                raise
            reason = (
                "GOVERNED_ANALYTICS_TOOL_TIMEOUT"
                if cancellation.reason_code == "TOOL_TIMEOUT"
                else reasons[exc.code]
            )
            return self._dynamic_terminal(state, budget, "failed", reason)
        if not isinstance(loop, DynamicAnalysisExecutionLoopV1):
            raise TypeError("dynamic factory must return the existing Execution loop")
        outcome = await loop.run(cancellation=cancellation)
        receipt = artifacts.resolve(
            outcome.receipt_ref,
            expected_kind="execution-loop-receipt.v1",
            expected_type=ExecutionLoopReceiptV1,
        )
        if (
            receipt != ExecutionLoopReceiptV1.model_validate(outcome.receipt.model_dump())
            or receipt.anchor != anchor
        ):
            raise ValueError("dynamic outcome must match its stored original loop receipt")
        batch_refs = tuple(
            dict.fromkeys(step.batch_ref for step in receipt.steps if step.status != "reused")
        )
        for ref in batch_refs:
            artifacts.resolve(
                ref,
                expected_kind=EXECUTION_BATCH_ARTIFACT_KIND,
                expected_type=ExecutionResultBatchV2,
            )
        if is_owner_run_cancellation_reason(cancellation.reason_code):
            return self._dynamic_terminal(
                state,
                budget,
                "cancelled",
                cancellation.reason_code,
                batch_refs=batch_refs,
                cancellation=cancellation,
            )
        if cancellation.reason_code == "TOOL_TIMEOUT":
            return self._dynamic_terminal(
                state, budget, "failed", "GOVERNED_ANALYTICS_TOOL_TIMEOUT", batch_refs=batch_refs
            )
        if receipt.stop_reason != "completed":
            refused = receipt.stop_reason in {
                "clarification_required",
                "no_authorized_tools",
                "authorization_revoked",
            }
            return self._dynamic_terminal(
                state,
                budget,
                "refused" if refused else "failed",
                f"GOVERNED_ANALYTICS_DYNAMIC_{receipt.stop_reason.upper()}",
                batch_refs=batch_refs,
            )
        if not batch_refs:
            return self._dynamic_terminal(
                state, budget, "failed", "GOVERNED_ANALYTICS_DYNAMIC_NO_COMPLETED_BATCH"
            )
        now = max(state.updated_at, self._clock())
        manifest = build_execution_loop_evidence_input_v1(
            outcome=outcome,
            anchor=anchor,
            root_input=root_input,
            artifacts=artifacts,
            artifact_id=f"execution-loop-evidence:{state.agent_run_id}",
            checked_at=now,
        )
        handoff = artifacts.put("execution-loop-evidence-input.v1", manifest)
        return AgentRunStatePatchV4(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=_patch_key(state, self.node_id, "dynamic-executed"),
            lifecycle="execution_ready",
            append_execution_batch_refs=batch_refs,
            execution_loop_evidence_input_ref=handoff,
            budget_state=self._dynamic_budget_state(state, receipt.budget.execution),
            next_action=_next(
                "process_evidence",
                "GOVERNED_ANALYTICS_DYNAMIC_EXECUTION_READY",
                handoff.artifact_id,
            ),
            append_reason_codes=("GOVERNED_ANALYTICS_DYNAMIC_EXECUTION_READY",),
            updated_at=now,
        )

    @staticmethod
    def _dynamic_budget_state(state, usage):
        return ExecutionBudgetState(
            max_calls=state.budget_state.max_calls,
            used_calls=usage.total_calls,
            max_elapsed_ms=state.budget_state.max_elapsed_ms,
            # The receipt retains the actual overrun; the checkpoint DTO has a hard ceiling.
            elapsed_ms=min(usage.elapsed_ms, state.budget_state.max_elapsed_ms),
        )

    def _dynamic_terminal(
        self, state, budget, lifecycle, reason, *, batch_refs=(), cancellation=None
    ):
        control = None
        if lifecycle == "cancelled":
            control = state.control_state.model_copy(
                update={
                    "cancellation_requested": True,
                    "cancellation_reason_code": cancellation.reason_code,
                }
            )
        return AgentRunStatePatchV4(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=_patch_key(state, self.node_id, reason.lower()),
            lifecycle=lifecycle,
            append_execution_batch_refs=batch_refs,
            budget_state=self._dynamic_budget_state(state, budget.snapshot().execution),
            control_state=control,
            next_action=_next(
                {"failed": "fail", "refused": "refuse", "cancelled": "cancel"}[lifecycle], reason
            ),
            append_reason_codes=(reason,),
            append_safe_errors=(
                SafeRunErrorV2(
                    error_id=f"error:{state.state_id}:{reason.lower()}",
                    code=reason,
                    source_node=self.node_id,
                    retryable=False,
                ),
            )
            if lifecycle == "failed"
            else (),
            updated_at=max(state.updated_at, self._clock()),
        )


class GovernedAnalyticsEvidenceNodeV4:
    node_id = "evidence"

    def __init__(self, *, analysis_budget: AnalysisBudget) -> None:
        self._analysis_budget = AnalysisBudget.model_validate(analysis_budget.model_dump())

    async def run(self, state, artifacts, *, cancellation) -> AgentRunStatePatchV4:
        del cancellation
        if state.lifecycle == "execution_ready":
            return _phase_started(
                state,
                node_id=self.node_id,
                lifecycle="evidence_processing",
                action="process_evidence",
                reason="GOVERNED_ANALYTICS_EVIDENCE_PROCESSING",
                target=state.execution_batch_refs[-1].artifact_id,
            )
        if state.lifecycle != "evidence_processing":
            raise ValueError("governed analytics Evidence requires execution_ready")
        if getattr(state, "execution_loop_evidence_input_ref", None) is not None:
            manifest = _resolve(
                artifacts,
                state.execution_loop_evidence_input_ref,
                "execution-loop-evidence-input.v1",
                ExecutionLoopEvidenceInputV1,
            )
            _require_loop_handoff_state(state, manifest)
            batches = tuple(
                _resolve(artifacts, ref, EXECUTION_BATCH_ARTIFACT_KIND, ExecutionResultBatchV2)
                for ref in state.execution_batch_refs
            )
            coordinated_at = max(
                state.updated_at,
                *(batch.completed_at + timedelta(microseconds=1) for batch in batches),
            )
            result = build_execution_loop_evidence_pipeline_v3(
                pipeline_id=(
                    f"pipeline:governed-analytics-loop:"
                    f"{state.execution_loop_evidence_input_ref.artifact_hash[:24]}"
                ),
                source_manifest_ref=state.execution_loop_evidence_input_ref,
                artifacts=artifacts,
                analysis_budget=self._analysis_budget,
                coordinated_at=coordinated_at,
            )
            bundle_kind, catalog_kind, input_kind = (
                "governed-evidence-bundle.v3",
                "evidence-citation-catalog.v3",
                "analysis-input.v3",
            )
        else:
            plan = _resolve(
                artifacts, state.execution_plan_ref, EXECUTION_PLAN_ARTIFACT_KIND, ExecutionPlan
            )
            execution_input = _resolve(
                artifacts,
                state.execution_input_ref,
                ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
                GovernedAnalyticsExecutionInputV2,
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
            coordinated_at = max(state.updated_at, batch.completed_at + timedelta(microseconds=1))
            result = build_governed_sales_evidence_pipeline(
                pipeline_id=f"pipeline:governed-analytics:{batch.batch_hash[:24]}",
                execution_batch=batch,
                execution_input=execution_input,
                execution_plan=plan,
                analysis_directive=directive,
                analysis_budget=self._analysis_budget,
                coordinated_at=coordinated_at,
            )
            bundle_kind, catalog_kind, input_kind = (
                EVIDENCE_BUNDLE_ARTIFACT_KIND,
                CITATION_CATALOG_ARTIFACT_KIND,
                ANALYSIS_INPUT_ARTIFACT_KIND,
            )
        if result.sufficiency_decision.outcome not in {"sufficient", "stop_with_limitations"}:
            return _terminal(
                state, self.node_id, "EVIDENCE_BOUNDED_DELTA_UNAVAILABLE", coordinated_at
            )
        if result.analysis_input is None:
            raise ValueError("sufficient Evidence requires its verified Analysis input")
        bundle_ref = artifacts.put(bundle_kind, result.evidence_bundle)
        catalog_ref = artifacts.put(catalog_kind, result.citation_catalog)
        input_ref = artifacts.put(input_kind, result.analysis_input)
        _require_ref(bundle_ref, result.evidence_bundle.to_ref(), "Evidence bundle")
        _require_ref(catalog_ref, result.citation_catalog.to_ref(), "Citation catalog")
        _require_ref(input_ref, result.analysis_input.to_ref(), "Analysis input")
        limited = result.analysis_input.handoff_mode == "limited"
        reason = (
            "GOVERNED_ANALYTICS_EVIDENCE_READY_LIMITED"
            if limited
            else "GOVERNED_ANALYTICS_EVIDENCE_READY"
        )
        return AgentRunStatePatchV4(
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


class GovernedAnalyticsAnalysisNodeV4:
    node_id = "analysis"

    def __init__(
        self,
        *,
        coordinator: GovernedSalesAnalysisCoordinator,
        monthly_summary_enabled: bool = False,
        adaptive_delivery_enabled: bool = False,
        explanation_service: AnalyticsExplanationService | None = None,
    ) -> None:
        self._coordinator = coordinator
        self._monthly_summary_enabled = monthly_summary_enabled
        self._adaptive_delivery_enabled = adaptive_delivery_enabled
        self._explanation_service = explanation_service

    async def run(self, state, artifacts, *, cancellation) -> AgentRunStatePatchV4:
        if state.lifecycle in {"evidence_ready", "evidence_ready_limited"}:
            limited = state.lifecycle == "evidence_ready_limited"
            return _phase_started(
                state,
                node_id=self.node_id,
                lifecycle="analyzing",
                action="run_analysis_limited" if limited else "run_analysis",
                reason="GOVERNED_ANALYTICS_ANALYSIS_RUNNING",
                target=state.analysis_input_ref.artifact_id,
            )
        if state.lifecycle != "analyzing":
            raise ValueError("governed analytics Analysis requires Evidence-ready state")
        if getattr(state, "execution_loop_evidence_input_ref", None) is not None:
            analysis_input = _resolve(
                artifacts, state.analysis_input_ref, "analysis-input.v3", AnalysisInputV3
            )
            _require_loop_evidence_state(state, analysis_input.evidence)
        else:
            analysis_input = _resolve(
                artifacts, state.analysis_input_ref, ANALYSIS_INPUT_ARTIFACT_KIND, AnalysisInputV2
            )
        produced_at = max(state.updated_at, analysis_input.handoff_at)
        summary = (
            self._monthly_summary_enabled
            and state.query_envelope_ref.artifact_schema_version
            in {"structured-data-query-envelope.v1", "query-envelope.v1", "query-envelope.v3"}
            and len(analysis_input.directive.metric_refs) == 1
            and analysis_input.directive.metric_refs[0].metric_id in SALES_METRICS
        )
        output = self._coordinator.analyze(
            analysis_input,
            produced_at=produced_at,
            **({"monthly_summary": True} if summary else {}),
            **(
                {"adaptive_delivery": True}
                if self._adaptive_delivery_enabled
                and state.query_envelope_ref.artifact_schema_version
                in {"query-envelope.v1", "query-envelope.v3"}
                else {}
            ),
        )
        if (
            summary
            and self._explanation_service is not None
            and state.query_envelope_ref.artifact_schema_version == "query-envelope.v3"
        ):
            if cancellation is not None and cancellation.is_cancelled:
                raise FiveLayerCancellationRequested("Analysis explanation cancelled")
            task = asyncio.create_task(self._explanation_service.enrich(output))
            loop = asyncio.get_running_loop()
            unregister = (
                cancellation.register_cancel_callback(
                    lambda: loop.call_soon_threadsafe(task.cancel)
                )
                if cancellation is not None
                else lambda: None
            )
            try:
                output = await task
            except asyncio.CancelledError:
                if cancellation is not None and cancellation.is_cancelled:
                    raise FiveLayerCancellationRequested("Analysis explanation cancelled") from None
                raise
            finally:
                unregister()
        output_ref = artifacts.put(ANALYSIS_OUTPUT_ARTIFACT_KIND, output)
        _require_ref(output_ref, _base_ref(output.to_ref()), "Analysis output")
        if output.outcome in {"not_ready", "refused"}:
            return _terminal(
                state,
                self.node_id,
                "ANALYSIS_NOT_READY_NO_BOUNDED_DELTA"
                if output.outcome == "not_ready"
                else "GOVERNED_ANALYTICS_ANALYSIS_REFUSED",
                produced_at,
                analysis_output_ref=output_ref,
            )
        limited = output.outcome == "deliverable_with_limitations"
        reason = (
            "GOVERNED_ANALYTICS_ANALYSIS_READY_LIMITED"
            if limited
            else "GOVERNED_ANALYTICS_ANALYSIS_READY"
        )
        return AgentRunStatePatchV4(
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


class GovernedAnalyticsDeliveryNodeV4:
    node_id = "delivery"

    def __init__(
        self,
        *,
        coordinator: GovernedSalesDeliveryCoordinator,
        delivery_request: DeliveryRequestV1 | None = None,
        delivery_request_factory: Callable[[AgentRunStateV4], DeliveryRequestV1] | None = None,
    ) -> None:
        if (delivery_request is None) == (delivery_request_factory is None):
            raise ValueError("Delivery node requires exactly one request source")
        self._coordinator = coordinator
        self._delivery_request = (
            DeliveryRequestV1.model_validate(delivery_request.model_dump())
            if delivery_request is not None
            else None
        )
        self._delivery_request_factory = delivery_request_factory

    async def run(self, state, artifacts, *, cancellation) -> AgentRunStatePatchV4:
        del cancellation
        delivery_request = (
            self._delivery_request
            if self._delivery_request is not None
            else self._delivery_request_factory(state)
        )
        delivery_request = DeliveryRequestV1.model_validate(delivery_request.model_dump())
        if delivery_request.request_ref != state.request_ref:
            raise ValueError("Delivery request does not match the AgentRun request")
        if state.lifecycle in {"analysis_ready", "analysis_ready_limited"}:
            limited = state.lifecycle == "analysis_ready_limited"
            return _phase_started(
                state,
                node_id=self.node_id,
                lifecycle="delivery_planning",
                action="plan_delivery_limited" if limited else "plan_delivery",
                reason="GOVERNED_ANALYTICS_DELIVERY_PLANNING",
                target=state.analysis_output_ref.artifact_id,
            )
        if state.lifecycle != "delivery_planning":
            raise ValueError("governed analytics Delivery requires Analysis-ready state")
        output = _resolve(
            artifacts,
            state.analysis_output_ref,
            ANALYSIS_OUTPUT_ARTIFACT_KIND,
            AnalysisOutputEnvelopeV2,
        )
        if getattr(state, "execution_loop_evidence_input_ref", None) is not None:
            catalog = _resolve(
                artifacts,
                state.citation_catalog_ref,
                "evidence-citation-catalog.v3",
                EvidenceCitationCatalogV3,
            )
            _require_loop_evidence_state(state, catalog.bundle)
            if output.analysis_input_ref != state.analysis_input_ref:
                raise ValueError("loop handoff Analysis output does not match its input")
        else:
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
        frozen_at = max(state.updated_at, output.produced_at, delivery_request.requested_at)
        result, answer, report = self._coordinator.deliver(
            output,
            delivery_request=delivery_request,
            citation_catalog=catalog,
            analysis_directive=directive,
            frozen_at=frozen_at,
        )
        if result.outcome in {"not_deliverable", "refused"}:
            reason = (
                "GOVERNED_ANALYTICS_DELIVERY_NOT_DELIVERABLE"
                if result.outcome == "not_deliverable"
                else "GOVERNED_ANALYTICS_DELIVERY_REFUSED"
            )
            return _terminal(state, self.node_id, reason, frozen_at)
        if result.plan is None or answer is None or report is None:
            raise ValueError("deliverable Delivery result requires plan, view, and snapshot")
        plan_ref = artifacts.put(DELIVERY_PLAN_ARTIFACT_KIND, result.plan)
        answer_ref = artifacts.put(ANSWER_VIEW_ARTIFACT_KIND, answer)
        report_ref = artifacts.put(REPORT_SNAPSHOT_ARTIFACT_KIND, report)
        _require_ref(plan_ref, _base_ref(result.plan.to_ref()), "Delivery plan")
        _require_ref(answer_ref, _base_ref(answer.to_ref()), "Answer view")
        _require_ref(report_ref, report.to_ref(), "Report snapshot")
        degraded = result.outcome == "planned_degraded"
        reason = (
            "GOVERNED_ANALYTICS_DELIVERY_READY_DEGRADED"
            if degraded
            else "GOVERNED_ANALYTICS_DELIVERY_READY"
        )
        return AgentRunStatePatchV4(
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


def _require_loop_handoff_state(state, manifest):
    plan = manifest.plan_ref
    if (
        manifest.to_ref() != state.execution_loop_evidence_input_ref
        or manifest.request_ref != state.request_ref
        or manifest.execution_input_ref != state.execution_input_ref
        or manifest.scope_grant_ref != state.scope_grant_ref
        or manifest.runtime_lineage_ref != state.runtime_lineage_ref
        or _base_ref(manifest.directive_ref) != state.analysis_directive_ref
        or (plan.execution_plan_id, plan.execution_plan_revision, plan.execution_plan_hash)
        != (
            state.execution_plan_ref.artifact_id,
            state.execution_plan_ref.revision,
            state.execution_plan_ref.artifact_hash,
        )
        or (plan.route_plan_id, plan.route_plan_revision, plan.route_plan_hash)
        != (
            state.route_plan_ref.artifact_id,
            state.route_plan_ref.revision,
            state.route_plan_ref.artifact_hash,
        )
        or tuple(child.batch_ref for child in manifest.child_bindings) != state.execution_batch_refs
    ):
        raise ValueError("loop Evidence handoff must preserve every original state source")


def _require_loop_evidence_state(state, bundle):
    _require_loop_handoff_state(state, bundle.source_manifest)
    if bundle.to_ref() != state.evidence_bundle_ref:
        raise ValueError("loop Evidence handoff Bundle does not match its state")


def _execution_closure(state, artifacts):
    plan = _resolve(
        artifacts, state.execution_plan_ref, EXECUTION_PLAN_ARTIFACT_KIND, ExecutionPlan
    )
    execution_input = _resolve(
        artifacts,
        state.execution_input_ref,
        ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
        GovernedAnalyticsExecutionInputV2,
    )
    control = _resolve(
        artifacts,
        state.execution_control_context_ref,
        EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
        ExecutionControlContextV2,
    )
    if (
        plan != control.plan
        or execution_input.runtime_lineage != state.runtime_lineage_ref
        or execution_input.scope_grant.to_execution_ref() != state.scope_grant_ref
        or execution_input.query_envelope_ref != state.query_envelope_ref
        or execution_input.route_plan_ref != state.route_plan_ref
        or _base_ref(execution_input.analysis_directive.to_ref()) != state.analysis_directive_ref
    ):
        raise ValueError("V4 Execution artifacts do not share one exact closure")
    return plan, execution_input, control


def _phase_started(state, *, node_id, lifecycle, action, reason, target):
    return AgentRunStatePatchV4(
        agent_run_id=state.agent_run_id,
        expected_revision=state.revision,
        source_node=node_id,
        idempotency_key=_patch_key(state, node_id, "started"),
        lifecycle=lifecycle,
        next_action=_next(action, reason, target),
        append_reason_codes=(reason,),
        updated_at=state.updated_at,
    )


def _resolve(artifacts, ref, kind, expected_type):
    if ref is None:
        raise ValueError(f"required {kind} checkpoint ref is missing")
    return artifacts.resolve(ref, expected_kind=kind, expected_type=expected_type)


def _require_ref(actual, expected, label):
    if _base_ref(actual) != _base_ref(expected):
        raise ValueError(f"stored {label} ref does not match its full artifact")


def _base_ref(ref):
    return VersionedArtifactRefV1.model_validate(ref.model_dump(mode="python", round_trip=True))


def _execution_batch_ref(batch):
    return VersionedArtifactRefV1(
        artifact_id=batch.batch_id,
        artifact_schema_version=batch.schema_version,
        revision=batch.revision,
        artifact_hash=batch.batch_hash,
    )


def _next(action, reason, target=None):
    return AgentRunNextActionV2(action=action, reason_code=reason, target_ref=target)


def _patch_key(state, node_id, phase):
    return f"{state.state_id}:{state.revision}:{node_id}:{phase}"


def _terminal(state, node_id, reason, updated_at, *, analysis_output_ref=None):
    return AgentRunStatePatchV4(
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


def _execution_failed(state, batch, batch_ref, reason):
    usage = batch.budget_usage
    return AgentRunStatePatchV4(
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


__all__ = [
    "GovernedAnalyticsAnalysisNodeV4",
    "GovernedAnalyticsDeliveryNodeV4",
    "GovernedAnalyticsEvidenceNodeV4",
    "GovernedAnalyticsExecutionNodeV4",
]
