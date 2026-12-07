"""Real-time V4 report artifact scope revalidation boundary."""

from __future__ import annotations

from typing import Protocol

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.identity.models import UserStatus
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4


class ReportArtifactScopeDenied(PermissionError):
    pass


class ReportArtifactScopeRevalidator(Protocol):
    def is_currently_authorized(
        self,
        *,
        actor: AuthorizationContext,
        snapshot: ReportSnapshotV4,
        action: str,
    ) -> bool:
        """Resolve the frozen grant and recheck current organization/source/entity scope.

        Implementations own the server-side grant catalog and current policy
        readers. A report id, creator relation, recipient relation, or frozen
        grant reference alone is never sufficient evidence for this decision.
        """


class ReportArtifactScopeAuthorizer:
    """Fail-closed adapter used by every V4 report-center artifact action."""

    def __init__(self, revalidator: ReportArtifactScopeRevalidator | None) -> None:
        self._revalidator = revalidator
        self._query_access_guard = None

    def attach_query_access_guard(self, guard) -> None:
        self._query_access_guard = guard

    def require_current_scope(
        self,
        *,
        actor: AuthorizationContext,
        snapshot: ReportSnapshotV4,
        action: str,
    ) -> None:
        resolved = ReportSnapshotV4.model_validate(snapshot.model_dump())
        if actor.user_status is not UserStatus.ACTIVE or self._revalidator is None:
            raise ReportArtifactScopeDenied("report artifact scope is unavailable")
        try:
            allowed = self._revalidator.is_currently_authorized(
                actor=actor,
                snapshot=resolved,
                action=action,
            )
        except Exception as exc:
            raise ReportArtifactScopeDenied("report artifact scope revalidation failed") from exc
        if not allowed:
            raise ReportArtifactScopeDenied("report artifact scope denied")
        if self._query_access_guard is not None:
            try:
                self._query_access_guard(actor, resolved, action)
            except Exception as exc:
                raise ReportArtifactScopeDenied("report artifact query rule denied") from exc


__all__ = [
    "ReportArtifactScopeAuthorizer",
    "ReportArtifactScopeDenied",
    "ReportArtifactScopeRevalidator",
]
