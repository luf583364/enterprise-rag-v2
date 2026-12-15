from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.application.knowledge_base.knowledge_scope_registry_provider import (
    V2GrantBackedKnowledgeScopeRegistryProvider,
)
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.identity.models import UserRole
from app.domain.knowledge_base.access_grants import (
    GrantStatus,
    GrantSubjectType,
    ResourceType,
    KnowledgeBaseGovernanceValidationError,
)
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.domain.identity.departments import MembershipType
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.sqlite_resource_authorization_store import (
    SqliteResourceAuthorizationStore,
)
from app.infrastructure.persistence.tables import ResourceGrantAuditRow, RoleRow, UserRow

NOW = datetime(2026, 9, 11, tzinfo=UTC)
SOURCES = ("sales_db", "express_db", "sales_lf_2024_2025")


def _stack():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityStore(sessions)
    users = [
        identities.create_user(
            username=name,
            display_name=name,
            password_hash="test",
            role=role,
            email=None,
            department=None,
            must_change_password=False,
            created_by="bootstrap",
            now=NOW,
        )
        for name, role in (
            ("admin", UserRole.ADMIN),
            ("analyst", UserRole.ANALYST),
            ("viewer", UserRole.VIEWER),
        )
    ]
    kbs = SqliteKnowledgeRegistry(sessions)
    kbs.create("policy", "Policy")
    store = SqliteKnowledgeBaseGovernanceStore(
        sessions, canonical_organization_id="org", database_source_ids=SOURCES
    )
    resolver = SqliteResourceAuthorizationStore(
        sessions,
        canonical_organization_id="org",
        enterprise_resource_authorization_enabled=True,
        database_source_ids=SOURCES,
    )
    return sessions, identities, users, kbs, store, resolver


def _database_grant(
    store, actor, subject_id, source="sales_db", subject_type=GrantSubjectType.USER, **kwargs
):
    return store.upsert_grant(
        source,
        subject_type=subject_type,
        subject_id=subject_id,
        actor_id=actor.user_id,
        status=GrantStatus.ACTIVE,
        resource_type=ResourceType.DATABASE_SOURCE,
        valid_until=NOW + timedelta(days=5),
        grant_reason="Explicit business authorization",
        **kwargs,
    )


def _super(identities, admin, target, **kwargs):
    return identities.roles.assign_role(
        user_id=target.user_id,
        role_id="builtin:super_admin",
        valid_from=kwargs.get("valid_from"),
        valid_until=kwargs.get("valid_until"),
        expected_role_version=1,
        actor_user_id=admin.user_id,
        reason="Owner approved super administrator",
        now=NOW,
    )


def test_database_personal_grant_is_scoped_audited_revocable_and_expiring():
    sessions, identities, (admin, user, _), _, store, resolver = _stack()
    initial_revision = identities.roles.get_authorization_revision()
    grant = _database_grant(store, admin, user.user_id)
    result = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW)
    assert result.knowledge_base_ids() == ()
    assert result.database_source_ids() == ("sales_db",)
    assert result.authorization_revision == initial_revision + 1
    assert result.authorization_revalidate_at == NOW + timedelta(days=5)
    assert result.authorized_resources[0].sources[0].source_kind.value == "DIRECT_USER_GRANT"
    assert resolver.resolve(actor_id=admin.user_id, evaluated_at=NOW).database_source_ids() == ()
    assert (
        resolver.resolve(
            actor_id=user.user_id, evaluated_at=NOW + timedelta(days=5)
        ).database_source_ids()
        == ()
    )
    store.set_grant_status(
        "sales_db",
        grant.grant_id,
        resource_type=ResourceType.DATABASE_SOURCE,
        status=GrantStatus.REVOKED,
        expected_revision=grant.revision,
        actor_id=admin.user_id,
    )
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).database_source_ids() == ()
    with sessions() as session:
        audit = session.scalars(
            select(ResourceGrantAuditRow).where(ResourceGrantAuditRow.grant_id == grant.grant_id)
        ).all()
        assert {row.action for row in audit} == {"RESOURCE_GRANT_CREATED", "RESOURCE_GRANT_REVOKED"}
        assert all(
            row.knowledge_base_id is None and row.database_source_id == "sales_db" for row in audit
        )


def test_department_database_grant_obeys_membership_validity_and_access_switch():
    sessions, _, (admin, user, _), _, store, resolver = _stack()
    departments = DepartmentMembershipStore(sessions)
    department = departments.create_department(
        department_code="sales", display_name="Sales", created_by=admin.user_id, now=NOW
    )
    membership = departments.assign_membership(
        user_id=user.user_id,
        department_id=department.department_id,
        membership_type=MembershipType.SECONDARY,
        access_enabled=True,
        valid_from=NOW,
        valid_until=NOW + timedelta(hours=1),
        assigned_by=admin.user_id,
        assign_reason="Department access",
        now=NOW,
    )
    _database_grant(
        store, admin, department.department_id, subject_type=GrantSubjectType.DEPARTMENT
    )
    result = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW)
    assert result.database_source_ids() == ("sales_db",)
    assert result.authorization_revalidate_at == NOW + timedelta(hours=1)
    assert result.authorized_resources[0].sources[0].membership_id == membership.membership_id
    assert (
        resolver.resolve(
            actor_id=user.user_id, evaluated_at=NOW + timedelta(hours=1)
        ).database_source_ids()
        == ()
    )
    from app.infrastructure.persistence.tables import UserDepartmentMembershipRow

    with sessions() as session:
        session.get(UserDepartmentMembershipRow, membership.membership_id).access_enabled = False
        session.commit()
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).database_source_ids() == ()


def test_super_admin_is_explicit_without_department_and_covers_new_resources():
    _, identities, (admin, user, _), kbs, _, resolver = _stack()
    assert resolver.resolve(actor_id=admin.user_id, evaluated_at=NOW).authorized_resources == ()
    assignment = _super(identities, admin, user, valid_until=NOW + timedelta(hours=2))
    result = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW)
    assert result.knowledge_base_ids() == ("policy",)
    assert result.database_source_ids() == tuple(sorted(SOURCES))
    assert result.authorization_revalidate_at == NOW + timedelta(hours=2)
    assert {
        source.grant_id for resource in result.authorized_resources for source in resource.sources
    } == {assignment.assignment_id}
    assert {
        source.source_kind.value
        for resource in result.authorized_resources
        for source in resource.sources
    } == {"SUPER_ADMIN_ROLE"}
    kbs.create("new-policy", "New Policy")
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).knowledge_base_ids() == (
        "new-policy",
        "policy",
    )
    assert (
        resolver.resolve(
            actor_id=user.user_id, evaluated_at=NOW + timedelta(hours=2)
        ).authorized_resources
        == ()
    )


@pytest.mark.parametrize("disabled_target", ["role", "user", "assignment"])
def test_super_admin_revocation_fails_closed(disabled_target):
    sessions, identities, (admin, user, _), _, _, resolver = _stack()
    assignment = _super(identities, admin, user)
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).database_source_ids()
    with sessions() as session:
        if disabled_target == "role":
            session.get(RoleRow, "builtin:super_admin").status = "DISABLED"
        elif disabled_target == "user":
            session.get(UserRow, user.user_id).is_active = False
            session.get(UserRow, user.user_id).status = "DISABLED"
        else:
            from app.infrastructure.persistence.tables import UserRoleAssignmentRow

            session.delete(session.get(UserRoleAssignmentRow, assignment.assignment_id))
        session.commit()
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).authorized_resources == ()


def test_unknown_database_and_rollback_do_not_create_authority():
    sessions, identities, (admin, user, _), _, store, resolver = _stack()
    with pytest.raises(
        KnowledgeBaseGovernanceValidationError, match="database_source_not_registered"
    ):
        _database_grant(store, admin, user.user_id, source="client-chosen-db")
    _database_grant(store, admin, user.user_id)
    _super(identities, admin, user)
    rollback = SqliteResourceAuthorizationStore(
        sessions, canonical_organization_id="org", database_source_ids=SOURCES
    )
    assert rollback.resolve(actor_id=user.user_id, evaluated_at=NOW).authorized_resources == ()
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).database_source_ids()


def test_super_admin_future_assignment_is_inert_until_effective_time():
    _, identities, (admin, user, _), _, _, resolver = _stack()
    _super(
        identities,
        admin,
        user,
        valid_from=NOW + timedelta(hours=2),
        valid_until=NOW + timedelta(hours=4),
    )
    before = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW)
    assert before.authorized_resources == ()
    assert before.authorization_revalidate_at == NOW + timedelta(hours=2)
    assert resolver.resolve(
        actor_id=user.user_id, evaluated_at=NOW + timedelta(hours=2)
    ).database_source_ids()


def test_capability_key_alone_cannot_impersonate_super_admin():
    sessions, _, (_, user, _), _, _, resolver = _stack()
    from app.infrastructure.persistence.tables import RoleCapabilityRow

    with sessions() as session:
        session.add(
            RoleCapabilityRow(
                role_id="builtin:analyst",
                capability_key="authorization.resource.query_all",
                assigned_at=NOW,
                assigned_by="fault-injection",
                reason="Spoofed capability only",
            )
        )
        session.commit()
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).authorized_resources == ()


def test_database_explanation_uses_same_authority_and_keeps_kb_ids_separate():
    sessions, identities, (admin, user, _), kbs, store, resolver = _stack()
    from app.application.access.effective_access_explain_service import (
        EffectiveAccessExplainService,
    )
    from app.application.access.effective_capability_service import AuthorizationContext
    from app.domain.identity.models import UserStatus
    from app.tests.test_effective_access_explain_service import _Available

    _database_grant(store, admin, user.user_id)
    kbs.create("sales_db", "Unrelated knowledge base with same identifier")
    service = EffectiveAccessExplainService(
        runtime_mode="enforce",
        identities=identities,
        memberships=DepartmentMembershipStore(sessions),
        resource_authorization=resolver,
        governance=store,
        availability=_Available(),
        database_source_ids=SOURCES,
        clock=lambda: NOW,
    )
    actor = AuthorizationContext(
        actor_id=admin.user_id,
        actor_username="admin",
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=frozenset({"authorization.grant.read"}),
        authorization_revision=1,
    )
    database = service.explain(
        actor=actor,
        user_id=user.user_id,
        resource_type="DATABASE_SOURCE",
        resource_id="sales_db",
        action="QUERY",
    )
    assert database.decision == "ALLOW"
    assert database.functional_capability == "business.analytics.execute"
    assert database.resource_sources[0].source_kind == "DIRECT_USER_GRANT"
    knowledge = service.explain(
        actor=actor,
        user_id=user.user_id,
        resource_type="KNOWLEDGE_BASE",
        resource_id="sales_db",
        action="QUERY",
    )
    assert knowledge.decision == "DENY"
    _super(identities, admin, user, valid_until=NOW + timedelta(hours=2))
    elevated = service.explain(
        actor=actor,
        user_id=user.user_id,
        resource_type="DATABASE_SOURCE",
        resource_id="express_db",
        action="QUERY",
    )
    assert elevated.decision == "ALLOW"
    assert elevated.resource_sources[0].source_kind == "SUPER_ADMIN_ROLE"
    assert elevated.resource_sources[0].valid_until == NOW + timedelta(hours=2)


def test_registry_preserves_only_authorized_database_bindings_and_exact_capabilities():
    _, identities, (admin, user, viewer), kbs, store, resolver = _stack()
    _database_grant(store, admin, user.user_id)
    _database_grant(store, admin, viewer.user_id)
    registry = AgentRunRegistry(
        roles={
            "analyst": RolePolicy(capabilities={"knowledge_search"}),
            "viewer": RolePolicy(capabilities=set()),
        },
        sources=[
            SourceRegistration(source_id="knowledge", source_type="knowledge", status="enabled"),
            SourceRegistration(
                source_id="sales_db",
                source_type="analytics",
                status="enabled",
                capabilities=frozenset({"governed_database_lookup"}),
            ),
            SourceRegistration(
                source_id="express_db",
                source_type="analytics",
                status="enabled",
                capabilities=frozenset({"governed_database_lookup"}),
            ),
        ],
    )

    class UnavailableKnowledgeCatalog:
        def list(self):
            raise OSError("unrelated knowledge catalog unavailable")

    provider = V2GrantBackedKnowledgeScopeRegistryProvider(
        base_registry=registry,
        knowledge_registry=UnavailableKnowledgeCatalog(),
        authorization_store=resolver,
        authorization_context_reader=identities.roles,
        enterprise_resource_authorization_enabled=True,
        clock=lambda: NOW,
    )

    def context(target):
        return ScopeRegistryContext(
            actor_id=target.user_id,
            role=target.role.value,
            workspace_preference="business",
            authorization_revision=identities.roles.get_authorization_revision(),
            auth_session_id="session",
            identity_version="identity.v1",
        )

    projected = provider.snapshot(context(user))
    assert tuple(item.source_id for item in projected.enabled_sources("analytics")) == ("sales_db",)
    assert projected.enabled_source("sales_db").capability_ids() == frozenset(
        {"governed_database_lookup"}
    )
    assert "business_lookup" in projected.role_policy("analyst").capabilities
    assert provider.snapshot(context(viewer)).enabled_sources("analytics") == ()


def test_database_explanation_distinguishes_disabled_source_from_unknown_source():
    from app.application.access.effective_access_explain_service import (
        EffectiveAccessExplainService,
    )
    from app.tests.test_access_review_service import _actor
    from app.tests.test_effective_access_explain_service import _Available

    sessions, identities, (admin, user, _), _, store, resolver = _stack()
    _database_grant(store, admin, user.user_id)
    service = EffectiveAccessExplainService(
        runtime_mode="enforce",
        identities=identities,
        memberships=DepartmentMembershipStore(sessions),
        resource_authorization=resolver,
        governance=store,
        availability=_Available(),
        database_source_ids=SOURCES,
        available_database_source_ids=("express_db",),
        clock=lambda: NOW,
    )
    disabled = service.explain(
        actor=_actor(),
        user_id=user.user_id,
        resource_type="DATABASE_SOURCE",
        resource_id="sales_db",
        action="QUERY",
    )
    assert disabled.decision == "DENY" and disabled.resource_available is False
    assert disabled.availability_reason == "DATABASE_SOURCE_DISABLED"
    unknown = service.explain(
        actor=_actor(),
        user_id=user.user_id,
        resource_type="DATABASE_SOURCE",
        resource_id="unknown_db",
        action="QUERY",
    )
    assert (
        unknown.decision == "DENY"
        and unknown.availability_reason == "DATABASE_SOURCE_NOT_REGISTERED"
    )


def test_access_review_recognizes_effective_super_role_and_flag_rollback():
    from app.application.access.access_review_service import AccessReviewService
    from app.infrastructure.persistence.sqlite_access_review_reader import SqliteAccessReviewReader
    from app.tests.test_access_review_service import _actor

    sessions, identities, (admin, user, _), kbs, _, _ = _stack()
    kbs.create("review-kb", "Review fixture")
    _super(identities, admin, user, valid_until=NOW + timedelta(hours=1))

    def codes(enabled, now):
        report = AccessReviewService(
            SqliteAccessReviewReader(sessions),
            canonical_organization_id="org-dhe",
            enterprise_resource_authorization_enabled=enabled,
        ).review(actor=_actor(), evaluated_at=now)
        return {finding.code for finding in report.findings if finding.subject_id == user.user_id}

    assert "ACTIVE_USER_WITHOUT_V2_RESOURCE" not in codes(True, NOW)
    assert "ACTIVE_USER_WITHOUT_DEPARTMENT" not in codes(True, NOW)
    assert "ACTIVE_USER_WITHOUT_V2_RESOURCE" in codes(False, NOW)
    assert "ACTIVE_USER_WITHOUT_V2_RESOURCE" in codes(True, NOW + timedelta(hours=1))
