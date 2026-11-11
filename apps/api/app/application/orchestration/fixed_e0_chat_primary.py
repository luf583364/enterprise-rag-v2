"""Cockpit adapter for the single fixed, read-only E0 Skill primary.

This adapter owns only the request-to-P2 compilation closure and the existing
chat-safe Delivery projection.  It neither owns a Tool, an executor, a retry
loop, nor a second capability graph.
"""

from __future__ import annotations

from app.application.delivery.verified_section_delivery import verified_section_access

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import anyio

from app.application.execution.authorized_resource_routing_service import ResourceRoutingDecision
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.application.orchestration.fixed_e0_primary_runtime import (
    FixedE0PrimaryRuntime,
    FixedE0PrimaryRuntimeError,
)
from app.application.execution.fixed_e0_skill_plan_compiler import (
    FixedE0SkillCompileError,
    FixedE0SkillPlanCompiler,
)
from app.application.skills.skill_catalog_provider import BuiltInSkillCatalogProvider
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
from app.domain.skill_runtime.fixed_e0_compile import (
    FixedE0SkillCompileRequestV1,
    KnowledgeSkillCompileRequestV2,
)
from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1, KnowledgeSkillSourceV1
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


class KnowledgeAccessRevalidator(Protocol):
    def revalidate_snapshot_access(self, **kwargs) -> None: ...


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
        selected_scope_enabled: bool = False,
        access_revalidator: KnowledgeAccessRevalidator | None = None,
    ) -> None:
        self._catalog, self._compiler, self._runtime = catalog_provider, compiler, runtime
        self._selected_scope_enabled = selected_scope_enabled
        self._access_revalidator = access_revalidator
        if selected_scope_enabled and access_revalidator is None:
            raise ValueError("knowledge Skill selected scope requires current access guard")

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
            allow_selected_scope=self._selected_scope_enabled,
        )
        knowledge_scope = None
        if self._selected_scope_enabled:
            try:
                by_kb = {
                    binding.kb_id: binding for binding in resource_routing.selected_source_bindings
                }
                knowledge_scope = KnowledgeSkillScopeV1(
                    grant=grant,
                    snapshot=resource_routing.knowledge_base_snapshot,
                    sources=tuple(
                        KnowledgeSkillSourceV1(
                            source_id=by_kb[kb].source_id,
                            kb_id=kb,
                            document_ids=by_kb[kb].document_ids,
                        )
                        for kb in resource_routing.plan.selected_resource_ids
                    ),
                    auth_session_id=resource_routing.auth_session_id,
                    identity_version=resource_routing.identity_version,
                )
                requested = query_envelope.requested_resources
                if (
                    knowledge_scope.auth_session_id != query_envelope.actor_context.auth_session_id
                    or knowledge_scope.identity_version
                    != query_envelope.actor_context.identity_version
                    or grant.actor_id != query_envelope.actor_context.actor_id
                ):
                    raise ValueError("knowledge Skill actor/session mismatch")
                if requested.selection_mode == "scoped" and not {
                    item.kb_id for item in knowledge_scope.sources
                } <= set(requested.knowledge_base_ids):
                    raise ValueError("selected knowledge bases exceed explicit scope")
            except (ValueError, KeyError) as exc:
                raise FixedE0ChatPrimaryError("KNOWLEDGE_SKILL_SELECTION_INVALID") from exc
        catalog = self._catalog.get_release()
        pins = tuple(
            entry.skill_pin
            for entry in catalog.entries
            if entry.skill_pin.skill_id == _FIXED_E0_SKILL_ID
        )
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
            runtime_data_profile_id=(
                f"knowledge-selection:{canonical_sha256([item.model_dump(mode='json') for item in knowledge_scope.sources])[:24]}"
                if knowledge_scope is not None
                else f"knowledge-source:{source.source_id}"
            ),
            runtime_data_profile_version=query_envelope.runtime_snapshot.data_profile_version,
            capability_registry_version=grant.capability_registry_version,
            source_binding_version=grant.source_binding_version,
            policy_snapshot_version=_policy_snapshot_version(grant),
        )
        now = datetime.now(UTC)
        request_type = (
            KnowledgeSkillCompileRequestV2
            if knowledge_scope is not None
            else FixedE0SkillCompileRequestV1
        )
        compile_request = request_type.build(
            compile_request_id=(
                "fixed-e0-chat-compile:"
                f"{canonical_sha256({'request': request_ref.model_dump(mode='json'), 'source': source.source_id})[:24]}"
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
            **({"knowledge_scope": knowledge_scope} if knowledge_scope is not None else {}),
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

        def require_delivery_access():
            if knowledge_scope is not None:
                self._access_revalidator.revalidate_snapshot_access(
                    stage="delivery",
                    scope_grant=grant,
                    auth_session_id=knowledge_scope.auth_session_id,
                    identity_version=knowledge_scope.identity_version,
                    snapshot_refs=tuple(
                        ref
                        for ref in knowledge_scope.snapshot.knowledge_bases
                        if ref.kb_id in {source.kb_id for source in knowledge_scope.sources}
                    ),
                    source_bindings=tuple(
                        sorted(
                            (
                                KnowledgeBaseSourceBinding(**item.model_dump())
                                for item in knowledge_scope.sources
                            ),
                            key=lambda item: (item.source_id, item.kb_id, item.document_ids),
                        )
                    ),
                )

        def require_section_access(view, catalog):
            selected = {item.kb_id: item for item in knowledge_scope.sources}
            for citation in view.citations:
                lineage = catalog.entry_for_evidence(citation.evidence_id).knowledge_base_lineage
                if lineage is None or lineage.kb_id not in selected:
                    raise PermissionError(
                        "verified section knowledge lineage is outside selected scope"
                    )
                binding = selected[lineage.kb_id]
                if binding.document_ids and lineage.document_id not in binding.document_ids:
                    raise PermissionError("verified section document is outside selected scope")
            require_delivery_access()

        try:
            with verified_section_access(
                require_section_access if knowledge_scope is not None else None
            ):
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
        if knowledge_scope is not None:
            await anyio.to_thread.run_sync(require_delivery_access)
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
    allow_selected_scope: bool = False,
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
    if allow_selected_scope:
        bindings = resource_routing.selected_source_bindings
        selection = resource_routing.plan
        selected = tuple(selection.selected_resource_ids)
        if (
            resource_routing.scope_grant != grant
            or selection.outcome != "selected"
            or selection.request_id != grant.request_id
            or selection.trace_id != grant.trace_id
            or selection.route_plan_id != route_plan.route_plan_id
            or selection.route_plan_revision != route_plan.revision
            or selection.scope_grant_id != grant.grant_id
            or selection.scope_grant_hash != grant.grant_hash
            or not bindings
            or len(bindings) != len(selected)
            or len({item.kb_id for item in bindings}) != len(bindings)
            or {item.kb_id for item in bindings} != set(selected)
            or not set(selected) <= set(grant.knowledge_base_ids)
            or not {item.source_id for item in bindings} <= set(grant.authorized_source_ids)
        ):
            raise FixedE0ChatPrimaryError("KNOWLEDGE_SKILL_SELECTION_INVALID")
        return next(item for item in bindings if item.kb_id == selected[0])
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
