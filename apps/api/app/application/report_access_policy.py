"""Ownership-first access policy for persisted reports and report jobs."""

from __future__ import annotations

from app.domain.identity.models import IdentityPrincipal, UserRole
from app.domain.reporting.snapshot import ReportJob, ReportSnapshot


class ReportAccessDenied(PermissionError):
    pass


class ReportAccessPolicy:
    """Only the stable creator identity or an administrator may access a report."""

    @staticmethod
    def can_access_snapshot(
        principal: IdentityPrincipal,
        snapshot: ReportSnapshot,
    ) -> bool:
        return principal.role is UserRole.ADMIN or snapshot.created_by == principal.user_id

    @staticmethod
    def can_access_job(principal: IdentityPrincipal, job: ReportJob) -> bool:
        return (
            principal.role is UserRole.ADMIN or job.report_request.requested_by == principal.user_id
        )

    def require_snapshot(
        self,
        principal: IdentityPrincipal,
        snapshot: ReportSnapshot,
    ) -> None:
        if not self.can_access_snapshot(principal, snapshot):
            raise ReportAccessDenied("report access denied")

    def require_job(self, principal: IdentityPrincipal, job: ReportJob) -> None:
        if not self.can_access_job(principal, job):
            raise ReportAccessDenied("report job access denied")

    def filter_snapshots(
        self,
        principal: IdentityPrincipal,
        snapshots: list[ReportSnapshot],
    ) -> list[ReportSnapshot]:
        return [item for item in snapshots if self.can_access_snapshot(principal, item)]
