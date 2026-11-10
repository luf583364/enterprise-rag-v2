"""Immutable ReportSnapshotV4 version and idempotency lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.snapshot_v4 import (
    ReportSnapshotRequestAssociationV1,
    ReportSnapshotV4,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.report_access_policy import ReportAccessDenied, ReportAccessPolicy
from app.application.access.report_artifact_scope_authorizer import ReportArtifactScopeAuthorizer
from app.domain.identity.models import UserStatus
from app.infrastructure.persistence.sqlite_report_schedule_store import (
    SqliteReportScheduleStore,
)
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore


class ReportRenderIdentityV4(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    template_id: str
    template_version: str
    renderer_version: str


@dataclass(frozen=True, slots=True)
class ReportVersionResult:
    snapshot: ReportSnapshotV4
    reused: bool
    request_association: ReportSnapshotRequestAssociationV1


@dataclass(frozen=True, slots=True)
class OrganizationReportRetentionPolicyV1:
    organization_id: str
    archive_after_days: int
    purge_after_days: int

    def __post_init__(self) -> None:
        if not self.organization_id:
            raise ValueError("retention organization_id must not be empty")
        if self.archive_after_days < 0:
            raise ValueError("archive_after_days must be non-negative")
        if self.purge_after_days <= self.archive_after_days:
            raise ValueError("purge_after_days must exceed archive_after_days")


@dataclass(frozen=True, slots=True)
class ReportRetentionDecisionV1:
    action: Literal["retain", "archive", "purge_eligible"]
    effective_at: datetime


class ReportVersionService:
    """Persist exact retries once and supersede only on authoritative change."""

    def __init__(
        self,
        store: SqliteReportStore,
        *,
        control_store: SqliteReportScheduleStore | None = None,
        scope_authorizer: ReportArtifactScopeAuthorizer | None = None,
        access_policy: ReportAccessPolicy | None = None,
        export_root: Path | None = None,
    ) -> None:
        self._store = store
        self._control = control_store
        self._scope = scope_authorizer
        self._access = access_policy or ReportAccessPolicy()
        self._export_root = export_root

    def persist_generated(
        self,
        snapshot: ReportSnapshotV4,
        *,
        canonical_html: bytes,
        render_identity: ReportRenderIdentityV4,
        runtime_retry_metadata: dict[str, object] | None = None,
    ) -> ReportVersionResult:
        candidate = ReportSnapshotV4.model_validate(snapshot.model_dump(mode="json"))
        actor_id = candidate.creator_provenance.actor_ref
        series_key = report_snapshot_v4_series_key(candidate)
        idempotency_key = report_snapshot_v4_idempotency_key(candidate, render_identity)
        for _attempt in range(8):
            existing = self._store.get_snapshot_v4_by_idempotency_key(
                idempotency_key,
                actor_id=actor_id,
            )
            if existing is not None:
                association = self._store.associate_snapshot_v4_request(
                    _request_association(candidate, existing),
                    idempotency_key=idempotency_key,
                    runtime_retry_metadata=runtime_retry_metadata,
                )
                return ReportVersionResult(
                    snapshot=existing,
                    reused=True,
                    request_association=association,
                )

            previous = self._store.get_latest_snapshot_v4_by_series(
                series_key,
                actor_id=actor_id,
            )
            revision = 1 if previous is None else previous.revision + 1
            if previous is None:
                occupied = self._store.get_snapshot_v4(candidate.report_snapshot_id)
                report_snapshot_id = (
                    candidate.report_snapshot_id
                    if occupied is None
                    else _collision_safe_snapshot_id(candidate.report_snapshot_id, series_key)
                )
            else:
                report_snapshot_id = previous.report_snapshot_id
            payload = candidate.model_dump(
                mode="json",
                exclude={
                    "schema_version",
                    "content_hash",
                    "report_snapshot_id",
                    "revision",
                    "supersedes",
                },
                round_trip=True,
            )
            version = ReportSnapshotV4.freeze(
                **payload,
                report_snapshot_id=report_snapshot_id,
                revision=revision,
                supersedes=previous.to_ref() if previous is not None else None,
            )
            association = _request_association(candidate, version)
            try:
                stored = self._store.save_snapshot_v4(
                    version,
                    series_key=series_key,
                    idempotency_key=idempotency_key,
                    canonical_html=canonical_html,
                    template_id=render_identity.template_id,
                    template_version=render_identity.template_version,
                    renderer_version=render_identity.renderer_version,
                    runtime_retry_metadata=runtime_retry_metadata,
                    request_association=association,
                )
            except ValueError as exc:
                if str(exc) not in {
                    "ReportSnapshotV4 idempotency key already exists",
                    "ReportSnapshotV4 lifecycle conflict",
                }:
                    raise
                continue
            durable_association = self._store.get_snapshot_v4_request_association(
                association.request_id,
                actor_id=association.actor_id,
            )
            if durable_association != association:
                raise RuntimeError("ReportSnapshotV4 request association was not persisted")
            return ReportVersionResult(
                snapshot=stored,
                reused=False,
                request_association=durable_association,
            )
        raise RuntimeError("ReportSnapshotV4 concurrent lifecycle did not converge")

    def set_archived(
        self,
        report_snapshot_id: str,
        *,
        actor_id: str,
        archived: bool,
        changed_at: datetime,
    ) -> None:
        self._store.set_snapshot_v4_archived(
            report_snapshot_id,
            actor_id=actor_id,
            archived=archived,
            changed_at=changed_at,
        )

    @staticmethod
    def evaluate_retention(
        snapshot: ReportSnapshotV4,
        *,
        is_archived: bool,
        policy: OrganizationReportRetentionPolicyV1,
        now: datetime,
    ) -> ReportRetentionDecisionV1:
        _require_aware(now)
        purge_at = snapshot.frozen_at + timedelta(days=policy.purge_after_days)
        if is_archived and now >= purge_at:
            return ReportRetentionDecisionV1("purge_eligible", purge_at)
        archive_at = snapshot.frozen_at + timedelta(days=policy.archive_after_days)
        if not is_archived and now >= archive_at:
            return ReportRetentionDecisionV1("archive", archive_at)
        return ReportRetentionDecisionV1(
            "retain",
            purge_at if is_archived else archive_at,
        )

    def archive_if_due(
        self,
        report_snapshot_id: str,
        *,
        run_id: str,
        actor: AuthorizationContext,
        policy: OrganizationReportRetentionPolicyV1,
        now: datetime,
    ) -> ReportRetentionDecisionV1:
        snapshot, organization_id = self._require_retention_access(
            report_snapshot_id,
            run_id=run_id,
            actor=actor,
            policy=policy,
            action="report.retention.archive",
        )
        metadata = self._store.get_snapshot_metadata(report_snapshot_id)
        if metadata is None:
            raise KeyError(report_snapshot_id)
        decision = self.evaluate_retention(
            snapshot,
            is_archived=metadata.is_archived,
            policy=policy,
            now=now,
        )
        if decision.action == "archive":
            assert self._control is not None
            self._control.archive_snapshot_with_audit(
                report_snapshot_id=report_snapshot_id,
                snapshot_owner_actor_id=snapshot.creator_provenance.actor_ref,
                organization_id=organization_id,
                actor_id=actor.actor_id,
                reason_code="RETENTION_ARCHIVE_DUE",
                occurred_at=now,
                request_id=snapshot.request_ref.request_id,
                trace_id=snapshot.request_ref.trace_id,
            )
        return decision

    def purge_explicit(
        self,
        report_snapshot_id: str,
        *,
        run_id: str,
        actor: AuthorizationContext,
        policy: OrganizationReportRetentionPolicyV1,
        now: datetime,
        reason_code: str,
    ) -> int:
        if not reason_code:
            raise ValueError("explicit report purge requires a reason code")
        snapshot, organization_id = self._require_retention_access(
            report_snapshot_id,
            run_id=run_id,
            actor=actor,
            policy=policy,
            action="report.retention.purge",
        )
        metadata = self._store.get_snapshot_metadata(report_snapshot_id)
        if metadata is None:
            raise KeyError(report_snapshot_id)
        decision = self.evaluate_retention(
            snapshot,
            is_archived=metadata.is_archived,
            policy=policy,
            now=now,
        )
        if decision.action != "purge_eligible":
            raise ValueError("report snapshot is not eligible for purge")
        assert self._control is not None
        return self._control.purge_snapshot_with_audit(
            report_snapshot_id=report_snapshot_id,
            organization_id=organization_id,
            actor_id=actor.actor_id,
            occurred_at=now,
            reason_code=reason_code,
            export_root=self._export_root,
        )

    def _require_retention_access(
        self,
        report_snapshot_id: str,
        *,
        run_id: str,
        actor: AuthorizationContext,
        policy: OrganizationReportRetentionPolicyV1,
        action: str,
    ) -> tuple[ReportSnapshotV4, str]:
        if self._control is None or self._scope is None:
            raise RuntimeError("governed report retention dependencies are unavailable")
        if actor.user_status is not UserStatus.ACTIVE or not actor.has_capability(
            "report.schedule.manage"
        ):
            raise ReportAccessDenied("report retention access denied")
        run = self._control.get_run(run_id)
        if (
            run is None
            or run.organization_id != policy.organization_id
            or run.report_snapshot_ref is None
            or run.report_snapshot_ref.artifact_id != report_snapshot_id
        ):
            raise ReportAccessDenied("report retention organization scope denied")
        snapshot = self._store.get_snapshot_v4(report_snapshot_id)
        if snapshot is None:
            raise KeyError(report_snapshot_id)
        self._access.require_snapshot(actor, snapshot)
        self._scope.require_current_scope(actor=actor, snapshot=snapshot, action=action)
        return snapshot, run.organization_id


def report_snapshot_v4_series_key(snapshot: ReportSnapshotV4) -> str:
    """Group one actor, stable governed scope, family and exact period."""

    return canonical_sha256(
        {
            "stable_scope": _stable_scope(snapshot),
            "report_family": snapshot.report_family,
            "report_profile_ref": snapshot.report_profile_ref.model_dump(mode="json"),
            "reporting_period": _stable_period(snapshot),
        }
    )


def report_snapshot_v4_idempotency_key(
    snapshot: ReportSnapshotV4,
    render_identity: ReportRenderIdentityV4,
) -> str:
    """Hash governed facts and stable provenance, excluding request-run identity."""

    presentation = snapshot.presentation_snapshot
    return canonical_sha256(
        {
            "series_key": report_snapshot_v4_series_key(snapshot),
            "period_label": snapshot.reporting_period.period_label,
            "effective_settings": snapshot.effective_settings.model_dump(mode="json"),
            "quality": snapshot.quality,
            "presentation": {
                "narratives": tuple(
                    {
                        "placement": item.placement,
                        "audience": item.audience,
                        "title": item.title,
                        "body": item.body,
                    }
                    for item in presentation.narratives
                ),
                "kpis": tuple(item.model_dump(mode="json") for item in presentation.kpis),
                "tables": tuple(
                    item.model_dump(mode="json", exclude={"table_id"})
                    for item in presentation.tables
                ),
            },
            "metric_definition_versions": tuple(
                item.model_dump(mode="json") for item in snapshot.metric_definition_versions
            ),
            "dimension_definition_versions": tuple(
                item.model_dump(mode="json") for item in snapshot.dimension_definition_versions
            ),
            # These refs point to immutable source reports, unlike the aligned
            # per-request Analysis/Evidence/Delivery artifact closure.
            "source_report_snapshot_refs": tuple(
                item.model_dump(mode="json") for item in snapshot.source_report_snapshot_refs
            ),
            "limitations": tuple(
                {
                    "code": item.code,
                    "message": item.message,
                    "severity": item.severity,
                }
                for item in snapshot.limitations
            ),
            "data_as_of": snapshot.data_as_of.isoformat(),
            "runtime_provenance": snapshot.runtime_ref.model_dump(mode="json"),
            "render_identity": render_identity.model_dump(mode="json"),
        }
    )


def _stable_scope(snapshot: ReportSnapshotV4) -> dict[str, object]:
    authorization = snapshot.creator_provenance.authorization_ref
    runtime = snapshot.runtime_ref
    return {
        "actor_id": snapshot.creator_provenance.actor_ref,
        "role_id": snapshot.creator_provenance.role_id,
        "role_version": snapshot.creator_provenance.role_version,
        "workspace": snapshot.request_ref.workspace,
        "scope_outcome": authorization.scope_outcome,
        "authorization_revision": authorization.authorization_revision,
        "runtime_data_profile_refs": tuple(
            item.model_dump(mode="json") for item in runtime.runtime_data_profile_refs
        ),
        "capability_registry_version": runtime.capability_registry_version,
        "source_binding_versions": runtime.source_binding_versions,
        "policy_snapshot_version": runtime.policy_snapshot_version,
    }


def _stable_period(snapshot: ReportSnapshotV4) -> dict[str, object]:
    period = snapshot.reporting_period
    return {
        "granularity": period.granularity,
        "period_mode": period.period_mode,
        "timezone": period.timezone,
        "primary_window": period.primary_window.model_dump(mode="json"),
        "comparison_windows": tuple(
            item.model_dump(mode="json") for item in period.comparison_windows
        ),
    }


def _request_association(
    candidate: ReportSnapshotV4,
    stored: ReportSnapshotV4,
) -> ReportSnapshotRequestAssociationV1:
    return ReportSnapshotRequestAssociationV1(
        request_id=candidate.request_ref.request_id,
        actor_id=candidate.creator_provenance.actor_ref,
        report_snapshot_ref=stored.to_ref(),
        associated_at=candidate.frozen_at,
    )


def _collision_safe_snapshot_id(candidate_id: str, series_key: str) -> str:
    suffix = f":{series_key[:12]}"
    return f"{candidate_id[: 256 - len(suffix)]}{suffix}"


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("report retention timestamps must be timezone-aware")


__all__ = [
    "OrganizationReportRetentionPolicyV1",
    "ReportRetentionDecisionV1",
    "ReportRenderIdentityV4",
    "ReportVersionResult",
    "ReportVersionService",
    "report_snapshot_v4_idempotency_key",
    "report_snapshot_v4_series_key",
]
