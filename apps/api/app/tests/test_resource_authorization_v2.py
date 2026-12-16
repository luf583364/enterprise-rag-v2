from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.identity.departments import DepartmentStatus, MembershipType
from app.domain.identity.models import UserRole
from app.domain.identity.resource_authorization import (
    ResourceGrantSource,
    ResourceGrantSourceKind,
)
from app.domain.knowledge_base.access_grants import GrantStatus, GrantSubjectType
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.sqlite_resource_authorization_store import (
    SqliteResourceAuthorizationStore,
)
from app.infrastructure.persistence.tables import ResourceGrantAuditRow, UserRow


NOW = datetime(2026, 8, 26, 12, 0, tzinfo=UTC)


def _stack():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityStore(sessions)
    departments = DepartmentMembershipStore(sessions)
    knowledge_bases = SqliteKnowledgeRegistry(sessions)
    governance = SqliteKnowledgeBaseGovernanceStore(sessions, canonical_organization_id="org-dhe")
    resolver = SqliteResourceAuthorizationStore(sessions, canonical_organization_id="org-dhe")
    user = identities.create_user(
        username="member",
        display_name="Member",
        password_hash="hash",
        role=UserRole.ANALYST,
        email=None,
        department="legacy",
        must_change_password=False,
        created_by="bootstrap",
        now=NOW,
    )
    return sessions, identities, departments, knowledge_bases, governance, resolver, user


def _department(store: DepartmentMembershipStore, code: str):
    return store.create_department(
        department_code=code,
        display_name=code.title(),
        created_by="bootstrap",
        now=NOW,
    )


def _assign(
    store: DepartmentMembershipStore,
    *,
    user_id: str,
    department_id: str,
    kind: MembershipType,
    access_enabled: bool = True,
    valid_from=None,
    valid_until=None,
):
    return store.assign_membership(
        user_id=user_id,
        department_id=department_id,
        membership_type=kind,
        access_enabled=access_enabled,
        valid_from=valid_from,
        valid_until=valid_until,
        assigned_by="bootstrap",
        assign_reason="Batch 4 test membership",
        now=NOW,
    )


def _grant(governance, *, kb_id: str, subject_type, subject_id: str, actor_id: str, **kwargs):
    return governance.upsert_grant(
        kb_id,
        subject_type=subject_type,
        subject_id=subject_id,
        status=GrantStatus.ACTIVE,
        actor_id=actor_id,
        **kwargs,
    )


def test_v2_uses_effective_primary_and_secondary_and_preserves_all_sources() -> None:
    _, _, departments, kbs, governance, resolver, user = _stack()
    sales = _department(departments, "sales")
    finance = _department(departments, "finance")
    primary = _assign(
        departments,
        user_id=user.user_id,
        department_id=sales.department_id,
        kind=MembershipType.PRIMARY,
    )
    secondary = _assign(
        departments,
        user_id=user.user_id,
        department_id=finance.department_id,
        kind=MembershipType.SECONDARY,
    )
    for kb_id in ("kb-sales", "kb-finance", "kb-both", "kb-direct"):
        kbs.create(kb_id, kb_id)
    _grant(
        governance,
        kb_id="kb-sales",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        actor_id=user.user_id,
    )
    _grant(
        governance,
        kb_id="kb-finance",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=finance.department_id,
        actor_id=user.user_id,
    )
    _grant(
        governance,
        kb_id="kb-both",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        actor_id=user.user_id,
    )
    _grant(
        governance,
        kb_id="kb-both",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=finance.department_id,
        actor_id=user.user_id,
    )
    _grant(
        governance,
        kb_id="kb-both",
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        actor_id=user.user_id,
        valid_until=NOW + timedelta(days=7),
        grant_reason="temporary analysis",
    )
    _grant(
        governance,
        kb_id="kb-direct",
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        actor_id=user.user_id,
        valid_until=NOW + timedelta(days=7),
        grant_reason="temporary analysis",
    )

    result = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW)

    assert result.knowledge_base_ids() == ("kb-both", "kb-direct", "kb-finance", "kb-sales")
    both = next(item for item in result.authorized_resources if item.resource_id == "kb-both")
    assert {(source.membership_id, source.source_kind.value) for source in both.sources} == {
        (primary.membership_id, "DEPARTMENT_GRANT"),
        (secondary.membership_id, "DEPARTMENT_GRANT"),
        (None, "DIRECT_USER_GRANT"),
    }


def test_canonical_organization_grant_applies_to_every_active_user_and_preserves_source() -> None:
    _, _, _, kbs, governance, resolver, user = _stack()
    kbs.create("kb-org", "Organization")
    grant = _grant(
        governance,
        kb_id="kb-org",
        subject_type=GrantSubjectType.ORGANIZATION,
        subject_id="org-dhe",
        actor_id=user.user_id,
        valid_until=NOW + timedelta(days=2),
    )

    result = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW)
    comparison = resolver.compare_v1_and_v2(actor_id=user.user_id, evaluated_at=NOW)

    assert result.knowledge_base_ids() == ("kb-org",)
    assert result.authorization_revalidate_at == NOW + timedelta(days=2)
    assert result.authorized_resources[0].sources == (
        ResourceGrantSource(
            source_kind=ResourceGrantSourceKind.ORGANIZATION_GRANT,
            grant_id=grant.grant_id,
            subject_type="ORGANIZATION",
            subject_id="org-dhe",
        ),
    )
    assert [(item.resource_id, item.kind.value) for item in comparison.differences] == [
        ("kb-org", "SAME")
    ]
    assert kbs.delete("kb-org")
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).knowledge_base_ids() == ()
    assert kbs.restore("kb-org", 1)
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).knowledge_base_ids() == (
        "kb-org",
    )


def test_organization_grant_is_exactly_scoped_and_never_applies_to_disabled_user() -> None:
    sessions, _, _, kbs, governance, resolver, user = _stack()
    kbs.create("kb-org", "Organization")
    _grant(
        governance,
        kb_id="kb-org",
        subject_type=GrantSubjectType.ORGANIZATION,
        subject_id="org-dhe",
        actor_id=user.user_id,
    )

    other_organization = SqliteResourceAuthorizationStore(
        sessions, canonical_organization_id="another-org"
    )
    assert (
        other_organization.resolve(actor_id=user.user_id, evaluated_at=NOW).knowledge_base_ids()
        == ()
    )

    with sessions() as session:
        row = session.get(UserRow, user.user_id)
        assert row is not None
        row.status = "DISABLED"
        row.is_active = False
        session.commit()
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).knowledge_base_ids() == ()


def test_v2_excludes_disabled_or_temporally_ineffective_memberships_and_grants() -> None:
    sessions, _, departments, kbs, governance, resolver, user = _stack()
    sales = _department(departments, "sales")
    finance = _department(departments, "finance")
    disabled = _assign(
        departments,
        user_id=user.user_id,
        department_id=sales.department_id,
        kind=MembershipType.PRIMARY,
        access_enabled=False,
    )
    _assign(
        departments,
        user_id=user.user_id,
        department_id=finance.department_id,
        kind=MembershipType.SECONDARY,
        valid_from=NOW + timedelta(days=1),
    )
    for kb_id in ("kb-sales", "kb-finance", "kb-direct-expired"):
        kbs.create(kb_id, kb_id)
    _grant(
        governance,
        kb_id="kb-sales",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        actor_id=user.user_id,
    )
    _grant(
        governance,
        kb_id="kb-finance",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=finance.department_id,
        actor_id=user.user_id,
    )
    _grant(
        governance,
        kb_id="kb-direct-expired",
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        actor_id=user.user_id,
        valid_until=NOW - timedelta(seconds=1),
        grant_reason="expired exception",
    )

    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).knowledge_base_ids() == ()
    departments.update_membership(
        disabled.membership_id,
        expected_revision=disabled.revision,
        updated_by="bootstrap",
        access_enabled=True,
        assign_reason="enable resource grants",
        now=NOW,
    )
    departments.update_department(
        sales.department_id,
        expected_revision=0,
        status=DepartmentStatus.INACTIVE,
        updated_by="bootstrap",
        now=NOW,
    )
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).knowledge_base_ids() == ()
    with sessions() as session:
        row = session.get(UserRow, user.user_id)
        assert row is not None
        row.status = "DISABLED"
        row.is_active = False
        session.commit()
    assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).knowledge_base_ids() == ()


def test_user_grants_require_expiry_and_grant_mutations_commit_audit_with_revision() -> None:
    sessions, _, departments, kbs, governance, resolver, user = _stack()
    kbs.create("kb-direct", "Direct")
    before = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).authorization_revision

    try:
        _grant(
            governance,
            kb_id="kb-direct",
            subject_type=GrantSubjectType.USER,
            subject_id=user.user_id,
            actor_id=user.user_id,
            grant_reason="missing expiry",
        )
    except Exception as exc:
        assert getattr(exc, "code", "") == "user_grant_valid_until_required"
    else:  # pragma: no cover
        raise AssertionError("User grant without expiry was accepted")

    after_failed_write = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW)
    assert after_failed_write.authorization_revision == before
    with sessions() as session:
        assert session.query(ResourceGrantAuditRow).count() == 0

    grant = _grant(
        governance,
        kb_id="kb-direct",
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        actor_id=user.user_id,
        valid_until=NOW + timedelta(days=1),
        grant_reason="seven-day exception",
    )
    after_create = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW)
    assert after_create.authorization_revision == before + 1
    assert after_create.knowledge_base_ids() == ("kb-direct",)
    revoked = governance.set_grant_status(
        "kb-direct",
        grant.grant_id,
        status=GrantStatus.REVOKED,
        expected_revision=grant.revision,
        actor_id=user.user_id,
    )
    assert revoked.status is GrantStatus.REVOKED
    assert (
        resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).authorization_revision
        == before + 2
    )
    with sessions() as session:
        audits = (
            session.query(ResourceGrantAuditRow).order_by(ResourceGrantAuditRow.created_at).all()
        )
    assert [item.action for item in audits] == ["RESOURCE_GRANT_CREATED", "RESOURCE_GRANT_REVOKED"]


def test_reason_only_change_and_preview_are_non_authorizing_and_non_mutating() -> None:
    sessions, _, _, kbs, governance, resolver, user = _stack()
    kbs.create("kb-direct", "Direct")
    grant = _grant(
        governance,
        kb_id="kb-direct",
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        actor_id=user.user_id,
        valid_until=NOW + timedelta(days=1),
        grant_reason="initial rationale",
    )
    before = resolver.resolve(actor_id=user.user_id, evaluated_at=NOW)
    updated = _grant(
        governance,
        kb_id="kb-direct",
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        actor_id=user.user_id,
        valid_until=NOW + timedelta(days=1),
        grant_reason="corrected rationale",
    )
    assert updated.revision == grant.revision
    assert (
        resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).authorization_revision
        == before.authorization_revision
    )

    preview = resolver.preview_grant(
        subject_type="USER",
        subject_id=user.user_id,
        knowledge_base_id="kb-direct",
        valid_from=None,
        valid_until=NOW + timedelta(days=2),
        evaluated_at=NOW,
    )
    assert preview.proposed_v2_authorized is True
    assert (
        resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).authorization_revision
        == before.authorization_revision
    )
    with sessions() as session:
        assert session.query(ResourceGrantAuditRow).count() == 1


def test_comparator_keeps_v1_primary_only_and_explains_v2_only_sources() -> None:
    _, _, departments, kbs, governance, resolver, user = _stack()
    sales = _department(departments, "sales")
    finance = _department(departments, "finance")
    _assign(
        departments,
        user_id=user.user_id,
        department_id=sales.department_id,
        kind=MembershipType.PRIMARY,
    )
    _assign(
        departments,
        user_id=user.user_id,
        department_id=finance.department_id,
        kind=MembershipType.SECONDARY,
    )
    for kb_id in ("kb-sales", "kb-finance", "kb-direct"):
        kbs.create(kb_id, kb_id)
    _grant(
        governance,
        kb_id="kb-sales",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        actor_id=user.user_id,
    )
    _grant(
        governance,
        kb_id="kb-finance",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=finance.department_id,
        actor_id=user.user_id,
    )
    _grant(
        governance,
        kb_id="kb-direct",
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        actor_id=user.user_id,
        valid_until=NOW + timedelta(days=1),
        grant_reason="temporary",
    )

    comparison = resolver.compare_v1_and_v2(actor_id=user.user_id, evaluated_at=NOW)

    assert comparison.v1_knowledge_base_ids == ("kb-sales",)
    assert comparison.v2.knowledge_base_ids() == ("kb-direct", "kb-finance", "kb-sales")
    assert {(item.resource_id, item.kind.value) for item in comparison.differences} == {
        ("kb-sales", "SAME"),
        ("kb-finance", "V2_ONLY"),
        ("kb-direct", "V2_ONLY"),
    }
