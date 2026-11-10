from __future__ import annotations

from datetime import timedelta

import pytest

from app.application.access.report_access_policy import ReportAccessDenied
from app.application.access.report_artifact_scope_authorizer import ReportArtifactScopeAuthorizer
from app.application.reporting.report_version_service import (
    OrganizationReportRetentionPolicyV1,
    ReportVersionService,
)
from app.infrastructure.persistence.tables import ExportArtifactRow, ReportControlAuditEventRow
from app.tests.test_report_in_app_delivery import _actor, _fixture


def test_organization_retention_archives_then_explicitly_audits_purge(tmp_path) -> None:
    fixture = _fixture(tmp_path, recipients=("recipient-1",))
    owner_id = fixture.snapshot.creator_provenance.actor_ref
    actor = _actor(
        owner_id,
        capabilities=frozenset({"report.read", "report.schedule.manage"}),
    )
    fixture.scope.allowed.add(owner_id)
    export_root = tmp_path / "exports"
    export_root.mkdir()
    exported = export_root / "report.csv"
    exported.write_bytes(b"sensitive export")
    with fixture.control._sessions.begin() as session:
        session.add(
            ExportArtifactRow(
                artifact_id="artifact-retention-1",
                report_id=fixture.snapshot.report_snapshot_id,
                format="csv",
                file_path=str(exported),
                file_size_bytes=16,
                content_hash=fixture.snapshot.content_hash,
                created_at=fixture.snapshot.frozen_at.isoformat(),
                created_by=owner_id,
                row_count=1,
                status="ready",
            )
        )
    service = ReportVersionService(
        fixture.reports,
        control_store=fixture.control,
        scope_authorizer=ReportArtifactScopeAuthorizer(fixture.scope),
        export_root=export_root,
    )
    policy = OrganizationReportRetentionPolicyV1(
        organization_id="org-1",
        archive_after_days=30,
        purge_after_days=60,
    )

    decision = service.archive_if_due(
        fixture.snapshot.report_snapshot_id,
        run_id=fixture.run.run_id,
        actor=actor,
        policy=policy,
        now=fixture.snapshot.frozen_at + timedelta(days=31),
    )
    assert decision.action == "archive"
    assert fixture.reports.get_snapshot_metadata(fixture.snapshot.report_snapshot_id).is_archived
    with fixture.control._sessions() as session:
        archive_audit = session.query(ReportControlAuditEventRow).filter_by(action="archive").one()
    assert archive_audit.reason_code == "RETENTION_ARCHIVE_DUE"
    assert (
        archive_audit.request_id,
        archive_audit.trace_id,
        archive_audit.outcome,
    ) == (
        fixture.snapshot.request_ref.request_id,
        fixture.snapshot.request_ref.trace_id,
        "succeeded",
    )

    count = service.purge_explicit(
        fixture.snapshot.report_snapshot_id,
        run_id=fixture.run.run_id,
        actor=actor,
        policy=policy,
        now=fixture.snapshot.frozen_at + timedelta(days=61),
        reason_code="ORG_RETENTION_EXPIRED",
    )
    assert count == 1
    assert fixture.reports.get_snapshot_v4(fixture.snapshot.report_snapshot_id) is None
    assert not exported.exists()
    with fixture.control._sessions() as session:
        audit = session.query(ReportControlAuditEventRow).filter_by(action="purge").one()
        assert session.get(ExportArtifactRow, "artifact-retention-1") is None
    assert audit.organization_id == "org-1"
    assert audit.reason_code == "ORG_RETENTION_EXPIRED"
    assert audit.details_json == {
        "purged_revisions": [1],
        "purged_export_artifacts": 1,
        "delivery_history": "retained_as_tombstone",
    }


def test_retention_fails_closed_for_wrong_org_permission_and_early_purge(tmp_path) -> None:
    fixture = _fixture(tmp_path, recipients=("recipient-1",))
    owner_id = fixture.snapshot.creator_provenance.actor_ref
    fixture.scope.allowed.add(owner_id)
    service = ReportVersionService(
        fixture.reports,
        control_store=fixture.control,
        scope_authorizer=ReportArtifactScopeAuthorizer(fixture.scope),
    )
    manager = _actor(
        owner_id,
        capabilities=frozenset({"report.read", "report.schedule.manage"}),
    )
    wrong_org = OrganizationReportRetentionPolicyV1(
        organization_id="org-2",
        archive_after_days=30,
        purge_after_days=60,
    )
    with pytest.raises(ReportAccessDenied):
        service.archive_if_due(
            fixture.snapshot.report_snapshot_id,
            run_id=fixture.run.run_id,
            actor=manager,
            policy=wrong_org,
            now=fixture.snapshot.frozen_at + timedelta(days=31),
        )

    policy = OrganizationReportRetentionPolicyV1("org-1", 30, 60)
    with pytest.raises(ReportAccessDenied):
        service.archive_if_due(
            fixture.snapshot.report_snapshot_id,
            run_id=fixture.run.run_id,
            actor=_actor(owner_id),
            policy=policy,
            now=fixture.snapshot.frozen_at + timedelta(days=31),
        )
    with pytest.raises(ValueError, match="not eligible"):
        service.purge_explicit(
            fixture.snapshot.report_snapshot_id,
            run_id=fixture.run.run_id,
            actor=manager,
            policy=policy,
            now=fixture.snapshot.frozen_at + timedelta(days=31),
            reason_code="TOO_EARLY",
        )


def test_retention_archive_rolls_back_when_audit_write_fails(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _fixture(tmp_path, recipients=("recipient-1",))
    owner_id = fixture.snapshot.creator_provenance.actor_ref
    fixture.scope.allowed.add(owner_id)
    service = ReportVersionService(
        fixture.reports,
        control_store=fixture.control,
        scope_authorizer=ReportArtifactScopeAuthorizer(fixture.scope),
    )
    actor = _actor(
        owner_id,
        capabilities=frozenset({"report.read", "report.schedule.manage"}),
    )
    policy = OrganizationReportRetentionPolicyV1("org-1", 30, 60)

    def reject_audit(**_kwargs):
        raise RuntimeError("audit store unavailable")

    monkeypatch.setattr(
        "app.infrastructure.persistence.sqlite_report_schedule_store._audit_row",
        reject_audit,
    )
    with pytest.raises(RuntimeError, match="audit store unavailable"):
        service.archive_if_due(
            fixture.snapshot.report_snapshot_id,
            run_id=fixture.run.run_id,
            actor=actor,
            policy=policy,
            now=fixture.snapshot.frozen_at + timedelta(days=31),
        )

    metadata = fixture.reports.get_snapshot_metadata(fixture.snapshot.report_snapshot_id)
    assert metadata is not None and metadata.is_archived is False
