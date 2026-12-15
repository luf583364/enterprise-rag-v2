from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from app.application.data_services.data_query_rule_service import DataQueryRuleService
from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.identity.models import UserStatus
from app.domain.knowledge_base.access_grants import (
    GrantStatus,
    GrantSubjectType,
    ResourceType,
    KnowledgeBaseGovernanceValidationError,
    KnowledgeBaseGrantRevisionConflictError,
)
from app.infrastructure.persistence.sqlite_data_query_rule_store import SqliteDataQueryRuleStore
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.infrastructure.persistence.sqlite_resource_authorization_store import (
    SqliteResourceAuthorizationStore,
)
from app.infrastructure.persistence.tables import DataQueryRuleAuditRow, ResourceGrantAuditRow
from app.schemas.data_query_rules import DataQueryRuleDefinition
from app.tests.test_enterprise_resource_authorization import _stack, _database_grant


RULES = tuple(
    DataQueryRuleDefinition(
        rule_id=key,
        source_id="sales_db",
        display_name=key,
        metric_id=key,
        query_id=f"{key}_by_month",
    )
    for key in ("sales_amount_total", "sales_order_count")
)


def stack(*, logistics=False, details=False):
    sessions, identities, (admin, user, other), *_ = _stack()
    rules = RULES
    sources = ("sales_db",)
    if details:
        from app.domain.db.lf_order_detail import GRADE_DETAIL, SALES_DETAIL

        rules += tuple(
            DataQueryRuleDefinition(
                rule_id=rule,
                source_id="sales_db",
                display_name="销售明细",
                metric_id="",
                query_id=rule,
            )
            for rule in (SALES_DETAIL, GRADE_DETAIL)
        )
    if logistics:
        from app.application.data_services.data_platform_runtime import (
            published_logistics_query_rules,
        )
        from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID

        rules += published_logistics_query_rules()
        sources += (LF_LOGISTICS_SOURCE_ID,)
    ids = tuple(rule.rule_id for rule in rules)
    grants = SqliteKnowledgeBaseGovernanceStore(
        sessions,
        canonical_organization_id="org",
        database_source_ids=sources,
        data_query_rule_ids=ids,
    )
    resolver = SqliteResourceAuthorizationStore(
        sessions,
        canonical_organization_id="org",
        database_source_ids=sources,
        enterprise_resource_authorization_enabled=True,
        data_query_rule_ids=ids,
    )
    store = SqliteDataQueryRuleStore(sessions)
    service = DataQueryRuleService(
        store, grants, resolver, rules=rules, source_ready=lambda _: True
    )
    return sessions, identities, admin, user, grants, resolver, store, service


def actor(user, *, manage=False):
    return AuthorizationContext(
        user.user_id,
        user.username,
        UserStatus.ACTIVE,
        (user.role.value,),
        frozenset(
            ("business.analytics.execute", "authorization.grant.read", "authorization.grant.manage")
            if manage
            else ("business.analytics.execute",)
        ),
        1,
    )


@pytest.mark.parametrize("rule_id", ["lf_customer_order_detail_v1", "lf_order_grade_detail_v1"])
def test_detail_uses_current_protected_role_even_if_ordinary_user_has_explicit_grants(rule_id):
    _, identities, admin, user, grants, resolver, _, service = stack(details=True)
    now = datetime.now(UTC)
    for kind, resource in (
        (ResourceType.DATABASE_SOURCE, "sales_db"),
        (ResourceType.DATA_QUERY_RULE, rule_id),
    ):
        grants.upsert_grant(
            resource,
            actor_id=admin.user_id,
            subject_type=GrantSubjectType.USER,
            subject_id=user.user_id,
            resource_type=kind,
            status=GrantStatus.ACTIVE,
            valid_until=now + timedelta(days=1),
            grant_reason="Synthetic historical direct grant",
            expected_revision=-1,
        )
    with pytest.raises(PermissionError):
        service.require_query(actor=actor(user), rule_id=rule_id)
    assert rule_id not in resolver.resolve(actor_id=user.user_id).data_query_rule_ids()
    assert not any(r.rule_id == rule_id for r in service.list_rules(actor=actor(user)))
    with pytest.raises(KnowledgeBaseGovernanceValidationError, match="protected_role_only"):
        grant(service, admin, user, rule_id)
    identities.roles.assign_role(
        user_id=user.user_id,
        role_id="builtin:super_admin",
        valid_from=now,
        valid_until=now + timedelta(hours=1),
        expected_role_version=1,
        actor_user_id=admin.user_id,
        reason="Temporary detail test",
        now=now,
    )
    assert service.require_query(actor=actor(user), rule_id=rule_id).can_execute
    assert (
        rule_id
        not in resolver.resolve(
            actor_id=user.user_id, evaluated_at=now + timedelta(hours=2)
        ).data_query_rule_ids()
    )


def grant(service, admin, user, rule_id="sales_amount_total", **kwargs):
    return service.upsert_grant(
        actor=actor(admin, manage=True),
        rule_id=rule_id,
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        status=GrantStatus.ACTIVE,
        valid_until=datetime.now(UTC) + timedelta(days=1),
        grant_reason="Approved test query",
        expected_revision=kwargs.get("expected_revision", -1),
    )


def test_same_source_rule_intersection_revocation_persists_and_audits():
    sessions, _, admin, user, grants, resolver, store, service = stack()
    _database_grant(grants, admin, user.user_id, valid_from=None)
    # The inherited helper uses a frozen expiry; use a current source authorization.
    grants.upsert_grant(
        "sales_db",
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        status=GrantStatus.ACTIVE,
        actor_id=admin.user_id,
        resource_type=ResourceType.DATABASE_SOURCE,
        valid_until=datetime.now(UTC) + timedelta(days=1),
        grant_reason="Current test scope",
    )
    assert service.list_rules(actor=actor(user)) == ()
    assert not store.has_history()
    entry = grant(service, admin, user)
    assert store.has_history()
    assert (
        entry.resource_type is ResourceType.DATA_QUERY_RULE
        and entry.resource_id == "sales_amount_total"
    )
    assert service.require_query(actor=actor(user), rule_id="sales_amount_total").can_execute
    assert [r.rule_id for r in service.list_rules(actor=actor(user))] == ["sales_amount_total"]
    with pytest.raises(PermissionError):
        service.require_query(actor=actor(user), rule_id="sales_order_count")
    with pytest.raises(KnowledgeBaseGrantRevisionConflictError):
        grant(service, admin, user)
    service.set_grant_status(
        actor=actor(admin, manage=True),
        rule_id="sales_amount_total",
        grant_id=entry.grant_id,
        status=GrantStatus.REVOKED,
        expected_revision=entry.revision,
    )
    with pytest.raises(PermissionError):
        service.require_query(actor=actor(user), rule_id="sales_amount_total")
    assert resolver.resolve(actor_id=user.user_id).data_query_rule_ids() == ()
    with sessions() as session:
        audit = session.scalars(
            select(ResourceGrantAuditRow).where(
                ResourceGrantAuditRow.query_rule_id == "sales_amount_total"
            )
        ).all()
        assert len(audit) == 2 and all(r.database_source_id is None for r in audit)


def test_rule_grant_uses_department_membership_expiry_and_flag_boundary():
    from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
    from app.domain.identity.departments import MembershipType

    sessions, _, admin, user, grants, resolver, _, service = stack()
    now = datetime.now(UTC)
    departments = DepartmentMembershipStore(sessions)
    department = departments.create_department(
        department_code="query-sales", display_name="Sales rules", created_by=admin.user_id, now=now
    )
    departments.assign_membership(
        user_id=user.user_id,
        department_id=department.department_id,
        membership_type=MembershipType.SECONDARY,
        access_enabled=True,
        valid_from=now,
        valid_until=now + timedelta(hours=1),
        assigned_by=admin.user_id,
        assign_reason="Sales query tests",
        now=now,
    )
    for kind, resource_id in (
        (ResourceType.DATABASE_SOURCE, "sales_db"),
        (ResourceType.DATA_QUERY_RULE, "sales_amount_total"),
    ):
        grants.upsert_grant(
            resource_id,
            resource_type=kind,
            subject_type=GrantSubjectType.DEPARTMENT,
            subject_id=department.department_id,
            status=GrantStatus.ACTIVE,
            actor_id=admin.user_id,
            grant_reason="Department query tests",
        )
    assert service.require_query(actor=actor(user), rule_id="sales_amount_total").can_execute
    assert (
        resolver.resolve(
            actor_id=user.user_id, evaluated_at=now + timedelta(hours=1)
        ).data_query_rule_ids()
        == ()
    )
    disabled = SqliteResourceAuthorizationStore(
        sessions,
        canonical_organization_id="org",
        database_source_ids=("sales_db",),
        data_query_rule_ids=("sales_amount_total",),
    )
    assert disabled.resolve(actor_id=user.user_id).data_query_rule_ids() == ()


def test_only_rule_grant_does_not_imply_source_and_super_admin_is_formal():
    _, identities, admin, user, _, _, _, service = stack()
    grant(service, admin, user)
    with pytest.raises(PermissionError):
        service.require_query(actor=actor(user), rule_id="sales_amount_total")
    identities.roles.assign_role(
        user_id=user.user_id,
        role_id="builtin:super_admin",
        valid_from=None,
        valid_until=None,
        expected_role_version=1,
        actor_user_id=admin.user_id,
        reason="Explicit super administrator test",
        now=datetime.now(UTC),
    )
    assert len(service.list_rules(actor=actor(user))) == 2
    assert service.require_query(actor=actor(user), rule_id="sales_order_count").can_execute
    assert service.list_rules(actor=actor(admin)) == ()  # username admin never grants query rights


def test_state_cas_definition_hash_restart_disabled_and_immutable_audit():
    sessions, _, admin, user, grants, resolver, store, service = stack()
    management = actor(admin, manage=True)
    rule = service.list_rules(actor=management, management=True)[0]
    result = service.set_state(
        actor=management,
        rule_id=rule.rule_id,
        enabled=False,
        expected_revision=0,
        definition_hash=rule.definition_hash,
        reason="Disable validation rule",
    )
    assert result.revision == 1 and not result.enabled
    restarted = DataQueryRuleService(
        SqliteDataQueryRuleStore(sessions),
        grants,
        resolver,
        rules=RULES,
        source_ready=lambda _: True,
    )
    assert not restarted.list_rules(actor=management, management=True)[0].enabled
    with pytest.raises(KnowledgeBaseGovernanceValidationError, match="revision_conflict"):
        service.set_state(
            actor=management,
            rule_id=rule.rule_id,
            enabled=True,
            expected_revision=0,
            definition_hash=rule.definition_hash,
            reason="Stale validation update",
        )
    with pytest.raises(KnowledgeBaseGovernanceValidationError, match="definition_conflict"):
        service.set_state(
            actor=management,
            rule_id=rule.rule_id,
            enabled=True,
            expected_revision=1,
            definition_hash="0" * 64,
            reason="Wrong definition update",
        )
    unavailable = DataQueryRuleService(
        store, grants, resolver, rules=RULES, source_ready=lambda _: False
    )
    with pytest.raises(KnowledgeBaseGovernanceValidationError, match="not_ready"):
        unavailable.set_state(
            actor=management,
            rule_id=rule.rule_id,
            enabled=True,
            expected_revision=1,
            definition_hash=rule.definition_hash,
            reason="Unavailable source update",
        )
    with pytest.raises(KnowledgeBaseGovernanceValidationError, match="not_registered"):
        service.set_state(
            actor=management,
            rule_id="unknown",
            enabled=True,
            expected_revision=0,
            definition_hash=rule.definition_hash,
            reason="Unknown rule update",
        )
    with sessions() as session:
        assert len(session.scalars(select(DataQueryRuleAuditRow)).all()) == 1
        with pytest.raises(Exception, match="immutable"):
            session.execute(text("DELETE FROM data_query_rule_audit"))


def test_access_review_keeps_expired_rule_resource_identity():
    from app.application.access.access_review_service import AccessReviewService
    from app.infrastructure.persistence.sqlite_access_review_reader import SqliteAccessReviewReader
    from app.tests.test_access_review_service import _actor

    sessions, _, admin, user, grants, _, _, _ = stack()
    now = datetime.now(UTC)
    grants.upsert_grant(
        "sales_amount_total",
        resource_type=ResourceType.DATA_QUERY_RULE,
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        status=GrantStatus.ACTIVE,
        actor_id=admin.user_id,
        valid_until=now - timedelta(hours=1),
        grant_reason="Expired rule for review",
        expected_revision=-1,
    )
    report = AccessReviewService(
        SqliteAccessReviewReader(sessions),
        canonical_organization_id="org",
        enterprise_resource_authorization_enabled=True,
    ).review(actor=_actor(), evaluated_at=now)
    assert any(
        finding.code == "EXPIRED_GRANT" and finding.resource_id == "sales_amount_total"
        for finding in report.findings
    )


def test_definition_refresh_can_enable_disabled_rule_but_not_unready_source():
    from dataclasses import replace

    _, _, admin, _, grants, resolver, store, service = stack()
    manager = actor(admin, manage=True)
    original = service.list_rules(actor=manager, management=True)[0]
    service.set_state(
        actor=manager,
        rule_id=original.rule_id,
        enabled=False,
        expected_revision=0,
        definition_hash=original.definition_hash,
        reason="Disable before definition release",
    )
    changed = tuple(
        replace(rule, definition_version_hash="new-approved-definition") for rule in RULES
    )
    upgraded = DataQueryRuleService(
        store, grants, resolver, rules=changed, source_ready=lambda _: True
    )
    descriptor = upgraded.list_rules(actor=manager, management=True)[0]
    assert not descriptor.enabled and not descriptor.ready and descriptor.source_ready
    restored = upgraded.set_state(
        actor=manager,
        rule_id=descriptor.rule_id,
        enabled=True,
        expected_revision=descriptor.revision,
        definition_hash=descriptor.definition_hash,
        reason="Confirm updated approved definition",
    )
    assert restored.enabled and restored.ready and restored.source_ready
    assert restored.revision == descriptor.revision + 1
    unavailable = DataQueryRuleService(
        store, grants, resolver, rules=changed, source_ready=lambda _: False
    )
    descriptor = unavailable.list_rules(actor=manager, management=True)[0]
    assert not descriptor.source_ready and not descriptor.ready
    with pytest.raises(KnowledgeBaseGovernanceValidationError, match="not_ready"):
        unavailable.set_state(
            actor=manager,
            rule_id=descriptor.rule_id,
            enabled=True,
            expected_revision=descriptor.revision,
            definition_hash=descriptor.definition_hash,
            reason="Cannot enable unavailable source",
        )
