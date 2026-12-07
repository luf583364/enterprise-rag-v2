from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
    RuntimeResourceAuthorizationUnavailable,
)
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    V2GrantBackedKnowledgeScopeRegistryProvider,
)
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.identity.resource_authorization import (
    AuthorizedResource,
    ResourceAuthorizationComparison,
    ResourceAuthorizationDifference,
    ResourceAuthorizationDifferenceKind,
    ResourceAuthorizationResult,
    ResourceGrantSource,
    ResourceGrantSourceKind,
)
from app.domain.knowledge_base.access_grants import GrantCapability, ResourceType
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryVersionUnavailable,
)


NOW = datetime(2026, 8, 26, 12, 0, tzinfo=UTC)


def _grant() -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id="grant-batch5",
        request_id="request-batch5",
        trace_id="request-batch5",
        actor_id="actor-batch5",
        role="analyst",
        workspace="knowledge",
        capability_registry_version="registry-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("knowledge_answer",),
        authorized_goal_types=("knowledge_answer",),
        authorized_capability_ids=("knowledge_search",),
        authorized_source_ids=("knowledge-source",),
        knowledge_base_ids=("kb-v1",),
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )


def _envelope(*, revision: int = 7):
    return SimpleNamespace(
        actor_context=SimpleNamespace(actor_id="actor-batch5", authorization_revision=revision)
    )


def _result(*, revision: int = 7, revalidate_at: datetime | None = None):
    return ResourceAuthorizationResult(
        actor_id="actor-batch5",
        authorization_revision=revision,
        evaluated_at=NOW,
        authorization_revalidate_at=revalidate_at,
        authorized_resources=(
            AuthorizedResource(
                resource_type=ResourceType.KNOWLEDGE_BASE,
                resource_id="kb-v2",
                actions=(GrantCapability.QUERY,),
                sources=(
                    ResourceGrantSource(
                        source_kind=ResourceGrantSourceKind.DIRECT_USER_GRANT,
                        grant_id="grant-v2",
                        subject_type="USER",
                        subject_id="actor-batch5",
                    ),
                ),
            ),
        ),
    )


class _Store:
    def __init__(self, *, result=None, comparison=None, error: Exception | None = None) -> None:
        self.result = result
        self.comparison = comparison
        self.error = error

    def resolve(self, *, actor_id: str, evaluated_at=None):
        assert actor_id == "actor-batch5"
        del evaluated_at
        if self.error is not None:
            raise self.error
        return self.result

    def compare_v1_and_v2(self, *, actor_id: str):
        assert actor_id == "actor-batch5"
        if self.error is not None:
            raise self.error
        return self.comparison


class _Formal:
    def __init__(self, *capability_keys: str) -> None:
        self._capability_keys = frozenset(capability_keys)

    def resolve_user_authorization(self, actor_id: str):
        assert actor_id == "actor-batch5"
        return SimpleNamespace(capability_keys=self._capability_keys)


class _KnowledgeRegistry:
    def list(self):
        return []


def test_legacy_and_shadow_preserve_the_v1_scope_outcome() -> None:
    base = _grant()
    legacy = ResourceAuthorizationRuntimeService(mode="legacy").decorate(
        envelope=_envelope(), grant=base, issued_at=NOW
    )
    assert legacy.grant.authorization_mode == "legacy"
    assert legacy.grant.knowledge_base_ids == ("kb-v1",)

    comparison = ResourceAuthorizationComparison(
        actor_id="actor-batch5",
        v1_knowledge_base_ids=("kb-v1",),
        v2=_result(),
        differences=(
            ResourceAuthorizationDifference(
                resource_id="kb-v2",
                kind=ResourceAuthorizationDifferenceKind.V2_ONLY,
                v2_sources=_result().authorized_resources[0].sources,
                reason="DIRECT_USER_GRANT",
            ),
        ),
    )
    shadow = ResourceAuthorizationRuntimeService(
        mode="shadow",
        authorization_store=_Store(comparison=comparison),
        authorization_context_reader=_Formal(),
    ).decorate(envelope=_envelope(), grant=base, issued_at=NOW)
    assert shadow.grant.authorization_mode == "shadow"
    assert shadow.grant.knowledge_base_ids == ("kb-v1",)
    assert shadow.grant.knowledge_query_capability_granted is False
    assert shadow.shadow_comparison == comparison

    degraded = ResourceAuthorizationRuntimeService(
        mode="shadow",
        authorization_store=_Store(error=RuntimeError("offline")),
        authorization_context_reader=_Formal(),
    ).decorate(envelope=_envelope(), grant=base, issued_at=NOW)
    assert degraded.grant.knowledge_base_ids == ("kb-v1",)
    assert degraded.shadow_comparison is None
    assert degraded.shadow_error == "RuntimeError"


def test_shadow_carries_formal_query_capability_without_broadening_v1_scope() -> None:
    base = _grant()
    comparison = ResourceAuthorizationComparison(
        actor_id="actor-batch5",
        v1_knowledge_base_ids=("kb-v1",),
        v2=_result(),
        differences=(),
    )
    decorated = ResourceAuthorizationRuntimeService(
        mode="shadow",
        authorization_store=_Store(comparison=comparison),
        authorization_context_reader=_Formal("knowledge.query.execute"),
    ).decorate(envelope=_envelope(), grant=base, issued_at=NOW)

    assert decorated.grant.authorization_mode == "shadow"
    assert decorated.grant.knowledge_query_capability_granted is True
    assert decorated.grant.knowledge_base_ids == base.knowledge_base_ids
    assert decorated.grant.authorized_source_ids == base.authorized_source_ids
    assert decorated.grant.authorized_goal_types == base.authorized_goal_types
    assert decorated.grant.authorized_capability_ids == base.authorized_capability_ids
    assert decorated.shadow_comparison == comparison


def test_enforce_requires_formal_capability_and_bounds_revalidation() -> None:
    base = _grant()
    revalidate_at = NOW + timedelta(minutes=20)
    service = ResourceAuthorizationRuntimeService(
        mode="enforce",
        authorization_store=_Store(result=_result(revalidate_at=revalidate_at)),
        authorization_context_reader=_Formal("knowledge.query.execute"),
    )
    decorated = service.decorate(envelope=_envelope(), grant=base, issued_at=NOW)
    assert decorated.grant.authorization_mode == "enforce"
    assert decorated.grant.authorization_revision == 7
    assert decorated.grant.knowledge_query_capability_granted is True
    assert decorated.grant.authorization_source_kinds == ("DIRECT_USER_GRANT",)
    assert decorated.grant.authorized_resource_types == ("KNOWLEDGE_BASE",)
    assert decorated.grant.authorized_resource_actions == ("QUERY",)
    assert decorated.grant.authorization_revalidate_at == base.expires_at
    # The ScopeGrant carrier remains V1-shaped here; actual resource selection
    # is enforced by the V2 registry provider and its source-binding fingerprint.
    assert decorated.grant.knowledge_base_ids == ("kb-v1",)

    denied = ResourceAuthorizationRuntimeService(
        mode="enforce",
        authorization_store=_Store(result=_result()),
        authorization_context_reader=_Formal(),
    ).decorate(envelope=_envelope(), grant=base, issued_at=NOW)
    assert denied.grant.scope_outcome == "denied"
    assert denied.grant.denied_reason_codes == ("KNOWLEDGE_QUERY_CAPABILITY_DENIED",)
    assert denied.grant.knowledge_base_ids == ()


def test_enforce_fails_closed_for_stale_or_unavailable_v2_state() -> None:
    base = _grant()
    service = ResourceAuthorizationRuntimeService(
        mode="enforce",
        authorization_store=_Store(result=_result(revision=8)),
        authorization_context_reader=_Formal("knowledge.query.execute"),
    )
    with pytest.raises(
        RuntimeResourceAuthorizationUnavailable, match="AUTHORIZATION_REVISION_CHANGED"
    ):
        service.decorate(envelope=_envelope(revision=7), grant=base, issued_at=NOW)

    unavailable = ResourceAuthorizationRuntimeService(
        mode="enforce",
        authorization_store=_Store(error=RuntimeError("offline")),
        authorization_context_reader=_Formal("knowledge.query.execute"),
    )
    with pytest.raises(RuntimeResourceAuthorizationUnavailable, match="SECURITY_STATE_UNAVAILABLE"):
        unavailable.decorate(envelope=_envelope(), grant=base, issued_at=NOW)


@pytest.mark.parametrize(
    ("goal", "capability", "source", "attachment_refs"),
    [
        ("business.order.lookup", "business_lookup", "database-sales", ()),
        ("business.analytics", "descriptive_analytics", "database-sales", ()),
        (
            "attachment.full_text.analyze",
            "attachment_full_text_analysis",
            "temporary-attachment",
            ("upload-1",),
        ),
        ("conversation.respond", "conversation", None, ()),
    ],
)
def test_knowledge_capability_does_not_erase_independent_authorized_work(
    goal: str, capability: str, source: str | None, attachment_refs: tuple[str, ...]
) -> None:
    base = _grant().model_copy(
        update={
            "requested_goal_types": (goal,),
            "authorized_goal_types": (goal,),
            "authorized_capability_ids": (capability,),
            "authorized_source_ids": (source,) if source is not None else (),
            "knowledge_base_ids": (),
            "attachment_refs": attachment_refs,
        }
    )
    decorated = (
        ResourceAuthorizationRuntimeService(
            mode="enforce",
            authorization_store=_Store(result=_result()),
            authorization_context_reader=_Formal(),
        )
        .decorate(envelope=_envelope(), grant=base, issued_at=NOW)
        .grant
    )

    assert decorated.scope_outcome == "full"
    assert decorated.authorized_goal_types == base.authorized_goal_types
    assert decorated.authorized_capability_ids == base.authorized_capability_ids
    assert decorated.authorized_source_ids == base.authorized_source_ids
    assert decorated.attachment_refs == base.attachment_refs
    assert decorated.knowledge_query_capability_granted is False
    assert decorated.knowledge_base_ids == ()


def test_file_record_lookup_still_requires_knowledge_query_capability() -> None:
    base = _grant().model_copy(
        update={
            "requested_goal_types": ("business.order.lookup",),
            "authorized_goal_types": ("business.order.lookup",),
            "authorized_capability_ids": ("business_lookup", "knowledge_search"),
        }
    )
    decorated = (
        ResourceAuthorizationRuntimeService(
            mode="enforce",
            authorization_store=_Store(result=_result()),
            authorization_context_reader=_Formal(),
        )
        .decorate(envelope=_envelope(), grant=base, issued_at=NOW)
        .grant
    )

    assert decorated.scope_outcome == "denied"
    assert decorated.denied_reason_codes == ("KNOWLEDGE_QUERY_CAPABILITY_DENIED",)
    assert decorated.authorized_source_ids == ()


def test_scope_grant_refs_bind_authorization_revision_and_revalidation_time() -> None:
    revalidate_at = NOW + timedelta(minutes=2)
    grant = _grant().model_copy(
        update={"authorization_revision": 7, "authorization_revalidate_at": revalidate_at}
    )
    assert grant.to_ref().authorization_revision == 7
    assert grant.to_ref().authorization_revalidate_at == revalidate_at
    assert grant.to_execution_ref().authorization_revision == 7
    assert grant.to_execution_ref().authorization_revalidate_at == revalidate_at


def test_enforce_registry_projects_only_v2_resources_and_formal_capability() -> None:
    base = AgentRunRegistry(
        roles={"analyst": RolePolicy(capabilities=set())},
        sources=[
            SourceRegistration(
                source_id="knowledge-main",
                source_type="knowledge",
                status="enabled",
                knowledge_base_ids=frozenset({"legacy-kb"}),
            )
        ],
    )
    provider = V2GrantBackedKnowledgeScopeRegistryProvider(
        base_registry=base,
        knowledge_registry=_KnowledgeRegistry(),
        authorization_store=_Store(result=_result()),
        authorization_context_reader=_Formal("knowledge.query.execute"),
    )
    context = ScopeRegistryContext(
        actor_id="actor-batch5",
        role="analyst",
        workspace_preference="knowledge",
        authorization_revision=7,
        auth_session_id="session-batch5",
        identity_version="identity-batch5",
    )
    registry = provider.snapshot(context)
    assert registry.enabled_sources("knowledge")[0].knowledge_base_ids == frozenset({"kb-v2"})
    assert "knowledge_search" in registry.authorization_for("analyst").allowed_capabilities

    stale = ScopeRegistryContext(
        actor_id="actor-batch5",
        role="analyst",
        workspace_preference="knowledge",
        authorization_revision=8,
        auth_session_id="session-batch5",
        identity_version="identity-batch5",
    )
    with pytest.raises(ScopeRegistryVersionUnavailable, match="authorization revision changed"):
        provider.snapshot(stale)


def test_enforce_registry_projects_web_search_only_from_formal_permission() -> None:
    base = AgentRunRegistry(
        roles={"analyst": RolePolicy(capabilities={"web.search"})},
        sources=[
            SourceRegistration(
                source_id="public_web_bing",
                source_type="public_web",
                status="enabled",
                capabilities=frozenset({"web_search"}),
            )
        ],
    )
    context = ScopeRegistryContext(
        actor_id="actor-batch5",
        role="analyst",
        workspace_preference="auto",
        authorization_revision=7,
        auth_session_id="session-batch5",
        identity_version="identity-batch5",
    )

    denied = V2GrantBackedKnowledgeScopeRegistryProvider(
        base_registry=base,
        knowledge_registry=_KnowledgeRegistry(),
        authorization_store=_Store(result=_result()),
        authorization_context_reader=_Formal(),
        enterprise_resource_authorization_enabled=True,
    ).snapshot(context)
    allowed = V2GrantBackedKnowledgeScopeRegistryProvider(
        base_registry=base,
        knowledge_registry=_KnowledgeRegistry(),
        authorization_store=_Store(result=_result()),
        authorization_context_reader=_Formal("network.web_search.use"),
        enterprise_resource_authorization_enabled=True,
    ).snapshot(context)

    assert "web.search" not in denied.authorization_for("analyst").allowed_capabilities
    assert "web.search" in allowed.authorization_for("analyst").allowed_capabilities
