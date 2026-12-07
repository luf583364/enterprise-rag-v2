from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
)
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    ActiveKnowledgeScopeRegistryProvider,
)
from app.domain.agent_run.registry import AgentRunRegistry, SourceRegistration
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry
from app.domain.agent_run.resolver import (
    EntityReference,
    ResolvedUnderstanding,
    SourceBindingReference,
)
from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    ScopeBroadeningError,
    assert_scope_not_broadened,
)
from app.domain.context.temporary_attachment_scope import (
    TemporaryAttachmentManifestBindingV1,
    TemporaryAttachmentScopeReasonCode,
    TemporaryAttachmentScopeResolutionV1,
    owner_session_binding_hash,
)

NOW = datetime(2026, 7, 20, 8, 30, tzinfo=UTC)


def _grant(**overrides: object) -> AuthorizedScopeGrant:
    payload: dict[str, object] = {
        "grant_id": "grant-1",
        "grant_version": "authorized-scope-grant.v1",
        "request_id": "req-1",
        "trace_id": "req-1",
        "actor_id": "user-1",
        "role": "analyst",
        "workspace": "business",
        "capability_registry_version": "capability-v1",
        "data_profile_version": "profile-smoke-v1",
        "source_binding_version": "binding-v1",
        "requested_goal_types": (
            "business.descriptive_analysis",
            "delivery.report_request",
        ),
        "authorized_goal_types": (
            "business.descriptive_analysis",
            "delivery.report_request",
        ),
        "authorized_capability_ids": (
            "descriptive_analytics",
            "report_generation",
        ),
        "authorized_source_ids": ("sales_smoke",),
        "authorized_entity_ids": ("company-toray",),
        "knowledge_base_ids": (),
        "document_ids": (),
        "attachment_refs": (),
        "row_policy_refs": ("row-policy:analyst-smoke-v1",),
        "field_policy_refs": ("field-policy:analyst-smoke-v1",),
        "scope_outcome": "full",
        "limitation_codes": (),
        "denied_reason_codes": (),
        "issued_at": NOW,
        "expires_at": NOW + timedelta(minutes=5),
        "parent_grant_hash": None,
    }
    payload.update(overrides)
    return AuthorizedScopeGrant.model_validate(payload)


def test_grant_is_immutable_hash_stable_and_converts_to_safe_ref() -> None:
    grant = _grant()
    equivalent = AuthorizedScopeGrant.model_validate(grant.model_dump(mode="json"))

    assert grant.grant_hash == equivalent.grant_hash
    assert len(grant.grant_hash) == 64
    assert grant.to_ref().grant_hash == grant.grant_hash
    assert grant.to_ref().expires_at == grant.expires_at
    with pytest.raises(ValidationError):
        grant.scope_outcome = "partial"  # type: ignore[misc]


def test_hash_changes_when_authorized_scope_changes() -> None:
    grant = _grant()
    narrowed = _grant(authorized_entity_ids=())

    assert narrowed.grant_hash != grant.grant_hash


def test_execution_ref_preserves_hash_outcome_and_expiry_without_full_scope() -> None:
    grant = _grant()
    ref = grant.to_execution_ref()

    assert ref.grant_id == grant.grant_id
    assert ref.grant_hash == grant.grant_hash
    assert ref.scope_outcome == "full"
    assert ref.expires_at == grant.expires_at
    assert "authorized_source_ids" not in ref.model_dump()


def test_grant_requires_aware_ordered_expiry_and_matching_request_trace() -> None:
    with pytest.raises(ValidationError, match="request_id must equal trace_id"):
        _grant(trace_id="other-trace")
    with pytest.raises(ValidationError, match="expires_at must be after issued_at"):
        _grant(expires_at=NOW)
    with pytest.raises(ValidationError, match="timezone-aware"):
        _grant(issued_at=NOW.replace(tzinfo=None))


def test_partial_and_denied_outcomes_have_fail_closed_shapes() -> None:
    partial = _grant(
        authorized_goal_types=("business.descriptive_analysis",),
        authorized_capability_ids=("descriptive_analytics",),
        scope_outcome="partial",
        limitation_codes=("AUTHORIZED_SCOPE_LIMITED",),
    )
    denied = _grant(
        authorized_goal_types=(),
        authorized_capability_ids=(),
        authorized_source_ids=(),
        authorized_entity_ids=(),
        row_policy_refs=(),
        field_policy_refs=(),
        scope_outcome="denied",
        denied_reason_codes=("SCOPE_NOT_AVAILABLE",),
    )

    assert partial.scope_outcome == "partial"
    assert denied.scope_outcome == "denied"
    with pytest.raises(ValidationError, match="partial scope requires limitation codes"):
        _grant(scope_outcome="partial")
    with pytest.raises(ValidationError, match="denied scope cannot authorize goals or resources"):
        _grant(scope_outcome="denied", denied_reason_codes=("SCOPE_NOT_AVAILABLE",))


def test_retry_can_only_preserve_or_narrow_every_scope_dimension() -> None:
    previous = _grant()
    current = _grant(
        grant_id="grant-2",
        authorized_goal_types=("business.descriptive_analysis",),
        authorized_capability_ids=("descriptive_analytics",),
        authorized_entity_ids=(),
        scope_outcome="partial",
        limitation_codes=("AUTHORIZED_SCOPE_LIMITED",),
        expires_at=previous.expires_at,
        parent_grant_hash=previous.grant_hash,
    )

    assert_scope_not_broadened(previous, current)

    broadened = current.model_copy(
        update={
            "authorized_source_ids": ("sales_smoke", "hidden_source"),
            "parent_grant_hash": previous.grant_hash,
        }
    )
    with pytest.raises(ScopeBroadeningError, match="authorized_source_ids"):
        assert_scope_not_broadened(previous, broadened)


def test_retry_cannot_change_identity_extend_expiry_or_lose_parent_hash() -> None:
    previous = _grant()

    with pytest.raises(ScopeBroadeningError, match="actor_id"):
        assert_scope_not_broadened(
            previous,
            _grant(
                grant_id="grant-2",
                actor_id="other-user",
                parent_grant_hash=previous.grant_hash,
            ),
        )
    with pytest.raises(ScopeBroadeningError, match="expires_at"):
        assert_scope_not_broadened(
            previous,
            _grant(
                grant_id="grant-2",
                expires_at=previous.expires_at + timedelta(seconds=1),
                parent_grant_hash=previous.grant_hash,
            ),
        )
    with pytest.raises(ScopeBroadeningError, match="parent_grant_hash"):
        assert_scope_not_broadened(previous, _grant(grant_id="grant-2"))


def test_retry_requires_new_grant_id_and_monotonic_issued_at() -> None:
    previous = _grant()
    with pytest.raises(ScopeBroadeningError, match="new grant_id"):
        assert_scope_not_broadened(
            previous,
            _grant(parent_grant_hash=previous.grant_hash),
        )
    with pytest.raises(ScopeBroadeningError, match="issued_at backwards"):
        assert_scope_not_broadened(
            previous,
            _grant(
                grant_id="grant-2",
                issued_at=previous.issued_at - timedelta(seconds=1),
                expires_at=previous.expires_at,
                parent_grant_hash=previous.grant_hash,
            ),
        )


def _envelope(
    *,
    role: str = "analyst",
    requested_resources: RequestedResources | None = None,
) -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id="req-1",
            trace_id="req-1",
            root_span_id="root-span",
            received_at=NOW,
        ),
        actor_context=ActorContext(
            actor_id="user-1",
            role=role,
            auth_session_id="auth-1",
            identity_version="identity-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-1",
            message_store_revision=1,
        ),
        query_input=QueryInput(
            raw_query="分析东丽2020年销售额",
            locale="zh-CN",
            timezone="Asia/Shanghai",
        ),
        workspace_preference="business",
        requested_resources=requested_resources or RequestedResources(),
        delivery_preference=DeliveryPreference(mode="analysis", stream=True),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="config-v1",
            capability_registry_version="capability-v1",
            standard_business_model_version="business-v1",
            data_profile_version="profile-smoke-v1",
            source_binding_version="binding-v1",
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=True,
        ),
    )


def _resolved(*, entity_id: str = "company-toray") -> ResolvedUnderstanding:
    return ResolvedUnderstanding(
        candidate=UnderstandingCandidate(
            workspace_candidate="business",
            task_candidate="sales_analysis",
            desired_output="analysis",
            deliverable_spec=DeliverableSpec(response_mode="inline_analysis"),
            confidence=0.95,
        ),
        entity_refs=[
            EntityReference(
                entity_id=entity_id,
                display_name="受控实体",
                entity_type="company",
            )
        ],
        source_binding=SourceBindingReference(binding_id="sales_smoke", status="enabled"),
    )


def _registry() -> AgentRunRegistry:
    return AgentRunRegistry.model_validate(
        {
            "roles": {
                "viewer": {
                    "capabilities": ["knowledge_search", "descriptive_analytics"],
                    "data_policy": {"allow_detail": False},
                    "row_policy_refs": ["row-policy:viewer-smoke-v1"],
                    "field_policy_refs": ["field-policy:viewer-smoke-v1"],
                },
                "analyst": {
                    "capabilities": [
                        "knowledge_search",
                        "business_lookup",
                        "descriptive_analytics",
                        "report_generation",
                    ],
                    "data_policy": {"allow_detail": True},
                    "row_policy_refs": ["row-policy:analyst-smoke-v1"],
                    "field_policy_refs": ["field-policy:analyst-smoke-v1"],
                },
            },
            "sources": [
                {
                    "source_id": "kb_default",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": ["kb-default"],
                    "document_ids": ["doc-public"],
                    "attachment_refs": [],
                },
                {
                    "source_id": "sales_smoke",
                    "source_type": "analytics",
                    "status": "enabled",
                },
                {
                    "source_id": "hidden_prod",
                    "source_type": "analytics",
                    "status": "disabled",
                },
            ],
            "entities": [
                {
                    "entity_id": "company-toray",
                    "entity_type": "company",
                    "canonical_name": "日本东丽",
                    "aliases": ["东丽"],
                    "source_ids": {"sales_smoke": "toray"},
                    "status": "enabled",
                },
                {
                    "entity_id": "company-other",
                    "entity_type": "company",
                    "canonical_name": "其他公司",
                    "aliases": [],
                    "source_ids": {"hidden_prod": "other"},
                    "status": "enabled",
                },
            ],
        }
    )


class _TemporaryAttachmentScopeResolver:
    def __init__(self, *, error_code: TemporaryAttachmentScopeReasonCode | None = None) -> None:
        self.error_code = error_code
        self.calls: list[tuple[str, str, tuple[str, ...]]] = []

    def resolve(
        self,
        *,
        actor_id: str,
        session_id: str,
        attachment_refs: tuple[str, ...],
    ) -> TemporaryAttachmentScopeResolutionV1:
        self.calls.append((actor_id, session_id, attachment_refs))
        if self.error_code is not None:
            raise TemporaryAttachmentScopeResolutionError(self.error_code)
        bindings = tuple(
            TemporaryAttachmentManifestBindingV1(
                attachment_ref=attachment_ref,
                content_hash=("a" if attachment_ref == "att-a" else "b") * 64,
                manifest_hash=("c" if attachment_ref == "att-a" else "d") * 64,
                source_truncated=False,
                owner_session_binding_hash=owner_session_binding_hash(
                    actor_id=actor_id,
                    session_id=session_id,
                ),
            )
            for attachment_ref in sorted(attachment_refs)
        )
        return TemporaryAttachmentScopeResolutionV1.create(manifest_bindings=bindings)


def _attachment_scope_service(
    *,
    enabled: bool,
    error_code: TemporaryAttachmentScopeReasonCode | None = None,
) -> tuple[AuthorizedScopeService, _TemporaryAttachmentScopeResolver]:
    registry = _registry()
    registry.roles["analyst"].capabilities.add("attachment_full_text_analysis.v1")
    resolver = _TemporaryAttachmentScopeResolver(error_code=error_code)
    return (
        AuthorizedScopeService(
            registry,
            temporary_attachment_scope_resolver=resolver,  # type: ignore[arg-type]
            attachment_full_text_analysis_enabled=enabled,
        ),
        resolver,
    )


def test_owned_temporary_attachments_receive_an_exact_dynamic_scope_grant() -> None:
    service, resolver = _attachment_scope_service(enabled=True)

    grant = service.authorize(
        envelope=_envelope(
            requested_resources=RequestedResources(attachment_refs=("att-b", "att-a"))
        ),
        goal_types=("knowledge.attachment_full_text_analysis",),
        resolved=_resolved(),
        grant_id="grant-attachment",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "full"
    assert grant.authorized_goal_types == ("knowledge.attachment_full_text_analysis",)
    assert grant.authorized_capability_ids == ("attachment_full_text_analysis.v1",)
    assert grant.authorized_source_ids == ("temporary-chat-attachment-store-v1",)
    assert grant.attachment_refs == ("att-a", "att-b")
    assert grant.knowledge_base_ids == ()
    assert grant.document_ids == ()
    assert grant.authorized_entity_ids == ()
    assert grant.row_policy_refs == ()
    assert grant.field_policy_refs == ()
    assert resolver.calls == [("user-1", "session-1", ("att-b", "att-a"))]


def test_attachment_full_text_scope_flag_off_keeps_dynamic_scope_denied() -> None:
    service, resolver = _attachment_scope_service(enabled=False)

    grant = service.authorize(
        envelope=_envelope(requested_resources=RequestedResources(attachment_refs=("att-a",))),
        goal_types=("knowledge.attachment_full_text_analysis",),
        resolved=_resolved(),
        grant_id="grant-attachment-disabled",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "denied"
    assert grant.denied_reason_codes == ("SCOPE_NOT_AVAILABLE",)
    assert resolver.calls == []


def test_missing_or_cross_session_attachment_is_denied_without_exposing_it() -> None:
    service, resolver = _attachment_scope_service(
        enabled=True,
        error_code="TEMPORARY_ATTACHMENT_SCOPE_UNAVAILABLE",
    )

    grant = service.authorize(
        envelope=_envelope(requested_resources=RequestedResources(attachment_refs=("att-hidden",))),
        goal_types=("knowledge.attachment_full_text_analysis",),
        resolved=_resolved(),
        grant_id="grant-attachment-denied",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "denied"
    assert grant.denied_reason_codes == ("SCOPE_NOT_AVAILABLE",)
    assert "att-hidden" not in grant.model_dump_json()
    assert resolver.calls == [("user-1", "session-1", ("att-hidden",))]


def test_other_goals_do_not_call_the_temporary_attachment_scope_resolver() -> None:
    service, resolver = _attachment_scope_service(enabled=True)

    grant = service.authorize(
        envelope=_envelope(role="viewer"),
        goal_types=("knowledge.question_answer",),
        resolved=_resolved(),
        grant_id="grant-knowledge-unchanged",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "full"
    assert grant.authorized_capability_ids == ("knowledge_search",)
    assert resolver.calls == []


def test_authorization_intersects_role_goals_source_entity_and_policy_refs() -> None:
    grant = AuthorizedScopeService(_registry()).authorize(
        envelope=_envelope(),
        goal_types=("business.descriptive_analysis", "delivery.report_request"),
        resolved=_resolved(),
        grant_id="grant-authorized",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "full"
    assert grant.authorized_capability_ids == (
        "descriptive_analytics",
        "report_generation",
    )
    assert grant.authorized_source_ids == ("sales_smoke",)
    assert grant.authorized_entity_ids == ("company-toray",)
    assert grant.row_policy_refs == ("row-policy:analyst-smoke-v1",)
    assert grant.field_policy_refs == ("field-policy:analyst-smoke-v1",)


def test_requested_resources_can_only_shrink_and_create_partial_scope() -> None:
    grant = AuthorizedScopeService(_registry()).authorize(
        envelope=_envelope(
            role="viewer",
            requested_resources=RequestedResources(
                knowledge_base_ids=("kb-default", "kb-hidden"),
                document_ids=("doc-public", "doc-hidden"),
            ),
        ),
        goal_types=("knowledge.question_answer", "business.descriptive_analysis"),
        resolved=_resolved(),
        grant_id="grant-partial",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "partial"
    assert grant.knowledge_base_ids == ("kb-default",)
    assert grant.document_ids == ("doc-public",)
    assert "kb-hidden" not in grant.model_dump_json()
    assert grant.limitation_codes == ("REQUESTED_RESOURCES_LIMITED",)


def test_omitted_knowledge_resources_use_server_authorized_registry_defaults() -> None:
    grant = AuthorizedScopeService(_registry()).authorize(
        envelope=_envelope(role="viewer"),
        goal_types=("knowledge.question_answer",),
        resolved=_resolved(),
        grant_id="grant-knowledge-defaults",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "full"
    assert grant.authorized_source_ids == ("kb_default",)
    assert grant.knowledge_base_ids == ("kb-default",)
    assert grant.document_ids == ("doc-public",)
    assert grant.limitation_codes == ()


def test_authorization_uses_an_internal_registry_snapshot() -> None:
    registry = _registry()
    service = AuthorizedScopeService(registry)
    registry.roles["viewer"].capabilities.add("report_generation")

    grant = service.authorize(
        envelope=_envelope(role="viewer"),
        goal_types=("delivery.report_request",),
        resolved=_resolved(),
        grant_id="grant-registry-snapshot",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "denied"
    assert grant.authorized_capability_ids == ()


def test_role_denial_and_entity_binding_denial_use_same_safe_shape() -> None:
    service = AuthorizedScopeService(_registry())
    role_denied = service.authorize(
        envelope=_envelope(role="viewer"),
        goal_types=("business.order.lookup",),
        resolved=_resolved(),
        grant_id="grant-role-denied",
        issued_at=NOW,
    )
    binding_denied = service.authorize(
        envelope=_envelope(role="analyst"),
        goal_types=("business.order.lookup",),
        resolved=_resolved(entity_id="company-other"),
        grant_id="grant-binding-denied",
        issued_at=NOW,
    )

    for grant in (role_denied, binding_denied):
        assert grant.scope_outcome == "denied"
        assert grant.denied_reason_codes == ("SCOPE_NOT_AVAILABLE",)
        assert grant.authorized_source_ids == ()
        assert grant.authorized_entity_ids == ()
        assert "hidden_prod" not in grant.model_dump_json()


def test_capability_denial_can_preserve_other_authorized_goal_as_partial() -> None:
    grant = AuthorizedScopeService(_registry()).authorize(
        envelope=_envelope(role="viewer"),
        goal_types=("knowledge.question_answer", "delivery.report_request"),
        resolved=_resolved(),
        grant_id="grant-goal-partial",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "partial"
    assert grant.authorized_goal_types == ("knowledge.question_answer",)
    assert grant.authorized_capability_ids == ("knowledge_search",)
    assert grant.limitation_codes == ("AUTHORIZED_GOALS_LIMITED",)


def test_unrelated_requested_knowledge_resources_never_expand_business_scope() -> None:
    grant = AuthorizedScopeService(_registry()).authorize(
        envelope=_envelope(
            requested_resources=RequestedResources(
                knowledge_base_ids=("kb-default",),
                document_ids=("doc-public",),
            )
        ),
        goal_types=("business.descriptive_analysis",),
        resolved=_resolved(),
        grant_id="grant-business-only",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "full"
    assert grant.knowledge_base_ids == ()
    assert grant.document_ids == ()
    assert grant.authorized_source_ids == ("sales_smoke",)


def test_explicit_knowledge_scope_binds_order_lookup_to_structured_file_capability() -> None:
    grant = AuthorizedScopeService(_registry()).authorize(
        envelope=_envelope(
            requested_resources=RequestedResources(
                knowledge_base_ids=("kb-default",),
                document_ids=("doc-public",),
            )
        ),
        goal_types=("business.order.lookup",),
        resolved=_resolved(),
        grant_id="grant-structured-file-lookup",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "full"
    assert grant.authorized_goal_types == ("business.order.lookup",)
    assert grant.authorized_capability_ids == ("business_lookup", "knowledge_search")
    assert grant.authorized_source_ids == ("kb_default",)
    assert grant.knowledge_base_ids == ("kb-default",)
    assert grant.document_ids == ("doc-public",)


def test_multiple_explicit_knowledge_bases_remain_bounded_for_structured_lookup() -> None:
    base = _registry()
    registry = base.model_copy(
        update={
            "sources": [
                *base.sources,
                SourceRegistration(
                    source_id="kb_archive",
                    source_type="knowledge",
                    status="enabled",
                    knowledge_base_ids=frozenset({"kb-archive"}),
                ),
            ]
        }
    )
    grant = AuthorizedScopeService(registry).authorize(
        envelope=_envelope(
            requested_resources=RequestedResources(
                knowledge_base_ids=("kb-default", "kb-archive"),
            )
        ),
        goal_types=("business.order.lookup",),
        resolved=_resolved(),
        grant_id="grant-structured-file-multi-kb",
        issued_at=NOW,
    )

    assert grant.authorized_source_ids == ("kb_archive", "kb_default")
    assert grant.knowledge_base_ids == ("kb-archive", "kb-default")


def test_active_kb_catalog_admits_new_kb_without_mutating_static_registry() -> None:
    base_registry = _registry()
    kb_registry = InMemoryKnowledgeRegistry()
    kb_registry.create("kb-new", "New knowledge base")
    provider = ActiveKnowledgeScopeRegistryProvider(
        base_registry=base_registry,
        knowledge_registry=kb_registry,
    )

    grant = AuthorizedScopeService(
        base_registry,
        registry_provider=provider,
    ).authorize(
        envelope=_envelope(
            role="viewer",
            requested_resources=RequestedResources(knowledge_base_ids=("kb-new",)),
        ),
        goal_types=("knowledge.question_answer",),
        resolved=_resolved(),
        grant_id="grant-dynamic-kb",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "full"
    assert grant.knowledge_base_ids == ("kb-new",)
    assert base_registry.enabled_sources("knowledge")[0].knowledge_base_ids == frozenset(
        {"kb-default"}
    )


def test_deleted_kb_is_removed_from_next_request_catalog_snapshot() -> None:
    base_registry = _registry()
    kb_registry = InMemoryKnowledgeRegistry()
    kb_registry.create("kb-new", "New knowledge base")
    provider = ActiveKnowledgeScopeRegistryProvider(
        base_registry=base_registry,
        knowledge_registry=kb_registry,
    )
    service = AuthorizedScopeService(base_registry, registry_provider=provider)
    kb_registry.delete("kb-new")

    grant = service.authorize(
        envelope=_envelope(
            role="viewer",
            requested_resources=RequestedResources(knowledge_base_ids=("kb-new",)),
        ),
        goal_types=("knowledge.question_answer",),
        resolved=_resolved(),
        grant_id="grant-deleted-kb",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "denied"
    assert grant.knowledge_base_ids == ()
