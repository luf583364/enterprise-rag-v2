"""Bounded, deterministic exports from immutable report snapshots."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from app.domain.reporting.csv_writer import render_csv, snapshot_row_count
from app.domain.reporting.markdown_renderer import render_html, render_markdown
from app.domain.reporting.snapshot import (
    ReportSnapshot,
    report_governance_snapshot,
    snapshot_content_hash,
)


class ExportFormat(str, Enum):
    markdown = "markdown"
    html = "html"
    csv = "csv"
    xlsx = "xlsx"
    pdf = "pdf"


class ExportArtifact(BaseModel):
    artifact_id: str
    report_id: str
    format: ExportFormat
    file_path: str
    file_size_bytes: int
    content_hash: str
    created_at: datetime
    created_by: str
    row_count: int | None
    status: Literal["queued", "running", "ready", "denied", "failed"]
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
    idempotency_key: str | None = None
    error_message: str | None = None


class RenderedExport(BaseModel):
    format: ExportFormat
    filename: str
    content: bytes
    media_type: str
    row_count: int


class ExportRenderError(ValueError):
    pass


class UnsupportedExportFormat(ExportRenderError):
    pass


class SnapshotHashMismatch(ExportRenderError):
    pass


class ExportLimitExceeded(ExportRenderError):
    pass


class ExportRenderer:
    def __init__(
        self,
        *,
        max_rows: int = 100_000,
        max_file_size_bytes: int = 25 * 1024 * 1024,
        html_renderer: Callable[[ReportSnapshot], bytes] | None = None,
        xlsx_renderer: Callable[[ReportSnapshot], bytes] | None = None,
        xlsx_row_counter: Callable[[ReportSnapshot], int] | None = None,
    ) -> None:
        self.max_rows = max_rows
        self.max_file_size_bytes = max_file_size_bytes
        self._html_renderer = html_renderer or render_html
        self._xlsx_renderer = xlsx_renderer
        self._xlsx_row_counter = xlsx_row_counter

    def render(self, snapshot: ReportSnapshot, export_format: ExportFormat) -> RenderedExport:
        if export_format is ExportFormat.pdf:
            raise UnsupportedExportFormat("PDF 暂不支持，敬请期待")
        self.validate_snapshot(snapshot)
        if export_format is ExportFormat.xlsx:
            if self._xlsx_renderer is None:
                raise UnsupportedExportFormat("正式 XLSX 渲染器未配置")
            row_count = (
                self._xlsx_row_counter(snapshot)
                if self._xlsx_row_counter is not None
                else snapshot_row_count(snapshot)
            )
        else:
            row_count = snapshot_row_count(snapshot)
        if row_count > self.max_rows:
            raise ExportLimitExceeded("导出行数超过上限，请缩小范围后重试")

        renderers = {
            ExportFormat.markdown: (render_markdown, "md", "text/markdown; charset=utf-8"),
            ExportFormat.html: (self._html_renderer, "html", "text/html; charset=utf-8"),
            ExportFormat.csv: (render_csv, "csv", "text/csv; charset=utf-8"),
            ExportFormat.xlsx: (
                self._xlsx_renderer,
                "xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
        }
        renderer, extension, media_type = renderers[export_format]
        content = renderer(snapshot)
        if len(content) > self.max_file_size_bytes:
            raise ExportLimitExceeded("导出文件超过大小上限，请缩小范围后重试")
        return RenderedExport(
            format=export_format,
            filename=_filename(
                snapshot,
                extension,
                suffix="_审计快照" if export_format is ExportFormat.csv else "",
            ),
            content=content,
            media_type=media_type,
            row_count=row_count,
        )

    def validate_snapshot(self, snapshot: ReportSnapshot) -> None:
        expected_hash = snapshot_content_hash(
            snapshot.metrics_snapshot,
            snapshot.charts_snapshot,
            snapshot.tables_snapshot,
            snapshot.narrative,
            report_governance_snapshot(snapshot),
        )
        if expected_hash != snapshot.content_hash:
            raise SnapshotHashMismatch("报告快照一致性校验失败，已拒绝导出")


def media_type_for(export_format: ExportFormat) -> str:
    return {
        ExportFormat.markdown: "text/markdown; charset=utf-8",
        ExportFormat.html: "text/html; charset=utf-8",
        ExportFormat.csv: "text/csv; charset=utf-8",
        ExportFormat.xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ExportFormat.pdf: "application/pdf",
    }[export_format]


def _filename(snapshot: ReportSnapshot, extension: str, *, suffix: str = "") -> str:
    report_names = {"sales_summary": "销售经营报告"}
    period_names = {
        "day": "日报",
        "week": "周报",
        "month": "月报",
        "quarter": "季报",
        "half_year": "半年报",
        "year": "年报",
    }
    name = report_names.get(snapshot.report_type, snapshot.report_type)
    period = period_names.get(snapshot.period_type, snapshot.period_type)
    raw = (
        f"{name}{period}_{snapshot.period_start.isoformat()}_"
        f"{snapshot.period_end.isoformat()}{suffix}"
    )
    safe = re.sub(r'[<>:"/\\|?*]', "_", raw).strip(" .")
    return f"{safe}.{extension}"
