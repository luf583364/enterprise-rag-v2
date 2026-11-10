from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.application.execution.temporary_attachment_execution_plan_compiler import (
    AttachmentFullTextExecutionCompileError,
    AttachmentFullTextExecutionPlanCompiler,
)
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.context.attachment_analysis import CHUNKER_VERSION
from app.domain.context.temporary_attachment_scope import (
    ATTACHMENT_CHUNKER_VERSION_INPUT,
    ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT,
    ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT,
    ATTACHMENT_MANIFEST_SET_HASH_INPUT,
    ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT,
    ATTACHMENT_ROUTE_PLAN_HASH_INPUT,
    TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    TemporaryAttachmentManifestBindingV1,
    TemporaryAttachmentScopeResolutionV1,
    owner_session_binding_hash,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import DeliveryPreference, RequestedResources
from app.domain.query_routing.route_plan import (
    EvidenceRequirement,
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef as RouteRequestRef,
    RoutePlan,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

NOW = datetime(2026, 9, 2, 8, 30, tzinfo=UTC)
ATTACHMENT_REFS = ("att_" + "a" * 32, "att_" + "b" * 32)


class _Resolver:
    def __init__(self, *, owner_hash: str | None = None) -> None:
        self.owner_hash = owner_hash
        self.calls: list[tuple[str, str, tuple[str, ...]]] = []

    def resolve(
        self,
        *,
        actor_id: str,
        session_id: str,
        attachment_refs: tuple[str, ...],
    ) -> TemporaryAttachmentScopeResolutionV1:
        self.calls.append((actor_id, session_id, attachment_refs))
        owner_hash = self.owner_hash or owner_session_binding_hash(
            actor_id=actor_id,
            session_id=session_id,
        )
        return TemporaryAttachmentScopeResolutionV1.create(
            manifest_bindings=tuple(
                TemporaryAttachmentManifestBindingV1(
                    attachment_ref=attachment_ref,
                    content_hash=f"{index:064x}",
                    manifest_hash=f"{index + 10:064x}",
                    source_truncated=False,
                    owner_session_binding_hash=owner_hash,
                )
                for index, attachment_ref in enumerate(attachment_refs, start=1)
            )
        )


def _request_ref(*, actor_id: str = "user-1") -> RequestRef:
    return RequestRef(
        request_id="req-attachment",
        trace_id="req-attachment",
        agent_run_id="run-attachment",
        actor_id=actor_id,
        workspace="knowledge",
        query_envelope_hash="a" * 64,
        context_packet_id="context-attachment",
        context_packet_revision=1,
    )


def _runtime_ref() -> RuntimeRef:
    return RuntimeRef(
        release_id="release-1",
        runtime_data_profile_id="temporary-attachment-profile",
        runtime_data_profile_version="profile-v1",
        capability_registry_version="capability-v1",
        source_binding_version="binding-v1",
        policy_snapshot_version="policy-v1",
    )


def _grant(*, expires_at: datetime | None = None) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id="grant-attachment",
        request_id="req-attachment",
        trace_id="req-attachment",
        actor_id="user-1",
        role="analyst",
        workspace="knowledge",
        capability_registry_version="capability-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=(TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,),
        authorized_goal_types=(TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,),
        authorized_capability_ids=(TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID,),
        authorized_source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
        attachment_refs=ATTACHMENT_REFS,
        scope_outcome="full",
        issued_at=NOW - timedelta(seconds=1),
        expires_at=expires_at or NOW + timedelta(minutes=5),
    )


def _route_plan(
    grant: AuthorizedScopeGrant,
    *,
    goal_type: str = TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    subject_refs: tuple[str, ...] = ATTACHMENT_REFS,
) -> RoutePlan:
    return RoutePlan(
        route_plan_id="route-attachment",
        revision=1,
        disposition="proceed",
        request_ref=RouteRequestRef(
            request_id="req-attachment",
            trace_id="req-attachment",
            query_envelope_hash="a" * 64,
            context_packet_id="context-attachment",
            context_packet_revision=1,
        ),
        query_resolution=QueryResolution(
            effective_query="请分析上传附件",
            dialogue_act="request",
            conversation_action="analyze",
            relation_type="standalone",
        ),
        goals=(
            GoalSpec(
                goal_id="goal-attachment",
                ordinal=1,
                domain="knowledge",
                goal_type=goal_type,
                objective="分析临时附件全文",
                standalone_query="请分析上传附件",
                evidence_requirements=(
                    EvidenceRequirement(
                        requirement_id="attachment-full-text",
                        evidence_kind="temporary_attachment",
                        subject_refs=subject_refs,
                    ),
                ),
                confidence=1.0,
            ),
        ),
        scope=RouteScope(
            scope_intent=ScopeIntent(
                requested_resource_refs=RequestedResources(
                    selection_mode="scoped",
                    attachment_refs=ATTACHMENT_REFS,
                ),
                derivation="explicit_user_selection",
            ),
            authorized_scope_grant_ref=grant.to_ref(),
            scope_outcome="full",
        ),
        delivery_intent=DeliveryPreference(mode="analysis", stream=True),
        policy_summary=PolicySummary(
            semantic_confidence=1.0,
            goal_registry_version="goal-registry-v1",
            slot_schema_version="slot-v1",
            policy_snapshot_version="policy-v1",
        ),
    )


def _compiler(resolver: _Resolver, *, enabled: bool = True):
    return AttachmentFullTextExecutionPlanCompiler(
        scope_resolver=resolver,  # type: ignore[arg-type]
        enabled=enabled,
        clock=lambda: NOW,
    )


def _compile(*, resolver: _Resolver | None = None, route_plan: RoutePlan | None = None):
    resolver = resolver or _Resolver()
    grant = _grant()
    route_plan = route_plan or _route_plan(grant)
    return _compiler(resolver).compile(
        route_plan=route_plan,
        scope_grant=grant,
        request_ref=_request_ref(),
        runtime_ref=_runtime_ref(),
        conversation_session_id="session-1",
    )


def test_compiler_builds_deterministic_single_node_bound_to_route_grant_and_manifest() -> None:
    resolver = _Resolver()
    first = _compile(resolver=resolver)
    second = _compile(resolver=resolver)

    assert first == second
    request = first.execution_request
    plan = first.execution_plan
    node = plan.nodes[0]
    assert request.route_plan_hash == canonical_sha256(_route_plan(_grant()))
    assert request.scope_grant_ref == _grant().to_execution_ref()
    assert request.attachment_refs == ATTACHMENT_REFS
    assert request.chunker_version == CHUNKER_VERSION
    assert request.max_calls == 1
    assert request.max_elapsed_ms == 60_000
    assert request.max_parallel_nodes == 1
    assert plan.shape == "single"
    assert plan.max_calls == 1
    assert plan.max_elapsed_ms == 60_000
    assert plan.approved_capabilities == [TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID]
    assert plan.source_binding_id == TEMPORARY_ATTACHMENT_SOURCE_ID
    assert plan.requirement_types == {"attachment-full-text": "temporary_attachment"}
    assert node.tool_name == "attachment_full_text_analysis"
    assert node.capability_id == TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID
    assert node.source_ids == (TEMPORARY_ATTACHMENT_SOURCE_ID,)
    assert node.attachment_refs == ATTACHMENT_REFS
    assert node.entity_refs == ()
    assert node.knowledge_base_ids == ()
    assert node.document_ids == ()
    assert node.inputs == {
        ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT: request.content_hash,
        ATTACHMENT_ROUTE_PLAN_HASH_INPUT: request.route_plan_hash,
        ATTACHMENT_MANIFEST_SET_HASH_INPUT: request.manifest_set_hash,
        ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT: request.owner_session_binding_hash,
        ATTACHMENT_CHUNKER_VERSION_INPUT: CHUNKER_VERSION,
        ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT: "2000",
    }
    assert plan.scope_binding is not None
    assert plan.scope_binding.route_plan_hash == request.route_plan_hash
    assert plan.scope_binding.scope_grant_ref == request.scope_grant_ref
    assert plan.scope_binding.attachment_refs == ATTACHMENT_REFS
    assert resolver.calls == [
        ("user-1", "session-1", ATTACHMENT_REFS),
        ("user-1", "session-1", ATTACHMENT_REFS),
    ]
    serialized = first.model_dump_json()
    assert "session-1" not in serialized
    assert "请分析上传附件" in serialized


def test_compiler_is_default_off_and_never_calls_resolver() -> None:
    resolver = _Resolver()
    grant = _grant()

    with pytest.raises(
        AttachmentFullTextExecutionCompileError,
        match="ATTACHMENT_FULL_TEXT_EXECUTION_DISABLED",
    ):
        _compiler(resolver, enabled=False).compile(
            route_plan=_route_plan(grant),
            scope_grant=grant,
            request_ref=_request_ref(),
            runtime_ref=_runtime_ref(),
            conversation_session_id="session-1",
        )

    assert resolver.calls == []


def test_compiler_rejects_non_attachment_goal_before_scope_resolution() -> None:
    resolver = _Resolver()
    grant = _grant()

    with pytest.raises(
        AttachmentFullTextExecutionCompileError,
        match="ATTACHMENT_ROUTE_GOAL_MISMATCH",
    ):
        _compiler(resolver).compile(
            route_plan=_route_plan(grant, goal_type="knowledge.question_answer"),
            scope_grant=grant,
            request_ref=_request_ref(),
            runtime_ref=_runtime_ref(),
            conversation_session_id="session-1",
        )

    assert resolver.calls == []


def test_compiler_rejects_evidence_subject_broadening_before_scope_resolution() -> None:
    resolver = _Resolver()
    grant = _grant()
    foreign_ref = "att_" + "f" * 32

    with pytest.raises(
        AttachmentFullTextExecutionCompileError,
        match="ATTACHMENT_EVIDENCE_SCOPE_MISMATCH",
    ):
        _compiler(resolver).compile(
            route_plan=_route_plan(grant, subject_refs=(*ATTACHMENT_REFS, foreign_ref)),
            scope_grant=grant,
            request_ref=_request_ref(),
            runtime_ref=_runtime_ref(),
            conversation_session_id="session-1",
        )

    assert resolver.calls == []


def test_compiler_rejects_expired_grant_before_scope_resolution() -> None:
    resolver = _Resolver()
    grant = _grant(expires_at=NOW)

    with pytest.raises(
        AttachmentFullTextExecutionCompileError,
        match="ATTACHMENT_SCOPE_GRANT_EXPIRED",
    ):
        _compiler(resolver).compile(
            route_plan=_route_plan(grant),
            scope_grant=grant,
            request_ref=_request_ref(),
            runtime_ref=_runtime_ref(),
            conversation_session_id="session-1",
        )

    assert resolver.calls == []


def test_compiler_rejects_foreign_owner_session_resolution() -> None:
    resolver = _Resolver(owner_hash="f" * 64)

    with pytest.raises(
        AttachmentFullTextExecutionCompileError,
        match="ATTACHMENT_SCOPE_BINDING_MISMATCH",
    ):
        _compile(resolver=resolver)


def test_compiler_rejects_execution_request_actor_mismatch() -> None:
    resolver = _Resolver()
    grant = _grant()

    with pytest.raises(
        AttachmentFullTextExecutionCompileError,
        match="ATTACHMENT_EXECUTION_REQUEST_MISMATCH",
    ):
        _compiler(resolver).compile(
            route_plan=_route_plan(grant),
            scope_grant=grant,
            request_ref=_request_ref(actor_id="user-other"),
            runtime_ref=_runtime_ref(),
            conversation_session_id="session-1",
        )

    assert resolver.calls == []


def test_execution_request_self_hash_rejects_tampering() -> None:
    request = _compile().execution_request
    tampered = request.model_copy(update={"route_plan_hash": "f" * 64})

    with pytest.raises(ValidationError, match="content hash mismatch"):
        type(request).model_validate(tampered.model_dump())


def test_compiler_rejects_route_plan_bound_to_another_grant() -> None:
    resolver = _Resolver()
    grant = _grant()
    route_plan = _route_plan(grant)
    other_grant = grant.model_copy(update={"grant_id": "grant-other"})

    with pytest.raises(
        AttachmentFullTextExecutionCompileError,
        match="ATTACHMENT_ROUTE_GRANT_MISMATCH",
    ):
        _compiler(resolver).compile(
            route_plan=route_plan,
            scope_grant=other_grant,
            request_ref=_request_ref(),
            runtime_ref=_runtime_ref(),
            conversation_session_id="session-1",
        )

    assert resolver.calls == []
