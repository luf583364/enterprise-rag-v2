from __future__ import annotations

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.legacy_authorization_policy_adapter import (
    AnalyticsDataPolicy,
    LEGACY_AUTHORIZATION_POLICY,
)
from app.domain.identity.models import UserStatus


def _context(
    *, roles: tuple[str, ...], capabilities: frozenset[str] = frozenset()
) -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="user-1",
        actor_username="user",
        user_status=UserStatus.ACTIVE,
        role_keys=roles,
        capability_keys=capabilities,
        authorization_revision=4,
    )


def test_legacy_policy_uses_formal_assignments_and_fails_closed_for_custom_only() -> None:
    assert (
        LEGACY_AUTHORIZATION_POLICY.analytics_data_policy(
            _context(roles=("viewer", "custom-report"))
        )
        is AnalyticsDataPolicy.SUMMARY
    )
    assert (
        LEGACY_AUTHORIZATION_POLICY.analytics_data_policy(_context(roles=("custom-report",)))
        is AnalyticsDataPolicy.DENY
    )
    assert LEGACY_AUTHORIZATION_POLICY.can_bypass_report_ownership(
        _context(roles=("admin", "custom-report"))
    )
    assert not LEGACY_AUTHORIZATION_POLICY.can_bypass_report_ownership(
        _context(roles=("custom-admin",))
    )


def test_restricted_observability_requires_formal_audit_capability() -> None:
    assert LEGACY_AUTHORIZATION_POLICY.can_read_restricted_observability(
        _context(roles=("viewer",), capabilities=frozenset({"system.audit.read"}))
    )
    assert not LEGACY_AUTHORIZATION_POLICY.can_read_restricted_observability(
        _context(roles=("admin",))
    )
