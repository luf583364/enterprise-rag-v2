"""Deprecated compatibility policy bridge backed by formal RBAC context.

This is the sole temporary home for legacy role-shaped data/resource policy.
It never receives an ``IdentityPrincipal`` or reads ``users.role``.  New
functional permissions must use ``EffectiveCapabilityService`` directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.identity.models import UserStatus


class AnalyticsDataPolicy(StrEnum):
    DENY = "deny"
    SUMMARY = "summary"
    FULL = "full"


@dataclass(frozen=True, slots=True)
class LegacyAuthorizationPolicyAdapter:
    """Fail-closed translation for policy debt not yet in the Capability catalog."""

    @staticmethod
    def legacy_role(context: AuthorizationContext) -> str:
        """Project formal server authorization to one legacy policy key.

        This is compatibility-only data-policy input.  It never authenticates
        a request and never accepts a client-supplied role.
        """

        if context.user_status is not UserStatus.ACTIVE:
            return "denied"
        for role in ("admin", "analyst", "viewer"):
            if role in context.role_keys:
                return role
        return "denied"

    def analytics_data_policy(self, context: AuthorizationContext) -> AnalyticsDataPolicy:
        role = self.legacy_role(context)
        if role in {"admin", "analyst"}:
            return AnalyticsDataPolicy.FULL
        if role == "viewer":
            return AnalyticsDataPolicy.SUMMARY
        return AnalyticsDataPolicy.DENY

    def can_bypass_report_ownership(self, context: AuthorizationContext) -> bool:
        """Deprecated legacy report bypass; not a generic platform-resource bypass."""

        return context.user_status is UserStatus.ACTIVE and "admin" in context.role_keys

    @staticmethod
    def can_read_restricted_observability(context: AuthorizationContext) -> bool:
        return context.user_status is UserStatus.ACTIVE and context.has_capability(
            "system.audit.read"
        )


LEGACY_AUTHORIZATION_POLICY = LegacyAuthorizationPolicyAdapter()
