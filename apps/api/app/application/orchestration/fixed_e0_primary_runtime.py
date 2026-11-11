"""P3 fixed-E0 primary adapter with one macro runtime and one executor batch.

This module intentionally owns neither a capability DAG nor a retry loop.  It
adapts a sealed P2 compilation into the existing five-layer macro runtime and
uses ``OrchestrationRuntime`` as the only path to ``PlanExecutor``.
"""

from __future__ import annotations

from app.domain.agent_run.verified_section import VerifiedSectionConsumerFactory

import logging
import anyio
from collections.abc import Callable
from datetime import UTC, datetime
from time import monotonic, monotonic_ns
from typing import Protocol

from app.application.execution.agent_tools import ToolExecutionContext
from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.application.analysis.analysis_strategy_selection import select_analysis_strategy
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContext,
    ArtifactResolver,
    ModelArtifactCodec,
    RequestScopedArtifactResolver,
)
from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.analysis.document_table_data_view_projector_v1 import (
    DocumentTableDataViewProjectorV1,
)
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.application.execution.execution_control_context import build_execution_control_context
from app.application.orchestration.five_layer_runtime import FiveLayerRunOptions, FiveLayerRuntime
from app.application.orchestration.orchestration_runtime import (
    ExecutionRunOptions,
    OrchestrationRuntime,
)
from app.application.query_routing.route_plan_analysis_directive_resolver import (
    RoutePlanAnalysisDirectiveResolver,
)
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.core.config import FeatureFlags
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_strategy_ports import AnalysisStrategyPort
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.delivery_v1 import DeliveryPlanRequestV1, DeliveryRequestV1
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.application.model_access.model_evidence_scope import model_evidence_scope
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import ArtifactRef, ExecutionResultBatch, RuntimeRef
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import (
    AgentRunNextActionV2,
    AgentRunStatePatchV2,
    AgentRunStateV2,
    SafeRunErrorV2,
)
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyDecision,
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
)
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.ports import EvidenceIngressContext
from app.domain.evidence.knowledge_skill_fusion import fuse_knowledge_candidates
from app.domain.observability.execution_evidence_trace import (
    FixedE0RetrievalSpanProjection,
    record_fixed_e0_retrieval_span,
    record_fixed_e0_stage_span,
)
from app.domain.observability.sink import ObservabilitySink
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.skill_runtime.fixed_e0_primary import (
    FixedE0AnalysisArtifactV1,
    FixedE0AnalysisRequestV1,
    FixedE0DeliveryArtifactV1,
    FixedE0PrimaryContextPacketV1,
    FixedE0PrimaryRunResultV1,
)
from app.domain.skill_runtime.fixed_e0_compile import KnowledgeSkillCompileRequestV2
from app.domain.skill_runtime.knowledge_retrieval_contract import (
    KNOWLEDGE_MULTI_KB_RETRIEVAL_V1,
    require_exact_multi_kb_node_scope,
)


logger = logging.getLogger(__name__)


class FixedE0PrimaryRuntimeError(RuntimeError):
    """Payload-free stable failure at the P3 primary boundary."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class FixedE0AnalysisPort(Protocol):
    def run(
        self,
        *,
        packet: FixedE0PrimaryContextPacketV1,
        evidence: GovernedEvidenceBundle,
        sufficiency: EvidenceSufficiencyDecision,
        analysis_request_ref: ArtifactRef,
        observed_at: datetime,
    ) -> FixedE0AnalysisArtifactV1: ...


class FixedE0DeliveryPort(Protocol):
    def run(
        self,
        *,
        evidence: GovernedEvidenceBundle,
        analysis: FixedE0AnalysisArtifactV1,
        locale: str,
        timezone: str,
        observed_at: datetime,
    ) -> FixedE0DeliveryArtifactV1: ...


class BatchFirstDocumentAnalysis:
    """Analysis-only adapter; it consumes governed Evidence and calls no Tool."""

    def __init__(
        self,
        *,
        strategy: AnalysisStrategyPort | None = None,
        knowledge_strategy: AnalysisStrategyPort | None = None,
        verifier: ClaimVerifierV2 | None = None,
        budget: AnalysisBudget | None = None,
        section_consumer_factory: VerifiedSectionConsumerFactory | None = None,
    ) -> None:
        self._resolver = RoutePlanAnalysisDirectiveResolver()
        self._section_consumer_factory = section_consumer_factory
        self._handoff = AnalysisHandoffServiceV2()
        self._strategy = strategy or StructuralAnalysisStrategy()
        self._knowledge_strategy = knowledge_strategy
        self._verifier = verifier or ClaimVerifierV2()
        self._snapshot_builder = VerifiedSnapshotBuilderV2()
        self._data_view_projector = DocumentTableDataViewProjectorV1()
        self._output_adapter = AnalysisOutputAdapterV1()
        self._budget = budget or AnalysisBudget(
            max_claims=256,
            max_comparison_cells=4096,
            max_output_tokens=8192,
            max_duration_ms=15_000,
        )

    def run(
        self,
        *,
        packet: FixedE0PrimaryContextPacketV1,
        evidence: GovernedEvidenceBundle,
        sufficiency: EvidenceSufficiencyDecision,
        analysis_request_ref: ArtifactRef,
        observed_at: datetime,
    ) -> FixedE0AnalysisArtifactV1:
        resolution = self._resolver.resolve(
            packet.route_plan,
            evidence,
            analysis_directive=packet.analysis_directive,
            analysis_directive_decision=packet.analysis_directive_decision,
        )
        if resolution.directive is None:
            raise FixedE0PrimaryRuntimeError(resolution.reason_codes[0])
        handoff = self._handoff.prepare(
            AnalysisHandoffRequestV2.create(
                handoff_request_id=(
                    f"fixed-e0-analysis-handoff-{canonical_sha256({'request': packet.request_ref.request_id, 'bundle': evidence.bundle_hash})[:24]}"
                ),
                idempotency_key=f"fixed-e0-analysis:{packet.request_ref.request_id}",
                evidence=evidence,
                sufficiency_decision=sufficiency,
                directive_decision=packet.analysis_directive_decision,
                directive=resolution.directive,
                budget=self._budget,
                limitations=tuple(
                    sorted(
                        {
                            code
                            for item in evidence.items
                            for code in item.admission_limitation_codes
                        }
                    )
                ),
                handoff_at=observed_at,
            )
        )
        if handoff.analysis_input is None:
            raise FixedE0PrimaryRuntimeError(handoff.decision.reason_codes[0])
        deadline_ns = monotonic_ns() + self._budget.max_duration_ms * 1_000_000
        strategy = select_analysis_strategy(
            packet.route_plan,
            default=self._strategy,
            knowledge=self._knowledge_strategy,
        )
        candidates = strategy.propose(handoff.analysis_input)
        verification = self._verifier.verify(
            handoff.analysis_input,
            candidates,
            deadline_ns=deadline_ns,
            section_consumer=self._section_consumer_factory(handoff.analysis_input)
            if self._section_consumer_factory
            else None,
        )
        if strategy is self._knowledge_strategy and verification.outcome in {
            "refused",
            "budget_exceeded",
        }:
            reasons = (
                candidates.reason_codes
                if candidates.outcome in {"unsupported", "budget_exceeded"}
                else tuple(item.reason_code for item in verification.rejected_claims)
                or verification.reason_codes
            )
            raise FixedE0PrimaryRuntimeError(reasons[0])
        snapshot_result = self._snapshot_builder.build(handoff.analysis_input, verification)
        verified_data_views = (
            self._data_view_projector.project(
                resolution.directive, evidence, snapshot_result.snapshot
            )
            if snapshot_result.snapshot is not None
            else ()
        )
        output = self._output_adapter.adapt(
            handoff,
            snapshot_result,
            verified_data_views=verified_data_views,
            produced_at=observed_at,
        )
        return FixedE0AnalysisArtifactV1(
            analysis_artifact_id=(
                f"fixed-e0-analysis-{canonical_sha256({'request': packet.request_ref.request_id, 'output': output.content_hash})[:24]}"
            ),
            analysis_request_ref=analysis_request_ref,
            analysis_output=output,
            snapshot_result=snapshot_result,
            created_at=observed_at,
        )


class BatchFirstDocumentDelivery:
    """Delivery-only adapter; it consumes verified Analysis and Evidence IDs."""

    def __init__(self) -> None:
        self._catalog_builder = EvidenceCitationCatalogBuilderV1()
        self._planner = DeterministicDeliveryPlannerV1()
        self._projector = DeterministicAnswerViewProjectorV1()

    def run(
        self,
        *,
        evidence: GovernedEvidenceBundle,
        analysis: FixedE0AnalysisArtifactV1,
        locale: str,
        timezone: str,
        observed_at: datetime,
    ) -> FixedE0DeliveryArtifactV1:
        output = analysis.analysis_output
        snapshot = analysis.snapshot_result.snapshot
        if snapshot is None or output.outcome not in {
            "deliverable",
            "deliverable_with_limitations",
        }:
            raise FixedE0PrimaryRuntimeError("ANALYSIS_OUTPUT_NOT_DELIVERABLE")
        server_catalog = self._catalog_builder.build_server_catalog(
            evidence,
            require_knowledge_base_lineage=True,
        )
        catalog = server_catalog.public_catalog
        request_hash = canonical_sha256(
            {
                "analysis": output.content_hash,
                "catalog": canonical_sha256(catalog),
                "locale": locale,
                "timezone": timezone,
            }
        )
        request = DeliveryRequestV1(
            delivery_request_id=f"fixed-e0-delivery-request-{request_hash[:24]}",
            request_ref=output.request_ref,
            surface="chat",
            format="view_model",
            detail_level="standard",
            locale=locale,
            timezone=timezone,
            requested_at=observed_at,
        )
        result = self._planner.plan(
            DeliveryPlanRequestV1(
                idempotency_key=f"fixed-e0-delivery:{request_hash}",
                analysis_output=output,
                analysis_output_ref=output.to_ref(),
                delivery_request=request,
                citation_catalog=catalog,
            ),
            snapshot,
        )
        if result.plan is None:
            raise FixedE0PrimaryRuntimeError(result.reason_codes[0])
        view = self._projector.project(
            result,
            output,
            snapshot,
            catalog,
            server_citation_catalog=server_catalog,
        )
        return FixedE0DeliveryArtifactV1(
            delivery_artifact_id=f"fixed-e0-delivery-{canonical_sha256({'plan': result.plan.content_hash, 'view': view.content_hash})[:24]}",
            analysis_artifact_ref=analysis.to_ref(),
            delivery_plan=result.plan,
            answer_view=view,
            created_at=observed_at,
        )


class _ExecutionNode:
    node_id = "execution"

    def __init__(
        self,
        runtime: OrchestrationRuntime,
        clock: Callable[[], datetime],
        observability_sink: ObservabilitySink | None = None,
    ) -> None:
        self._runtime, self._clock = runtime, clock
        self._observability_sink = observability_sink

    async def run(
        self, state: AgentRunStateV2, artifacts: ArtifactResolver
    ) -> AgentRunStatePatchV2:
        if state.lifecycle == "route_ready":
            return _patch(
                state,
                self.node_id,
                "executing",
                "execute_plan",
                "FIXED_E0_EXECUTION_STARTED",
                self._clock(),
            )
        try:
            packet = _resolve_packet(state, artifacts, "execution")
            plan = _resolve(
                state.execution_plan_ref,
                artifacts,
                "execution-plan",
                ExecutionPlan,
                state,
                "execution",
            )
            _assert_execution_closure(packet, plan)
            control = build_execution_control_context(
                plan, validated_at=packet.compile_request.scope_grant.issued_at
            )
            node = plan.nodes[0]
            knowledge_scope = (
                packet.compile_request.knowledge_scope
                if isinstance(packet.compile_request, KnowledgeSkillCompileRequestV2)
                else None
            )
            context = ToolExecutionContext(
                control=control,
                effective_query=packet.route_plan.query_resolution.effective_query,
                knowledge_base_id=(
                    node.knowledge_base_ids[0] if len(node.knowledge_base_ids) == 1 else None
                ),
                source_ids=tuple(sorted(node.source_ids)),
                document_ids=tuple(sorted(node.document_ids)),
                attachment_refs=tuple(sorted(node.attachment_refs)),
                knowledge_scope=knowledge_scope,
            )
            try:
                batch = await self._runtime.execute(
                    plan,
                    context,
                    ExecutionRunOptions(
                        idempotency_key=f"fixed-e0:{state.agent_run_id}:{plan.execution_id}:r1",
                        expected_plan_revision=plan.revision,
                        execution_round=1,
                        superstep=state.control_state.superstep,
                    ),
                )
            except FixedE0PrimaryRuntimeError:
                raise
            except Exception as exc:
                raise FixedE0PrimaryRuntimeError("FIXED_E0_EXECUTOR_FAILED") from exc
            _assert_batch_closure(packet, plan, batch)
            if knowledge_scope is not None:
                record_fixed_e0_retrieval_span(
                    self._observability_sink,
                    trace_id=batch.request_ref.trace_id,
                    release_id=batch.runtime_ref.release_id,
                    projection=FixedE0RetrievalSpanProjection(
                        stage="request",
                        selected_kb_count=len(knowledge_scope.sources),
                        tool_calls=batch.budget_usage.used_calls,
                    ),
                    started_at=batch.started_at,
                    completed_at=batch.completed_at,
                    duration_ms=max(
                        0, int((batch.completed_at - batch.started_at).total_seconds() * 1000)
                    ),
                    status=(
                        "ok"
                        if all(item.status in {"ok", "empty"} for item in batch.results)
                        else "error"
                    ),
                )
            try:
                batch_ref = artifacts.put(
                    "execution-batch", batch, access=_access(state, "execution")
                )
            except Exception as exc:
                raise FixedE0PrimaryRuntimeError(
                    "FIXED_E0_EXECUTION_ARTIFACT_STORE_FAILED"
                ) from exc
            budget = ExecutionBudgetState(
                max_calls=state.budget_state.max_calls,
                used_calls=batch.budget_usage.used_calls,
                max_elapsed_ms=state.budget_state.max_elapsed_ms,
                elapsed_ms=batch.budget_usage.elapsed_ms,
            )
            return _patch(
                state,
                self.node_id,
                "execution_ready",
                "process_evidence",
                "FIXED_E0_EXECUTION_READY",
                self._clock(),
                append_execution_batch_refs=(batch_ref,),
                budget_state=budget,
            )
        except Exception as exc:
            return _refusal_patch(
                state, self.node_id, _stable_code(exc, "FIXED_E0_EXECUTION_FAILED"), self._clock()
            )


class _EvidenceNode:
    node_id = "evidence"

    def __init__(
        self,
        assembler: EvidenceAssembler,
        admission: EvidenceAdmissionGate,
        clock: Callable[[], datetime],
        observability_sink: ObservabilitySink | None = None,
    ) -> None:
        self._assembler, self._admission, self._clock = assembler, admission, clock
        self._observability_sink = observability_sink

    async def run(
        self, state: AgentRunStateV2, artifacts: ArtifactResolver
    ) -> AgentRunStatePatchV2:
        if state.lifecycle == "execution_ready":
            return _patch(
                state,
                self.node_id,
                "evidence_processing",
                "process_evidence",
                "FIXED_E0_EVIDENCE_STARTED",
                self._clock(),
            )
        try:
            packet = _resolve_packet(state, artifacts, "evidence")
            batch = _resolve(
                state.execution_batch_refs[-1],
                artifacts,
                "execution-batch",
                ExecutionResultBatch,
                state,
                "evidence",
            )
            if isinstance(packet.compile_request, KnowledgeSkillCompileRequestV2) and any(
                item.status not in {"ok", "empty"} for item in batch.results
            ):
                # Preserve the failed batch and budget for audit, but never
                # interpret a denied/unavailable backend as absence of evidence.
                # The batch is request-scoped; retain only its safe failure
                # identity in the existing process log before it is released.
                for item in batch.results:
                    if item.status not in {"ok", "empty"}:
                        logger.warning(
                            "knowledge skill retrieval unavailable "
                            "request_id=%s trace_id=%s tool_id=%s status=%s error_code=%s",
                            batch.request_ref.request_id,
                            batch.request_ref.trace_id,
                            item.capability_ref.capability_id,
                            item.status,
                            item.error.code if item.error is not None else None,
                            extra={"request_id": batch.request_ref.request_id},
                        )
                raise FixedE0PrimaryRuntimeError("KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE")
            ingress = EvidenceIngressContext(
                request_ref=batch.request_ref,
                plan_ref=batch.plan_ref,
                scope_grant_ref=batch.scope_grant_ref,
                runtime_ref=batch.runtime_ref,
                expected_batch_id=batch.batch_id,
                expected_batch_revision=batch.revision,
                expected_batch_hash=batch.batch_hash,
            )
            processing = self._assembler.ingest(batch, ingress)
            if isinstance(packet.compile_request, KnowledgeSkillCompileRequestV2):
                # The hash-sealed context packet already carries the compilation;
                # Evidence is not permitted to read the Execution plan artifact.
                plan = packet.compilation.execution_plan
                _assert_batch_closure(packet, plan, batch)
                ranking_stage = None
                if (
                    plan.nodes[0].inputs.get("knowledge_retrieval_contract")
                    == KNOWLEDGE_MULTI_KB_RETRIEVAL_V1
                ):
                    ranking_stage = require_exact_multi_kb_node_scope(
                        plan.nodes[0], packet.compile_request.knowledge_scope
                    )
                if ranking_stage != "retrieval_finalized":
                    fusion_started_at = self._clock()
                    fusion_started = monotonic()
                    processing = fuse_knowledge_candidates(
                        processing,
                        tuple(
                            source.kb_id
                            for source in packet.compile_request.knowledge_scope.sources
                        ),
                    )
                    record_fixed_e0_retrieval_span(
                        self._observability_sink,
                        trace_id=batch.request_ref.trace_id,
                        release_id=batch.runtime_ref.release_id,
                        projection=FixedE0RetrievalSpanProjection(
                            stage="evidence_fusion",
                            selected_kb_count=len(packet.compile_request.knowledge_scope.sources),
                        ),
                        started_at=fusion_started_at,
                        completed_at=self._clock(),
                        duration_ms=max(0, int((monotonic() - fusion_started) * 1000)),
                    )
            admitted = self._admission.admit(processing, assessed_at=self._clock())
            bundle = self._assembler.assemble_bundle(
                admitted, packet.evidence_requirements, built_at=self._clock()
            )
            decision = EvidenceSufficiencyJudge().judge(
                bundle,
                SufficiencyEvaluationContext(
                    expected_bundle_ref=ArtifactRef(
                        artifact_id=bundle.bundle_id,
                        revision=bundle.revision,
                        artifact_hash=bundle.bundle_hash,
                    ),
                    request_ref=batch.request_ref,
                    plan_ref=batch.plan_ref,
                    scope_grant_ref=batch.scope_grant_ref,
                    runtime_ref=batch.runtime_ref,
                    assessed_at=self._clock(),
                    delta_attempts_used=0,
                    remaining_calls=0,
                    remaining_elapsed_ms=max(
                        0, state.budget_state.max_elapsed_ms - state.budget_state.elapsed_ms
                    ),
                ),
            )
            bundle_ref = artifacts.put(
                "governed-evidence-bundle", bundle, access=_access(state, "evidence")
            )
            analysis_request = FixedE0AnalysisRequestV1(
                analysis_request_id=f"fixed-e0-analysis-request-{canonical_sha256({'bundle': bundle.bundle_hash, 'decision': decision.decision_hash})[:24]}",
                context_packet_ref=packet.to_ref(),
                evidence_bundle_ref=bundle_ref,
                sufficiency_decision=decision,
                created_at=self._clock(),
            )
            analysis_request_ref = artifacts.put(
                "fixed-e0-analysis-request", analysis_request, access=_access(state, "evidence")
            )
            limited = decision.outcome != "sufficient"
            return _patch(
                state,
                self.node_id,
                "evidence_ready_limited" if limited else "evidence_ready",
                "run_analysis_limited" if limited else "run_analysis",
                "FIXED_E0_EVIDENCE_LIMITED" if limited else "FIXED_E0_EVIDENCE_READY",
                self._clock(),
                evidence_bundle_ref=bundle_ref,
                analysis_input_ref=analysis_request_ref,
            )
        except Exception as exc:
            return _refusal_patch(
                state, self.node_id, _stable_code(exc, "FIXED_E0_EVIDENCE_FAILED"), self._clock()
            )


class _AnalysisNode:
    node_id = "analysis"

    def __init__(
        self,
        service: FixedE0AnalysisPort,
        clock: Callable[[], datetime],
        observability_sink: ObservabilitySink | None = None,
    ) -> None:
        self._service, self._clock = service, clock
        self._observability_sink = observability_sink

    async def run(
        self, state: AgentRunStateV2, artifacts: ArtifactResolver
    ) -> AgentRunStatePatchV2:
        if state.lifecycle in {"evidence_ready", "evidence_ready_limited"}:
            return _patch(
                state,
                self.node_id,
                "analyzing",
                state.next_action.action,
                "FIXED_E0_ANALYSIS_STARTED",
                self._clock(),
            )
        stage_started_at = self._clock()
        stage_started = monotonic()
        stage_completed = False
        try:
            packet = _resolve_packet(state, artifacts, "analysis")
            evidence = _resolve(
                state.evidence_bundle_ref,
                artifacts,
                "governed-evidence-bundle",
                GovernedEvidenceBundle,
                state,
                "analysis",
            )
            request = _resolve(
                state.analysis_input_ref,
                artifacts,
                "fixed-e0-analysis-request",
                FixedE0AnalysisRequestV1,
                state,
                "analysis",
            )
            # Analysis ports are synchronous and may invoke a bounded model.
            # Keep the API event loop available for other users and revocation.
            with model_evidence_scope(evidence):
                analysis = await anyio.to_thread.run_sync(
                    lambda: self._service.run(
                        packet=packet,
                        evidence=evidence,
                        sufficiency=request.sufficiency_decision,
                        analysis_request_ref=request.to_ref(),
                        observed_at=self._clock(),
                    )
                )
            ref = artifacts.put(
                "fixed-e0-analysis-artifact", analysis, access=_access(state, "analysis")
            )
            if analysis.analysis_output.outcome not in {
                "deliverable",
                "deliverable_with_limitations",
            }:
                return _refusal_patch(
                    state, self.node_id, "ANALYSIS_OUTPUT_NOT_DELIVERABLE", self._clock()
                )
            limited = analysis.analysis_output.outcome == "deliverable_with_limitations"
            patch = _patch(
                state,
                self.node_id,
                "analysis_ready_limited" if limited else "analysis_ready",
                "plan_delivery_limited" if limited else "plan_delivery",
                "FIXED_E0_ANALYSIS_READY",
                self._clock(),
                analysis_output_ref=ref,
            )
            stage_completed = True
            return patch
        except Exception as exc:
            return _refusal_patch(
                state, self.node_id, _stable_code(exc, "FIXED_E0_ANALYSIS_FAILED"), self._clock()
            )
        finally:
            record_fixed_e0_stage_span(
                self._observability_sink,
                trace_id=state.request_ref.trace_id,
                release_id=state.runtime_ref.release_id,
                stage="analysis",
                started_at=stage_started_at,
                completed_at=self._clock(),
                duration_ms=max(0, int((monotonic() - stage_started) * 1000)),
                status="ok" if stage_completed else "error",
            )


class _DeliveryNode:
    node_id = "delivery"

    def __init__(
        self,
        service: FixedE0DeliveryPort,
        clock: Callable[[], datetime],
        delivery_sink: Callable[[FixedE0DeliveryArtifactV1], None] | None = None,
        observability_sink: ObservabilitySink | None = None,
    ) -> None:
        self._service, self._clock, self._delivery_sink = service, clock, delivery_sink
        self._observability_sink = observability_sink

    async def run(
        self, state: AgentRunStateV2, artifacts: ArtifactResolver
    ) -> AgentRunStatePatchV2:
        if state.lifecycle in {"analysis_ready", "analysis_ready_limited"}:
            return _patch(
                state,
                self.node_id,
                "delivery_planning",
                state.next_action.action,
                "FIXED_E0_DELIVERY_STARTED",
                self._clock(),
            )
        stage_started_at = self._clock()
        stage_started = monotonic()
        stage_completed = False
        try:
            packet = _resolve_packet(state, artifacts, "delivery")
            evidence = _resolve(
                state.evidence_bundle_ref,
                artifacts,
                "governed-evidence-bundle",
                GovernedEvidenceBundle,
                state,
                "delivery",
            )
            analysis = _resolve(
                state.analysis_output_ref,
                artifacts,
                "fixed-e0-analysis-artifact",
                FixedE0AnalysisArtifactV1,
                state,
                "delivery",
            )
            delivery = self._service.run(
                evidence=evidence,
                analysis=analysis,
                locale=packet.locale,
                timezone=packet.timezone,
                observed_at=self._clock(),
            )
            artifacts.put("fixed-e0-delivery-artifact", delivery, access=_access(state, "delivery"))
            if self._delivery_sink is not None:
                self._delivery_sink(delivery)
            patch = _patch(
                state,
                self.node_id,
                "delivery_ready",
                "persist_delivery",
                "FIXED_E0_DELIVERY_READY",
                self._clock(),
                delivery_plan_ref=ArtifactRef(
                    artifact_id=delivery.delivery_plan.delivery_plan_id,
                    revision=1,
                    artifact_hash=delivery.delivery_plan.content_hash,
                ),
                answer_view_ref=ArtifactRef(
                    artifact_id=delivery.answer_view.view_model_id,
                    revision=1,
                    artifact_hash=delivery.answer_view.content_hash,
                ),
            )
            stage_completed = True
            return patch
        except Exception as exc:
            return _refusal_patch(
                state, self.node_id, _stable_code(exc, "FIXED_E0_DELIVERY_FAILED"), self._clock()
            )
        finally:
            record_fixed_e0_stage_span(
                self._observability_sink,
                trace_id=state.request_ref.trace_id,
                release_id=state.runtime_ref.release_id,
                stage="delivery",
                started_at=stage_started_at,
                completed_at=self._clock(),
                duration_ms=max(0, int((monotonic() - stage_started) * 1000)),
                status="ok" if stage_completed else "error",
            )


class FixedE0PrimaryRuntime:
    """P3 entry point. The macro runtime owns transitions; this class owns setup only."""

    runtime_id = "fixed-e0-primary-runtime.v1"

    def __init__(
        self,
        *,
        flags: FeatureFlags,
        orchestration_runtime: OrchestrationRuntime,
        evidence_assembler: EvidenceAssembler,
        evidence_admission_gate: EvidenceAdmissionGate
        | Callable[[RuntimeRef], EvidenceAdmissionGate],
        analysis_service: FixedE0AnalysisPort | None = None,
        delivery_service: FixedE0DeliveryPort | None = None,
        clock: Callable[[], datetime] | None = None,
        macro_runtime_factory: Callable[..., FiveLayerRuntime] = CurrentFiveLayerRuntime,
        observability_sink: ObservabilitySink | None = None,
    ) -> None:
        self._flags, self._clock = flags, (clock or (lambda: datetime.now(UTC)))
        self._artifacts = RequestScopedArtifactResolver(_codecs(), clock=self._clock)
        self._orchestration_runtime = orchestration_runtime
        self._evidence_assembler = evidence_assembler
        self._evidence_admission_gate = evidence_admission_gate
        self._analysis_service = analysis_service or BatchFirstDocumentAnalysis()
        self._delivery_service = delivery_service or BatchFirstDocumentDelivery()
        self._macro_runtime_factory = macro_runtime_factory
        self._observability_sink = observability_sink

    def _macro(
        self,
        *,
        packet: FixedE0PrimaryContextPacketV1,
        delivery_sink: Callable[[FixedE0DeliveryArtifactV1], None] | None,
    ) -> FiveLayerRuntime:
        admission = self._evidence_admission_gate
        if callable(admission):
            admission = admission(packet.compile_request.runtime_ref)
        return self._macro_runtime_factory(
            nodes=(
                _ExecutionNode(self._orchestration_runtime, self._clock, self._observability_sink),
                _EvidenceNode(
                    self._evidence_assembler, admission, self._clock, self._observability_sink
                ),
                _AnalysisNode(self._analysis_service, self._clock, self._observability_sink),
                _DeliveryNode(
                    self._delivery_service,
                    self._clock,
                    delivery_sink,
                    self._observability_sink,
                ),
            ),
            artifacts=self._artifacts,
            clock=self._clock,
        )

    async def run(
        self, *, packet: FixedE0PrimaryContextPacketV1, query_envelope_ref: ArtifactRef
    ) -> AgentRunStateV2:
        state, _ = await self._run(packet=packet, query_envelope_ref=query_envelope_ref)
        return state

    async def run_to_delivery(
        self, *, packet: FixedE0PrimaryContextPacketV1, query_envelope_ref: ArtifactRef
    ) -> FixedE0PrimaryRunResultV1:
        deliveries: list[FixedE0DeliveryArtifactV1] = []
        state, _ = await self._run(
            packet=packet,
            query_envelope_ref=query_envelope_ref,
            delivery_sink=deliveries.append,
        )
        if state.lifecycle not in {"delivery_ready", "delivery_ready_degraded"}:
            raise FixedE0PrimaryRuntimeError(
                state.reason_codes[-1] if state.reason_codes else "FIXED_E0_DELIVERY_NOT_READY"
            )
        if len(deliveries) != 1:
            raise FixedE0PrimaryRuntimeError("FIXED_E0_DELIVERY_ARTIFACT_MISSING")
        return FixedE0PrimaryRunResultV1(state=state, delivery_artifact=deliveries[0])

    async def _run(
        self,
        *,
        packet: FixedE0PrimaryContextPacketV1,
        query_envelope_ref: ArtifactRef,
        delivery_sink: Callable[[FixedE0DeliveryArtifactV1], None] | None = None,
    ) -> tuple[AgentRunStateV2, tuple[FixedE0DeliveryArtifactV1, ...]]:
        if not self._flags.skill_fixed_e0_primary_v1:
            raise FixedE0PrimaryRuntimeError("SKILL_FIXED_E0_PRIMARY_DISABLED")
        if query_envelope_ref.artifact_hash != packet.request_ref.query_envelope_hash:
            raise FixedE0PrimaryRuntimeError("FIXED_E0_QUERY_ENVELOPE_MISMATCH")
        now = self._clock()
        grant = packet.compile_request.scope_grant
        if not grant.issued_at <= now < grant.expires_at:
            raise FixedE0PrimaryRuntimeError("SCOPE_GRANT_EXPIRED")
        route_ref = self._artifacts.put(
            "route-plan",
            packet.route_plan,
            access=ArtifactAccessContext(
                request_ref=packet.request_ref,
                scope_grant_ref=grant.to_execution_ref(),
                runtime_ref=packet.compile_request.runtime_ref,
                stage="query_routing",
            ),
        )
        context_ref = self._artifacts.put(
            "fixed-e0-primary-context",
            packet,
            access=ArtifactAccessContext(
                request_ref=packet.request_ref,
                scope_grant_ref=grant.to_execution_ref(),
                runtime_ref=packet.compile_request.runtime_ref,
                stage="query_routing",
            ),
        )
        plan_ref = self._artifacts.put(
            "execution-plan",
            packet.compilation.execution_plan,
            access=ArtifactAccessContext(
                request_ref=packet.request_ref,
                scope_grant_ref=grant.to_execution_ref(),
                runtime_ref=packet.compile_request.runtime_ref,
                stage="execution",
            ),
        )
        state = AgentRunStateV2(
            state_id=f"fixed-e0-state-{packet.request_ref.agent_run_id}",
            agent_run_id=packet.request_ref.agent_run_id,
            revision=1,
            lifecycle="route_ready",
            request_ref=packet.request_ref,
            query_envelope_ref=query_envelope_ref,
            context_packet_ref=context_ref,
            route_plan_ref=route_ref,
            execution_plan_ref=plan_ref,
            scope_grant_ref=grant.to_execution_ref(),
            runtime_ref=packet.compile_request.runtime_ref,
            budget_state=ExecutionBudgetState(
                max_calls=packet.compilation.execution_plan.max_calls,
                used_calls=0,
                max_elapsed_ms=packet.compilation.execution_plan.max_elapsed_ms,
                elapsed_ms=0,
            ),
            next_action=AgentRunNextActionV2(
                action="execute_plan", reason_code="FIXED_E0_ROUTE_READY"
            ),
            reason_codes=("FIXED_E0_ROUTE_READY",),
            created_at=now,
            updated_at=now,
        )
        result = await self._macro(packet=packet, delivery_sink=delivery_sink).run(
            state,
            FiveLayerRunOptions(
                thread_id=state.agent_run_id,
                max_transitions=16,
                stop_before_action="persist_delivery",
            ),
        )
        return result, ()


def _codecs() -> tuple[ModelArtifactCodec, ...]:
    return (
        ModelArtifactCodec(
            "fixed-e0-primary-context",
            FixedE0PrimaryContextPacketV1,
            lambda value: value.to_ref(),
            frozenset({"query_routing"}),
            frozenset({"execution", "evidence", "analysis", "delivery"}),
        ),
        ModelArtifactCodec(
            "route-plan",
            RoutePlan,
            lambda value: ArtifactRef(
                artifact_id=value.route_plan_id,
                revision=value.revision,
                artifact_hash=canonical_sha256(value),
            ),
            frozenset({"query_routing"}),
            frozenset({"execution", "evidence", "analysis", "delivery"}),
        ),
        ModelArtifactCodec(
            "execution-plan",
            ExecutionPlan,
            lambda value: ArtifactRef(
                artifact_id=value.execution_id,
                revision=value.revision,
                artifact_hash=canonical_sha256(value),
            ),
            frozenset({"execution"}),
            frozenset({"execution"}),
        ),
        ModelArtifactCodec(
            "execution-batch",
            ExecutionResultBatch,
            lambda value: ArtifactRef(
                artifact_id=value.batch_id, revision=value.revision, artifact_hash=value.batch_hash
            ),
            frozenset({"execution"}),
            frozenset({"evidence"}),
        ),
        ModelArtifactCodec(
            "governed-evidence-bundle",
            GovernedEvidenceBundle,
            lambda value: ArtifactRef(
                artifact_id=value.bundle_id,
                revision=value.revision,
                artifact_hash=value.bundle_hash,
            ),
            frozenset({"evidence"}),
            frozenset({"analysis", "delivery"}),
        ),
        ModelArtifactCodec(
            "fixed-e0-analysis-request",
            FixedE0AnalysisRequestV1,
            lambda value: value.to_ref(),
            frozenset({"evidence"}),
            frozenset({"analysis"}),
        ),
        ModelArtifactCodec(
            "fixed-e0-analysis-artifact",
            FixedE0AnalysisArtifactV1,
            lambda value: value.to_ref(),
            frozenset({"analysis"}),
            frozenset({"delivery"}),
        ),
        ModelArtifactCodec(
            "fixed-e0-delivery-artifact",
            FixedE0DeliveryArtifactV1,
            lambda value: value.to_ref(),
            frozenset({"delivery"}),
            frozenset({"delivery"}),
        ),
    )


def _access(state: AgentRunStateV2, stage: str) -> ArtifactAccessContext:
    return ArtifactAccessContext(
        request_ref=state.request_ref,
        scope_grant_ref=state.scope_grant_ref,
        runtime_ref=state.runtime_ref,
        stage=stage,
    )  # type: ignore[arg-type]


def _resolve(
    ref: ArtifactRef | None,
    artifacts: ArtifactResolver,
    kind: str,
    model_type,
    state: AgentRunStateV2,
    stage: str,
):
    if ref is None:
        raise FixedE0PrimaryRuntimeError("FIXED_E0_REQUIRED_ARTIFACT_MISSING")
    return artifacts.resolve(
        ref, expected_kind=kind, expected_type=model_type, access=_access(state, stage)
    )


def _resolve_packet(
    state: AgentRunStateV2, artifacts: ArtifactResolver, stage: str
) -> FixedE0PrimaryContextPacketV1:
    return _resolve(
        state.context_packet_ref,
        artifacts,
        "fixed-e0-primary-context",
        FixedE0PrimaryContextPacketV1,
        state,
        stage,
    )


def _assert_execution_closure(packet: FixedE0PrimaryContextPacketV1, plan: ExecutionPlan) -> None:
    if plan != packet.compilation.execution_plan or canonical_sha256(plan) != canonical_sha256(
        packet.compilation.execution_plan
    ):
        raise FixedE0PrimaryRuntimeError("FIXED_E0_EXECUTION_PLAN_MISMATCH")


def _assert_batch_closure(
    packet: FixedE0PrimaryContextPacketV1, plan: ExecutionPlan, batch: ExecutionResultBatch
) -> None:
    binding = plan.scope_binding
    if (
        binding is None
        or batch.request_ref != packet.request_ref
        or batch.scope_grant_ref != binding.scope_grant_ref
        or batch.plan_ref.execution_plan_hash != canonical_sha256(plan)
    ):
        raise FixedE0PrimaryRuntimeError("FIXED_E0_EXECUTION_BATCH_MISMATCH")


def _patch(
    state: AgentRunStateV2,
    node: str,
    lifecycle: str,
    action: str,
    reason: str,
    now: datetime,
    **values,
) -> AgentRunStatePatchV2:
    return AgentRunStatePatchV2(
        agent_run_id=state.agent_run_id,
        expected_revision=state.revision,
        source_node=node,
        idempotency_key=f"fixed-e0:{state.agent_run_id}:{node}:{state.revision}",
        lifecycle=lifecycle,
        next_action=AgentRunNextActionV2(action=action, reason_code=reason),
        append_reason_codes=(reason,),
        updated_at=now,
        **values,
    )


def _refusal_patch(
    state: AgentRunStateV2, node: str, code: str, now: datetime
) -> AgentRunStatePatchV2:
    error_id = f"fixed-e0-error-{canonical_sha256({'run': state.agent_run_id, 'node': node, 'revision': state.revision, 'code': code})[:24]}"
    return _patch(
        state,
        node,
        "refused",
        "refuse",
        code,
        now,
        append_safe_errors=(
            SafeRunErrorV2(error_id=error_id, code=code, source_node=node, retryable=False),
        ),
    )


def _stable_code(exc: Exception, fallback: str) -> str:
    if isinstance(exc, FixedE0PrimaryRuntimeError):
        return exc.code
    code = getattr(exc, "code", None)
    return code if isinstance(code, str) and code.isupper() and 3 <= len(code) <= 128 else fallback


def build_fixed_e0_primary_runtime(
    *,
    flags: FeatureFlags,
    orchestration_runtime: OrchestrationRuntime,
    evidence_assembler: EvidenceAssembler,
    evidence_admission_gate: EvidenceAdmissionGate,
    analysis_service: FixedE0AnalysisPort | None = None,
    clock: Callable[[], datetime] | None = None,
    macro_runtime_factory: Callable[..., FiveLayerRuntime] = CurrentFiveLayerRuntime,
    observability_sink: ObservabilitySink | None = None,
) -> FixedE0PrimaryRuntime | None:
    """Feature-flagged construction boundary; disabled leaves the legacy path intact."""
    if not flags.skill_fixed_e0_primary_v1:
        return None
    return FixedE0PrimaryRuntime(
        flags=flags,
        orchestration_runtime=orchestration_runtime,
        evidence_assembler=evidence_assembler,
        evidence_admission_gate=evidence_admission_gate,
        analysis_service=analysis_service,
        clock=clock,
        macro_runtime_factory=macro_runtime_factory,
        observability_sink=observability_sink,
    )
