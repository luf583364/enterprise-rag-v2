"""Rule explanations project canonical resources, never a second ACL calculation."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.api import effective_access_explain as api
from app.application.data_services.data_query_rule_service import DataQueryRuleService
from app.application.access.effective_access_explain_service import EffectiveAccessExplainService
from app.domain.identity.departments import MembershipType
from app.domain.knowledge_base.access_grants import GrantStatus, GrantSubjectType, ResourceType
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.schemas.effective_access_explain import (
    EffectiveAccessExplainRequest,
    EffectiveAccessExplainResponse,
)
from app.tests.test_data_query_rule_service import RULES, actor, stack


def setup():
    sessions, identities, admin, user, grants, resolver, store, rules = stack()
    now = datetime.now(UTC)
    memberships = DepartmentMembershipStore(sessions)
    service = EffectiveAccessExplainService(
        runtime_mode="enforce",
        identities=identities,
        memberships=memberships,
        resource_authorization=resolver,
        governance=grants,
        availability=object(),
        clock=lambda: now,
        database_source_ids=("sales_db",),
        data_query_rules=rules,
    )
    return sessions, identities, admin, user, grants, store, rules, memberships, service, now


def grant(
    grants,
    admin,
    user,
    *,
    kind=ResourceType.DATA_QUERY_RULE,
    subject_type=GrantSubjectType.USER,
    subject_id=None,
    end=None,
):
    return grants.upsert_grant(
        "sales_amount_total" if kind is ResourceType.DATA_QUERY_RULE else "sales_db",
        resource_type=kind,
        subject_type=subject_type,
        subject_id=subject_id or user.user_id,
        actor_id=admin.user_id,
        status=GrantStatus.ACTIVE,
        valid_until=end or datetime.now(UTC) + timedelta(days=1),
        grant_reason="Approved canonical query scope",
    )


def explain(service, admin, user):
    return service.explain(
        actor=actor(admin, manage=True),
        user_id=user.user_id,
        resource_type="DATA_QUERY_RULE",
        resource_id="sales_amount_total",
        action="QUERY",
    )


@pytest.mark.parametrize(
    "source,rule,expected",
    [
        (True, False, "RULE_NOT_AUTHORIZED"),
        (False, True, "SOURCE_NOT_AUTHORIZED"),
        (True, True, None),
    ],
)
def test_rule_explanation_requires_source_and_rule_not_manager_capability(source, rule, expected):
    _, _, admin, user, grants, _, rules, _, service, _ = setup()
    if source:
        grant(grants, admin, user, kind=ResourceType.DATABASE_SOURCE)
    if rule:
        grant(grants, admin, user)
    result = explain(service, admin, user)
    assert result.decision == ("DENY" if expected else "ALLOW")
    assert result.functional_capability == "business.analytics.execute"
    assert result.functional_capability_allowed
    assert result.data_query_rule.source_authorized is source
    assert result.data_query_rule.rule_authorized is rule
    if expected:
        assert expected in result.reason_codes
    else:
        assert rules.require_query(actor=actor(user), rule_id="sales_amount_total").can_execute
        assert result.resource_sources[0].source_kind == "DIRECT_USER_GRANT"
        assert result.data_query_rule.source_sources[0].valid_until is not None
    response = EffectiveAccessExplainResponse.from_domain(result)
    assert response.data_query_rule.source_authorized is source


def test_personal_revoke_retains_department_access_and_explains_organization_source():
    _, _, admin, user, grants, _, _, memberships, service, now = setup()
    department = memberships.create_department(
        department_code="rule-sales", display_name="Sales", created_by=admin.user_id, now=now
    )
    member = memberships.assign_membership(
        user_id=user.user_id,
        department_id=department.department_id,
        membership_type=MembershipType.SECONDARY,
        access_enabled=True,
        valid_from=now - timedelta(minutes=1),
        valid_until=now + timedelta(hours=1),
        assigned_by=admin.user_id,
        assign_reason="Effective rule team",
        now=now,
    )
    grant(
        grants,
        admin,
        user,
        kind=ResourceType.DATABASE_SOURCE,
        subject_type=GrantSubjectType.ORGANIZATION,
        subject_id="org",
    )
    grant(
        grants,
        admin,
        user,
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=department.department_id,
    )
    direct = grant(grants, admin, user)
    assert len(explain(service, admin, user).resource_sources) == 2
    grants.set_grant_status(
        "sales_amount_total",
        direct.grant_id,
        resource_type=ResourceType.DATA_QUERY_RULE,
        status=GrantStatus.REVOKED,
        expected_revision=direct.revision,
        actor_id=admin.user_id,
    )
    result = explain(service, admin, user)
    assert result.decision == "ALLOW"
    assert result.resource_sources[0].source_kind == "DEPARTMENT_GRANT"
    assert result.resource_sources[0].membership_id == member.membership_id
    assert result.memberships[0].participates_in_v2
    assert result.data_query_rule.source_sources[0].source_kind == "ORGANIZATION_GRANT"
    service._clock = lambda: now + timedelta(hours=2)
    expired = explain(service, admin, user)
    assert expired.decision == "DENY"
    assert "MEMBERSHIP_EXPIRED" in expired.memberships[0].reason_codes
    assert "RULE_GRANT_REVOKED" in expired.reason_codes


def test_protected_super_admin_and_its_assignment_expiry_are_canonical():
    _, identities, admin, user, _, _, _, _, service, now = setup()
    identities.roles.assign_role(
        user_id=user.user_id,
        role_id="builtin:super_admin",
        valid_from=None,
        valid_until=now + timedelta(hours=1),
        expected_role_version=1,
        actor_user_id=admin.user_id,
        reason="Explicit protected role",
        now=now,
    )
    result = explain(service, admin, user)
    assert result.decision == "ALLOW"
    assert result.resource_sources[0].source_kind == "SUPER_ADMIN_ROLE"
    assert result.resource_sources[0].valid_until == now + timedelta(hours=1)
    assert result.data_query_rule.source_sources[0].source_kind == "SUPER_ADMIN_ROLE"
    assert explain(service, admin, admin).decision == "DENY"  # username is not authority
    service._clock = lambda: now + timedelta(hours=2)
    assert explain(service, admin, user).decision == "DENY"


def test_rule_grants_do_not_replace_the_target_functional_capability():
    _, identities, admin, _, grants, _, _, _, service, _ = setup()
    viewer = identities.get_user_by_username("viewer")
    grant(grants, admin, viewer, kind=ResourceType.DATABASE_SOURCE)
    grant(grants, admin, viewer)
    result = explain(service, admin, viewer)
    assert result.v2_allowed and result.resource_available
    assert result.decision == "DENY" and not result.functional_capability_allowed
    assert result.reason_codes == ("FUNCTION_NOT_ALLOWED",)


def test_expired_rule_grant_is_explained_without_becoming_authority():
    _, _, admin, user, grants, _, _, _, service, now = setup()
    grant(grants, admin, user, kind=ResourceType.DATABASE_SOURCE)
    grant(grants, admin, user, end=now - timedelta(minutes=1))
    result = explain(service, admin, user)
    assert result.decision == "DENY" and result.resource_sources == ()
    assert "RULE_NOT_AUTHORIZED" in result.reason_codes
    assert "RULE_GRANT_EXPIRED" in result.reason_codes


@pytest.mark.parametrize("state", ["disabled", "source_unready", "definition_expired"])
def test_rule_state_denials_match_the_query_boundary(state):
    _, _, admin, user, grants, store, rules, _, service, _ = setup()
    grant(grants, admin, user, kind=ResourceType.DATABASE_SOURCE)
    grant(grants, admin, user)
    original = rules.list_rules(actor=actor(admin, manage=True), management=True)[0]
    if state in ("disabled", "definition_expired"):
        rules.set_state(
            actor=actor(admin, manage=True),
            rule_id=original.rule_id,
            enabled=state != "disabled",
            expected_revision=0,
            definition_hash=original.definition_hash,
            reason="Explain lifecycle change",
        )
    if state == "source_unready":
        rules._ready = lambda _: False
    elif state == "definition_expired":
        changed = tuple(
            replace(rule, definition_version_hash="changed-approved-release") for rule in RULES
        )
        rules = DataQueryRuleService(
            store, grants, rules._resolver, rules=changed, source_ready=lambda _: True
        )
        service._data_query_rules = rules
    result = explain(service, admin, user)
    assert result.decision == "DENY"
    assert (
        result.availability_reason
        == {
            "disabled": "DATA_QUERY_RULE_DISABLED",
            "source_unready": "DATA_QUERY_RULE_NOT_READY",
            "definition_expired": "DATA_QUERY_RULE_DEFINITION_CONFLICT",
        }[state]
    )
    with pytest.raises(ValueError):
        rules.require_query(actor=actor(user), rule_id="sales_amount_total")


def test_route_contract_and_provider_keep_registered_rule_authority(monkeypatch):
    sessions, _, admin, user, grants, _, rules, _, _, _ = setup()
    grant(grants, admin, user, kind=ResourceType.DATABASE_SOURCE)
    grant(grants, admin, user)
    api._effective_access_explain_service.cache_clear()
    monkeypatch.setattr(api, "make_engine", lambda _: sessions.kw["bind"])
    monkeypatch.setattr(
        api,
        "get_container",
        lambda: SimpleNamespace(
            database_authorization_sources=(
                SimpleNamespace(source_id="sales_db", status="enabled"),
            ),
            data_query_rule_service=rules,
        ),
    )
    settings = SimpleNamespace(
        database_url="sqlite://fixture",
        canonical_organization_id="org",
        flags=SimpleNamespace(
            resource_authorization_runtime_mode="enforce", enterprise_resource_authorization_v1=True
        ),
    )
    try:
        service = api.get_effective_access_explain_service(settings)
        request = EffectiveAccessExplainRequest(
            user_id=user.user_id,
            resource_type="DATA_QUERY_RULE",
            resource_id="sales_amount_total",
            action="QUERY",
        )
        response = api.explain_effective_access(request, actor(admin, manage=True), service)
        assert response.decision == "ALLOW"
        assert (
            response.data_query_rule.source_authorized and response.data_query_rule.rule_authorized
        )
        assert api.get_effective_access_explain_service(settings) is service
        with pytest.raises(ValidationError):
            EffectiveAccessExplainRequest.model_validate(
                {**request.model_dump(), "SQL": "SELECT secret"}
            )
    finally:
        api._effective_access_explain_service.cache_clear()
