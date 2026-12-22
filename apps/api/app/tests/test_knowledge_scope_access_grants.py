from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.access.knowledge_base_access_guard import (
    DefaultKnowledgeBaseAccessGuard,
    KnowledgeBaseAccessTarget,
    KnowledgeBaseSourceBinding,
    ScopeRegistryCurrentKnowledgeBaseAuthorizationReader,
)
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    GrantBackedKnowledgeScopeRegistryProvider,
)
from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.agent_run.resolver import ResolvedUnderstanding
from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.identity.departments import DepartmentStatus
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.domain.knowledge_base.access_grants import GrantStatus, GrantSubjectType
from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.knowledge_base.ports import KnowledgeBaseAdmissionState
from app.domain.query_routing.query_envelope import RuntimeSnapshot
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryVersionUnavailable,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.infrastructure.persistence.sqlite_knowledge_scope_authorization_reader import (
    SqliteKnowledgeScopeAuthorizationReader,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.schemas.chat_ingress import (
    ChatIngressRequest,
    DeliveryPreferenceInput,
    RequestedResourcesInput,
)


NOW = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)
ORGANIZATION_ID = "org-dhe"


def _stack(
    *,
    role: UserRole = UserRole.ANALYST,
    capabilities: frozenset[str] = frozenset({"knowledge_search"}),
):
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityStore(sessions)
    departments = DepartmentMembershipStore(sessions)
    knowledge_bases = SqliteKnowledgeRegistry(sessions)
    governance = SqliteKnowledgeBaseGovernanceStore(
        sessions,
        canonical_organization_id=ORGANIZATION_ID,
    )
    user = identities.create_user(
        username="operator",
        display_name="Operator",
        password_hash="hash",
        role=role,
        email=None,
        department="legacy-free-text",
        must_change_password=False,
        created_by="admin-1",
        now=NOW,
    )
    session = identities.create_session(
        user_id=user.user_id,
        token_hash="token-hash",
        expires_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    reader = SqliteKnowledgeScopeAuthorizationReader(
        sessions,
        canonical_organization_id=ORGANIZATION_ID,
        clock=lambda: NOW,
    )
    base_registry = AgentRunRegistry(
        roles={
            role.value: RolePolicy(capabilities=set(capabilities)),
        },
        sources=[
            SourceRegistration(
                source_id="knowledge-main",
                source_type="knowledge",
                status="enabled",
                knowledge_base_ids=frozenset({"configured-placeholder"}),
            )
        ],
    )
    provider = GrantBackedKnowledgeScopeRegistryProvider(
        base_registry=base_registry,
        knowledge_registry=knowledge_bases,
        authorization_reader=reader,
    )
    return (
        engine,
        identities,
        departments,
        knowledge_bases,
        governance,
        user,
        session,
        provider,
    )


def _context(
    user,
    session,
    *,
    department_id: str | None,
    authorization_revision: int = 0,
) -> ScopeRegistryContext:
    return ScopeRegistryContext(
        actor_id=user.user_id,
        role=user.role.value,
        workspace_preference="knowledge",
        authorization_revision=authorization_revision,
        auth_session_id=session.session_id,
        identity_version="identity.v1",
        primary_department_id=department_id,
    )


def _department(departments: DepartmentMembershipStore, code: str):
    return departments.create_department(
        department_code=code,
        display_name=code.title(),
        created_by="admin-1",
        now=NOW,
    )


def _active_grant(governance, kb_id: str, subject_type, subject_id: str):
    return governance.upsert_grant(
        kb_id,
        subject_type=subject_type,
        subject_id=subject_id,
        status=GrantStatus.ACTIVE,
        actor_id="admin-1",
    )


def _knowledge_ids(provider, context: ScopeRegistryContext) -> tuple[str, ...]:
    registry = provider.snapshot(context)
    return tuple(
        sorted(
            {
                kb_id
                for source in registry.enabled_sources("knowledge")
                for kb_id in source.knowledge_base_ids
            }
        )
    )


def test_department_and_organization_query_grants_form_sorted_deduplicated_scope() -> None:
    _, _, departments, kbs, governance, user, session, provider = _stack()
    sales = _department(departments, "sales")
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
        now=NOW,
    )
    for kb_id in ("kb-zeta", "kb-alpha"):
        kbs.create(kb_id, kb_id)
    _active_grant(governance, "kb-zeta", GrantSubjectType.DEPARTMENT, sales.department_id)
    _active_grant(governance, "kb-alpha", GrantSubjectType.DEPARTMENT, sales.department_id)
    _active_grant(governance, "kb-alpha", GrantSubjectType.ORGANIZATION, ORGANIZATION_ID)

    assert _knowledge_ids(provider, _context(user, session, department_id=sales.department_id)) == (
        "kb-alpha",
        "kb-zeta",
    )
    assert kbs.delete("kb-zeta")
    assert _knowledge_ids(provider, _context(user, session, department_id=sales.department_id)) == (
        "kb-alpha",
    )


def test_department_isolation_and_no_primary_falls_back_only_to_organization() -> None:
    _, _, departments, kbs, governance, user, session, provider = _stack()
    sales = _department(departments, "sales")
    finance = _department(departments, "finance")
    for kb_id in ("kb-sales", "kb-finance", "kb-common"):
        kbs.create(kb_id, kb_id)
    _active_grant(governance, "kb-sales", GrantSubjectType.DEPARTMENT, sales.department_id)
    _active_grant(governance, "kb-finance", GrantSubjectType.DEPARTMENT, finance.department_id)
    _active_grant(governance, "kb-common", GrantSubjectType.ORGANIZATION, ORGANIZATION_ID)

    assert _knowledge_ids(provider, _context(user, session, department_id=None)) == ("kb-common",)
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=finance.department_id,
        updated_by="admin-1",
        now=NOW,
    )
    assert _knowledge_ids(
        provider,
        _context(user, session, department_id=finance.department_id),
    ) == ("kb-common", "kb-finance")


def test_secondary_membership_with_future_access_marker_never_expands_v1_kb_scope() -> None:
    """Batch 3 organization facts must not become a hidden Resource Grant path."""

    _, _, departments, kbs, governance, user, session, provider = _stack()
    sales = _department(departments, "sales")
    finance = _department(departments, "finance")
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
        now=NOW,
    )
    departments.assign_membership(
        user_id=user.user_id,
        department_id=finance.department_id,
        membership_type="SECONDARY",
        access_enabled=True,
        valid_from=None,
        valid_until=None,
        assigned_by="admin-1",
        assign_reason="Cross-functional organization membership",
        now=NOW,
    )
    for kb_id in ("kb-sales", "kb-finance"):
        kbs.create(kb_id, kb_id)
    _active_grant(governance, "kb-sales", GrantSubjectType.DEPARTMENT, sales.department_id)
    _active_grant(governance, "kb-finance", GrantSubjectType.DEPARTMENT, finance.department_id)

    assert _knowledge_ids(
        provider,
        _context(user, session, department_id=sales.department_id),
    ) == ("kb-sales",)


@pytest.mark.parametrize("inactive_subject", ["department", "grant"])
def test_inactive_department_or_grant_is_ignored(inactive_subject: str) -> None:
    _, _, departments, kbs, governance, user, session, provider = _stack()
    sales = _department(departments, "sales")
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
        now=NOW,
    )
    kbs.create("kb-sales", "Sales")
    grant = _active_grant(
        governance,
        "kb-sales",
        GrantSubjectType.DEPARTMENT,
        sales.department_id,
    )
    if inactive_subject == "department":
        departments.update_department(
            sales.department_id,
            expected_revision=0,
            status=DepartmentStatus.INACTIVE,
            updated_by="admin-1",
            now=NOW,
        )
    else:
        governance.set_grant_status(
            "kb-sales",
            grant.grant_id,
            status=GrantStatus.INACTIVE,
            expected_revision=0,
            actor_id="admin-1",
        )

    expected_department_id = None if inactive_subject == "department" else sales.department_id
    assert (
        _knowledge_ids(
            provider,
            _context(user, session, department_id=expected_department_id),
        )
        == ()
    )


def test_kb_owner_admin_role_and_pending_classification_do_not_create_or_remove_scope() -> None:
    _, _, _, kbs, governance, user, session, provider = _stack(role=UserRole.ADMIN)
    kbs.create("kb-owned", "Owned", owner_actor_id=user.user_id)
    kbs.create("kb-shared-owner", "Shared owner", owner_actor_id=None)
    kbs.create("kb-granted-pending", "Granted pending", owner_actor_id="someone-else")
    _active_grant(
        governance,
        "kb-granted-pending",
        GrantSubjectType.ORGANIZATION,
        ORGANIZATION_ID,
    )

    assert _knowledge_ids(provider, _context(user, session, department_id=None)) == (
        "kb-granted-pending",
    )


@pytest.mark.parametrize("role", [UserRole.ADMIN, UserRole.ANALYST, UserRole.VIEWER])
def test_ordinary_chat_roles_all_use_query_grants(role: UserRole) -> None:
    _, _, _, kbs, governance, user, session, provider = _stack(role=role)
    kbs.create("kb-common", "Common")
    _active_grant(
        governance,
        "kb-common",
        GrantSubjectType.ORGANIZATION,
        ORGANIZATION_ID,
    )

    assert _knowledge_ids(provider, _context(user, session, department_id=None)) == ("kb-common",)


def test_grant_revision_changes_source_binding_version_even_when_kb_set_is_unchanged() -> None:
    _, _, departments, kbs, governance, user, session, provider = _stack()
    sales = _department(departments, "sales")
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
        now=NOW,
    )
    kbs.create("kb-policy", "Policy")
    _active_grant(
        governance,
        "kb-policy",
        GrantSubjectType.DEPARTMENT,
        sales.department_id,
    )
    context = _context(user, session, department_id=sales.department_id)
    first = provider.snapshot(context)
    first_version = provider.source_binding_version(first)
    governance.upsert_grant(
        "kb-policy",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        status=GrantStatus.ACTIVE,
        actor_id="admin-2",
    )
    second = provider.snapshot(context)

    assert _knowledge_ids(provider, context) == ("kb-policy",)
    assert provider.source_binding_version(second) != first_version
    assert provider.snapshot_for_source_binding_version(first_version, context) == first


def test_authorization_fingerprint_ignores_grant_timestamps() -> None:
    engine, _, _, kbs, governance, user, session, provider = _stack()
    kbs.create("kb-policy", "Policy")
    grant = _active_grant(
        governance,
        "kb-policy",
        GrantSubjectType.ORGANIZATION,
        ORGANIZATION_ID,
    )
    context = _context(user, session, department_id=None)
    first_version = provider.source_binding_version(provider.snapshot(context))
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE knowledge_base_access_grants "
                "SET updated_at = :updated_at WHERE grant_id = :grant_id"
            ),
            {"updated_at": NOW + timedelta(days=30), "grant_id": grant.grant_id},
        )

    assert provider.source_binding_version(provider.snapshot(context)) == first_version


def test_revoked_session_and_stale_primary_claim_fail_closed() -> None:
    _, identities, departments, _, _, user, session, provider = _stack()
    sales = _department(departments, "sales")
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
        now=NOW,
    )

    with pytest.raises(ScopeRegistryVersionUnavailable):
        provider.snapshot(_context(user, session, department_id=None))
    with pytest.raises(ScopeRegistryVersionUnavailable):
        provider.snapshot(_context(user, session, department_id="wrong-department"))

    identities.revoke_session(session.session_id, now=NOW)
    with pytest.raises(ScopeRegistryVersionUnavailable):
        provider.snapshot(_context(user, session, department_id=sales.department_id))


def test_provider_requires_exact_server_identity_context() -> None:
    _, _, _, _, _, user, _, provider = _stack()
    with pytest.raises(ScopeRegistryVersionUnavailable):
        provider.snapshot(
            ScopeRegistryContext(
                actor_id=user.user_id,
                role=user.role.value,
                workspace_preference="knowledge",
            )
        )


@pytest.mark.parametrize(
    "client_kb_ids",
    [("kb-alpha",), ("kb-hidden",), ("kb-alpha", "kb-hidden")],
)
def test_scope_grant_uses_all_server_grants_and_ignores_client_kb_expansion_or_shrink(
    client_kb_ids: tuple[str, ...],
) -> None:
    _, _, departments, kbs, governance, user, session, provider = _stack()
    sales = _department(departments, "sales")
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
        now=NOW,
    )
    persisted_grants = {}
    for kb_id in ("kb-alpha", "kb-zeta"):
        kbs.create(kb_id, kb_id)
        persisted_grants[kb_id] = _active_grant(
            governance,
            kb_id,
            GrantSubjectType.DEPARTMENT,
            sales.department_id,
        )
    context = _context(user, session, department_id=sales.department_id)
    registry = provider.snapshot(context)
    source_binding_version = provider.source_binding_version(registry)
    envelope = QueryEnvelopeService().build(
        ChatIngressRequest(
            contract_version="chat-ingress.v1",
            message="查询销售制度",
            conversation_session_id="conversation-1",
            workspace_preference="knowledge",
            requested_resources=RequestedResourcesInput(
                selection_mode="scoped",
                knowledge_base_ids=client_kb_ids,
            ),
            delivery_preference=DeliveryPreferenceInput(mode="answer", stream=True),
        ),
        principal=IdentityPrincipal(
            user_id=user.user_id,
            username=user.username,
            display_name=user.display_name,
            email=None,
            department=sales.display_name,
            role=user.role,
            must_change_password=False,
            session_id=session.session_id,
            expires_at=session.expires_at,
            primary_department_id=sales.department_id,
            primary_department=sales,
        ),
        session_revisions=_RevisionSource(),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="configuration-1",
            capability_registry_version="capability-1",
            standard_business_model_version="business-1",
            data_profile_version="data-profile-1",
            source_binding_version=source_binding_version,
        ),
        request_id="request-1",
        root_span_id="span-1",
        restricted_snapshot_enabled=False,
        received_at=NOW,
    )
    governance.set_grant_status(
        "kb-alpha",
        persisted_grants["kb-alpha"].grant_id,
        status=GrantStatus.INACTIVE,
        expected_revision=persisted_grants["kb-alpha"].revision,
        actor_id="admin-1",
    )
    kbs.create("kb-new-after-request", "New after request")
    _active_grant(
        governance,
        "kb-new-after-request",
        GrantSubjectType.DEPARTMENT,
        sales.department_id,
    )
    grant = AuthorizedScopeService(
        registry,
        registry_provider=provider,
    ).authorize(
        envelope=envelope,
        goal_types=("knowledge.question_answer",),
        resolved=ResolvedUnderstanding(
            candidate=UnderstandingCandidate(
                workspace_candidate="knowledge",
                task_candidate="knowledge_qa",
                desired_output="answer",
                deliverable_spec=DeliverableSpec(response_mode="answer_only"),
                confidence=1.0,
            ),
            entity_refs=[],
            source_binding=None,
        ),
        grant_id="grant-runtime-1",
        issued_at=NOW,
    )

    assert envelope.requested_resources.knowledge_base_ids == ()
    assert grant.knowledge_base_ids == ("kb-alpha", "kb-zeta")
    assert "kb-hidden" not in grant.model_dump_json()
    assert "kb-new-after-request" not in grant.model_dump_json()


class _RevisionSource:
    def current_revision(self, session_id: str) -> int:
        assert session_id == "conversation-1"
        return 0


class _KnowledgeBaseAdmissionReader:
    def inspect_knowledge_base_admission_state(
        self,
        kb_id: str,
    ) -> KnowledgeBaseAdmissionState:
        return KnowledgeBaseAdmissionState(
            kb_id=kb_id,
            kb_status="active",
            migration_state="legacy",
            kb_emergency_disabled=False,
        )

    def inspect_document_admission_state(self, kb_id: str, document_id: str):
        raise AssertionError("KB-only access checks must not read document state")


@pytest.mark.parametrize("stage", ["backend_read", "evidence_ingress", "delivery"])
@pytest.mark.parametrize("authorization_change", ["grant_revoke", "primary_change"])
def test_access_guard_reopens_query_grants_at_each_security_stage(
    stage: str,
    authorization_change: str,
) -> None:
    (
        _,
        identities,
        departments,
        kbs,
        governance,
        user,
        session,
        provider,
    ) = _stack()
    sales = _department(departments, "sales")
    finance = _department(departments, "finance")
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
        now=NOW,
    )
    kbs.create("kb-policy", "Policy")
    persisted_grant = _active_grant(
        governance,
        "kb-policy",
        GrantSubjectType.DEPARTMENT,
        sales.department_id,
    )
    if authorization_change == "primary_change":
        _active_grant(
            governance,
            "kb-policy",
            GrantSubjectType.DEPARTMENT,
            finance.department_id,
        )
    runtime_grant = AuthorizedScopeGrant(
        grant_id="runtime-grant-1",
        request_id="request-1",
        trace_id="request-1",
        actor_id=user.user_id,
        role=user.role.value,
        workspace="knowledge",
        capability_registry_version="capabilities-v1",
        data_profile_version="data-profile-v1",
        source_binding_version=provider.source_binding_version(
            provider.snapshot(_context(user, session, department_id=sales.department_id))
        ),
        requested_goal_types=("knowledge.question_answer",),
        authorized_goal_types=("knowledge.question_answer",),
        authorized_capability_ids=("knowledge_search",),
        authorized_source_ids=("knowledge-main",),
        knowledge_base_ids=("kb-policy",),
        document_ids=(),
        row_policy_refs=(),
        field_policy_refs=(),
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=4),
    )
    guard = DefaultKnowledgeBaseAccessGuard(
        authorization_reader=ScopeRegistryCurrentKnowledgeBaseAuthorizationReader(
            registry_provider=provider,
            identity_reader=identities,
            clock=lambda: NOW,
        ),
        document_state_reader=_KnowledgeBaseAdmissionReader(),
        require_identity_session=True,
    )
    target = KnowledgeBaseAccessTarget(
        kb_id="kb-policy",
        document_id=None,
        source_id="knowledge-main",
    )
    binding = KnowledgeBaseSourceBinding(
        source_id="knowledge-main",
        kb_id="kb-policy",
    )

    guard.require_access(
        stage=stage,
        grant=runtime_grant,
        actor_id=user.user_id,
        auth_session_id=session.session_id,
        identity_version="identity.v1",
        targets=(target,),
        source_bindings=(binding,),
        checked_at=NOW,
    )
    if authorization_change == "grant_revoke":
        governance.set_grant_status(
            "kb-policy",
            persisted_grant.grant_id,
            status=GrantStatus.INACTIVE,
            expected_revision=persisted_grant.revision,
            actor_id="admin-1",
        )
    else:
        departments.set_primary_department(
            user_id=user.user_id,
            department_id=finance.department_id,
            updated_by="admin-1",
            now=NOW,
        )

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        guard.require_access(
            stage=stage,
            grant=runtime_grant,
            actor_id=user.user_id,
            auth_session_id=session.session_id,
            identity_version="identity.v1",
            targets=(target,),
            source_bindings=(binding,),
            checked_at=NOW,
        )
    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_REVOKED"


@pytest.mark.parametrize("authorization_mode", ["legacy", "shadow"])
@pytest.mark.parametrize("stage", ["backend_read", "evidence_ingress", "delivery"])
def test_access_guard_reuses_the_pinned_revision_for_v1_backed_runtime_modes(
    authorization_mode: str,
    stage: str,
) -> None:
    (
        _,
        identities,
        departments,
        kbs,
        governance,
        user,
        session,
        provider,
    ) = _stack()
    sales = _department(departments, "sales")
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
        now=NOW,
    )
    kbs.create("kb-policy", "Policy")
    _active_grant(
        governance,
        "kb-policy",
        GrantSubjectType.DEPARTMENT,
        sales.department_id,
    )
    authorization_revision = identities.roles.resolve_user_authorization(
        user.user_id
    ).authorization_revision
    context = _context(
        user,
        session,
        department_id=sales.department_id,
        authorization_revision=authorization_revision,
    )
    runtime_grant = AuthorizedScopeGrant(
        grant_id="runtime-grant-pinned-revision",
        request_id="request-pinned-revision",
        trace_id="request-pinned-revision",
        actor_id=user.user_id,
        role=user.role.value,
        workspace="knowledge",
        authorization_mode=authorization_mode,
        authorization_revision=authorization_revision,
        capability_registry_version="capabilities-v1",
        data_profile_version="data-profile-v1",
        source_binding_version=provider.source_binding_version(provider.snapshot(context)),
        requested_goal_types=("knowledge.question_answer",),
        authorized_goal_types=("knowledge.question_answer",),
        authorized_capability_ids=("knowledge_search",),
        authorized_source_ids=("knowledge-main",),
        knowledge_base_ids=("kb-policy",),
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=4),
    )
    guard = DefaultKnowledgeBaseAccessGuard(
        authorization_reader=ScopeRegistryCurrentKnowledgeBaseAuthorizationReader(
            registry_provider=provider,
            identity_reader=identities,
            clock=lambda: NOW,
        ),
        document_state_reader=_KnowledgeBaseAdmissionReader(),
        require_identity_session=True,
    )

    approval = guard.require_access(
        stage=stage,
        grant=runtime_grant,
        actor_id=user.user_id,
        auth_session_id=session.session_id,
        identity_version="identity.v1",
        targets=(
            KnowledgeBaseAccessTarget(
                kb_id="kb-policy",
                document_id=None,
                source_id="knowledge-main",
            ),
        ),
        source_bindings=(
            KnowledgeBaseSourceBinding(
                source_id="knowledge-main",
                kb_id="kb-policy",
            ),
        ),
        checked_at=NOW,
    )

    assert approval.stage == stage


def test_corrupt_multiple_active_primary_departments_fail_closed() -> None:
    engine, _, departments, _, _, user, session, provider = _stack()
    sales = _department(departments, "sales")
    finance = _department(departments, "finance")
    departments.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
        now=NOW,
    )
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX uq_user_department_memberships_active_primary"))
        connection.execute(
            text(
                """
                INSERT INTO user_department_memberships (
                    membership_id, user_id, department_id, is_primary, status,
                    revision, created_at, updated_at, created_by, updated_by
                ) VALUES (
                    :membership_id, :user_id, :department_id, 1, 'ACTIVE',
                    0, :created_at, :updated_at, 'admin-1', 'admin-1'
                )
                """
            ),
            {
                "membership_id": "membership-corrupt-finance",
                "user_id": user.user_id,
                "department_id": finance.department_id,
                "created_at": NOW,
                "updated_at": NOW,
            },
        )

    with pytest.raises(ScopeRegistryVersionUnavailable):
        provider.snapshot(_context(user, session, department_id=sales.department_id))
