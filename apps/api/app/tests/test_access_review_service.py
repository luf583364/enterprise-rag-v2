from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.application.access.access_review_service import AccessReviewForbidden, AccessReviewService
from app.application.access.effective_capability_service import AuthorizationContext
from app.api.authorization_reviews import _filter_report
from app.domain.identity.departments import MembershipType
from app.domain.identity.models import UserStatus
from app.domain.knowledge_base.access_grants import GrantSubjectType
from app.infrastructure.persistence.sqlite_access_review_reader import SqliteAccessReviewReader
from app.tests.test_resource_authorization_v2 import NOW, _assign, _department, _grant, _stack


def _actor() -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="reviewer",
        actor_username="reviewer",
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=frozenset({"authorization.grant.read"}),
        authorization_revision=1,
    )


def test_review_treats_canonical_organization_grant_as_effective_for_all_active_users() -> None:
    sessions, _, _, kbs, governance, _, user = _stack()
    kbs.create("kb-org", "Organization")
    _grant(
        governance,
        kb_id="kb-org",
        subject_type=GrantSubjectType.ORGANIZATION,
        subject_id="org-dhe",
        actor_id=user.user_id,
    )
    service = AccessReviewService(
        SqliteAccessReviewReader(sessions), canonical_organization_id="org-dhe"
    )

    report = service.review(actor=_actor(), evaluated_at=NOW)
    readiness = service.cutover_readiness(actor=_actor(), evaluated_at=NOW)

    assert [(item.code, item.severity.value) for item in report.findings] == [
        ("ACTIVE_USER_WITHOUT_DEPARTMENT", "WARNING"),
        ("AUTHORIZED_RESOURCE_UNAVAILABLE", "WARNING"),
        ("HIGH_RISK_CAPABILITY_HOLDER", "INFO"),
    ]
    assert readiness.status == "READY"
    assert readiness.blocker_codes == ()


def test_review_reports_expiry_disabled_membership_and_direct_grant() -> None:
    sessions, _, departments, kbs, governance, _, user = _stack()
    sales = _department(departments, "sales")
    _assign(
        departments,
        user_id=user.user_id,
        department_id=sales.department_id,
        kind=MembershipType.PRIMARY,
        access_enabled=False,
        valid_until=NOW + timedelta(days=7),
    )
    kbs.create("kb-direct", "Direct")
    _grant(
        governance,
        kb_id="kb-direct",
        subject_type=GrantSubjectType.USER,
        subject_id=user.user_id,
        actor_id=user.user_id,
        valid_until=NOW + timedelta(days=7),
        grant_reason="temporary review fixture",
    )
    _grant(
        governance,
        kb_id="kb-direct",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        actor_id=user.user_id,
        valid_until=NOW - timedelta(seconds=1),
    )
    service = AccessReviewService(
        SqliteAccessReviewReader(sessions), canonical_organization_id="org-dhe"
    )

    codes = {item.code for item in service.review(actor=_actor(), evaluated_at=NOW).findings}

    assert {
        "DIRECT_USER_GRANT",
        "DIRECT_USER_GRANT_EXPIRING",
        "MEMBERSHIP_ACCESS_DISABLED",
        "MEMBERSHIP_EXPIRING",
    } <= codes
    assert "EXPIRED_GRANT" in codes


def test_review_requires_a_formal_session_read_capability() -> None:
    sessions, *_ = _stack()
    service = AccessReviewService(
        SqliteAccessReviewReader(sessions), canonical_organization_id="org-dhe"
    )
    denied = AuthorizationContext(
        actor_id="reviewer",
        actor_username="reviewer",
        user_status=UserStatus.ACTIVE,
        role_keys=(),
        capability_keys=frozenset(),
        authorization_revision=1,
        credential_kind="legacy_api_key",
    )

    with pytest.raises(AccessReviewForbidden):
        service.review(actor=denied, evaluated_at=datetime(2026, 8, 26, tzinfo=UTC))


def test_review_filter_keeps_stable_evaluation_metadata() -> None:
    sessions, _, _, kbs, governance, _, user = _stack()
    kbs.create("kb-org", "Organization")
    _grant(
        governance,
        kb_id="kb-org",
        subject_type=GrantSubjectType.ORGANIZATION,
        subject_id="org-dhe",
        actor_id=user.user_id,
    )
    service = AccessReviewService(
        SqliteAccessReviewReader(sessions),
        canonical_organization_id="org-dhe",
        runtime_mode="shadow",
    )
    report = service.review(actor=_actor(), evaluated_at=NOW)

    filtered = _filter_report(
        report,
        severity="WARNING",
        category="DATA_GOVERNANCE",
        code="ACTIVE_USER_WITHOUT_DEPARTMENT",
        user_id=user.user_id,
    )
    readiness = service.cutover_readiness(actor=_actor(), evaluated_at=NOW)

    assert filtered.evaluated_at == report.evaluated_at
    assert filtered.evaluated_revision == report.evaluated_revision
    assert [item.code for item in filtered.findings] == ["ACTIVE_USER_WITHOUT_DEPARTMENT"]
    assert readiness.runtime_mode == "shadow"
    assert readiness.high_impact_count == 0
