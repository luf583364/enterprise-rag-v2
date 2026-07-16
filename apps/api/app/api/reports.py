"""REST polling API for on-demand report jobs and immutable snapshots."""

from __future__ import annotations

import hashlib
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from app.api.auth import require_authenticated_or_api_key
from app.application.container import Container, get_container
from app.application.report_access_policy import ReportAccessDenied, ReportAccessPolicy
from app.application.report_render_service import ReportRenderService
from app.application.report_render_model_builder import ReportRenderHashMismatch
from app.domain.identity.models import IdentityPrincipal
from app.domain.observability.models import AuditRecord
from app.domain.reporting.export_renderer import (
    ExportArtifact,
    ExportFormat,
    ExportLimitExceeded,
    ExportRenderer,
    SnapshotHashMismatch,
    UnsupportedExportFormat,
    media_type_for,
)
from app.domain.reporting.render_model import ReportPreviewModel
from app.domain.reporting.snapshot import ReportJob, ReportRequest, ReportSnapshot
from app.infrastructure.persistence.tables import ExportArtifactRow
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer

router = APIRouter(prefix="/api/reports", tags=["reports"])
SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")
DEFAULT_EXPORT_DIR = Path(__file__).resolve().parents[2] / "data" / "report_exports"
_ACCESS_POLICY = ReportAccessPolicy()
_DEFAULT_RENDER_SERVICE = ReportRenderService()
_DEFAULT_HTML_RENDERER = HtmlReportRenderer()
REPORT_PREVIEW_CSP = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src 'none'; "
    "script-src 'none'; connect-src 'none'; frame-ancestors 'self'; base-uri 'none'; "
    "form-action 'none'"
)


class ReportExportRequest(BaseModel):
    format: ExportFormat
    role: str | None = None
    created_by: str = "api-user"


class ExportArtifactResponse(BaseModel):
    artifact_id: str
    report_id: str
    format: ExportFormat
    file_size_bytes: int
    content_hash: str
    created_at: datetime
    created_by: str
    row_count: int | None
    status: str
    snapshot_content_hash: str | None = None
    render_input_hash: str | None = None
    template_id: str | None = None
    template_version: str | None = None
    renderer_version: str | None = None
    artifact_sha256: str | None = None
    media_type: str | None = None
    byte_size: int | None = None
    artifact_rendered_at: datetime | None = None
    artifact_requested_by: str | None = None

    @classmethod
    def from_artifact(cls, artifact: ExportArtifact) -> "ExportArtifactResponse":
        return cls.model_validate(artifact.model_dump(exclude={"file_path"}))


@router.post("/generate", response_model=ReportJob, status_code=status.HTTP_202_ACCEPTED)
def generate_report(
    request: ReportRequest,
    background_tasks: BackgroundTasks,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ReportJob:
    secured_request = request.model_copy(
        update={
            "requested_by": principal.user_id,
            "requested_by_role": principal.role.value,
        }
    )
    job = container.report_service.create_job(secured_request)
    background_tasks.add_task(container.report_service.run_job, job.job_id)
    return job


@router.get("/jobs/{job_id}", response_model=ReportJob)
def get_report_job(
    job_id: str,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ReportJob:
    try:
        job = container.report_service.get_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report job not found") from exc
    try:
        _ACCESS_POLICY.require_job(principal, job)
    except ReportAccessDenied as exc:
        _audit_access_denied(container, principal, job.report_id or job_id, "report.job")
        raise HTTPException(status_code=403, detail="report job access denied") from exc
    return job


@router.post("/{report_id}/export", response_model=ExportArtifactResponse)
def export_report(
    report_id: str,
    request: ReportExportRequest,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ExportArtifactResponse:
    started = time.perf_counter()
    request_id = f"report-export-{uuid.uuid4()}"
    outbox = _require_outbox(container)
    try:
        snapshot = container.report_service.get_report(report_id)
    except KeyError as exc:
        _audit(
            outbox,
            request_id=request_id,
            report_id=report_id,
            export_format=request.format,
            outcome="error",
            reason="report_not_found",
            row_count=0,
            release_id=getattr(container, "release_id", None),
            started=started,
        )
        raise HTTPException(status_code=404, detail="report not found") from exc

    _audit_report_event(
        container,
        principal,
        report_id=report_id,
        action="report.export_requested",
        outcome="ok",
        reason=f"format:{request.format.value}",
        row_count=0,
        started=started,
        release_id=snapshot.release_id,
    )
    if request.format is ExportFormat.pdf and _ACCESS_POLICY.can_access_snapshot(
        principal, snapshot
    ):
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            request.format,
            "format_not_supported",
            started,
        )
        raise HTTPException(status_code=400, detail="PDF 暂不支持，敬请期待")

    artifact_id = f"report-export-{uuid.uuid4()}"
    if not _ACCESS_POLICY.can_access_snapshot(principal, snapshot):
        artifact = ExportArtifact(
            artifact_id=artifact_id,
            report_id=report_id,
            format=request.format,
            file_path="",
            file_size_bytes=0,
            content_hash=snapshot.content_hash,
            created_at=datetime.now(SHANGHAI),
            created_by=principal.user_id,
            row_count=None,
            status="denied",
            snapshot_content_hash=snapshot.content_hash,
            media_type=media_type_for(request.format),
            byte_size=0,
            artifact_requested_by=principal.user_id,
        )
        _save_artifact(container, artifact)
        _audit(
            outbox,
            request_id=request_id,
            report_id=report_id,
            export_format=request.format,
            outcome="denied",
            reason="ownership_mismatch",
            row_count=0,
            release_id=snapshot.release_id,
            started=started,
        )
        raise HTTPException(status_code=403, detail="当前角色无权导出该报告")

    renderer = ExportRenderer(
        max_rows=getattr(container, "report_export_max_rows", 100_000),
        max_file_size_bytes=getattr(
            container, "report_export_max_file_size_bytes", 25 * 1024 * 1024
        ),
        html_renderer=lambda _snapshot: _html_renderer(container).render(
            _render_service(container).build(snapshot),
            max_detail_rows=20,
        ),
    )
    try:
        rendered = renderer.render(snapshot, request.format)
        render_model = _render_service(container).build(snapshot)
    except UnsupportedExportFormat as exc:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            request.format,
            "format_not_supported",
            started,
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SnapshotHashMismatch as exc:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            request.format,
            "snapshot_hash_mismatch",
            started,
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ExportLimitExceeded as exc:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            request.format,
            "export_limit_exceeded",
            started,
        )
        raise HTTPException(status_code=413, detail=str(exc)) from exc

    export_dir = _export_dir(container)
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / f"{artifact_id}-{rendered.filename}"
    path.write_bytes(rendered.content)
    rendered_at = datetime.now(SHANGHAI)
    artifact = ExportArtifact(
        artifact_id=artifact_id,
        report_id=report_id,
        format=request.format,
        file_path=str(path),
        file_size_bytes=len(rendered.content),
        content_hash=snapshot.content_hash,
        created_at=rendered_at,
        created_by=principal.user_id,
        row_count=rendered.row_count,
        status="ready",
        snapshot_content_hash=snapshot.content_hash,
        render_input_hash=render_model.render_input_hash,
        template_id=render_model.template_id,
        template_version=render_model.template_version,
        renderer_version=render_model.renderer_version,
        artifact_sha256=hashlib.sha256(rendered.content).hexdigest(),
        media_type=rendered.media_type,
        byte_size=len(rendered.content),
        artifact_rendered_at=rendered_at,
        artifact_requested_by=principal.user_id,
    )
    _save_artifact(container, artifact)
    _audit(
        outbox,
        request_id=request_id,
        report_id=report_id,
        export_format=request.format,
        outcome="ok",
        reason="export_ready",
        row_count=rendered.row_count,
        release_id=snapshot.release_id,
        started=started,
    )
    return ExportArtifactResponse.from_artifact(artifact)


@router.get("/{report_id}/export/{artifact_id}/download")
def download_report_export(
    report_id: str,
    artifact_id: str,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> FileResponse:
    started = time.perf_counter()
    request_id = f"report-export-download-{uuid.uuid4()}"
    outbox = _require_outbox(container)
    try:
        snapshot = container.report_service.get_report(report_id)
    except KeyError as exc:
        _audit(
            outbox,
            request_id=request_id,
            report_id=report_id,
            export_format=ExportFormat.markdown,
            outcome="error",
            reason="report_not_found",
            row_count=0,
            release_id=getattr(container, "release_id", None),
            started=started,
        )
        raise HTTPException(status_code=404, detail="report not found") from exc
    artifact = _get_artifact(container, artifact_id)
    if artifact is None or artifact.report_id != report_id or artifact.status != "ready":
        _audit(
            outbox,
            request_id=request_id,
            report_id=report_id,
            export_format=artifact.format if artifact is not None else ExportFormat.markdown,
            outcome="error",
            reason="artifact_not_found",
            row_count=0,
            release_id=snapshot.release_id,
            started=started,
        )
        raise HTTPException(status_code=404, detail="export artifact not found")
    if not _ACCESS_POLICY.can_access_snapshot(principal, snapshot):
        _audit(
            outbox,
            request_id=request_id,
            report_id=report_id,
            export_format=artifact.format,
            outcome="denied",
            reason="ownership_mismatch",
            row_count=artifact.row_count or 0,
            release_id=snapshot.release_id,
            started=started,
        )
        raise HTTPException(status_code=403, detail="当前角色无权下载该报告")
    try:
        ExportRenderer().validate_snapshot(snapshot)
    except SnapshotHashMismatch as exc:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            artifact.format,
            "snapshot_hash_mismatch",
            started,
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if artifact.content_hash != snapshot.content_hash:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            artifact.format,
            "artifact_hash_mismatch",
            started,
        )
        raise HTTPException(status_code=409, detail="导出文件一致性校验失败")
    if artifact.snapshot_content_hash not in {None, snapshot.content_hash}:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            artifact.format,
            "artifact_snapshot_hash_mismatch",
            started,
        )
        raise HTTPException(status_code=409, detail="export snapshot hash mismatch")
    path = Path(artifact.file_path).resolve()
    export_dir = _export_dir(container).resolve()
    if export_dir not in path.parents or not path.is_file():
        _audit(
            outbox,
            request_id=request_id,
            report_id=report_id,
            export_format=artifact.format,
            outcome="error",
            reason="export_file_not_found",
            row_count=artifact.row_count or 0,
            release_id=snapshot.release_id,
            started=started,
        )
        raise HTTPException(status_code=404, detail="export file not found")
    if artifact.artifact_sha256 is not None and _file_sha256(path) != artifact.artifact_sha256:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            artifact.format,
            "artifact_file_hash_mismatch",
            started,
        )
        raise HTTPException(status_code=409, detail="export file hash mismatch")
    _audit(
        outbox,
        request_id=request_id,
        report_id=report_id,
        export_format=artifact.format,
        outcome="ok",
        reason="download_ready",
        row_count=artifact.row_count or 0,
        release_id=snapshot.release_id,
        started=started,
    )
    filename = path.name.removeprefix(f"{artifact.artifact_id}-")
    return FileResponse(
        path,
        media_type=media_type_for(artifact.format),
        filename=filename,
    )


@router.get("/{report_id}", response_model=ReportSnapshot)
def get_report(
    report_id: str,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ReportSnapshot:
    try:
        snapshot = container.report_service.get_report(report_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report not found") from exc
    try:
        _ACCESS_POLICY.require_snapshot(principal, snapshot)
    except ReportAccessDenied as exc:
        _audit_access_denied(container, principal, report_id, "report.detail")
        raise HTTPException(status_code=403, detail="report access denied") from exc
    return snapshot


@router.get("/{report_id}/preview", response_model=ReportPreviewModel)
def preview_report(
    report_id: str,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ReportPreviewModel:
    started = time.perf_counter()
    try:
        snapshot = container.report_service.get_report(report_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report not found") from exc
    try:
        _ACCESS_POLICY.require_snapshot(principal, snapshot)
    except ReportAccessDenied as exc:
        _audit_access_denied(container, principal, report_id, "report.preview")
        raise HTTPException(status_code=403, detail="report preview access denied") from exc
    preview = _render_service(container).preview(snapshot)
    _audit_report_event(
        container,
        principal,
        report_id=report_id,
        action="report.preview",
        outcome="ok",
        reason="preview_ready",
        row_count=len(preview.detail.preview_rows),
        started=started,
        release_id=snapshot.release_id,
    )
    return preview


@router.get("/{report_id}/preview.html", response_class=HTMLResponse)
def preview_report_html(
    report_id: str,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> HTMLResponse:
    started = time.perf_counter()
    try:
        snapshot = container.report_service.get_report(report_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report not found") from exc
    try:
        _ACCESS_POLICY.require_snapshot(principal, snapshot)
    except ReportAccessDenied as exc:
        _audit_access_denied(container, principal, report_id, "report.preview_html")
        raise HTTPException(status_code=403, detail="report preview access denied") from exc
    try:
        model = _render_service(container).build(snapshot)
        content = _html_renderer(container).render(model, max_detail_rows=20)
    except ReportRenderHashMismatch as exc:
        _audit_report_event(
            container,
            principal,
            report_id=report_id,
            action="report.hash_mismatch",
            outcome="error",
            reason="snapshot_hash_mismatch",
            row_count=0,
            started=started,
            release_id=snapshot.release_id,
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    _audit_report_event(
        container,
        principal,
        report_id=report_id,
        action="report.preview",
        outcome="ok",
        reason="preview_html_ready",
        row_count=min(model.detail.frozen_row_count, 20),
        started=started,
        release_id=snapshot.release_id,
    )
    return HTMLResponse(
        content=content,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": REPORT_PREVIEW_CSP,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )


@router.get("", response_model=list[ReportSnapshot])
def list_reports(
    report_type: str | None = Query(default=None),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> list[ReportSnapshot]:
    snapshots = container.report_service.list_reports(report_type)
    return _ACCESS_POLICY.filter_snapshots(principal, snapshots)


def _require_outbox(container):
    outbox = getattr(container, "outbox", None)
    if outbox is None:
        raise HTTPException(status_code=503, detail="report export audit outbox unavailable")
    return outbox


def _session_factory(container):
    sessions = getattr(container, "state_sessions", None)
    if sessions is not None:
        return sessions
    service = getattr(container, "report_service", None)
    store = getattr(service, "_store", None)
    sessions = getattr(store, "_sessions", None)
    if sessions is None:
        raise HTTPException(status_code=503, detail="report export store unavailable")
    return sessions


def _save_artifact(container, artifact: ExportArtifact) -> None:
    with _session_factory(container)() as session:
        session.add(
            ExportArtifactRow(
                artifact_id=artifact.artifact_id,
                report_id=artifact.report_id,
                format=artifact.format.value,
                file_path=artifact.file_path,
                file_size_bytes=artifact.file_size_bytes,
                content_hash=artifact.content_hash,
                created_at=artifact.created_at.isoformat(),
                created_by=artifact.created_by,
                row_count=artifact.row_count,
                status=artifact.status,
                snapshot_content_hash=artifact.snapshot_content_hash,
                render_input_hash=artifact.render_input_hash,
                template_id=artifact.template_id,
                template_version=artifact.template_version,
                renderer_version=artifact.renderer_version,
                artifact_sha256=artifact.artifact_sha256,
                media_type=artifact.media_type,
                byte_size=artifact.byte_size,
                artifact_rendered_at=(
                    artifact.artifact_rendered_at.isoformat()
                    if artifact.artifact_rendered_at is not None
                    else None
                ),
                artifact_requested_by=artifact.artifact_requested_by,
            )
        )
        session.commit()


def _get_artifact(container, artifact_id: str) -> ExportArtifact | None:
    with _session_factory(container)() as session:
        row = session.get(ExportArtifactRow, artifact_id)
        if row is None:
            return None
        return ExportArtifact(
            artifact_id=row.artifact_id,
            report_id=row.report_id,
            format=row.format,
            file_path=row.file_path,
            file_size_bytes=row.file_size_bytes,
            content_hash=row.content_hash,
            created_at=datetime.fromisoformat(row.created_at),
            created_by=row.created_by,
            row_count=row.row_count,
            status=row.status,
            snapshot_content_hash=row.snapshot_content_hash,
            render_input_hash=row.render_input_hash,
            template_id=row.template_id,
            template_version=row.template_version,
            renderer_version=row.renderer_version,
            artifact_sha256=row.artifact_sha256,
            media_type=row.media_type,
            byte_size=row.byte_size,
            artifact_rendered_at=(
                datetime.fromisoformat(row.artifact_rendered_at)
                if row.artifact_rendered_at is not None
                else None
            ),
            artifact_requested_by=row.artifact_requested_by,
        )


def _export_dir(container) -> Path:
    return Path(getattr(container, "report_export_dir", DEFAULT_EXPORT_DIR))


def _render_service(container) -> ReportRenderService:
    return getattr(container, "report_render_service", _DEFAULT_RENDER_SERVICE)


def _html_renderer(container) -> HtmlReportRenderer:
    return getattr(container, "report_html_renderer", _DEFAULT_HTML_RENDERER)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _audit_access_denied(
    container,
    principal: IdentityPrincipal,
    report_id: str,
    action: str,
) -> None:
    _audit_report_event(
        container,
        principal,
        report_id=report_id,
        action="report.access_denied",
        outcome="denied",
        reason=f"{action}:ownership_mismatch",
        row_count=0,
        started=time.perf_counter(),
        release_id=getattr(container, "release_id", None),
    )


def _audit_report_event(
    container,
    principal: IdentityPrincipal,
    *,
    report_id: str,
    action: str,
    outcome: str,
    reason: str,
    row_count: int,
    started: float,
    release_id: str | None,
) -> None:
    outbox = _require_outbox(container)
    record = AuditRecord(
        request_id=f"{action}-{uuid.uuid4()}",
        ts=datetime.now(SHANGHAI).isoformat(),
        db_slot="report_snapshot",
        query_id=report_id,
        release_id=release_id,
        query_type=action,
        slot_keys=["actor_id", principal.user_id, "actor_role", principal.role.value],
        row_count=row_count,
        outcome=outcome,
        reason=reason,
        latency_ms=max(0, int((time.perf_counter() - started) * 1000)),
    )
    outbox.enqueue("audit", record.model_dump(mode="json"))


def _audit_export_failure(
    outbox,
    request_id: str,
    snapshot: ReportSnapshot,
    export_format: ExportFormat,
    reason: str,
    started: float,
) -> None:
    _audit(
        outbox,
        request_id=request_id,
        report_id=snapshot.report_id,
        export_format=export_format,
        outcome="error",
        reason=reason,
        row_count=0,
        release_id=snapshot.release_id,
        started=started,
    )


def _audit(
    outbox,
    *,
    request_id: str,
    report_id: str,
    export_format: ExportFormat,
    outcome: str,
    reason: str,
    row_count: int,
    release_id: str | None,
    started: float,
) -> None:
    if outcome == "denied":
        action = "report.access_denied"
    elif "hash_mismatch" in reason:
        action = "report.hash_mismatch"
    elif reason == "export_ready":
        action = "report.export_ready"
    elif reason == "download_ready":
        action = "report.download"
    elif outcome == "error":
        action = "report.export_failed"
    else:
        action = f"report.export:{export_format.value}"
    record = AuditRecord(
        request_id=request_id,
        ts=datetime.now(SHANGHAI).isoformat(),
        db_slot="report_snapshot",
        query_id=report_id,
        release_id=release_id,
        query_type=action,
        slot_keys=["workspace_mode", "report_id", "export_format"],
        row_count=row_count,
        outcome=outcome,
        reason=reason,
        latency_ms=max(0, int((time.perf_counter() - started) * 1000)),
    )
    outbox.enqueue("audit", record.model_dump(mode="json"))
