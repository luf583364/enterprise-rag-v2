"""Single governed primary path for temporary-attachment full-text analysis.

This facade intentionally owns only the transitions between the already
declared five-layer seams.  It neither reads attachments directly nor calls a
model: Execution owns the tool invocation, Evidence owns admission and
sufficiency, Analysis owns claim verification, and Delivery owns the public
Answer View.
"""

from __future__ import annotations

from app.application.execution.execution_progress import observe_phase
from app.application.delivery.verified_section_delivery import verified_section_consumer
from app.application.analysis.attachment_semantic_failures import attachment_failure_reason_codes
from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    AttachmentDraftReviewV1,
)
from app.application.analysis.attachment_draft_review import attachment_draft_review

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from app.application.execution.agent_tools import ToolExecutionContext
from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.delivery.answer_view_projector_v1 import attachment_compatibility_text
from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.delivery.attachment_full_text_delivery import (
    AttachmentFullTextDeliveryCoordinator,
)
from app.application.execution.execution_control_context import build_execution_control_context
from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceOrchestrator,
)
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.execution.temporary_attachment_execution_plan_compiler import (
    AttachmentFullTextExecutionPlanCompiler,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.answer_view_model import AnswerViewModelV1, CitationItemV2
from app.domain.agent_run.evidence import EvidenceRequirementSpec, GovernedEvidenceBundle
from app.application.model_access.model_evidence_scope import model_evidence_scope
from app.domain.agent_run.execution_result import ArtifactRef, PlanRef, RequestRef, RuntimeRef
from app.domain.agent_run.models import ContextPacket
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
)
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


AttachmentFullTextPrimaryOutcome = Literal[
    "delivered",
    "delivered_with_limitations",
    "not_ready",
    "refused",
]


class AttachmentFullTextPrimaryError(RuntimeError):
    """Payload-free terminal error for the attachment primary runtime."""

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


@dataclass(frozen=True)
class AttachmentFullTextPrimaryResult:
    """Public Delivery result plus safe lineage references only."""

    outcome: Literal["delivered", "delivered_with_limitations"]
    view_model: AnswerViewModelV1
    compatibility_text: str
    citations: tuple[CitationItemV2, ...]
    execution_plan_ref: ArtifactRef
    evidence_bundle_ref: ArtifactRef
    analysis_artifact_ref: ArtifactRef
    delivery_plan_ref: ArtifactRef
    reason_codes: tuple[str, ...]


_DEFAULT_ANALYSIS_BUDGET = AnalysisBudget(
    max_claims=512,
    max_comparison_cells=1,
    max_output_tokens=8_192,
    # The published proposal binding is independently capped at 60 seconds.
    # Keep a separate window for semantic verification after proposal returns.
    max_duration_ms=90_000,
)


class AttachmentFullTextPrimaryRuntime:
    """Compose the one attachment Execution -> Evidence -> Analysis -> Delivery chain."""

    def __init__(
        self,
        *,
        runtime_ref: RuntimeRef | None = None,
        runtime_data_profile_id: str | None = None,
        execution_compiler: AttachmentFullTextExecutionPlanCompiler,
        execution_evidence: ExecutionEvidenceOrchestrator | None = None,
        execution_evidence_factory: Callable[[RuntimeRef], ExecutionEvidenceOrchestrator]
        | None = None,
        analysis: AttachmentFullTextAnalysisCoordinator | None = None,
        delivery: AttachmentFullTextDeliveryCoordinator | None = None,
        directive_service: AnalysisDirectiveService | None = None,
        analysis_budget: AnalysisBudget = _DEFAULT_ANALYSIS_BUDGET,
        sales_report_specialist_enabled: bool = False,
        order_calculation_enabled: bool = False,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if runtime_ref is None and not isinstance(runtime_data_profile_id, str):
            raise ValueError("attachment primary requires a runtime reference or profile id")
        if runtime_ref is not None and runtime_data_profile_id is not None:
            raise ValueError("attachment primary accepts one runtime reference source")
        profile_id = (runtime_data_profile_id or "").strip()
        if runtime_ref is None and not profile_id:
            raise ValueError("attachment primary runtime data profile id is required")
        if (execution_evidence is None) == (execution_evidence_factory is None):
            raise ValueError(
                "attachment primary requires exactly one Execution/Evidence runtime source"
            )
        self._runtime_ref = runtime_ref
        self._runtime_data_profile_id = profile_id
        self._execution_compiler = execution_compiler
        self._execution_evidence = execution_evidence
        self._execution_evidence_factory = execution_evidence_factory
        self._analysis = analysis or AttachmentFullTextAnalysisCoordinator(
            section_consumer_factory=verified_section_consumer
        )
        self._delivery = delivery or AttachmentFullTextDeliveryCoordinator()
        self._directives = directive_service or AnalysisDirectiveService()
        self._analysis_budget = analysis_budget
        self._sales_report_specialist_enabled = sales_report_specialist_enabled
        self._order_calculation_enabled = order_calculation_enabled
        self._clock = clock or (lambda: datetime.now(UTC))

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
        analysis_draft: AttachmentAnalysisDraftV1 | None = None,
        attachment_draft_review_consumer: Callable[[AttachmentDraftReviewV1], None] | None = None,
    ) -> AttachmentFullTextPrimaryResult:
        """Run exactly one authorized attachment chain or fail before Delivery.

        The caller supplies only Routing-owned artifacts.  Context, scope and
        runtime bindings are reconstructed here from those artifacts rather
        than accepted as a mutable tool context.
        """

        observed_at = _aware(self._clock())
        if (
            session_id is not None
            and session_id != query_envelope.conversation_context.conversation_session_id
        ):
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_SESSION_MISMATCH",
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
            compilation = self._execution_compiler.compile(
                route_plan=route_plan,
                scope_grant=grant,
                request_ref=request_ref,
                runtime_ref=runtime_ref,
                conversation_session_id=query_envelope.conversation_context.conversation_session_id,
            )
            control = build_execution_control_context(
                compilation.execution_plan,
                validated_at=observed_at,
            )
            execution_context = ToolExecutionContext(
                control=control,
                effective_query=compilation.execution_request.original_query,
                session_id=query_envelope.conversation_context.conversation_session_id,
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
                        "attachment-full-text-primary:"
                        f"{canonical_sha256({'request': request_ref.model_dump(mode='json'), 'plan': compilation.execution_plan.model_dump(mode='json')})}"
                    ),
                    expected_plan_revision=compilation.execution_plan.revision,
                ),
                assessed_at=observed_at,
            )
        except AttachmentFullTextPrimaryError:
            raise
        except Exception as exc:
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_EXECUTION_OR_EVIDENCE_FAILED",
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
        try:
            observe_phase(request_ref.request_id, "analysis")
            handoff = AnalysisHandoffRequestV2.create(
                handoff_request_id=(
                    "attachment-primary-handoff-"
                    f"{canonical_sha256({'bundle': evidence.bundle_hash, 'directive': directive.to_ref().model_dump(mode='json')})[:24]}"
                ),
                idempotency_key=(
                    "attachment-primary-analysis:"
                    f"{canonical_sha256({'bundle': evidence.bundle_hash, 'decision': execution.final_decision.decision_hash})}"
                ),
                evidence=evidence,
                sufficiency_decision=execution.final_decision,
                directive_decision=directive_decision,
                directive=directive,
                budget=self._analysis_budget,
                limitations=(
                    execution.final_decision.reason_codes
                    if execution.final_decision.outcome == "stop_with_limitations"
                    else ()
                ),
                handoff_at=observed_at,
            )
            from app.domain.context.attachment_query_strategy import (
                attachment_blank_columns,
                attachment_execution_query,
            )
            from app.domain.query_routing.report_work_intent import ATTACHMENT_SALES_ROUTES

            options = (
                {"strategy": AttachmentDraftStrategy(analysis_draft)}
                if analysis_draft is not None
                else {}
            )
            if set(ATTACHMENT_SALES_ROUTES.values()).intersection(
                route_plan.policy_summary.authorization_reason_codes
            ):
                from app.application.analysis.attachment_sales_report import (
                    AttachmentSalesReportStrategy,
                )

                question = route_plan.goals[0].attachment_sales_question
                if (
                    not self._sales_report_specialist_enabled
                    or options
                    or question is None
                    or question.route_code
                    not in route_plan.policy_summary.authorization_reason_codes
                ):
                    raise ValueError("ATTACHMENT_SALES_ASSIGNMENT_CHANGED")
                sales_strategy = AttachmentSalesReportStrategy(question)
                options = {"strategy": sales_strategy, "calculation_verifier": sales_strategy}
            elif columns := attachment_blank_columns(query_envelope.query_input.raw_query):
                from app.application.analysis.attachment_calculation import (
                    AttachmentBlankCountStrategy,
                )

                if (
                    options
                    or len(directive.subject_refs) != 1
                    or directive.resolved_query.strip()
                    != query_envelope.query_input.raw_query.strip()
                    or directive.resolved_query != route_plan.query_resolution.effective_query
                    or directive.resolved_query != route_plan.goals[0].standalone_query
                ):
                    raise ValueError("ATTACHMENT_TABLE_INTENT_MISMATCH")
                counts = AttachmentBlankCountStrategy(columns)
                options = {"strategy": counts, "calculation_verifier": counts}
            elif (
                self._order_calculation_enabled
                and not options
                and len(directive.subject_refs) == 1
                and directive.resolved_query.strip()
                == attachment_execution_query(context_packet, query_envelope).strip()
                and directive.resolved_query == route_plan.query_resolution.effective_query
            ):
                from app.application.analysis.attachment_order_calculation import (
                    AttachmentOrderCalculationStrategy,
                )
                from app.application.analysis.attachment_sales_report import supports_order_csv

                goal = route_plan.goals[0]
                order_question = goal.attachment_order_question
                if order_question is not None and (
                    goal.standalone_query != directive.resolved_query
                    or order_question.replacement
                    != (
                        directive.resolved_query.strip()
                        != query_envelope.query_input.raw_query.strip()
                    )
                ):
                    raise ValueError("ATTACHMENT_ORDER_INTENT_MISMATCH")
                if order_question is not None and supports_order_csv(evidence):
                    calculation = AttachmentOrderCalculationStrategy(
                        order_question.calculation_terms()
                    )
                    options = {"strategy": calculation, "calculation_verifier": calculation}
            with model_evidence_scope(evidence):
                analysis_result = await asyncio.to_thread(
                    self._analysis.analyze,
                    handoff,
                    produced_at=observed_at,
                    **options,
                )
        except Exception as exc:
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_ANALYSIS_FAILED",
                reason_codes=_safe_reason_codes(exc),
                terminal_stage="analysis",
                execution_invoked=True,
                retrieval_invoked=True,
            ) from exc
        if analysis_result.outcome != "verified" or analysis_result.artifact is None:
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
                reason_codes=analysis_result.reason_codes,
                terminal_stage="analysis",
                execution_invoked=True,
                retrieval_invoked=True,
            )

        try:
            observe_phase(request_ref.request_id, "delivery")
            delivery_result = self._delivery.deliver(
                evidence,
                analysis_result.artifact,
                locale=query_envelope.query_input.locale,
                timezone=query_envelope.query_input.timezone,
                observed_at=observed_at,
            )
        except Exception as exc:
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_DELIVERY_FAILED",
                reason_codes=_safe_reason_codes(exc),
                terminal_stage="delivery",
                execution_invoked=True,
                retrieval_invoked=True,
            ) from exc
        if (
            delivery_result.outcome not in {"delivered", "delivered_with_limitations"}
            or delivery_result.answer_view is None
            or delivery_result.plan_result is None
            or delivery_result.plan_result.plan is None
        ):
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_DELIVERY_NOT_DELIVERABLE",
                reason_codes=delivery_result.reason_codes,
                terminal_stage="delivery",
                execution_invoked=True,
                retrieval_invoked=True,
            )

        view = delivery_result.answer_view
        text = attachment_compatibility_text(view)
        if not text:
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_EMPTY_DELIVERY",
                reason_codes=view.reason_codes,
                terminal_stage="delivery",
                execution_invoked=True,
                retrieval_invoked=True,
            )
        citations = tuple(view.citations)
        if any(item.source_type != "temporary_attachment" for item in citations):
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_CITATION_TYPE_INVALID",
                terminal_stage="delivery",
                execution_invoked=True,
                retrieval_invoked=True,
            )
        if analysis_draft is not None and attachment_draft_review_consumer is not None:
            try:
                review = attachment_draft_review(analysis_draft, analysis_result.artifact, evidence)
                if review is not None:
                    attachment_draft_review_consumer(review)
            except Exception as exc:
                raise AttachmentFullTextPrimaryError(
                    "ATTACHMENT_DRAFT_REVIEW_FAILED",
                    terminal_stage="analysis",
                    execution_invoked=True,
                    retrieval_invoked=True,
                ) from exc
        return AttachmentFullTextPrimaryResult(
            outcome=delivery_result.outcome,
            view_model=view,
            compatibility_text=text,
            citations=citations,
            execution_plan_ref=ArtifactRef(
                artifact_id=compilation.execution_plan.execution_id,
                revision=compilation.execution_plan.revision,
                artifact_hash=canonical_sha256(compilation.execution_plan),
            ),
            evidence_bundle_ref=ArtifactRef(
                artifact_id=evidence.bundle_id,
                revision=evidence.revision,
                artifact_hash=evidence.bundle_hash,
            ),
            analysis_artifact_ref=analysis_result.artifact.to_ref(),
            delivery_plan_ref=delivery_result.plan_result.plan.to_ref(),
            reason_codes=delivery_result.reason_codes,
        )

    def _runtime_ref_for(
        self,
        query_envelope: QueryEnvelope,
        route_plan: RoutePlan,
    ) -> RuntimeRef:
        """Bind a dynamic runtime reference only after trusted ingress is frozen.

        Container construction has no authenticated actor/session context and
        therefore must not pre-freeze a request snapshot.  A legacy-injected
        reference remains accepted for deterministic tests, but production
        derives all mutable version fields from the already validated envelope.
        """

        if self._runtime_ref is not None:
            return self._runtime_ref
        snapshot = query_envelope.runtime_snapshot
        return RuntimeRef(
            release_id=snapshot.release_id,
            runtime_data_profile_id=self._runtime_data_profile_id,
            runtime_data_profile_version=snapshot.data_profile_version,
            capability_registry_version=snapshot.capability_registry_version,
            source_binding_version=snapshot.source_binding_version,
            policy_snapshot_version=route_plan.policy_summary.policy_snapshot_version,
        )

    def _execution_evidence_for(self, runtime_ref: RuntimeRef) -> ExecutionEvidenceOrchestrator:
        if self._execution_evidence is not None:
            return self._execution_evidence
        assert self._execution_evidence_factory is not None
        return self._execution_evidence_factory(runtime_ref)

    def _resolve_directive(
        self,
        route_plan: RoutePlan,
        *,
        analysis_directive: AnalysisDirective | None,
        analysis_directive_decision: AnalysisDirectiveDecision | None,
    ) -> tuple[AnalysisDirective, AnalysisDirectiveDecision]:
        if (analysis_directive is None) != (analysis_directive_decision is None):
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_DIRECTIVE_INCOMPLETE",
                terminal_stage="routing",
            )
        if analysis_directive is None:
            built = self._directives.build(route_plan)
            analysis_directive, analysis_directive_decision = built.directive, built.decision
        assert analysis_directive is not None and analysis_directive_decision is not None
        if (
            analysis_directive_decision.outcome != "ready"
            or analysis_directive_decision.route_plan_id != route_plan.route_plan_id
            or analysis_directive_decision.route_plan_revision != route_plan.revision
            or analysis_directive_decision.directive_ref != analysis_directive.to_ref()
            or analysis_directive.analysis_kind != "document_analysis"
            or set(analysis_directive.subject_refs)
            != set(route_plan.scope.scope_intent.requested_resource_refs.attachment_refs)
        ):
            raise AttachmentFullTextPrimaryError(
                "ATTACHMENT_PRIMARY_DIRECTIVE_INVALID",
                terminal_stage="routing",
            )
        return analysis_directive, analysis_directive_decision


def _request_ref(
    query_envelope: QueryEnvelope,
    context_packet: ContextPacket,
    grant: AuthorizedScopeGrant,
) -> RequestRef:
    return RequestRef(
        request_id=query_envelope.request_context.request_id,
        trace_id=query_envelope.request_context.trace_id,
        agent_run_id=context_packet.envelope.agent_run_id,
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=canonical_sha256(query_envelope),
        context_packet_id=context_packet.context_packet_id,
        # A newly assembled packet starts at revision 1; history has its own revision.
        context_packet_revision=1,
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
        raise AttachmentFullTextPrimaryError(
            "ATTACHMENT_PRIMARY_SCOPE_GRANT_INACTIVE",
            terminal_stage="authorization",
        )
    route_ref = route_plan.request_ref
    if (
        route_plan.disposition != "proceed"
        or len(route_plan.goals) != 1
        or route_plan.goals[0].goal_type != TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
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
        raise AttachmentFullTextPrimaryError(
            "ATTACHMENT_PRIMARY_ROUTING_LINEAGE_MISMATCH",
            terminal_stage="routing",
        )


def _requirements(route_plan: RoutePlan) -> tuple[EvidenceRequirementSpec, ...]:
    goal = route_plan.goals[0]
    requirements = tuple(
        EvidenceRequirementSpec(
            requirement_id=item.requirement_id,
            evidence_kind=item.evidence_kind,
            subject_refs=item.subject_refs,
            minimum_distinct_items=1,
        )
        for item in goal.evidence_requirements
    )
    if not requirements or any(
        item.evidence_kind != "temporary_attachment" for item in requirements
    ):
        raise AttachmentFullTextPrimaryError("ATTACHMENT_PRIMARY_REQUIREMENTS_INVALID")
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
        # The final comparison deliberately contains only typed lineage values;
        # it never needs attachment content to prove closure.
        raise AttachmentFullTextPrimaryError(
            "ATTACHMENT_PRIMARY_EVIDENCE_LINEAGE_MISMATCH",
            terminal_stage="evidence",
            execution_invoked=True,
            retrieval_invoked=True,
        )


def _safe_reason_codes(exc: Exception) -> tuple[str, ...]:
    return attachment_failure_reason_codes(exc)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise AttachmentFullTextPrimaryError("ATTACHMENT_PRIMARY_CLOCK_INVALID")
    return value


__all__ = [
    "AttachmentFullTextPrimaryError",
    "AttachmentFullTextPrimaryOutcome",
    "AttachmentFullTextPrimaryResult",
    "AttachmentFullTextPrimaryRuntime",
]
