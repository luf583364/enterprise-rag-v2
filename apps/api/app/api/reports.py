"""REST polling API for on-demand report jobs and immutable snapshots."""

from __future__ import annotations

import hashlib
import os
import re
import time
import uuid
from collections import defaultdict
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path
from threading import Lock
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.auth import (
    get_authorization_context_or_api_key,
    require_authenticated_or_api_key,
    require_session_capability,
)
from app.application.bootstrap.container import Container, get_container
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.reporting.goal_report_artifact_service import (
    GoalReportArtifactDenied,
    GoalReportArtifactUnavailable,
)
from app.domain.reporting.goal_report_artifact import GoalReportHtmlArtifactRefV1
from app.domain.reporting.interaction_task_v1 import (
    ReportInteractionStateV1 as ReportInteractionStateResponse,
)
from app.application.access.report_access_policy import ReportAccessDenied, ReportAccessPolicy
from app.application.access.report_artifact_scope_authorizer import (
    ReportArtifactScopeAuthorizer,
    ReportArtifactScopeDenied,
)
from app.application.reporting.report_render_service import ReportRenderService
from app.application.delivery.report_render_model_builder import ReportRenderHashMismatch
from app.domain.identity.models import IdentityPrincipal
from app.domain.authorization.capabilities import AUDIT_READ_CAPABILITY
from app.domain.observability.models import AuditRecord
from app.domain.reporting.export_renderer import (
    ExportArtifact,
    ExportFormat,
    ExportLimitExceeded,
    ExportRenderer,
    RenderedExport,
    SnapshotHashMismatch,
    UnsupportedExportFormat,
    media_type_for,
)
from app.domain.reporting.snapshot_v3 import (
    HistoricalReportSnapshotV3AuthorizationV1,
    ReportSnapshotV3,
)
from app.domain.reporting.snapshot_v4 import ReportSnapshotSummaryV4, ReportSnapshotV4
from app.domain.reporting.integrity import ReportSnapshotIntegrityError
from app.infrastructure.reporting.business_csv_renderer import render_business_csv
from app.domain.reporting.render_model import ReportPreviewModel
from app.domain.reporting.snapshot import ReportJob, ReportRequest, ReportSnapshot
from app.infrastructure.persistence.tables import ExportArtifactRow, OutboxRow
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.pdf_renderer import PdfRenderError
from app.infrastructure.reporting.xlsx_renderer import (
    XlsxRenderLimitExceeded,
    XlsxReportRenderer,
)
from app.schemas.reports import (
    ReportArchiveRequest,
    ReportArchiveResponse,
    ReportCenterGroup,
    ReportCenterPage,
    ReportCenterVersion,
    ReportExportJobListResponse,
    ReportExportJobResponse,
    HistoricalAnalysisListResponse,
    HistoricalAnalysisOutputRefResponse,
    HistoricalAnalysisSummaryResponse,
    ReportRequestRecoveryResponse,
)


class _VisibleReportVersion(ReportCenterVersion):
    """Internal integrity field omitted by the public parent response model."""

    content_hash: str


router = APIRouter(prefix="/api/reports", tags=["reports"])
SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")
DEFAULT_EXPORT_DIR = Path(__file__).resolve().parents[2] / "data" / "report_exports"
_ACCESS_POLICY = ReportAccessPolicy()
_DEFAULT_RENDER_SERVICE = ReportRenderService()
_DEFAULT_HTML_RENDERER = HtmlReportRenderer()
require_report_read = require_session_capability("report.read")
require_report_generate = require_session_capability("report.generate")
require_report_export = require_session_capability("report.export")
REPORT_INTEGRITY_ERROR_CODE = "REPORT_SNAPSHOT_INTEGRITY_FAILED"
REPORT_INTEGRITY_ERROR_MESSAGE = "报告完整性校验失败，当前不可查看或导出"
REPORT_INTEGRITY_FAILURE_COUNT_HEADER = "X-Report-Integrity-Failure-Count"
_INTEGRITY_AUDIT_LOCK = Lock()
REPORT_PREVIEW_CSP = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src 'none'; "
    "script-src 'none'; connect-src 'none'; frame-ancestors 'self'; base-uri 'none'; "
    "form-action 'none'"
)


def _read_goal_artifact(container, actor, report_snapshot_id, *, action, format="html"):
    started = time.perf_counter()
    service = getattr(container, "report_service", None)
    if service is None:
        raise HTTPException(503, detail="GOAL_REPORT_ARTIFACT_UNAVAILABLE")
    try:
        stored = service.read_goal_report_html(
            report_snapshot_id, actor, action=action, format=format
        )
    except GoalReportArtifactUnavailable as exc:
        raise HTTPException(503, detail=str(exc)) from None
    except (GoalReportArtifactDenied, KeyError):
        _audit_report_event(
            container,
            actor,
            report_id=report_snapshot_id,
            action=action,
            outcome="denied",
            reason="GOAL_REPORT_CURRENT_SCOPE_DENIED",
            row_count=0,
            started=started,
            release_id=getattr(container, "release_id", None),
        )
        raise HTTPException(404, detail="GOAL_REPORT_NOT_AVAILABLE") from None
    except ReportSnapshotIntegrityError:
        _audit_report_event(
            container,
            actor,
            report_id=report_snapshot_id,
            action=action,
            outcome="error",
            reason=REPORT_INTEGRITY_ERROR_CODE,
            row_count=0,
            started=started,
            release_id=getattr(container, "release_id", None),
        )
        raise HTTPException(409, detail=REPORT_INTEGRITY_ERROR_CODE) from None
    _audit_report_event(
        container,
        actor,
        report_id=report_snapshot_id,
        action=action,
        outcome="ok",
        reason="GOAL_REPORT_HTML_READY",
        row_count=0,
        started=started,
        release_id=stored.snapshot.input.composite.grant.release_id,
    )
    return stored


@router.get("/goal-artifacts/{report_snapshot_id}", response_model=GoalReportHtmlArtifactRefV1)
def get_goal_report_artifact(
    report_snapshot_id: str,
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
):
    return _read_goal_artifact(container, actor, report_snapshot_id, action="report.read").artifact


@router.get("/goal-artifacts/{report_snapshot_id}/preview")
def preview_goal_report_artifact(
    report_snapshot_id: str,
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
):
    stored = _read_goal_artifact(container, actor, report_snapshot_id, action="report.preview")
    return HTMLResponse(
        stored.canonical_html,
        headers={
            "Content-Security-Policy": REPORT_PREVIEW_CSP,
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/goal-artifacts/{report_snapshot_id}/export")
def export_goal_report_artifact(
    report_snapshot_id: str,
    format: str = Query(default="html"),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_export),
):
    stored = _read_goal_artifact(
        container, actor, report_snapshot_id, action="report.export", format=format
    )
    return Response(
        stored.canonical_html,
        media_type="text/html",
        headers={
            "Content-Disposition": f'attachment; filename="{stored.artifact.report_snapshot_id}.html"',
            "Content-Security-Policy": REPORT_PREVIEW_CSP,
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/analysis-outputs", response_model=HistoricalAnalysisListResponse)
def list_historical_analysis_outputs(
    limit: int = Query(default=50, ge=1, le=100),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_generate),
) -> HistoricalAnalysisListResponse:
    """List exact historical Analysis refs that remain authorized for this actor."""

    service = getattr(container, "historical_analysis_access_service", None)
    enabled = bool(getattr(container, "governed_standard_reports_v1_enabled", False))
    if service is None or not enabled:
        return HistoricalAnalysisListResponse(items=())
    summaries = service.list_authorized(
        actor=actor,
        limit=limit,
    )
    return HistoricalAnalysisListResponse(
        items=tuple(
            HistoricalAnalysisSummaryResponse(
                analysis_output_ref=HistoricalAnalysisOutputRefResponse(
                    artifact_id=item.analysis_output_id,
                    artifact_schema_version=item.artifact_schema_version,
                    revision=item.revision,
                    artifact_hash=item.artifact_hash,
                ),
                metric_ids=item.metric_ids,
                dimension_ids=item.dimension_ids,
                outcome=item.outcome,
                limitation_codes=item.limitation_codes,
                data_as_of=item.data_as_of,
                produced_at=item.produced_at,
            )
            for item in summaries
        )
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
    error_message: str | None = None

    @classmethod
    def from_artifact(cls, artifact: ExportArtifact) -> "ExportArtifactResponse":
        return cls.model_validate(artifact.model_dump(exclude={"file_path", "idempotency_key"}))


class PdfRendererHealthResponse(BaseModel):
    enabled: bool
    ready: bool
    code: str
    message: str


@router.post("/generate", response_model=ReportJob, status_code=status.HTTP_202_ACCEPTED)
def generate_report(
    request: ReportRequest,
    background_tasks: BackgroundTasks,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    actor: AuthorizationContext = Depends(get_authorization_context_or_api_key),
) -> ReportJob:
    secured_request = request.model_copy(
        update={
            "requested_by": actor.actor_id,
            # Historical snapshot metadata remains API-compatible only.  It is
            # never consulted by ReportAccessPolicy.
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
    actor: AuthorizationContext = Depends(require_report_read),
) -> ReportJob:
    try:
        job = container.report_service.get_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report job not found") from exc
    try:
        _ACCESS_POLICY.require_job(actor, job)
    except ReportAccessDenied as exc:
        _audit_access_denied(container, actor, job.report_id or job_id, "report.job")
        raise HTTPException(status_code=403, detail="report job access denied") from exc
    return job


@router.get("/pdf/health", response_model=PdfRendererHealthResponse)
def get_pdf_renderer_health(
    container: Container = Depends(get_container),
    _actor: AuthorizationContext = Depends(require_report_export),
) -> PdfRendererHealthResponse:
    enabled = bool(getattr(container, "report_pdf_enabled", False))
    renderer = getattr(container, "report_pdf_renderer", None)
    if renderer is None or not hasattr(renderer, "health_check"):
        return PdfRendererHealthResponse(
            enabled=enabled,
            ready=False,
            code="renderer_missing",
            message="PDF 渲染器未配置",
        )
    health = renderer.health_check()
    return PdfRendererHealthResponse(
        enabled=enabled,
        ready=enabled and health.ready,
        code=health.code if enabled else "feature_disabled",
        message=health.message if enabled else "PDF 导出功能未启用",
    )


@router.post("/{report_id}/export", response_model=ExportArtifactResponse)
def export_report(
    report_id: str,
    request: ReportExportRequest,
    background_tasks: BackgroundTasks,
    response: Response,
    revision: int | None = Query(default=None, ge=1),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_export),
) -> ExportArtifactResponse:
    started = time.perf_counter()
    request_id = f"report-export-{uuid.uuid4()}"
    outbox = _require_outbox(container)
    snapshot = _load_authorized_report(
        container,
        actor,
        report_id,
        action="report.export",
        revision=revision,
    )

    _audit_report_event(
        container,
        actor,
        report_id=report_id,
        action="report.export_requested",
        outcome="ok",
        reason=f"format:{request.format.value}",
        row_count=0,
        started=started,
        release_id=_snapshot_release_id(snapshot),
    )
    artifact_id = f"report-export-{uuid.uuid4()}"

    if isinstance(snapshot, ReportSnapshotV4):
        return _queue_v4_export(
            container=container,
            actor=actor,
            snapshot=snapshot,
            export_format=request.format,
            artifact_id=artifact_id,
            background_tasks=background_tasks,
            response=response,
        )

    if request.format is ExportFormat.pdf:
        if not bool(getattr(container, "report_pdf_enabled", False)):
            _audit_export_failure(
                outbox,
                request_id,
                snapshot,
                request.format,
                "pdf_feature_disabled",
                started,
            )
            raise HTTPException(status_code=400, detail="PDF 导出未启用")
        try:
            render_model = _render_service(container).build(snapshot)
        except ReportRenderHashMismatch:
            _audit_export_failure(
                outbox,
                request_id,
                snapshot,
                request.format,
                "snapshot_hash_mismatch",
                started,
            )
            _raise_integrity_failed()
        idempotency_key = _pdf_idempotency_key(report_id, render_model.render_input_hash)
        existing = _find_artifact_by_idempotency(container, idempotency_key)
        if existing is not None and existing.status == "ready":
            if _artifact_file_is_valid(container, existing):
                _audit(
                    outbox,
                    request_id=request_id,
                    report_id=report_id,
                    export_format=request.format,
                    outcome="ok",
                    reason="idempotent_ready_reuse",
                    row_count=existing.row_count or 0,
                    release_id=_snapshot_release_id(snapshot),
                    started=started,
                )
                return ExportArtifactResponse.from_artifact(existing)
            existing = existing.model_copy(
                update={
                    "status": "failed",
                    "file_path": "",
                    "file_size_bytes": 0,
                    "byte_size": 0,
                    "artifact_sha256": None,
                    "error_message": "PDF 文件不可用，请重新生成",
                }
            )
            _save_artifact(container, existing)
        if existing is not None and existing.status in {"queued", "running"}:
            response.status_code = status.HTTP_202_ACCEPTED
            return ExportArtifactResponse.from_artifact(existing)

        queued_at = datetime.now(SHANGHAI)
        artifact = ExportArtifact(
            artifact_id=existing.artifact_id if existing is not None else artifact_id,
            report_id=report_id,
            format=ExportFormat.pdf,
            file_path="",
            file_size_bytes=0,
            content_hash=snapshot.content_hash,
            created_at=existing.created_at if existing is not None else queued_at,
            created_by=actor.actor_id,
            row_count=render_model.detail.frozen_row_count,
            status="queued",
            snapshot_content_hash=snapshot.content_hash,
            render_input_hash=render_model.render_input_hash,
            template_id=render_model.template_id,
            template_version=render_model.template_version,
            renderer_version=render_model.renderer_version,
            media_type=media_type_for(ExportFormat.pdf),
            byte_size=0,
            artifact_requested_by=actor.actor_id,
            idempotency_key=idempotency_key,
            error_message=None,
        )
        if not _save_artifact(container, artifact):
            winner = _find_artifact_by_idempotency(container, idempotency_key)
            if winner is None:
                raise HTTPException(status_code=409, detail="PDF 导出任务并发创建失败，请重试")
            response.status_code = (
                status.HTTP_200_OK if winner.status == "ready" else status.HTTP_202_ACCEPTED
            )
            return ExportArtifactResponse.from_artifact(winner)
        _audit(
            outbox,
            request_id=request_id,
            report_id=report_id,
            export_format=request.format,
            outcome="ok",
            reason="export_queued",
            row_count=artifact.row_count or 0,
            release_id=_snapshot_release_id(snapshot),
            started=started,
        )
        background_tasks.add_task(
            _run_pdf_export,
            container,
            artifact.artifact_id,
            snapshot.report_id,
        )
        response.status_code = status.HTTP_202_ACCEPTED
        return ExportArtifactResponse.from_artifact(artifact)

    try:
        render_model = _render_service(container).build(snapshot)
        xlsx_renderer = XlsxReportRenderer(
            max_rows=getattr(container, "report_export_max_rows", 100_000),
            max_cells=getattr(container, "report_export_max_cells", 1_000_000),
        )

        def render_business_xlsx(_snapshot: ReportSnapshot) -> bytes:
            try:
                return xlsx_renderer.render(render_model)
            except XlsxRenderLimitExceeded as exc:
                raise ExportLimitExceeded(str(exc)) from exc

        renderer = ExportRenderer(
            max_rows=getattr(container, "report_export_max_rows", 100_000),
            max_file_size_bytes=getattr(
                container, "report_export_max_file_size_bytes", 25 * 1024 * 1024
            ),
            html_renderer=lambda _snapshot: _html_renderer(container).render(
                render_model,
                max_detail_rows=20,
            ),
            xlsx_renderer=render_business_xlsx,
            xlsx_row_counter=lambda _snapshot: xlsx_renderer.business_row_count(render_model),
        )
        rendered = (
            _render_v3_export(snapshot, request.format, render_model, container)
            if isinstance(snapshot, ReportSnapshotV3)
            else renderer.render(snapshot, request.format)
        )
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
    except SnapshotHashMismatch:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            request.format,
            "snapshot_hash_mismatch",
            started,
        )
        _raise_integrity_failed()
    except ReportRenderHashMismatch:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            request.format,
            "snapshot_hash_mismatch",
            started,
        )
        _raise_integrity_failed()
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
        created_by=actor.actor_id,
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
        artifact_requested_by=actor.actor_id,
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
        release_id=_snapshot_release_id(snapshot),
        started=started,
    )
    return ExportArtifactResponse.from_artifact(artifact)


@router.get("/{report_id}/export/{artifact_id}", response_model=ExportArtifactResponse)
def get_report_export_status(
    report_id: str,
    artifact_id: str,
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_export),
) -> ExportArtifactResponse:
    _load_authorized_report(
        container,
        actor,
        report_id,
        action="report.export_status",
    )
    artifact = _get_artifact(container, artifact_id)
    if artifact is None or artifact.report_id != report_id:
        raise HTTPException(status_code=404, detail="export artifact not found")
    _load_authorized_report(
        container,
        actor,
        report_id,
        action="report.export_status",
        revision=_artifact_report_revision(container, artifact),
    )
    return ExportArtifactResponse.from_artifact(artifact)


@router.get("/{report_id}/export/{artifact_id}/download")
def download_report_export(
    report_id: str,
    artifact_id: str,
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_export),
) -> FileResponse:
    started = time.perf_counter()
    request_id = f"report-export-download-{uuid.uuid4()}"
    outbox = _require_outbox(container)
    _load_authorized_report(
        container,
        actor,
        report_id,
        action="report.download",
    )
    artifact = _get_artifact(container, artifact_id)
    if artifact is None or artifact.report_id != report_id:
        raise HTTPException(status_code=404, detail="export artifact not found")
    snapshot = _load_authorized_report(
        container,
        actor,
        report_id,
        action="report.download",
        revision=_artifact_report_revision(container, artifact),
    )
    if artifact.status != "ready":
        _audit(
            outbox,
            request_id=request_id,
            report_id=report_id,
            export_format=artifact.format if artifact is not None else ExportFormat.markdown,
            outcome="error",
            reason="artifact_not_found",
            row_count=0,
            release_id=_snapshot_release_id(snapshot),
            started=started,
        )
        raise HTTPException(status_code=404, detail="export artifact not found")
    try:
        if isinstance(snapshot, ReportSnapshotV4):
            ReportSnapshotV4.model_validate(snapshot.model_dump())
        elif isinstance(snapshot, ReportSnapshotV3):
            type(snapshot).model_validate(snapshot.model_dump())
        else:
            ExportRenderer().validate_snapshot(snapshot)
    except SnapshotHashMismatch:
        _audit_export_failure(
            outbox,
            request_id,
            snapshot,
            artifact.format,
            "snapshot_hash_mismatch",
            started,
        )
        _raise_integrity_failed()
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
            release_id=_snapshot_release_id(snapshot),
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
        release_id=_snapshot_release_id(snapshot),
        started=started,
    )
    filename = path.name.removeprefix(f"{artifact.artifact_id}-")
    return FileResponse(
        path,
        media_type=media_type_for(artifact.format),
        filename=filename,
    )


@router.get("/center", response_model=ReportCenterPage)
def list_report_center(
    response: Response,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    family: str | None = Query(default=None),
    granularity: str | None = Query(default=None),
    period_mode: str | None = Query(default=None),
    period_start_from: date | None = Query(default=None),
    period_start_to: date | None = Query(default=None),
    report_status: str | None = Query(default=None, alias="status"),
    owner: str | None = Query(default=None),
    archived: bool | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
) -> ReportCenterPage:
    result = _report_center_page(
        container,
        actor,
        page=page,
        page_size=page_size,
        family=family,
        granularity=granularity,
        period_mode=period_mode,
        period_start_from=period_start_from,
        period_start_to=period_start_to,
        report_status=report_status,
        owner=owner,
        archived=archived,
        q=q,
    )
    if result.integrity_failure_count is not None:
        response.headers[REPORT_INTEGRITY_FAILURE_COUNT_HEADER] = str(
            result.integrity_failure_count
        )
    return result


@router.get("/export-jobs", response_model=ReportExportJobListResponse)
def list_report_export_jobs(
    report_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_export),
) -> ReportExportJobListResponse:
    visible = _visible_report_versions(container, actor, action="report.export_jobs")
    visible_by_hash = {item.content_hash: item for item in visible}
    visible_ids = {item.report_id for item in visible}
    if report_id is not None:
        visible_ids &= {report_id}
    artifacts = _list_artifacts(container, tuple(sorted(visible_ids)))
    return ReportExportJobListResponse(
        items=tuple(
            _export_job_response(
                artifact, visible_by_hash.get(artifact.snapshot_content_hash or "")
            )
            for artifact in artifacts
            if artifact.snapshot_content_hash in visible_by_hash
        )
    )


@router.get("/by-request/{request_id}", response_model=ReportRequestRecoveryResponse)
def recover_report_by_request(
    request_id: str,
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
) -> ReportRequestRecoveryResponse:
    snapshot = container.report_service.get_snapshot_v4_by_request_id(
        request_id,
        actor_id=actor.actor_id,
    )
    if snapshot is None:
        raise HTTPException(status_code=404, detail="report request not found")
    try:
        _ACCESS_POLICY.require_snapshot(actor, snapshot)
        _report_scope_authorizer(container).require_current_scope(
            actor=actor,
            snapshot=snapshot,
            action="report.recover",
        )
    except (ReportAccessDenied, ReportArtifactScopeDenied) as exc:
        raise HTTPException(status_code=403, detail="report request access denied") from exc
    return ReportRequestRecoveryResponse(
        request_id=request_id,
        report_id=snapshot.report_snapshot_id,
        revision=snapshot.revision,
        secure_report_path=(
            f"/api/reports/{quote(snapshot.report_snapshot_id, safe='')}/preview.html"
            f"?revision={snapshot.revision}"
        ),
    )


def _require_report_interaction(container):
    if not getattr(container, "sales_report_interaction_v1_enabled", False):
        raise HTTPException(status_code=404, detail="report interaction unavailable")


@router.get("/tasks/by-request/{request_id}", response_model=ReportInteractionStateResponse)
def get_report_interaction_state(
    request_id: str,
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
):
    _require_report_interaction(container)
    task = container.report_service.get_interaction_task(request_id, actor_id=actor.actor_id)
    if task is None:
        raise HTTPException(status_code=404, detail="report task not found")
    response = ReportInteractionStateResponse(
        **task.model_dump(
            exclude={"schema_version", "actor_id", "session_id", "created_at", "attempt"}
        )
    )
    coordinator = getattr(container, "governed_standard_report_coordinator", None)
    if coordinator is not None and task.analysis_ready and task.state in {"rendering", "failed"}:
        try:
            snapshot = coordinator.pending_artifact_snapshot(request_id, actor_id=actor.actor_id)
            _ACCESS_POLICY.require_snapshot(actor, snapshot)
            _report_scope_authorizer(container).require_current_scope(
                actor=actor, snapshot=snapshot, action="report.summary_recover"
            )
            response = response.model_copy(
                update={
                    "summary_view": coordinator.pending_artifact_view(
                        request_id, actor_id=actor.actor_id
                    )
                }
            )
        except KeyError:
            pass
        except (ReportAccessDenied, ReportArtifactScopeDenied) as exc:
            raise HTTPException(status_code=403, detail="report summary access denied") from exc
    return response


@router.get("/tasks", response_model=list[ReportInteractionStateResponse])
def list_report_interaction_states(
    session_id: str = Query(min_length=1, max_length=128),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
):
    _require_report_interaction(container)
    return [
        ReportInteractionStateResponse(
            **task.model_dump(
                exclude={"schema_version", "actor_id", "session_id", "created_at", "attempt"}
            )
        )
        for task in container.report_service.list_interaction_tasks(
            session_id=session_id, actor_id=actor.actor_id
        )
    ]


@router.post("/tasks/by-request/{request_id}/cancel", response_model=ReportInteractionStateResponse)
def cancel_report_interaction(
    request_id: str,
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
):
    _require_report_interaction(container)
    _require_outbox(container)
    task = container.report_service.cancel_interaction_task(request_id, actor_id=actor.actor_id)
    if task is None:
        raise HTTPException(status_code=404, detail="report task not found")
    _audit_report_event(
        container,
        actor,
        report_id=request_id,
        action="report.task_cancel",
        outcome="ok",
        reason=task.state,
        row_count=0,
        started=time.perf_counter(),
        release_id=getattr(container, "release_id", None),
    )
    return ReportInteractionStateResponse(
        **task.model_dump(
            exclude={"schema_version", "actor_id", "session_id", "created_at", "attempt"}
        )
    )


@router.post("/tasks/by-request/{request_id}/retry", response_model=ReportRequestRecoveryResponse)
async def retry_report_interaction(
    request_id: str,
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_export),
):
    _require_report_interaction(container)
    _require_outbox(container)
    existing = container.report_service.get_snapshot_v4_by_request_id(
        request_id, actor_id=actor.actor_id
    )
    if existing is not None:
        return recover_report_by_request(request_id, container, actor)
    coordinator = getattr(container, "governed_standard_report_coordinator", None)
    if coordinator is None:
        raise HTTPException(status_code=409, detail="report artifact retry unavailable")
    try:
        snapshot = coordinator.pending_artifact_snapshot(request_id, actor_id=actor.actor_id)
        _ACCESS_POLICY.require_snapshot(actor, snapshot)
        _report_scope_authorizer(container).require_current_scope(
            actor=actor, snapshot=snapshot, action="report.retry"
        )
        await coordinator.retry_artifact(request_id, actor_id=actor.actor_id)
    except (ReportAccessDenied, ReportArtifactScopeDenied) as exc:
        raise HTTPException(status_code=403, detail="report retry access denied") from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=409, detail="原核验结果已无法复用，请重新发起分析。"
        ) from exc
    _audit_report_event(
        container,
        actor,
        report_id=request_id,
        action="report.task_retry",
        outcome="ok",
        reason="verified_snapshot_reused",
        row_count=0,
        started=time.perf_counter(),
        release_id=getattr(container, "release_id", None),
    )
    return recover_report_by_request(request_id, container, actor)


@router.post("/{report_id}/archive", response_model=ReportArchiveResponse)
def set_report_archive_state(
    report_id: str,
    request: ReportArchiveRequest,
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_export),
) -> ReportArchiveResponse:
    snapshot = _load_authorized_report(
        container,
        actor,
        report_id,
        action="report.archive" if request.archived else "report.unarchive",
    )
    if not isinstance(snapshot, ReportSnapshotV4):
        raise HTTPException(status_code=409, detail="legacy reports are read-only")
    try:
        container.report_service.set_snapshot_v4_archived(
            report_id,
            actor_id=actor.actor_id,
            archived=request.archived,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report not found") from exc
    return ReportArchiveResponse(report_id=report_id, archived=request.archived)


@router.get(
    "/{report_id}",
    response_model=(
        ReportSnapshot
        | HistoricalReportSnapshotV3AuthorizationV1
        | ReportSnapshotV3
        | ReportSnapshotSummaryV4
    ),
)
def get_report(
    report_id: str,
    revision: int | None = Query(default=None, ge=1),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
) -> ReportSnapshot | ReportSnapshotV3 | ReportSnapshotSummaryV4:
    snapshot = _load_authorized_report(
        container, actor, report_id, action="report.detail", revision=revision
    )
    return snapshot.to_summary() if isinstance(snapshot, ReportSnapshotV4) else snapshot


@router.get("/{report_id}/preview", response_model=ReportPreviewModel)
def preview_report(
    report_id: str,
    revision: int | None = Query(default=None, ge=1),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
) -> ReportPreviewModel:
    started = time.perf_counter()
    snapshot = _load_authorized_report(
        container, actor, report_id, action="report.preview", revision=revision
    )
    preview = _render_service(container).preview(snapshot)
    _audit_report_event(
        container,
        actor,
        report_id=report_id,
        action="report.preview",
        outcome="ok",
        reason="preview_ready",
        row_count=len(preview.detail.preview_rows),
        started=started,
        release_id=_snapshot_release_id(snapshot),
    )
    return preview


@router.get("/{report_id}/preview.html", response_class=HTMLResponse)
def preview_report_html(
    report_id: str,
    revision: int | None = Query(default=None, ge=1),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
) -> HTMLResponse:
    started = time.perf_counter()
    snapshot = _load_authorized_report(
        container,
        actor,
        report_id,
        action="report.preview_html",
        revision=revision,
    )
    try:
        if isinstance(snapshot, ReportSnapshotV4):
            content = container.report_service.get_snapshot_v4_canonical_html(
                snapshot.report_snapshot_id,
                revision=snapshot.revision,
            )
            model = _render_service(container).restore_v4(snapshot)
        else:
            model = _render_service(container).build(snapshot)
            content = _html_renderer(container).render(model, max_detail_rows=20)
    except ReportRenderHashMismatch:
        _audit_report_event(
            container,
            actor,
            report_id=report_id,
            action="report.hash_mismatch",
            outcome="error",
            reason="snapshot_hash_mismatch",
            row_count=0,
            started=started,
            release_id=_snapshot_release_id(snapshot),
        )
        _raise_integrity_failed()
    _audit_report_event(
        container,
        actor,
        report_id=report_id,
        action="report.preview",
        outcome="ok",
        reason="preview_html_ready",
        row_count=min(model.detail.frozen_row_count, 20),
        started=started,
        release_id=_snapshot_release_id(snapshot),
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


@router.get(
    "",
    response_model=list[
        ReportSnapshot
        | HistoricalReportSnapshotV3AuthorizationV1
        | ReportSnapshotV3
        | ReportSnapshotSummaryV4
    ],
)
def list_reports(
    response: Response,
    report_type: str | None = Query(default=None),
    container: Container = Depends(get_container),
    actor: AuthorizationContext = Depends(require_report_read),
) -> list[
    ReportSnapshot
    | HistoricalReportSnapshotV3AuthorizationV1
    | ReportSnapshotV3
    | ReportSnapshotSummaryV4
]:
    metadata = _ACCESS_POLICY.filter_metadata(
        actor,
        container.report_service.list_report_metadata(report_type),
    )
    results = container.report_service.list_report_results(
        tuple(item.report_id for item in metadata)
    )
    failures = [item.failure for item in results if item.failure is not None]
    for failure in failures:
        _audit_integrity_failure_once(container, actor, failure)
    if actor.has_capability(AUDIT_READ_CAPABILITY):
        response.headers[REPORT_INTEGRITY_FAILURE_COUNT_HEADER] = str(len(failures))
    visible = []
    for item in results:
        snapshot = item.snapshot
        if snapshot is None:
            continue
        if isinstance(snapshot, ReportSnapshotV4):
            try:
                _report_scope_authorizer(container).require_current_scope(
                    actor=actor,
                    snapshot=snapshot,
                    action="report.list",
                )
            except ReportArtifactScopeDenied:
                continue
        visible.append(
            snapshot.to_summary() if isinstance(snapshot, ReportSnapshotV4) else snapshot
        )
    return visible


def _report_center_page(
    container,
    actor: AuthorizationContext,
    *,
    page: int,
    page_size: int,
    family: str | None,
    granularity: str | None,
    period_mode: str | None,
    period_start_from: date | None,
    period_start_to: date | None,
    report_status: str | None,
    owner: str | None,
    archived: bool | None,
    q: str | None,
) -> ReportCenterPage:
    versions = _visible_report_versions(container, actor, action="report.list")
    needle = (q or "").strip().casefold()
    filtered = [
        item
        for item in versions
        if (family is None or item.report_family == family)
        and (granularity is None or item.granularity == granularity)
        and (period_mode is None or item.period_mode == period_mode)
        and (period_start_from is None or item.period_start.date() >= period_start_from)
        and (period_start_to is None or item.period_start.date() <= period_start_to)
        and (report_status is None or item.status == report_status)
        and (owner is None or item.created_by == owner)
        and (archived is None or item.is_archived is archived)
        and (
            not needle
            or needle in item.title.casefold()
            or needle in item.period_label.casefold()
            or needle in item.report_profile_id.casefold()
        )
    ]
    grouped: dict[str, list[_VisibleReportVersion]] = defaultdict(list)
    for item in filtered:
        grouped[_report_group_key(item)].append(item)
    groups = []
    for key, history in grouped.items():
        history.sort(key=lambda item: (item.revision, item.created_at), reverse=True)
        latest = next((item for item in history if item.is_latest), history[0])
        groups.append(
            ReportCenterGroup(
                group_key=key,
                definition_id=latest.definition_id,
                report_family=latest.report_family,
                title=latest.title,
                granularity=latest.granularity,
                period_mode=latest.period_mode,
                period_label=latest.period_label,
                period_start=latest.period_start,
                period_end_exclusive=latest.period_end_exclusive,
                latest=latest,
                versions=tuple(history),
            )
        )
    groups.sort(
        key=lambda item: (item.period_start, item.latest.revision, item.latest.created_at),
        reverse=True,
    )
    total_groups = len(groups)
    offset = (page - 1) * page_size
    failures = _authorized_integrity_failure_count(container, actor)
    return ReportCenterPage(
        items=tuple(groups[offset : offset + page_size]),
        page=page,
        page_size=page_size,
        total_groups=total_groups,
        total_versions=len(filtered),
        integrity_failure_count=(failures if actor.has_capability(AUDIT_READ_CAPABILITY) else None),
    )


def _visible_report_versions(
    container,
    actor: AuthorizationContext,
    *,
    action: str,
) -> list[_VisibleReportVersion]:
    metadata = _ACCESS_POLICY.filter_metadata(
        actor,
        container.report_service.list_report_metadata(),
    )
    results = container.report_service.list_report_results(
        tuple(item.report_id for item in metadata)
    )
    metadata_by_version = {(item.report_id, item.revision): item for item in metadata}
    visible: list[_VisibleReportVersion] = []
    for result in results:
        if result.failure is not None:
            _audit_integrity_failure_once(container, actor, result.failure)
            continue
        snapshot = result.snapshot
        if snapshot is None:
            continue
        revision = snapshot.revision if isinstance(snapshot, ReportSnapshotV4) else None
        item_metadata = metadata_by_version.get(
            (result.metadata.report_id, revision), result.metadata
        )
        if isinstance(snapshot, ReportSnapshotV4):
            try:
                _report_scope_authorizer(container).require_current_scope(
                    actor=actor,
                    snapshot=snapshot,
                    action=action,
                )
            except ReportArtifactScopeDenied:
                continue
        visible.append(_report_center_version(snapshot, item_metadata))
    return visible


def _report_center_version(snapshot, metadata) -> _VisibleReportVersion:
    if isinstance(snapshot, ReportSnapshotV4):
        period = snapshot.reporting_period
        profile = snapshot.report_profile_ref
        return _VisibleReportVersion(
            report_id=snapshot.report_snapshot_id,
            revision=snapshot.revision,
            schema_version=snapshot.schema_version,
            definition_id=profile.artifact_id,
            report_family=snapshot.report_family,
            report_profile_id=profile.artifact_id,
            report_profile_revision=profile.revision,
            title=_report_title(snapshot.report_family, period.granularity, profile.artifact_id),
            granularity=period.granularity,
            period_mode=period.period_mode,
            period_label=period.period_label,
            period_start=period.primary_window.start_at,
            period_end_exclusive=period.primary_window.end_at_exclusive,
            quality=snapshot.quality,
            limitation_codes=tuple(item.code for item in snapshot.limitations),
            material_limitations=tuple(
                item.message for item in snapshot.limitations if item.severity != "info"
            ),
            data_as_of=snapshot.data_as_of,
            created_at=snapshot.frozen_at,
            created_by=snapshot.creator_provenance.actor_ref,
            content_hash=snapshot.content_hash,
            is_latest=metadata.is_latest,
            is_archived=metadata.is_archived,
            legacy_read_only=False,
            available_formats=("html", "pdf", "xlsx", "csv"),
        )
    period_start = datetime.combine(snapshot.period_start, datetime_time.min, tzinfo=SHANGHAI)
    period_end = datetime.combine(
        snapshot.period_end + timedelta(days=1), datetime_time.min, tzinfo=SHANGHAI
    )
    is_v3 = isinstance(snapshot, ReportSnapshotV3)
    family = snapshot.report_kind if is_v3 else snapshot.report_type
    profile_id = snapshot.report_kind if is_v3 else snapshot.template_id
    profile_revision = snapshot.revision if is_v3 else 1
    return _VisibleReportVersion(
        report_id=snapshot.report_id,
        revision=profile_revision,
        schema_version=metadata.schema_version or "report-snapshot.v1",
        definition_id=profile_id,
        report_family=family,
        report_profile_id=profile_id,
        report_profile_revision=profile_revision,
        title=_report_title(family, snapshot.period_type, profile_id),
        granularity=snapshot.period_type,
        period_mode="completed",
        period_label=f"{snapshot.period_start.isoformat()} – {snapshot.period_end.isoformat()}",
        period_start=period_start,
        period_end_exclusive=period_end,
        quality="unknown",
        data_as_of=snapshot.data_as_of,
        created_at=snapshot.created_at,
        created_by=snapshot.created_by,
        content_hash=snapshot.content_hash,
        is_latest=True,
        is_archived=False,
        legacy_read_only=True,
        available_formats=("html", "pdf", "xlsx", "csv"),
    )


def _report_group_key(item: _VisibleReportVersion) -> str:
    material = "|".join(
        (
            item.definition_id,
            item.period_start.isoformat(),
            item.period_end_exclusive.isoformat(),
            item.period_mode,
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _report_title(family: str, granularity: str, profile_id: str) -> str:
    period_name = {"day": "日报", "week": "周报", "month": "月报"}.get(granularity, "报告")
    family_name = {
        "sales_standard_v1": "销售经营",
        "logistics_standard_v1": "物流经营",
        "ad_hoc": "分析结果",
        "fixed_sales_monthly": "历史销售",
        "sales_summary": "历史销售",
    }.get(family)
    return f"{family_name or profile_id}{period_name}"


def _authorized_integrity_failure_count(container, actor: AuthorizationContext) -> int:
    metadata = _ACCESS_POLICY.filter_metadata(
        actor,
        container.report_service.list_report_metadata(),
    )
    return sum(
        item.failure is not None
        for item in container.report_service.list_report_results(
            tuple(value.report_id for value in metadata)
        )
    )


def _load_authorized_report(
    container,
    actor: AuthorizationContext,
    report_id: str,
    *,
    action: str,
    revision: int | None = None,
) -> ReportSnapshot | ReportSnapshotV3 | ReportSnapshotV4:
    """Authorize from payload-free metadata before validating immutable content."""

    try:
        metadata = container.report_service.get_report_metadata(report_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report not found") from exc
    try:
        _ACCESS_POLICY.require_metadata(actor, metadata)
    except ReportAccessDenied as exc:
        _audit_access_denied(container, actor, report_id, action)
        raise HTTPException(status_code=403, detail="report access denied") from exc
    try:
        snapshot = (
            container.report_service.get_snapshot_v4_version(report_id, revision=revision)
            if revision is not None and metadata.schema_version == "report-snapshot.v4"
            else container.report_service.get_report(report_id)
        )
    except ReportSnapshotIntegrityError as failure:
        _audit_integrity_failure_once(container, actor, failure)
        _raise_integrity_failed()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report version not found") from exc
    if isinstance(snapshot, ReportSnapshotV4):
        try:
            _report_scope_authorizer(container).require_current_scope(
                actor=actor,
                snapshot=snapshot,
                action=action,
            )
        except ReportArtifactScopeDenied as exc:
            _audit_access_denied(container, actor, report_id, action)
            raise HTTPException(status_code=403, detail="report artifact scope denied") from exc
    return snapshot


def _raise_integrity_failed() -> None:
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": REPORT_INTEGRITY_ERROR_CODE,
            "message": REPORT_INTEGRITY_ERROR_MESSAGE,
        },
    )


def _audit_integrity_failure_once(
    container,
    actor: AuthorizationContext,
    failure: ReportSnapshotIntegrityError,
) -> None:
    fingerprint = hashlib.sha256(
        f"{failure.report_snapshot_id}:{failure.validator_version}".encode("utf-8")
    ).hexdigest()[:32]
    request_id = f"report-integrity-{fingerprint}"
    with _INTEGRITY_AUDIT_LOCK:
        with _session_factory(container)() as session:
            existing = session.scalar(
                select(OutboxRow.id)
                .where(
                    OutboxRow.kind == "audit",
                    OutboxRow.payload_json["request_id"].as_string() == request_id,
                )
                .limit(1)
            )
        if existing is not None:
            return
        record = AuditRecord(
            request_id=request_id,
            ts=datetime.now(SHANGHAI).isoformat(),
            db_slot="report_snapshot",
            query_id=failure.report_snapshot_id,
            release_id=getattr(container, "release_id", None),
            query_type="report_snapshot_integrity_failed",
            slot_keys=[
                "actor_id",
                actor.actor_id,
                "validator_version",
                failure.validator_version,
            ],
            row_count=0,
            outcome="denied",
            reason=failure.reason_code,
            latency_ms=0,
        )
        _require_outbox(container).enqueue("audit", record.model_dump(mode="json"))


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


def _report_scope_authorizer(container) -> ReportArtifactScopeAuthorizer:
    configured = getattr(container, "report_artifact_scope_authorizer", None)
    if configured is not None and hasattr(configured, "require_current_scope"):
        return configured
    return ReportArtifactScopeAuthorizer(
        getattr(container, "report_artifact_scope_revalidator", None)
    )


def _queue_v4_export(
    *,
    container,
    actor: AuthorizationContext,
    snapshot: ReportSnapshotV4,
    export_format: ExportFormat,
    artifact_id: str,
    background_tasks: BackgroundTasks,
    response: Response,
) -> ExportArtifactResponse:
    if export_format is ExportFormat.markdown:
        raise HTTPException(status_code=400, detail="V4 reports support HTML, PDF, XLSX and CSV")
    model = _render_service(container).restore_v4(snapshot)
    idempotency_key = hashlib.sha256(
        (
            f"{snapshot.report_snapshot_id}:{snapshot.revision}:"
            f"{snapshot.content_hash}:{export_format.value}:{model.render_input_hash}"
        ).encode("utf-8")
    ).hexdigest()
    existing = _find_artifact_by_idempotency(container, idempotency_key)
    if existing is not None and existing.status in {"queued", "running", "ready"}:
        response.status_code = (
            status.HTTP_200_OK if existing.status == "ready" else status.HTTP_202_ACCEPTED
        )
        return ExportArtifactResponse.from_artifact(existing)
    created_at = datetime.now(SHANGHAI)
    artifact = ExportArtifact(
        artifact_id=existing.artifact_id if existing is not None else artifact_id,
        report_id=snapshot.report_snapshot_id,
        format=export_format,
        file_path="",
        file_size_bytes=0,
        content_hash=snapshot.content_hash,
        created_at=existing.created_at if existing is not None else created_at,
        created_by=actor.actor_id,
        row_count=sum(item.total_rows for item in snapshot.presentation_snapshot.tables),
        status="queued",
        snapshot_content_hash=snapshot.content_hash,
        render_input_hash=model.render_input_hash,
        template_id=model.template_id,
        template_version=model.template_version,
        renderer_version=model.renderer_version,
        media_type=media_type_for(export_format),
        byte_size=0,
        artifact_requested_by=actor.actor_id,
        idempotency_key=idempotency_key,
        error_message=None,
    )
    if not _save_artifact(container, artifact):
        winner = _find_artifact_by_idempotency(container, idempotency_key)
        if winner is None:
            raise HTTPException(status_code=409, detail="report export job conflict")
        response.status_code = (
            status.HTTP_200_OK if winner.status == "ready" else status.HTTP_202_ACCEPTED
        )
        return ExportArtifactResponse.from_artifact(winner)
    background_tasks.add_task(
        _run_v4_export,
        container,
        artifact.artifact_id,
        snapshot.report_snapshot_id,
        snapshot.revision,
    )
    response.status_code = status.HTTP_202_ACCEPTED
    return ExportArtifactResponse.from_artifact(artifact)


def _run_v4_export(
    container,
    artifact_id: str,
    report_id: str,
    revision: int,
) -> None:
    artifact = _get_artifact(container, artifact_id)
    if artifact is None:
        return
    running = artifact.model_copy(update={"status": "running", "error_message": None})
    _save_artifact(container, running)
    try:
        snapshot = container.report_service.get_snapshot_v4_version(report_id, revision=revision)
        model = _render_service(container).restore_v4(snapshot)
        if artifact.format is ExportFormat.html:
            content = container.report_service.get_snapshot_v4_canonical_html(
                report_id, revision=revision
            )
        elif artifact.format is ExportFormat.pdf:
            html = container.report_service.get_snapshot_v4_canonical_html(
                report_id, revision=revision
            )
            renderer = getattr(container, "report_pdf_renderer", None)
            if not bool(getattr(container, "report_pdf_enabled", False)) or renderer is None:
                raise PdfRenderError("PDF renderer unavailable")
            content = renderer.render(html, expected_text=[model.report.title])
        elif artifact.format is ExportFormat.xlsx:
            content = XlsxReportRenderer(
                max_rows=getattr(container, "report_export_max_rows", 100_000)
            ).render(model, include_technical_lineage=False)
        elif artifact.format is ExportFormat.csv:
            content = render_business_csv(model, include_technical_lineage=False)
        else:
            raise UnsupportedExportFormat("unsupported V4 report export format")
        max_size = getattr(container, "report_export_max_file_size_bytes", 25 * 1024 * 1024)
        if len(content) > max_size:
            raise ExportLimitExceeded("report export exceeds the configured size limit")
        export_dir = _export_dir(container)
        export_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{report_id.replace(':', '-')}-r{revision}.{artifact.format.value}"
        path = export_dir / f"{artifact_id}-{filename}"
        temp_path = export_dir / f".{artifact_id}-{uuid.uuid4().hex}.tmp"
        try:
            temp_path.write_bytes(content)
            artifact_sha256 = _file_sha256(temp_path)
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)
        rendered_at = datetime.now(SHANGHAI)
        _save_artifact(
            container,
            running.model_copy(
                update={
                    "status": "ready",
                    "file_path": str(path),
                    "file_size_bytes": len(content),
                    "byte_size": len(content),
                    "artifact_sha256": artifact_sha256,
                    "artifact_rendered_at": rendered_at,
                    "media_type": media_type_for(artifact.format),
                }
            ),
        )
    except Exception as exc:
        _save_artifact(
            container,
            running.model_copy(
                update={
                    "status": "failed",
                    "file_path": "",
                    "file_size_bytes": 0,
                    "byte_size": 0,
                    "error_message": str(exc)[:500],
                }
            ),
        )


def _save_artifact(container, artifact: ExportArtifact) -> bool:
    with _session_factory(container)() as session:
        row = session.get(ExportArtifactRow, artifact.artifact_id)
        values = {
            "artifact_id": artifact.artifact_id,
            "report_id": artifact.report_id,
            "format": artifact.format.value,
            "file_path": artifact.file_path,
            "file_size_bytes": artifact.file_size_bytes,
            "content_hash": artifact.content_hash,
            "created_at": artifact.created_at.isoformat(),
            "created_by": artifact.created_by,
            "row_count": artifact.row_count,
            "status": artifact.status,
            "snapshot_content_hash": artifact.snapshot_content_hash,
            "render_input_hash": artifact.render_input_hash,
            "template_id": artifact.template_id,
            "template_version": artifact.template_version,
            "renderer_version": artifact.renderer_version,
            "artifact_sha256": artifact.artifact_sha256,
            "media_type": artifact.media_type,
            "byte_size": artifact.byte_size,
            "artifact_rendered_at": (
                artifact.artifact_rendered_at.isoformat()
                if artifact.artifact_rendered_at is not None
                else None
            ),
            "artifact_requested_by": artifact.artifact_requested_by,
            "idempotency_key": artifact.idempotency_key,
            "error_message": artifact.error_message,
        }
        if row is None:
            session.add(ExportArtifactRow(**values))
        else:
            for name, value in values.items():
                setattr(row, name, value)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            if artifact.idempotency_key is not None:
                return False
            raise
    return True


def _get_artifact(container, artifact_id: str) -> ExportArtifact | None:
    with _session_factory(container)() as session:
        row = session.get(ExportArtifactRow, artifact_id)
        if row is None:
            return None
        return _artifact_from_row(row)


def _list_artifacts(container, report_ids: tuple[str, ...]) -> list[ExportArtifact]:
    if not report_ids:
        return []
    with _session_factory(container)() as session:
        rows = session.scalars(
            select(ExportArtifactRow)
            .where(ExportArtifactRow.report_id.in_(report_ids))
            .order_by(ExportArtifactRow.created_at.desc(), ExportArtifactRow.artifact_id.desc())
        ).all()
    return [_artifact_from_row(row) for row in rows]


def _artifact_from_row(row: ExportArtifactRow) -> ExportArtifact:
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
        idempotency_key=row.idempotency_key,
        error_message=row.error_message,
    )


def _artifact_report_revision(container, artifact: ExportArtifact) -> int | None:
    for result in container.report_service.list_report_results((artifact.report_id,)):
        snapshot = result.snapshot
        if (
            isinstance(snapshot, ReportSnapshotV4)
            and snapshot.content_hash == artifact.snapshot_content_hash
        ):
            return snapshot.revision
    return None


def _export_job_response(
    artifact: ExportArtifact,
    report: ReportCenterVersion | None,
) -> ReportExportJobResponse:
    return ReportExportJobResponse(
        artifact_id=artifact.artifact_id,
        report_id=artifact.report_id,
        report_revision=report.revision if report is not None else None,
        format=artifact.format.value,
        status=artifact.status,
        created_at=artifact.created_at,
        created_by=artifact.created_by,
        file_size_bytes=artifact.file_size_bytes,
        row_count=artifact.row_count,
        snapshot_content_hash=artifact.snapshot_content_hash,
        artifact_sha256=artifact.artifact_sha256,
        media_type=artifact.media_type,
        error_message=artifact.error_message,
    )


def _find_artifact_by_idempotency(container, idempotency_key: str) -> ExportArtifact | None:
    with _session_factory(container)() as session:
        artifact_id = session.scalar(
            select(ExportArtifactRow.artifact_id).where(
                ExportArtifactRow.idempotency_key == idempotency_key
            )
        )
    return _get_artifact(container, artifact_id) if artifact_id is not None else None


def _pdf_idempotency_key(report_id: str, render_input_hash: str) -> str:
    material = f"{report_id}:pdf:{render_input_hash}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _run_pdf_export(container, artifact_id: str, report_id: str) -> None:
    started = time.perf_counter()
    request_id = f"report-pdf-background-{uuid.uuid4()}"
    outbox = getattr(container, "outbox", None)
    artifact = _get_artifact(container, artifact_id)
    if artifact is None:
        return
    try:
        snapshot = container.report_service.get_report(report_id)
        artifact = artifact.model_copy(update={"status": "running", "error_message": None})
        _save_artifact(container, artifact)
        render_model = _render_service(container).build(snapshot)
        if render_model.render_input_hash != artifact.render_input_hash:
            raise ReportRenderHashMismatch("render input changed after PDF was queued")
        html = _html_renderer(container).render_export(
            render_model,
            max_detail_rows=getattr(container, "report_pdf_max_detail_rows", 10_000),
        )
        renderer = getattr(container, "report_pdf_renderer", None)
        if renderer is None or not hasattr(renderer, "render"):
            raise PdfRenderError("PDF renderer unavailable")
        content = renderer.render(
            html,
            expected_text=[
                render_model.report.title,
                *[str(kpi.display_value) for kpi in render_model.kpis[:2]],
            ],
        )
        max_size = getattr(container, "report_pdf_max_file_size_bytes", 25 * 1024 * 1024)
        if len(content) > max_size:
            raise PdfRenderError("PDF 文件超过大小上限，请缩小范围后重试")
        export_dir = _export_dir(container)
        export_dir.mkdir(parents=True, exist_ok=True)
        filename = _pdf_filename(snapshot)
        path = export_dir / f"{artifact_id}-{filename}"
        temp_path = export_dir / f".{artifact_id}-{uuid.uuid4().hex}.tmp"
        try:
            temp_path.write_bytes(content)
            artifact_sha256 = _file_sha256(temp_path)
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)
        rendered_at = datetime.now(SHANGHAI)
        ready = artifact.model_copy(
            update={
                "status": "ready",
                "file_path": str(path),
                "file_size_bytes": len(content),
                "byte_size": len(content),
                "artifact_sha256": artifact_sha256,
                "artifact_rendered_at": rendered_at,
                "error_message": None,
            }
        )
        _save_artifact(container, ready)
        if outbox is not None:
            _audit(
                outbox,
                request_id=request_id,
                report_id=report_id,
                export_format=ExportFormat.pdf,
                outcome="ok",
                reason="export_ready",
                row_count=ready.row_count or 0,
                release_id=_snapshot_release_id(snapshot),
                started=started,
            )
    except Exception:
        failed = artifact.model_copy(
            update={
                "status": "failed",
                "file_path": "",
                "file_size_bytes": 0,
                "byte_size": 0,
                "artifact_sha256": None,
                "artifact_rendered_at": None,
                "error_message": "PDF 生成失败，请稍后重试",
            }
        )
        _save_artifact(container, failed)
        if outbox is not None:
            _audit(
                outbox,
                request_id=request_id,
                report_id=report_id,
                export_format=ExportFormat.pdf,
                outcome="error",
                reason="pdf_render_failed",
                row_count=failed.row_count or 0,
                release_id=getattr(container, "release_id", None),
                started=started,
            )


def _pdf_filename(snapshot: ReportSnapshot | ReportSnapshotV3) -> str:
    report_names = {"sales_summary": "销售经营报告"}
    period_names = {
        "day": "日报",
        "week": "周报",
        "month": "月报",
        "quarter": "季报",
        "year": "年报",
        "yoy": "同比报告",
    }
    raw = (
        f"{report_names.get(snapshot.report_type, snapshot.report_type)}"
        f"{period_names.get(snapshot.period_type, snapshot.period_type)}_"
        f"{snapshot.period_start.isoformat()}_{snapshot.period_end.isoformat()}"
    )
    safe = re.sub(r'[<>:"/\\|?*]', "_", raw).strip(" .")
    return f"{safe}.pdf"


def _export_dir(container) -> Path:
    return Path(getattr(container, "report_export_dir", DEFAULT_EXPORT_DIR))


def _render_v3_export(
    snapshot: ReportSnapshotV3,
    export_format: ExportFormat,
    render_model,
    container,
) -> RenderedExport:
    if export_format is ExportFormat.markdown:
        raise UnsupportedExportFormat("ReportSnapshotV3 supports HTML/PDF/XLSX/CSV only")
    max_rows = getattr(container, "report_export_max_rows", 100_000)
    xlsx = XlsxReportRenderer(
        max_rows=max_rows,
        max_cells=getattr(container, "report_export_max_cells", 1_000_000),
    )
    row_count = xlsx.business_row_count(render_model)
    if row_count > max_rows:
        raise ExportLimitExceeded("report export row limit exceeded")
    if export_format is ExportFormat.html:
        content = _html_renderer(container).render_export(
            render_model,
            max_detail_rows=20,
            include_technical_lineage=False,
        )
        extension = "html"
    elif export_format is ExportFormat.xlsx:
        content = xlsx.render(render_model, include_technical_lineage=False)
        extension = "xlsx"
    elif export_format is ExportFormat.csv:
        content = render_business_csv(render_model, include_technical_lineage=False)
        extension = "csv"
    else:
        raise UnsupportedExportFormat(str(export_format))
    max_bytes = getattr(container, "report_export_max_file_size_bytes", 25 * 1024 * 1024)
    if len(content) > max_bytes:
        raise ExportLimitExceeded("report export file size limit exceeded")
    filename = f"sales_monthly_{snapshot.period_start.isoformat()}_{snapshot.period_end.isoformat()}.{extension}"
    return RenderedExport(
        format=export_format,
        filename=filename,
        content=content,
        media_type=media_type_for(export_format),
        row_count=row_count,
    )


def _render_service(container) -> ReportRenderService:
    return getattr(container, "report_render_service", _DEFAULT_RENDER_SERVICE)


def _html_renderer(container) -> HtmlReportRenderer:
    return getattr(container, "report_html_renderer", _DEFAULT_HTML_RENDERER)


def _snapshot_report_id(
    snapshot: ReportSnapshot | ReportSnapshotV3 | ReportSnapshotV4,
) -> str:
    return (
        snapshot.report_snapshot_id
        if isinstance(snapshot, ReportSnapshotV4)
        else snapshot.report_id
    )


def _snapshot_release_id(
    snapshot: ReportSnapshot | ReportSnapshotV3 | ReportSnapshotV4,
) -> str | None:
    return (
        snapshot.runtime_ref.release_id
        if isinstance(snapshot, ReportSnapshotV4)
        else snapshot.release_id
    )


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _artifact_file_is_valid(container, artifact: ExportArtifact) -> bool:
    if not artifact.file_path or not artifact.artifact_sha256:
        return False
    path = Path(artifact.file_path).resolve()
    export_dir = _export_dir(container).resolve()
    return (
        export_dir in path.parents
        and path.is_file()
        and _file_sha256(path) == artifact.artifact_sha256
    )


def _audit_access_denied(
    container,
    actor: AuthorizationContext,
    report_id: str,
    action: str,
) -> None:
    _audit_report_event(
        container,
        actor,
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
    actor: AuthorizationContext,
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
        slot_keys=[
            "actor_id",
            actor.actor_id,
            "authorization_revision",
            str(actor.authorization_revision),
        ],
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
        report_id=_snapshot_report_id(snapshot),
        export_format=export_format,
        outcome="error",
        reason=reason,
        row_count=0,
        release_id=_snapshot_release_id(snapshot),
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
