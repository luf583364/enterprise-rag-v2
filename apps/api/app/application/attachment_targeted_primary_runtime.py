"""One governed primary path for exact-question temporary-attachment retrieval.

This is deliberately a profile facade, not a second retrieval pipeline.  It
only connects the existing Execution/Evidence, Analysis, and Delivery seams
after Query Routing has selected ``knowledge.attachment_targeted_question``.
The full-text attachment facade remains independent.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from app.application.agent_tools import ToolExecutionContext
from app.application.analysis_directive_service import AnalysisDirectiveService
from app.application.attachment_primary_dispatcher import AttachmentPrimaryResultV1
from app.application.attachment_targeted_analysis import AttachmentTargetedAnalysisCoordinator
from app.application.attachment_targeted_delivery import AttachmentTargetedDeliveryCoordinator
from app.application.execution_control_context import build_execution_control_context
from app.application.execution_evidence_orchestrator import ExecutionEvidenceOrchestrator
from app.application.orchestration_runtime import ExecutionRunOptions
from app.application.temporary_attachment_targeted_plan_compiler import (
    AttachmentTargetedExecutionPlanCompiler,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.evidence import EvidenceRequirementSpec, GovernedEvidenceBundle
from app.domain.agent_run.execution_result import ArtifactRef, PlanRef, RequestRef, RuntimeRef
from app.domain.agent_run.models import ContextPacket
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
)
from app.domain.evidence.candidates import AttachmentRetrievedChunkSupportContentV1
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


class AttachmentTargetedPrimaryError(RuntimeError):
    """Payload-free terminal primary failure; callers must not retry as full text."""

    def __init__(
        self,
        code: str,
        *,
        reason_codes: tuple[str, ...] = (),
        terminal_stage: Literal[
            "routing", "authorization", "execution", "evidence", "analysis", "delivery"
        ] = "execution",
        execution_invoked: bool = False,
        retrieval_invoked: bool = False,
    ) -> None:
        self.code = code
        self.reason_codes = tuple(dict.fromkeys((code, *reason_codes)))
        self.terminal_stage = terminal_stage
        self.execution_invoked = execution_invoked
        self.retrieval_invoked = retrieval_invoked
        super().__init__(code)


_DEFAULT_ANALYSIS_BUDGET = AnalysisBudget(
    max_claims=8,
    max_comparison_cells=1,
    max_output_tokens=1_536,
    max_duration_ms=15_000,
)
_TERMINAL_RETRIEVAL_REASONS = frozenset(
    {"ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT", "ATTACHMENT_TARGETED_LOW_CONFIDENCE"}
)


@dataclass(frozen=True, kw_only=True)
class AttachmentTargetedPrimaryRuntime:
    """Compose exactly one targeted Execution -> Evidence -> Analysis -> Delivery run."""

    runtime_ref: RuntimeRef | None = None
    execution_compiler: AttachmentTargetedExecutionPlanCompiler
    execution_evidence: ExecutionEvidenceOrchestrator | None = None
    execution_evidence_factory: Callable[[RuntimeRef], ExecutionEvidenceOrchestrator] | None = None
    analysis: AttachmentTargetedAnalysisCoordinator | None = None
    delivery: AttachmentTargetedDeliveryCoordinator | None = None
    directive_service: AnalysisDirectiveService | None = None
    analysis_budget: AnalysisBudget = _DEFAULT_ANALYSIS_BUDGET
    clock: Callable[[], datetime] | None = None
    runtime_data_profile_id: str | None = None

    def __post_init__(self) -> None:
        if self.runtime_ref is not None and self.runtime_data_profile_id is not None:
            raise ValueError("targeted primary accepts one runtime reference source")
        if self.runtime_ref is None and not (self.runtime_data_profile_id or "").strip():
            raise ValueError("targeted primary requires a runtime reference or profile id")
        if (self.execution_evidence is None) == (self.execution_evidence_factory is None):
            raise ValueError(
                "targeted primary requires exactly one Execution/Evidence runtime source"
            )

    async def run(
        self,
        *,
        query_envelope: QueryEnvelope,
        context_packet: ContextPacket,
        route_plan: RoutePlan,
        grant: AuthorizedScopeGrant,
        session_id: str | None = None,
        analysis_directive: AnalysisDirective | None = None,
        analysis_directive_decision: AnalysisDirectiveDecision | None = None,
    ) -> AttachmentPrimaryResultV1:
        observed_at = _aware((self.clock or (lambda: datetime.now(UTC)))())
        bound_session = query_envelope.conversation_context.conversation_session_id
        if session_id is not None and session_id != bound_session:
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_SESSION_MISMATCH",
                terminal_stage="routing",
            )
        runtime_ref = self._runtime_ref_for(query_envelope, route_plan)
        request_ref = _request_ref(query_envelope, context_packet, grant)
        _validate_routing_closure(
            query_envelope=query_envelope,
            context_packet=context_packet,
            route_plan=route_plan,
            grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime_ref,
            observed_at=observed_at,
        )
        directive, directive_decision = self._resolve_directive(
            route_plan,
            analysis_directive=analysis_directive,
            analysis_directive_decision=analysis_directive_decision,
        )

        execution_invoked = False
        try:
            compilation = self.execution_compiler.compile(
                route_plan=route_plan,
                scope_grant=grant,
                request_ref=request_ref,
                runtime_ref=runtime_ref,
                conversation_session_id=bound_session,
            )
            control = build_execution_control_context(
                compilation.execution_plan, validated_at=observed_at
            )
            # The signed compiler request is the sole source of the tool query.
            execution_context = ToolExecutionContext(
                control=control,
                effective_query=compilation.execution_request.original_query,
                session_id=bound_session,
                source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
                attachment_refs=compilation.execution_request.attachment_refs,
            )
            execution_evidence = self._execution_evidence_for(runtime_ref)
            requirements = _requirements(route_plan)
            execution_invoked = True
            execution = await execution_evidence.run(
                compilation.execution_plan,
                execution_context,
                requirements,
                ExecutionRunOptions(
                    idempotency_key=(
                        "attachment-targeted-primary:"
                        f"{canonical_sha256({'request': request_ref.model_dump(mode='json'), 'plan': compilation.execution_plan.model_dump(mode='json')})}"
                    ),
                    expected_plan_revision=compilation.execution_plan.revision,
                ),
                assessed_at=observed_at,
            )
        except AttachmentTargetedPrimaryError:
            raise
        except Exception as exc:
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_EXECUTION_OR_EVIDENCE_FAILED",
                reason_codes=_safe_reason_codes(exc),
                execution_invoked=execution_invoked,
            ) from exc

        evidence = execution.bundles[-1]
        _validate_execution_lineage(
            evidence=evidence,
            request_ref=request_ref,
            runtime_ref=runtime_ref,
            plan_ref=control.plan_ref,
            grant=grant,
        )
        _validate_targeted_evidence_scope(
            evidence,
            requested_refs=compilation.execution_request.attachment_refs,
        )
        try:
            handoff = self._handoff(
                evidence=evidence,
                directive=directive,
                directive_decision=directive_decision,
                decision=execution.final_decision,
                observed_at=observed_at,
            )
            analysis_result = (self.analysis or AttachmentTargetedAnalysisCoordinator()).analyze(
                handoff,
                produced_at=observed_at,
            )
        except Exception as exc:
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_ANALYSIS_FAILED",
                reason_codes=_safe_reason_codes(exc),
                terminal_stage="analysis",
                execution_invoked=True,
                retrieval_invoked=True,
            ) from exc

        terminal_reason = _terminal_retrieval_reason(execution, analysis_result.reason_codes)
        delivery = self.delivery or AttachmentTargetedDeliveryCoordinator()
        if analysis_result.outcome != "verified" or analysis_result.artifact is None:
            if analysis_result.analysis_output is not None and terminal_reason is not None:
                refusal_output = _with_terminal_reason(
                    analysis_result.analysis_output, terminal_reason
                )
                refusal = delivery.project_refusal(
                    refusal_output,
                    locale=query_envelope.query_input.locale,
                    timezone=query_envelope.query_input.timezone,
                    observed_at=observed_at,
                    reason_codes=tuple(
                        dict.fromkeys((terminal_reason, *analysis_result.reason_codes))
                    ),
                )
                if refusal.outcome == "refused" and refusal.answer_view is not None:
                    return AttachmentPrimaryResultV1(
                        outcome="refused",
                        view_model=refusal.answer_view,
                        compatibility_text=_compatibility_text(refusal.answer_view),
                        citations=(),
                        lineage_refs=tuple(
                            item
                            for item in (
                                _plan_ref(compilation.execution_plan),
                                _bundle_ref(evidence),
                                refusal.delivery_plan_ref,
                            )
                            if item is not None
                        ),
                        reason_codes=tuple(
                            dict.fromkeys((*refusal.reason_codes, *analysis_result.reason_codes))
                        ),
                    )
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
                reason_codes=analysis_result.reason_codes,
                terminal_stage="analysis",
                execution_invoked=True,
                retrieval_invoked=True,
            )

        if (
            analysis_result.artifact.requested_attachment_refs
            != compilation.execution_request.attachment_refs
            or not analysis_result.artifact.hit_attachment_refs
            or not set(analysis_result.artifact.hit_attachment_refs)
            <= set(compilation.execution_request.attachment_refs)
        ):
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_HIT_SCOPE_MISMATCH",
                terminal_stage="analysis",
                execution_invoked=True,
                retrieval_invoked=True,
            )
        try:
            delivered = delivery.deliver(
                evidence,
                analysis_result.artifact,
                locale=query_envelope.query_input.locale,
                timezone=query_envelope.query_input.timezone,
                observed_at=observed_at,
            )
        except Exception as exc:
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_DELIVERY_FAILED",
                reason_codes=_safe_reason_codes(exc),
                terminal_stage="delivery",
                execution_invoked=True,
                retrieval_invoked=True,
            ) from exc
        if (
            delivered.outcome != "delivered_with_limitations"
            or delivered.answer_view is None
            or delivered.delivery_plan_ref is None
        ):
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_DELIVERY_NOT_DELIVERABLE",
                reason_codes=delivered.reason_codes,
                terminal_stage="delivery",
                execution_invoked=True,
                retrieval_invoked=True,
            )
        view = delivered.answer_view
        compatibility_text = _compatibility_text(view)
        if not compatibility_text:
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_EMPTY_DELIVERY",
                reason_codes=view.reason_codes,
                terminal_stage="delivery",
                execution_invoked=True,
                retrieval_invoked=True,
            )
        citations = tuple(view.citations)
        if (
            not citations
            or any(item.source_type != "temporary_attachment" for item in citations)
            or {item.evidence_id for item in citations}
            != set(analysis_result.artifact.selected_evidence_ids)
        ):
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_CITATION_CLOSURE_INVALID",
                terminal_stage="delivery",
                execution_invoked=True,
                retrieval_invoked=True,
            )
        return AttachmentPrimaryResultV1(
            outcome="delivered_with_limitations",
            view_model=view,
            compatibility_text=compatibility_text,
            citations=citations,
            lineage_refs=(
                _plan_ref(compilation.execution_plan),
                _bundle_ref(evidence),
                analysis_result.artifact.to_ref(),
                delivered.delivery_plan_ref,
            ),
            reason_codes=tuple(
                dict.fromkeys((*delivered.reason_codes, *analysis_result.reason_codes))
            ),
        )

    def _runtime_ref_for(self, envelope: QueryEnvelope, plan: RoutePlan) -> RuntimeRef:
        if self.runtime_ref is not None:
            return self.runtime_ref
        snapshot = envelope.runtime_snapshot
        return RuntimeRef(
            release_id=snapshot.release_id,
            runtime_data_profile_id=(self.runtime_data_profile_id or "").strip(),
            runtime_data_profile_version=snapshot.data_profile_version,
            capability_registry_version=snapshot.capability_registry_version,
            source_binding_version=snapshot.source_binding_version,
            policy_snapshot_version=plan.policy_summary.policy_snapshot_version,
        )

    def _execution_evidence_for(self, runtime_ref: RuntimeRef) -> ExecutionEvidenceOrchestrator:
        if self.execution_evidence is not None:
            return self.execution_evidence
        assert self.execution_evidence_factory is not None
        return self.execution_evidence_factory(runtime_ref)

    def _resolve_directive(
        self,
        route_plan: RoutePlan,
        *,
        analysis_directive: AnalysisDirective | None,
        analysis_directive_decision: AnalysisDirectiveDecision | None,
    ) -> tuple[AnalysisDirective, AnalysisDirectiveDecision]:
        if (analysis_directive is None) != (analysis_directive_decision is None):
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_DIRECTIVE_INCOMPLETE",
                terminal_stage="routing",
            )
        if analysis_directive is None:
            built = (self.directive_service or AnalysisDirectiveService()).build(route_plan)
            analysis_directive, analysis_directive_decision = built.directive, built.decision
        if analysis_directive is None or analysis_directive_decision is None:
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_DIRECTIVE_INVALID",
                terminal_stage="routing",
            )
        requested_refs = tuple(
            sorted(route_plan.scope.scope_intent.requested_resource_refs.attachment_refs)
        )
        if (
            analysis_directive_decision.outcome != "ready"
            or analysis_directive_decision.route_plan_id != route_plan.route_plan_id
            or analysis_directive_decision.route_plan_revision != route_plan.revision
            or analysis_directive_decision.directive_ref != analysis_directive.to_ref()
            or analysis_directive.analysis_kind != "grounded_answer"
            or analysis_directive.goal_refs != (TEMPORARY_ATTACHMENT_TARGETED_GOAL,)
            or tuple(sorted(analysis_directive.subject_refs)) != requested_refs
        ):
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_DIRECTIVE_INVALID",
                terminal_stage="routing",
            )
        return analysis_directive, analysis_directive_decision

    def _handoff(
        self,
        *,
        evidence: GovernedEvidenceBundle,
        directive: AnalysisDirective,
        directive_decision: AnalysisDirectiveDecision,
        decision,
        observed_at: datetime,
    ) -> AnalysisHandoffRequestV2:
        return AnalysisHandoffRequestV2.create(
            handoff_request_id=(
                "attachment-targeted-primary-handoff-"
                f"{canonical_sha256({'bundle': evidence.bundle_hash, 'directive': directive.to_ref().model_dump(mode='json')})[:24]}"
            ),
            idempotency_key=(
                "attachment-targeted-primary-analysis:"
                f"{canonical_sha256({'bundle': evidence.bundle_hash, 'decision': decision.decision_hash})}"
            ),
            evidence=evidence,
            sufficiency_decision=decision,
            directive_decision=directive_decision,
            directive=directive,
            budget=self.analysis_budget,
            limitations=(
                decision.reason_codes if decision.outcome == "stop_with_limitations" else ()
            ),
            handoff_at=observed_at,
        )


def _request_ref(
    envelope: QueryEnvelope, packet: ContextPacket, grant: AuthorizedScopeGrant
) -> RequestRef:
    return RequestRef(
        request_id=envelope.request_context.request_id,
        trace_id=envelope.request_context.trace_id,
        agent_run_id=packet.envelope.agent_run_id,
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=canonical_sha256(envelope),
        context_packet_id=packet.context_packet_id,
        context_packet_revision=envelope.conversation_context.message_store_revision,
    )


def _validate_routing_closure(
    *,
    query_envelope: QueryEnvelope,
    context_packet: ContextPacket,
    route_plan: RoutePlan,
    grant: AuthorizedScopeGrant,
    request_ref: RequestRef,
    runtime_ref: RuntimeRef,
    observed_at: datetime,
) -> None:
    if not grant.issued_at <= observed_at < grant.expires_at:
        raise AttachmentTargetedPrimaryError(
            "ATTACHMENT_TARGETED_PRIMARY_SCOPE_GRANT_INACTIVE",
            terminal_stage="authorization",
        )
    route_ref = route_plan.request_ref
    if (
        route_plan.disposition != "proceed"
        or len(route_plan.goals) != 1
        or route_plan.goals[0].goal_type != TEMPORARY_ATTACHMENT_TARGETED_GOAL
        or route_plan.scope.authorized_scope_grant_ref != grant.to_ref()
        or route_ref.request_id != request_ref.request_id
        or route_ref.trace_id != request_ref.trace_id
        or route_ref.query_envelope_hash != request_ref.query_envelope_hash
        or route_ref.context_packet_id != request_ref.context_packet_id
        or route_ref.context_packet_revision != request_ref.context_packet_revision
        or route_plan.query_resolution.effective_query != context_packet.effective_query
        or context_packet.envelope.request_id != request_ref.request_id
        or context_packet.envelope.session_id
        != query_envelope.conversation_context.conversation_session_id
        or query_envelope.actor_context.actor_id != grant.actor_id
        or grant.request_id != request_ref.request_id
        or grant.trace_id != request_ref.trace_id
        or grant.actor_id != request_ref.actor_id
        or grant.workspace != request_ref.workspace
        or grant.capability_registry_version != runtime_ref.capability_registry_version
        or grant.data_profile_version != runtime_ref.runtime_data_profile_version
        or grant.source_binding_version != runtime_ref.source_binding_version
        or query_envelope.runtime_snapshot.release_id != runtime_ref.release_id
        or query_envelope.runtime_snapshot.capability_registry_version
        != runtime_ref.capability_registry_version
        or query_envelope.runtime_snapshot.data_profile_version
        != runtime_ref.runtime_data_profile_version
        or query_envelope.runtime_snapshot.source_binding_version
        != runtime_ref.source_binding_version
    ):
        raise AttachmentTargetedPrimaryError(
            "ATTACHMENT_TARGETED_PRIMARY_ROUTING_LINEAGE_MISMATCH",
            terminal_stage="routing",
        )


def _requirements(route_plan: RoutePlan) -> tuple[EvidenceRequirementSpec, ...]:
    requirements = tuple(
        EvidenceRequirementSpec(
            requirement_id=item.requirement_id,
            evidence_kind=item.evidence_kind,
            subject_refs=item.subject_refs,
            minimum_distinct_items=1,
        )
        for item in route_plan.goals[0].evidence_requirements
    )
    if not requirements or any(
        item.evidence_kind != "temporary_attachment" for item in requirements
    ):
        raise AttachmentTargetedPrimaryError("ATTACHMENT_TARGETED_PRIMARY_REQUIREMENTS_INVALID")
    return requirements


def _validate_execution_lineage(
    *,
    evidence: GovernedEvidenceBundle,
    request_ref: RequestRef,
    runtime_ref: RuntimeRef,
    plan_ref: PlanRef,
    grant: AuthorizedScopeGrant,
) -> None:
    if (
        evidence.request_ref != request_ref
        or evidence.runtime_ref != runtime_ref
        or evidence.plan_ref != plan_ref
        or evidence.scope_grant_ref != grant.to_execution_ref()
    ):
        raise AttachmentTargetedPrimaryError(
            "ATTACHMENT_TARGETED_PRIMARY_EVIDENCE_LINEAGE_MISMATCH",
            terminal_stage="evidence",
            execution_invoked=True,
            retrieval_invoked=True,
        )


def _validate_targeted_evidence_scope(
    evidence: GovernedEvidenceBundle, *, requested_refs: tuple[str, ...]
) -> None:
    requirement_refs = tuple(
        sorted({ref for item in evidence.requirements for ref in item.subject_refs})
    )
    if requirement_refs != requested_refs:
        raise AttachmentTargetedPrimaryError(
            "ATTACHMENT_TARGETED_PRIMARY_REQUESTED_UNIVERSE_MISMATCH",
            terminal_stage="evidence",
            execution_invoked=True,
            retrieval_invoked=True,
        )
    for item in evidence.items:
        content = item.candidate.content
        if (
            not isinstance(content, AttachmentRetrievedChunkSupportContentV1)
            or item.candidate.subject_refs != requested_refs
            or content.retrieval_scope_attachment_refs != requested_refs
            or content.attachment_ref not in requested_refs
        ):
            raise AttachmentTargetedPrimaryError(
                "ATTACHMENT_TARGETED_PRIMARY_EVIDENCE_SCOPE_MISMATCH",
                terminal_stage="evidence",
                execution_invoked=True,
                retrieval_invoked=True,
            )


def _terminal_retrieval_reason(execution, analysis_reasons: tuple[str, ...]) -> str | None:
    candidates = [*analysis_reasons, *execution.final_decision.reason_codes]
    for batch in execution.execution_batches:
        candidates.extend(result.error.code for result in batch.results if result.error is not None)
    for code in candidates:
        if code in _TERMINAL_RETRIEVAL_REASONS:
            return code
    # An empty targeted tool result is semantically a no-hit, never a cue to
    # switch into whole-document analysis.
    if any(
        result.status == "empty"
        for batch in execution.execution_batches
        for result in batch.results
    ):
        return "ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT"
    return None


def _with_terminal_reason(
    output: AnalysisOutputEnvelopeV1, reason: str
) -> AnalysisOutputEnvelopeV1:
    values = output.model_dump(
        mode="python", exclude={"schema_version", "content_hash", "reason_codes"}
    )
    return AnalysisOutputEnvelopeV1.create(
        **values,
        reason_codes=tuple(dict.fromkeys((reason, *output.reason_codes))),
    )


def _plan_ref(plan) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=plan.execution_id, revision=plan.revision, artifact_hash=canonical_sha256(plan)
    )


def _bundle_ref(bundle: GovernedEvidenceBundle) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=bundle.bundle_id, revision=bundle.revision, artifact_hash=bundle.bundle_hash
    )


def _compatibility_text(view) -> str:
    sections: list[str] = []
    for block in view.blocks:
        if block.kind == "summary":
            body = block.body.strip()
            title = block.headline.strip() or block.label.strip() or "结论"
            sections.append(f"## {title}\n\n{body}" if body else f"## {title}")
        elif block.kind == "key_findings":
            title = block.label.strip() or "核心发现"
            lines = []
            for index, item in enumerate(block.items, start=1):
                if not item.text.strip():
                    continue
                marker = f"{index}." if block.label.strip() == "行动建议" else "-"
                lines.append(f"{marker} {item.text.strip()}")
            items = "\n".join(lines)
            sections.append(f"## {title}\n\n{items}" if items else f"## {title}")
        elif block.kind == "limitations":
            items = "\n".join(
                f"- {item.message.strip()}" for item in block.items if item.message.strip()
            )
            sections.append(f"## 限制说明\n\n{items}" if items else "## 限制说明")
        elif block.kind == "refusal":
            sections.append(f"## {block.title.strip()}\n\n{block.message.strip()}")
    return "\n\n".join(section for section in sections if section.strip()).strip()


def _safe_reason_codes(exc: Exception) -> tuple[str, ...]:
    code = getattr(exc, "code", None)
    return (
        (code,)
        if isinstance(code, str) and code and len(code) <= 128 and code.replace("_", "").isalnum()
        else ()
    )


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise AttachmentTargetedPrimaryError("ATTACHMENT_TARGETED_PRIMARY_CLOCK_INVALID")
    return value


__all__ = ["AttachmentTargetedPrimaryError", "AttachmentTargetedPrimaryRuntime"]
