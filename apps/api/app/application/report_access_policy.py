"""Ownership-first access policy for persisted reports and report jobs."""

from __future__ import annotations

from app.application.effective_capability_service import AuthorizationContext
from app.application.legacy_authorization_policy_adapter import LEGACY_AUTHORIZATION_POLICY
from app.domain.reporting.integrity import ReportSnapshotMetadata
from app.domain.reporting.snapshot import ReportJob, ReportSnapshot
from app.domain.reporting.snapshot_v3 import ReportSnapshotV3

ReportAccessSnapshot = ReportSnapshot | ReportSnapshotV3


class ReportAccessDenied(PermissionError):
    pass


class ReportAccessPolicy:
    """Only the stable creator identity or the deprecated formal-RBAC bypass may access a report."""

    @staticmethod
    def can_access_snapshot(
        actor: AuthorizationContext,
        snapshot: ReportAccessSnapshot,
    ) -> bool:
        return (
            LEGACY_AUTHORIZATION_POLICY.can_bypass_report_ownership(actor)
            or snapshot.created_by == actor.actor_id
        )

    @staticmethod
    def can_access_job(actor: AuthorizationContext, job: ReportJob) -> bool:
        return (
            LEGACY_AUTHORIZATION_POLICY.can_bypass_report_ownership(actor)
            or job.report_request.requested_by == actor.actor_id
        )

    @staticmethod
    def can_access_metadata(
        actor: AuthorizationContext,
        metadata: ReportSnapshotMetadata,
    ) -> bool:
        return (
            LEGACY_AUTHORIZATION_POLICY.can_bypass_report_ownership(actor)
            or metadata.created_by == actor.actor_id
        )

    def require_snapshot(
        self,
        actor: AuthorizationContext,
        snapshot: ReportAccessSnapshot,
    ) -> None:
        if not self.can_access_snapshot(actor, snapshot):
            raise ReportAccessDenied("report access denied")

    def require_job(self, actor: AuthorizationContext, job: ReportJob) -> None:
        if not self.can_access_job(actor, job):
            raise ReportAccessDenied("report job access denied")

    def require_metadata(
        self,
        actor: AuthorizationContext,
        metadata: ReportSnapshotMetadata,
    ) -> None:
        if not self.can_access_metadata(actor, metadata):
            raise ReportAccessDenied("report access denied")

    def filter_snapshots(
        self,
        actor: AuthorizationContext,
        snapshots: list[ReportAccessSnapshot],
    ) -> list[ReportAccessSnapshot]:
        return [item for item in snapshots if self.can_access_snapshot(actor, item)]

    def filter_metadata(
        self,
        actor: AuthorizationContext,
        values: list[ReportSnapshotMetadata],
    ) -> list[ReportSnapshotMetadata]:
        return [item for item in values if self.can_access_metadata(actor, item)]
