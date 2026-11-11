"""Framework-neutral Execution -> Evidence loop with at most one bounded Delta."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from time import perf_counter_ns
from typing import Literal

from pydantic import model_validator

from app.application.execution.agent_tools import ToolExecutionContext
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.execution.execution_progress import observe_phase
from app.application.execution.execution_control_context import ExecutionControlContext
from app.application.orchestration.orchestration_runtime import (
    ExecutionRunOptions,
    OrchestrationRuntime,
)
from app.domain.agent_run.delta_replanner import (
    DeltaPlanResult,
    DeltaReplanner,
    EvidenceRequirementDelta,
    build_evidence_requirement_delta,
)
from app.domain.agent_run.evidence import (
    EvidenceRequirementSpec,
    GovernedEvidenceBundle,
)
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    ExecutionResultBatch,
    PlanRef,
)
from app.domain.agent_run.plan_validator import PlanValidator
from app.domain.agent_run.state import NextAction
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyDecision,
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
    calculate_evidence_gain,
)
from app.domain.evidence.decisions import EvidenceAdmissionResult
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.ports import EvidenceIngressContext
from app.domain.observability.execution_evidence_trace import (
    ExecutionEvidenceNodeKind,
    ExecutionEvidenceTraceRecorder,
    ExecutionMode,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

EXECUTION_EVIDENCE_RUN_RESULT_SCHEMA_VERSION = "execution-evidence-run-result.v1"


class ExecutionEvidenceRunResult(ContractModel):
    schema_version: Literal[EXECUTION_EVIDENCE_RUN_RESULT_SCHEMA_VERSION] = (
        EXECUTION_EVIDENCE_RUN_RESULT_SCHEMA_VERSION
    )
    runtime_id: str
    execution_batches: tuple[ExecutionResultBatch, ...]
    admissions: tuple[EvidenceAdmissionResult, ...]
    bundles: tuple[GovernedEvidenceBundle, ...]
    sufficiency_decisions: tuple[EvidenceSufficiencyDecision, ...]
    delta_requirement: EvidenceRequirementDelta | None = None
    delta_plan_result: DeltaPlanResult | None = None
    final_decision: EvidenceSufficiencyDecision

    @model_validator(mode="after")
    def _run_is_bounded_and_closed(self) -> "ExecutionEvidenceRunResult":
        count = len(self.execution_batches)
        if count not in {1, 2}:
            raise ValueError("Execution/Evidence run must contain one or two rounds")
        if len(self.admissions) != count or len(self.bundles) != count:
            raise ValueError("every execution round needs one admission and Bundle")
        if len(self.sufficiency_decisions) not in {count, count + 1}:
            raise ValueError("decisions must cover every Bundle and an optional terminalized Delta")
        if len(self.sufficiency_decisions) == count + 1 and not (
            count == 1
            and self.sufficiency_decisions[0].outcome == "delta_required"
            and self.sufficiency_decisions[-1].outcome in {"stop_with_limitations", "refused"}
        ):
            raise ValueError("only an unexecuted Delta may add a terminal decision")
        if self.final_decision != self.sufficiency_decisions[-1]:
            raise ValueError("final decision must be the last sufficiency decision")
        if count == 2 and (
            self.delta_requirement is None
            or self.delta_plan_result is None
            or self.delta_plan_result.status != "ready"
        ):
            raise ValueError("second round requires one ready bounded Delta")
        if (
            count == 1
            and self.delta_plan_result is not None
            and (self.delta_plan_result.status == "ready")
        ):
            raise ValueError("ready Delta plan must be executed in the same run")
        return self


class ExecutionEvidenceOrchestrator:
    """Coordinates adjacent contracts without embedding a scheduler framework."""

    def __init__(
        self,
        *,
        runtime: OrchestrationRuntime,
        plan_validator: PlanValidator,
        evidence_assembler: EvidenceAssembler,
        admission_gate: EvidenceAdmissionGate,
        sufficiency_judge: EvidenceSufficiencyJudge | None = None,
        delta_replanner: DeltaReplanner | None = None,
        trace_recorder: ExecutionEvidenceTraceRecorder | None = None,
    ) -> None:
        self._runtime = runtime
        self._plan_validator = plan_validator
        self._assembler = evidence_assembler
        self._admission = admission_gate
        self._judge = sufficiency_judge or EvidenceSufficiencyJudge()
        self._replanner = delta_replanner or DeltaReplanner(max_replans=1)
        self._trace = trace_recorder

    async def run(
        self,
        plan: ExecutionPlan,
        context: ToolExecutionContext,
        requirements: tuple[EvidenceRequirementSpec, ...],
        options: ExecutionRunOptions,
        *,
        assessed_at: datetime,
    ) -> ExecutionEvidenceRunResult:
        started_at, started_tick = _trace_start()
        try:
            validated_plan = self._plan_validator.validate(plan)
        except Exception:
            self._record_stage(
                "plan_validation",
                started_at=started_at,
                started_tick=started_tick,
                status="error",
                reason_codes=("PLAN_VALIDATION_FAILED",),
                object_ref=f"execution-plan:{plan.execution_id}.{plan.revision}",
                object_hash=canonical_sha256(plan),
                max_calls=plan.max_calls,
            )
            raise
        self._record_stage(
            "plan_validation",
            started_at=started_at,
            started_tick=started_tick,
            object_ref=f"execution-plan:{plan.execution_id}.{plan.revision}",
            object_hash=canonical_sha256(plan),
            max_calls=plan.max_calls,
        )
        execution_started_at, execution_started_tick = _trace_start()
        try:
            initial_batch = await self._runtime.execute(
                validated_plan,
                context,
                options,
            )
        except Exception:
            self._record_stage(
                "capability_execution",
                started_at=execution_started_at,
                started_tick=execution_started_tick,
                status="error",
                reason_codes=("EXECUTION_RUNTIME_FAILED",),
                object_ref=(
                    f"execution-plan:{validated_plan.execution_id}.{validated_plan.revision}"
                ),
                object_hash=canonical_sha256(validated_plan),
                max_calls=validated_plan.max_calls,
            )
            raise
        self._record_batch(validated_plan, initial_batch)
        initial_admission, initial_bundle = await asyncio.to_thread(
            self._process,
            initial_batch,
            requirements,
            assessed_at=assessed_at,
        )
        remaining_calls = max(
            0, initial_batch.budget_usage.max_calls - initial_batch.budget_usage.used_calls
        )
        remaining_elapsed = max(
            0,
            initial_batch.budget_usage.max_elapsed_ms - initial_batch.budget_usage.elapsed_ms,
        )
        initial_decision = await asyncio.to_thread(
            self._judge_bundle,
            initial_bundle,
            SufficiencyEvaluationContext(
                expected_bundle_ref=_bundle_ref(initial_bundle),
                request_ref=initial_bundle.request_ref,
                plan_ref=initial_bundle.plan_ref,
                scope_grant_ref=initial_bundle.scope_grant_ref,
                runtime_ref=initial_bundle.runtime_ref,
                assessed_at=assessed_at,
                delta_attempts_used=0,
                remaining_calls=remaining_calls,
                remaining_elapsed_ms=remaining_elapsed,
            ),
            execution_round=1,
        )
        if initial_decision.outcome != "delta_required":
            self._record_analysis_handoff(initial_decision, execution_round=1)
            return self._result(
                (initial_batch,),
                (initial_admission,),
                (initial_bundle,),
                (initial_decision,),
            )

        started_at, started_tick = _trace_start()
        delta = build_evidence_requirement_delta(
            initial_bundle,
            initial_decision,
            initial_batch,
            validated_plan,
            remaining_calls=remaining_calls,
            remaining_elapsed_ms=remaining_elapsed,
            generated_at=assessed_at,
        )
        delta_plan_result = self._replanner.plan_delta(
            validated_plan,
            delta,
            planned_at=assessed_at,
        )
        self._record_stage(
            "delta_planning",
            started_at=started_at,
            started_tick=started_tick,
            status=("denied" if delta_plan_result.status == "refused" else "ok"),
            execution_mode="bounded_delta",
            object_ref=f"evidence-delta:{delta.delta_id}",
            object_hash=delta.delta_fingerprint,
            reason_codes=delta_plan_result.reason_codes,
            max_calls=delta.remaining_budget.remaining_calls,
        )
        if delta_plan_result.status != "ready" or delta_plan_result.plan is None:
            decision_started_at, decision_started_tick = _trace_start()
            stopped = _terminalize(
                initial_decision,
                outcome=(
                    "refused" if delta_plan_result.status == "refused" else "stop_with_limitations"
                ),
                reason_code=delta_plan_result.reason_codes[0],
            )
            self._record_decision(
                stopped,
                execution_round=1,
                started_at=decision_started_at,
                started_tick=decision_started_tick,
            )
            self._record_analysis_handoff(stopped, execution_round=1)
            return self._result(
                (initial_batch,),
                (initial_admission,),
                (initial_bundle,),
                (initial_decision, stopped),
                delta=delta,
                delta_plan_result=delta_plan_result,
            )

        delta_plan = self._plan_validator.validate_delta(
            validated_plan,
            delta,
            delta_plan_result,
        )
        delta_context = _delta_context(
            context,
            delta_plan,
            validated_at=assessed_at,
        )
        delta_options = ExecutionRunOptions(
            idempotency_key=f"{options.idempotency_key}:delta:{delta.delta_fingerprint[:16]}",
            expected_plan_revision=delta_plan.revision,
            execution_round=options.execution_round + 1,
            superstep=options.superstep + 1,
        )
        execution_started_at, execution_started_tick = _trace_start()
        try:
            delta_batch = await self._runtime.execute(
                delta_plan,
                delta_context,
                delta_options,
            )
        except Exception:
            self._record_stage(
                "capability_execution",
                started_at=execution_started_at,
                started_tick=execution_started_tick,
                status="error",
                execution_mode="bounded_delta",
                execution_round=2,
                superstep=delta_options.superstep,
                reason_codes=("EXECUTION_RUNTIME_FAILED",),
                object_ref=f"execution-plan:{delta_plan.execution_id}.{delta_plan.revision}",
                object_hash=canonical_sha256(delta_plan),
                max_calls=delta_plan.max_calls,
            )
            raise
        self._record_batch(
            delta_plan,
            delta_batch,
            dependency_plan=validated_plan,
        )
        delta_admission, delta_bundle = await asyncio.to_thread(
            self._process,
            delta_batch,
            requirements,
            assessed_at=assessed_at,
            previous_bundle=initial_bundle,
        )
        gain = calculate_evidence_gain(initial_bundle, delta_bundle)
        final_decision = await asyncio.to_thread(
            self._judge_bundle,
            delta_bundle,
            SufficiencyEvaluationContext(
                expected_bundle_ref=_bundle_ref(delta_bundle),
                request_ref=delta_bundle.request_ref,
                plan_ref=delta_bundle.plan_ref,
                scope_grant_ref=delta_bundle.scope_grant_ref,
                runtime_ref=delta_bundle.runtime_ref,
                assessed_at=assessed_at,
                delta_attempts_used=1,
                remaining_calls=0,
                remaining_elapsed_ms=0,
                evidence_gain=gain,
            ),
            execution_round=2,
        )
        self._record_analysis_handoff(final_decision, execution_round=2)
        return self._result(
            (initial_batch, delta_batch),
            (initial_admission, delta_admission),
            (initial_bundle, delta_bundle),
            (initial_decision, final_decision),
            delta=delta,
            delta_plan_result=delta_plan_result,
        )

    def _process(
        self,
        batch: ExecutionResultBatch,
        requirements: tuple[EvidenceRequirementSpec, ...],
        *,
        assessed_at: datetime,
        previous_bundle: GovernedEvidenceBundle | None = None,
    ) -> tuple[EvidenceAdmissionResult, GovernedEvidenceBundle]:
        observe_phase(batch.request_ref.request_id, "evidence")
        execution_mode: ExecutionMode = (
            "bounded_delta" if batch.execution_mode == "bounded_delta" else "initial"
        )
        started_at, started_tick = _trace_start()
        try:
            processing = self._assembler.ingest(
                batch,
                EvidenceIngressContext(
                    request_ref=batch.request_ref,
                    plan_ref=batch.plan_ref,
                    scope_grant_ref=batch.scope_grant_ref,
                    runtime_ref=batch.runtime_ref,
                    expected_batch_id=batch.batch_id,
                    expected_batch_revision=batch.revision,
                    expected_batch_hash=batch.batch_hash,
                ),
            )
        except Exception:
            self._record_stage(
                "normalization",
                started_at=started_at,
                started_tick=started_tick,
                status="error",
                execution_mode=execution_mode,
                execution_round=batch.execution_round,
                superstep=batch.superstep,
                object_ref=f"execution-batch:{batch.batch_id}",
                object_hash=batch.batch_hash,
                reason_codes=("EVIDENCE_INGRESS_FAILED",),
                used_calls=batch.budget_usage.used_calls,
                max_calls=batch.budget_usage.max_calls,
            )
            raise
        self._record_stage(
            "normalization",
            started_at=started_at,
            started_tick=started_tick,
            execution_mode=execution_mode,
            execution_round=batch.execution_round,
            superstep=batch.superstep,
            object_ref=f"execution-batch:{batch.batch_id}",
            object_hash=batch.batch_hash,
            item_count=len(processing.candidates),
            used_calls=batch.budget_usage.used_calls,
            max_calls=batch.budget_usage.max_calls,
        )
        started_at, started_tick = _trace_start()
        try:
            admission = self._admission.admit(processing, assessed_at=assessed_at)
        except Exception:
            self._record_stage(
                "evidence_validation",
                started_at=started_at,
                started_tick=started_tick,
                status="error",
                execution_mode=execution_mode,
                execution_round=batch.execution_round,
                superstep=batch.superstep,
                object_ref=f"execution-batch:{batch.batch_id}",
                object_hash=batch.batch_hash,
                reason_codes=("EVIDENCE_ADMISSION_FAILED",),
                item_count=len(processing.candidates),
                used_calls=batch.budget_usage.used_calls,
                max_calls=batch.budget_usage.max_calls,
            )
            raise
        self._record_stage(
            "evidence_validation",
            started_at=started_at,
            started_tick=started_tick,
            execution_mode=execution_mode,
            execution_round=batch.execution_round,
            superstep=batch.superstep,
            object_ref=f"evidence-admission:{admission.result_hash[:32]}",
            object_hash=admission.result_hash,
            item_count=len(admission.items),
            used_calls=batch.budget_usage.used_calls,
            max_calls=batch.budget_usage.max_calls,
        )
        started_at, started_tick = _trace_start()
        try:
            bundle = self._assembler.assemble_bundle(
                admission,
                requirements,
                built_at=assessed_at,
                previous_bundle=previous_bundle,
            )
        except Exception:
            self._record_stage(
                "coverage",
                started_at=started_at,
                started_tick=started_tick,
                status="error",
                execution_mode=execution_mode,
                execution_round=batch.execution_round,
                superstep=batch.superstep,
                object_ref=f"evidence-admission:{admission.result_hash[:32]}",
                object_hash=admission.result_hash,
                reason_codes=("EVIDENCE_BUNDLE_FAILED",),
                item_count=len(admission.items),
                used_calls=batch.budget_usage.used_calls,
                max_calls=batch.budget_usage.max_calls,
            )
            raise
        self._record_stage(
            "coverage",
            started_at=started_at,
            started_tick=started_tick,
            execution_mode=execution_mode,
            execution_round=batch.execution_round,
            superstep=batch.superstep,
            object_ref=f"evidence-bundle:{bundle.bundle_id}.{bundle.revision}",
            object_hash=bundle.bundle_hash,
            item_count=len(bundle.items),
            used_calls=batch.budget_usage.used_calls,
            max_calls=batch.budget_usage.max_calls,
        )
        return admission, bundle

    def _record_stage(
        self,
        kind: ExecutionEvidenceNodeKind,
        *,
        started_at: datetime,
        started_tick: int,
        status: Literal["ok", "error", "denied", "skipped"] = "ok",
        execution_mode: ExecutionMode = "initial",
        execution_round: int = 1,
        superstep: int = 0,
        object_ref: str | None = None,
        object_hash: str | None = None,
        reason_codes: tuple[str, ...] = (),
        item_count: int = 0,
        used_calls: int = 0,
        max_calls: int = 0,
    ) -> None:
        if self._trace is None:
            return
        try:
            completed_at = datetime.now(UTC)
            self._trace.record_stage(
                kind,
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=max(0, (perf_counter_ns() - started_tick) // 1_000_000),
                status=status,
                execution_mode=execution_mode,
                execution_round=execution_round,
                superstep=superstep,
                object_ref=object_ref,
                object_hash=object_hash,
                reason_codes=reason_codes,
                item_count=item_count,
                used_calls=used_calls,
                max_calls=max_calls,
            )
        except Exception:
            pass

    def _record_batch(
        self,
        plan: ExecutionPlan,
        batch: ExecutionResultBatch,
        *,
        dependency_plan: ExecutionPlan | None = None,
    ) -> None:
        if self._trace is None:
            return
        try:
            self._trace.record_execution_batch(
                plan,
                batch,
                dependency_plan=dependency_plan,
            )
        except Exception:
            pass

    def _record_decision(
        self,
        decision: EvidenceSufficiencyDecision,
        *,
        execution_round: int,
        started_at: datetime,
        started_tick: int,
    ) -> None:
        self._record_stage(
            "sufficiency",
            started_at=started_at,
            started_tick=started_tick,
            status=("denied" if decision.outcome == "refused" else "ok"),
            execution_mode=("bounded_delta" if execution_round > 1 else "initial"),
            execution_round=execution_round,
            object_ref=f"sufficiency:{decision.decision_id}",
            object_hash=decision.decision_hash,
            reason_codes=decision.reason_codes,
            item_count=len(decision.requirement_coverage),
        )

    def _judge_bundle(
        self,
        bundle: GovernedEvidenceBundle,
        context: SufficiencyEvaluationContext,
        *,
        execution_round: int,
    ) -> EvidenceSufficiencyDecision:
        started_at, started_tick = _trace_start()
        try:
            decision = self._judge.judge(bundle, context)
        except Exception:
            self._record_stage(
                "sufficiency",
                started_at=started_at,
                started_tick=started_tick,
                status="error",
                execution_mode=("bounded_delta" if execution_round > 1 else "initial"),
                execution_round=execution_round,
                object_ref=f"evidence-bundle:{bundle.bundle_id}.{bundle.revision}",
                object_hash=bundle.bundle_hash,
                reason_codes=("EVIDENCE_SUFFICIENCY_FAILED",),
                item_count=len(bundle.requirement_coverage),
            )
            raise
        self._record_decision(
            decision,
            execution_round=execution_round,
            started_at=started_at,
            started_tick=started_tick,
        )
        return decision

    def _record_analysis_handoff(
        self,
        decision: EvidenceSufficiencyDecision,
        *,
        execution_round: int,
    ) -> None:
        if decision.next_action.action not in {
            "continue_to_analysis",
            "continue_to_analysis_limited",
        }:
            return
        started_at, started_tick = _trace_start()
        self._record_stage(
            "analysis_handoff",
            started_at=started_at,
            started_tick=started_tick,
            execution_mode=("bounded_delta" if execution_round > 1 else "initial"),
            execution_round=execution_round,
            object_ref=f"evidence-bundle:{decision.bundle_ref.artifact_id}.{decision.bundle_ref.revision}",
            object_hash=decision.bundle_hash,
            reason_codes=decision.reason_codes,
        )

    def _result(
        self,
        batches: tuple[ExecutionResultBatch, ...],
        admissions: tuple[EvidenceAdmissionResult, ...],
        bundles: tuple[GovernedEvidenceBundle, ...],
        decisions: tuple[EvidenceSufficiencyDecision, ...],
        *,
        delta: EvidenceRequirementDelta | None = None,
        delta_plan_result: DeltaPlanResult | None = None,
    ) -> ExecutionEvidenceRunResult:
        return ExecutionEvidenceRunResult(
            runtime_id=self._runtime.runtime_id,
            execution_batches=batches,
            admissions=admissions,
            bundles=bundles,
            sufficiency_decisions=decisions,
            delta_requirement=delta,
            delta_plan_result=delta_plan_result,
            final_decision=decisions[-1],
        )


def _delta_context(
    context: ToolExecutionContext,
    plan: ExecutionPlan,
    *,
    validated_at: datetime,
) -> ToolExecutionContext:
    parent = context.control.plan_ref
    plan_ref = PlanRef(
        route_plan_id=parent.route_plan_id,
        route_plan_revision=parent.route_plan_revision,
        route_plan_hash=parent.route_plan_hash,
        execution_plan_id=plan.execution_id,
        execution_plan_revision=plan.revision,
        execution_plan_hash=canonical_sha256(plan),
    )
    control = ExecutionControlContext(
        plan=plan,
        plan_ref=plan_ref,
        binding=context.control.binding,
        validated_at=validated_at,
    )
    return context.model_copy(update={"control": control})


def _terminalize(
    decision: EvidenceSufficiencyDecision,
    *,
    outcome: Literal["stop_with_limitations", "refused"],
    reason_code: str,
) -> EvidenceSufficiencyDecision:
    action = "refuse" if outcome == "refused" else "continue_to_analysis_limited"
    fingerprint = canonical_sha256(
        {
            "prior_decision_hash": decision.decision_hash,
            "outcome": outcome,
            "reason_code": reason_code,
        }
    )
    return EvidenceSufficiencyDecision(
        decision_id=f"sufficiency-{fingerprint[:24]}",
        bundle_ref=decision.bundle_ref,
        bundle_hash=decision.bundle_hash,
        outcome=outcome,
        requirement_coverage=decision.requirement_coverage,
        unresolved_requirement_ids=(
            () if outcome == "refused" else decision.unresolved_requirement_ids
        ),
        reason_codes=(reason_code,),
        next_action=NextAction(
            action=action,
            reason_code=reason_code,
            target_ref=decision.bundle_ref.artifact_id,
        ),
        assessed_at=decision.assessed_at,
    )


def _bundle_ref(bundle: GovernedEvidenceBundle) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=bundle.bundle_id,
        revision=bundle.revision,
        artifact_hash=bundle.bundle_hash,
    )


def _trace_start() -> tuple[datetime, int]:
    return datetime.now(UTC), perf_counter_ns()
