"""Cockpit adapter for the single fixed, read-only E0 Skill primary.

This adapter owns only the request-to-P2 compilation closure and the existing
chat-safe Delivery projection.  It neither owns a Tool, an executor, a retry
loop, nor a second capability graph.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from app.application.authorized_resource_routing_service import ResourceRoutingDecision
from app.application.fixed_e0_primary_runtime import (
    FixedE0PrimaryRuntime,
    FixedE0PrimaryRuntimeError,
)
from app.application.fixed_e0_skill_plan_compiler import (
    FixedE0SkillCompileError,
    FixedE0SkillPlanCompiler,
)
from app.application.skill_catalog_provider import BuiltInSkillCatalogProvider
from app.domain.agent_run.answer_view_model import AnswerViewModelV1, CitationItemV2
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import ArtifactRef, RequestRef, RuntimeRef
from app.domain.agent_run.models import ContextPacket
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.skill_runtime.fixed_e0_compile import FixedE0SkillCompileRequestV1
from app.domain.skill_runtime.fixed_e0_primary import FixedE0PrimaryContextPacketV1

_FIXED_E0_SKILL_ID = "knowledge.answer-policy"
_FIXED_E0_GOAL = "knowledge.question_answer"
_FIXED_E0_EVIDENCE_REQUIREMENTS = (
    EvidenceRequirementSpec(
        requirement_id="knowledge-evidence",
        evidence_kind="document_support",
        minimum_distinct_items=1,
    ),
)


class FixedE0ChatPrimaryError(RuntimeError):
    """Stable, payload-free cockpit rejection before or after one governed run."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class FixedE0ChatPrimaryResult:
    view_model: AnswerViewModelV1
    citations: tuple[CitationItemV2, ...]
    skill_id: str
    skill_version: str


class FixedE0ChatPrimary:
    """Compile one exact server-authorized knowledge question and deliver it."""

    def __init__(
        self,
        *,
        catalog_provider: BuiltInSkillCatalogProvider,
        compiler: FixedE0SkillPlanCompiler,
        runtime: FixedE0PrimaryRuntime,
    ) -> None:
        self._catalog, self._compiler, self._runtime = catalog_provider, compiler, runtime

    async def run(
        self,
        *,
        query_envelope: QueryEnvelope,
        context_packet: ContextPacket,
        route_plan: RoutePlan,
        grant: AuthorizedScopeGrant,
        resource_routing: ResourceRoutingDecision,
        analysis_directive: AnalysisDirective | None,
        analysis_directive_decision: AnalysisDirectiveDecision | None,
    ) -> FixedE0ChatPrimaryResult:
        source = _validated_single_knowledge_binding(
            query_envelope=query_envelope,
            context_packet=context_packet,
            route_plan=route_plan,
            grant=grant,
            resource_routing=resource_routing,
        )
        catalog = self._catalog.get_release()
        pins = tuple(entry.skill_pin for entry in catalog.entries if entry.skill_pin.skill_id == _FIXED_E0_SKILL_ID)
        if len(pins) != 1:
            raise FixedE0ChatPrimaryError("FIXED_E0_CATALOG_PIN_UNAVAILABLE")
        if (
            analysis_directive is None
            or analysis_directive_decision is None
            or analysis_directive_decision.outcome != "ready"
        ):
            raise FixedE0ChatPrimaryError("FIXED_E0_ANALYSIS_DIRECTIVE_NOT_BOUND")
        route_request = route_plan.request_ref
        request_ref = RequestRef(
            request_id=route_request.request_id,
            trace_id=route_request.trace_id,
            agent_run_id=context_packet.envelope.agent_run_id,
            actor_id=query_envelope.actor_context.actor_id,
            workspace=grant.workspace,
            query_envelope_hash=route_request.query_envelope_hash,
            context_packet_id=route_request.context_packet_id,
            context_packet_revision=route_request.context_packet_revision,
        )
        runtime_ref = RuntimeRef(
            release_id=query_envelope.runtime_snapshot.release_id,
            runtime_data_profile_id=f"knowledge-source:{source.source_id}",
            runtime_data_profile_version=query_envelope.runtime_snapshot.data_profile_version,
            capability_registry_version=grant.capability_registry_version,
            source_binding_version=grant.source_binding_version,
            policy_snapshot_version=_policy_snapshot_version(grant),
        )
        now = datetime.now(UTC)
        compile_request = FixedE0SkillCompileRequestV1.build(
            compile_request_id=(
                "fixed-e0-chat-compile:"
                f"{canonical_sha256({'request': request_ref, 'source': source.source_id})[:24]}"
            ),
            catalog_release_ref=catalog.to_ref(),
            skill_pin=pins[0],
            request_ref=request_ref,
            route_plan_id=route_plan.route_plan_id,
            route_plan_revision=route_plan.revision,
            route_plan_hash=canonical_sha256(route_plan),
            route_goal_type=_FIXED_E0_GOAL,
            scope_grant=grant,
            runtime_ref=runtime_ref,
            source_binding_id=source.source_id,
            requested_at=now,
        )
        try:
            compilation = self._compiler.compile(compile_request)
        except FixedE0SkillCompileError as exc:
            raise FixedE0ChatPrimaryError(exc.code) from exc
        packet = FixedE0PrimaryContextPacketV1.build(
            context_packet_id=request_ref.context_packet_id,
            revision=request_ref.context_packet_revision,
            request_ref=request_ref,
            compile_request=compile_request,
            compilation=compilation,
            route_plan=route_plan,
            analysis_directive=analysis_directive,
            analysis_directive_decision=analysis_directive_decision,
            evidence_requirements=_FIXED_E0_EVIDENCE_REQUIREMENTS,
            created_at=now,
        )
        try:
            result = await self._runtime.run_to_delivery(
                packet=packet,
                query_envelope_ref=ArtifactRef(
                    artifact_id=query_envelope.request_context.request_id,
                    revision=1,
                    artifact_hash=canonical_sha256(query_envelope),
                ),
            )
        except FixedE0PrimaryRuntimeError as exc:
            raise FixedE0ChatPrimaryError(exc.code) from exc
        return FixedE0ChatPrimaryResult(
            view_model=result.delivery_artifact.answer_view,
            citations=result.delivery_artifact.answer_view.citations,
            skill_id=pins[0].skill_id,
            skill_version=pins[0].skill_version,
        )


def _validated_single_knowledge_binding(
    *,
    query_envelope: QueryEnvelope,
    context_packet: ContextPacket,
    route_plan: RoutePlan,
    grant: AuthorizedScopeGrant,
    resource_routing: ResourceRoutingDecision,
):
    if (
        route_plan.disposition != "proceed"
        or len(route_plan.goals) != 1
        or route_plan.goals[0].goal_type != _FIXED_E0_GOAL
    ):
        raise FixedE0ChatPrimaryError("FIXED_E0_ROUTE_GOAL_NOT_ELIGIBLE")
    route_request = route_plan.request_ref
    if (
        route_request.request_id != query_envelope.request_context.request_id
        or route_request.trace_id != query_envelope.request_context.trace_id
        or route_request.query_envelope_hash != canonical_sha256(query_envelope)
        or route_request.context_packet_id != context_packet.context_packet_id
        or route_request.context_packet_revision < 1
    ):
        raise FixedE0ChatPrimaryError("FIXED_E0_ROUTE_REQUEST_MISMATCH")
    # ``ContextPacket`` deliberately carries the runtime AgentRun envelope,
    # whereas ``QueryEnvelope`` is the frozen server ingress contract.  They
    # are different DTOs and must never be compared wholesale.  Bind their
    # shared immutable request/query identity instead.
    if (
        context_packet.envelope.request_id != query_envelope.request_context.request_id
        or context_packet.envelope.raw_query != query_envelope.query_input.raw_query
    ):
        raise FixedE0ChatPrimaryError("FIXED_E0_CONTEXT_REQUEST_MISMATCH")
    if (
        grant.scope_outcome == "denied"
        or not grant.knowledge_query_capability_granted
        or _FIXED_E0_GOAL not in grant.authorized_goal_types
        or "knowledge_search" not in grant.authorized_capability_ids
        or datetime.now(UTC) >= grant.expires_at
    ):
        raise FixedE0ChatPrimaryError("FIXED_E0_SCOPE_NOT_EXECUTABLE")
    if resource_routing.scope_grant != grant or len(resource_routing.selected_source_bindings) != 1:
        raise FixedE0ChatPrimaryError("FIXED_E0_SINGLE_RESOURCE_REQUIRED")
    binding = resource_routing.selected_source_bindings[0]
    if (
        grant.authorized_source_ids != (binding.source_id,)
        or grant.knowledge_base_ids != (binding.kb_id,)
        or tuple(resource_routing.plan.selected_resource_ids) != (binding.kb_id,)
    ):
        raise FixedE0ChatPrimaryError("FIXED_E0_RESOURCE_SCOPE_MISMATCH")
    return binding


def _policy_snapshot_version(grant: AuthorizedScopeGrant) -> str:
    return "policy-snapshot.sha256:" + canonical_sha256(
        {
            "row_policy_refs": tuple(sorted(grant.row_policy_refs)),
            "field_policy_refs": tuple(sorted(grant.field_policy_refs)),
        }
    )
