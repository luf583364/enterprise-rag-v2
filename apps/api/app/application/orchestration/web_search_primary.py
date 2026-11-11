"""Request-scoped public web search on the existing five-layer chain."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic_ns

import anyio

from app.application.execution.agent_tools import ToolExecutionContext
from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.orchestration.document_rag_primary_runtime import document_compatibility_text
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.evidence.evidence_bundle_reader import EvidenceBundleReader
from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.application.execution.execution_control_context import build_execution_control_context
from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceOrchestrator,
)
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.execution.plan_executor import PlanExecutor
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.application.execution.web_search_execution_plan_compiler import (
    WEB_SEARCH_CAPABILITY_ID,
    WebSearchExecutionPlanCompiler,
)
from app.application.execution.web_search_tool import WebSearchExecutionTool
from app.domain.agent_run.analysis import AnalysisBudget, AnalysisInputV1
from app.domain.agent_run.analysis_strategy_ports import AnalysisStrategyPort
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.answer_view_model import AnswerViewModelV1, CitationItemV2
from app.domain.agent_run.delivery_v1 import DeliveryPlanRequestV1, DeliveryRequestV1
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import ArtifactRef, RequestRef, RuntimeRef
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.plan_validator import PlanValidator
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelopeV3
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.web_search.ports import WebSearchProvider
from app.application.access.network_policy_service import NetworkPolicyService


class WebSearchPrimaryError(RuntimeError):
    """Stable, payload-free terminal failure for the public-web primary."""

    def __init__(
        self,
        code: str,
        *,
        reason_codes: tuple[str, ...] = (),
        terminal_stage: str = "execution",
        execution_invoked: bool = False,
    ) -> None:
        self.code = code
        self.reason_codes = tuple(dict.fromkeys((code, *reason_codes)))
        self.terminal_stage = terminal_stage
        self.execution_invoked = execution_invoked
        super().__init__(code)


@dataclass(frozen=True)
class WebSearchPrimaryResult:
    view_model: AnswerViewModelV1
    compatibility_text: str
    citations: tuple[CitationItemV2, ...]
    execution_plan_ref: ArtifactRef
    evidence_bundle_ref: ArtifactRef
    analysis_output_ref: ArtifactRef
    delivery_plan_ref: ArtifactRef
    reason_codes: tuple[str, ...]


_ANALYSIS_BUDGET = AnalysisBudget(
    max_claims=10,
    max_comparison_cells=1,
    max_output_tokens=2_048,
    max_duration_ms=5_000,
)


class WebSearchPrimary:
    """Join one authorized web-search Goal to governed Analysis and Delivery."""

    def __init__(
        self,
        *,
        registry: AgentRunRegistry,
        evidence_assembler: EvidenceAssembler,
        provider: WebSearchProvider,
        network: NetworkPolicyService,
        network_context: ResolvedNetworkContextV1,
        enabled: Callable[[], bool],
        runtime_data_profile_id: str,
        analysis_factory: Callable[[AnalysisInputV1], AnalysisStrategyPort] | None = None,
        analysis_budget: AnalysisBudget = _ANALYSIS_BUDGET,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._registry = registry
        self._evidence_assembler = evidence_assembler
        self._provider = provider
        self._network = network
        self._network_context = network_context
        self._enabled = enabled
        self._runtime_data_profile_id = runtime_data_profile_id
        self._clock = clock
        self._analysis_factory = analysis_factory
        self._analysis_budget = analysis_budget

    async def run(
        self,
        *,
        query_envelope: QueryEnvelopeV3,
        context_packet: ContextPacket,
        route_plan: RoutePlan,
        grant: AuthorizedScopeGrant,
        analysis_directive: AnalysisDirective | None = None,
        analysis_directive_decision: AnalysisDirectiveDecision | None = None,
    ) -> WebSearchPrimaryResult:
        now = self._clock()
        request_ref = _request_ref(query_envelope, context_packet, grant)
        runtime_ref = _runtime_ref(
            query_envelope,
            route_plan,
            runtime_data_profile_id=self._runtime_data_profile_id,
        )
        _validate_routing_closure(
            query_envelope=query_envelope,
            network_context=self._network_context,
            context_packet=context_packet,
            route_plan=route_plan,
            grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime_ref,
            now=now,
        )
        directive, directive_decision = _directive(
            route_plan,
            analysis_directive,
            analysis_directive_decision,
        )

        compiler = WebSearchExecutionPlanCompiler(registry=self._registry, clock=self._clock)
        plan = compiler.compile(
            route_plan=route_plan,
            scope_grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime_ref,
        )
        control = build_execution_control_context(plan, validated_at=now)
        context = ToolExecutionContext(
            control=control,
            effective_query=route_plan.query_resolution.effective_query,
            session_id=query_envelope.conversation_context.conversation_session_id,
            source_ids=tuple(grant.authorized_source_ids),
        )
        tool = WebSearchExecutionTool(
            self._provider,
            network=self._network,
            network_context=self._network_context,
            enabled=self._enabled,
            clock=self._clock,
        )
        execution_evidence = ExecutionEvidenceOrchestrator(
            runtime=CurrentOrchestrationRuntime(PlanExecutor([tool], clock=self._clock)),
            plan_validator=PlanValidator(
                approved_capabilities={WEB_SEARCH_CAPABILITY_ID},
                approved_source_bindings=set(grant.authorized_source_ids),
            ),
            evidence_assembler=self._evidence_assembler,
            admission_gate=EvidenceAdmissionGate(
                default_admission_policy(
                    policy_snapshot_version=runtime_ref.policy_snapshot_version
                )
            ),
        )
        try:
            execution = await execution_evidence.run(
                plan,
                context,
                _requirements(route_plan),
                ExecutionRunOptions(
                    idempotency_key=(
                        "web-search-primary:"
                        f"{canonical_sha256({'request': request_ref.model_dump(mode='json'), 'plan': plan.model_dump(mode='json')})}"
                    ),
                    expected_plan_revision=plan.revision,
                ),
                assessed_at=now,
            )
        except Exception as exc:
            raise WebSearchPrimaryError(
                "WEB_SEARCH_PRIMARY_EXECUTION_OR_EVIDENCE_FAILED",
                reason_codes=_safe_reason_codes(exc),
                execution_invoked=True,
            ) from exc
        execution_errors = tuple(
            result.error.code
            for batch in execution.execution_batches
            for result in batch.results
            if result.error is not None
        )
        if execution_errors:
            raise WebSearchPrimaryError(
                "WEB_SEARCH_PRIMARY_EXECUTION_FAILED",
                reason_codes=execution_errors,
                execution_invoked=True,
            )
        if not execution.bundles:
            raise WebSearchPrimaryError(
                "WEB_SEARCH_PRIMARY_EVIDENCE_MISSING",
                terminal_stage="evidence",
                execution_invoked=True,
            )
        evidence = execution.bundles[-1]
        if (
            evidence.request_ref != request_ref
            or evidence.runtime_ref != runtime_ref
            or evidence.plan_ref != control.plan_ref
            or evidence.scope_grant_ref != grant.to_execution_ref()
        ):
            raise WebSearchPrimaryError(
                "WEB_SEARCH_PRIMARY_EVIDENCE_LINEAGE_MISMATCH",
                terminal_stage="evidence",
                execution_invoked=True,
            )
        if execution.final_decision.outcome not in {"sufficient", "stop_with_limitations"}:
            raise WebSearchPrimaryError(
                "WEB_SEARCH_PRIMARY_EVIDENCE_NOT_DELIVERABLE",
                reason_codes=execution.final_decision.reason_codes,
                terminal_stage="evidence",
                execution_invoked=True,
            )

        handoff = AnalysisHandoffServiceV2().prepare(
            AnalysisHandoffRequestV2.create(
                handoff_request_id=(
                    "web-search-handoff-"
                    f"{canonical_sha256({'bundle': evidence.bundle_hash, 'directive': directive.to_ref().model_dump(mode='json')})[:24]}"
                ),
                idempotency_key=f"web-search-analysis:{request_ref.request_id}",
                evidence=evidence,
                sufficiency_decision=execution.final_decision,
                directive_decision=directive_decision,
                directive=directive,
                budget=self._analysis_budget,
                limitations=EvidenceBundleReader(evidence).limitation_codes(),
                handoff_at=now,
            )
        )
        if handoff.analysis_input is None:
            raise WebSearchPrimaryError(
                "WEB_SEARCH_PRIMARY_ANALYSIS_NOT_READY",
                reason_codes=handoff.decision.reason_codes,
                terminal_stage="analysis",
                execution_invoked=True,
            )
        if self._analysis_factory is None:
            raise WebSearchPrimaryError(
                "WEB_SEARCH_ANSWER_PROVIDER_UNAVAILABLE",
                terminal_stage="analysis",
                execution_invoked=True,
            )
        deadline_ns = monotonic_ns() + self._analysis_budget.max_duration_ms * 1_000_000
        # Selection is model work in Analysis, followed by the existing exact-support verifier.
        candidates = await anyio.to_thread.run_sync(
            lambda: self._analysis_factory(handoff.analysis_input).propose(handoff.analysis_input)
        )
        if not candidates.claims:
            raise WebSearchPrimaryError(
                candidates.reason_codes[0],
                reason_codes=candidates.reason_codes,
                terminal_stage="analysis",
                execution_invoked=True,
            )
        verification = ClaimVerifierV2().verify(
            handoff.analysis_input,
            candidates,
            deadline_ns=deadline_ns,
        )
        snapshot_result = VerifiedSnapshotBuilderV2().build(
            handoff.analysis_input,
            verification,
        )
        output = AnalysisOutputAdapterV1().adapt(
            handoff,
            snapshot_result,
            produced_at=now,
        )
        snapshot = snapshot_result.snapshot
        if (
            output.outcome not in {"deliverable", "deliverable_with_limitations"}
            or snapshot is None
        ):
            raise WebSearchPrimaryError(
                "WEB_SEARCH_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
                reason_codes=output.reason_codes,
                terminal_stage="analysis",
                execution_invoked=True,
            )

        catalog = (
            EvidenceCitationCatalogBuilderV1()
            .build_server_catalog(
                evidence,
                require_knowledge_base_lineage=False,
            )
            .public_catalog
        )
        delivery_request = DeliveryRequestV1(
            delivery_request_id=f"web-search-delivery-request-{request_ref.request_id}",
            request_ref=output.request_ref,
            surface="chat",
            format="view_model",
            detail_level="standard",
            locale=query_envelope.query_input.locale,
            timezone=query_envelope.query_input.timezone,
            requested_at=now,
        )
        delivery = DeterministicDeliveryPlannerV1().plan(
            DeliveryPlanRequestV1(
                idempotency_key=f"web-search-delivery:{request_ref.request_id}",
                analysis_output=output,
                analysis_output_ref=output.to_ref(),
                delivery_request=delivery_request,
                citation_catalog=catalog,
            ),
            snapshot,
        )
        if delivery.plan is None:
            raise WebSearchPrimaryError(
                "WEB_SEARCH_PRIMARY_DELIVERY_FAILED",
                reason_codes=delivery.reason_codes,
                terminal_stage="delivery",
                execution_invoked=True,
            )
        view = DeterministicAnswerViewProjectorV1().project(
            delivery,
            output,
            snapshot,
            catalog,
        )
        text = document_compatibility_text(view)
        if not text:
            raise WebSearchPrimaryError(
                "WEB_SEARCH_PRIMARY_EMPTY_DELIVERY",
                terminal_stage="delivery",
                execution_invoked=True,
            )
        return WebSearchPrimaryResult(
            view_model=view,
            compatibility_text=text,
            citations=tuple(view.citations),
            execution_plan_ref=ArtifactRef(
                artifact_id=plan.execution_id,
                revision=plan.revision,
                artifact_hash=canonical_sha256(plan),
            ),
            evidence_bundle_ref=ArtifactRef(
                artifact_id=evidence.bundle_id,
                revision=evidence.revision,
                artifact_hash=evidence.bundle_hash,
            ),
            analysis_output_ref=output.to_ref(),
            delivery_plan_ref=delivery.plan.to_ref(),
            reason_codes=tuple(
                dict.fromkeys((*execution.final_decision.reason_codes, *view.reason_codes))
            ),
        )


def _request_ref(
    envelope: QueryEnvelopeV3,
    packet: ContextPacket,
    grant: AuthorizedScopeGrant,
) -> RequestRef:
    return RequestRef(
        request_id=envelope.request_context.request_id,
        trace_id=envelope.request_context.trace_id,
        agent_run_id=packet.envelope.agent_run_id,
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=canonical_sha256(envelope),
        context_packet_id=packet.context_packet_id,
        # A newly assembled packet starts at revision 1; history has its own revision.
        context_packet_revision=1,
    )


def _runtime_ref(
    envelope: QueryEnvelopeV3,
    route_plan: RoutePlan,
    *,
    runtime_data_profile_id: str,
) -> RuntimeRef:
    snapshot = envelope.runtime_snapshot
    return RuntimeRef(
        release_id=snapshot.release_id,
        runtime_data_profile_id=runtime_data_profile_id,
        runtime_data_profile_version=snapshot.data_profile_version,
        capability_registry_version=snapshot.capability_registry_version,
        source_binding_version=snapshot.source_binding_version,
        policy_snapshot_version=route_plan.policy_summary.policy_snapshot_version,
    )


def _validate_routing_closure(
    *,
    query_envelope: QueryEnvelopeV3,
    network_context: ResolvedNetworkContextV1,
    context_packet: ContextPacket,
    route_plan: RoutePlan,
    grant: AuthorizedScopeGrant,
    request_ref: RequestRef,
    runtime_ref: RuntimeRef,
    now: datetime,
) -> None:
    route_ref = route_plan.request_ref
    if (
        now.tzinfo is None
        or now.utcoffset() is None
        or not grant.issued_at <= now < grant.expires_at
        or query_envelope.network_context != network_context
        or network_context.answer_method != "web_search"
        or network_context.request_id != request_ref.request_id
        or network_context.trace_id != request_ref.trace_id
        or network_context.actor_id != request_ref.actor_id
        or network_context.conversation_session_id
        != query_envelope.conversation_context.conversation_session_id
        or network_context.authorization_revision != grant.authorization_revision
        or route_plan.disposition != "proceed"
        or len(route_plan.goals) != 1
        or route_plan.goals[0].goal_type != "web.search"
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
        or grant.actor_id != request_ref.actor_id
        or grant.request_id != request_ref.request_id
        or grant.trace_id != request_ref.trace_id
        or grant.capability_registry_version != runtime_ref.capability_registry_version
        or grant.data_profile_version != runtime_ref.runtime_data_profile_version
        or grant.source_binding_version != runtime_ref.source_binding_version
        or tuple(grant.authorized_goal_types) != ("web.search",)
        or tuple(grant.authorized_capability_ids) != ("web.search",)
        or len(grant.authorized_source_ids) != 1
    ):
        raise WebSearchPrimaryError(
            "WEB_SEARCH_PRIMARY_ROUTING_LINEAGE_MISMATCH",
            terminal_stage="routing",
        )


def _directive(
    route_plan: RoutePlan,
    directive: AnalysisDirective | None,
    decision: AnalysisDirectiveDecision | None,
) -> tuple[AnalysisDirective, AnalysisDirectiveDecision]:
    if (directive is None) != (decision is None):
        raise WebSearchPrimaryError(
            "WEB_SEARCH_PRIMARY_DIRECTIVE_INCOMPLETE",
            terminal_stage="routing",
        )
    if directive is None:
        built = AnalysisDirectiveService().build(route_plan)
        directive, decision = built.directive, built.decision
    if (
        directive is None
        or decision is None
        or decision.outcome != "ready"
        or decision.route_plan_id != route_plan.route_plan_id
        or decision.route_plan_revision != route_plan.revision
        or decision.directive_ref != directive.to_ref()
        or directive.analysis_kind != "grounded_answer"
    ):
        raise WebSearchPrimaryError(
            "WEB_SEARCH_PRIMARY_DIRECTIVE_INVALID",
            terminal_stage="routing",
        )
    return directive, decision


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
    if not requirements or any(item.evidence_kind != "public_web" for item in requirements):
        raise WebSearchPrimaryError("WEB_SEARCH_PRIMARY_REQUIREMENTS_INVALID")
    return requirements


def _safe_reason_codes(exc: Exception) -> tuple[str, ...]:
    values = (getattr(exc, "code", None), *getattr(exc, "reason_codes", ()))
    return tuple(
        dict.fromkeys(
            value
            for value in values
            if isinstance(value, str)
            and value
            and len(value) <= 128
            and value.replace("_", "").isalnum()
        )
    )


__all__ = ["WebSearchPrimary", "WebSearchPrimaryError", "WebSearchPrimaryResult"]
