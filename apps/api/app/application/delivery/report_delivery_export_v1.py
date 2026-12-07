"""D6 report delivery: one projection, one render model, four formats."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from app.application.reporting.report_render_service import ReportRenderService
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.delivery_ports import ReportDeliverySnapshotProjectorPort
from app.domain.reporting.render_model import ReportRenderModel
from app.domain.reporting.snapshot import ReportSnapshot
from app.infrastructure.reporting.business_csv_renderer import render_business_csv
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.xlsx_renderer import XlsxReportRenderer

DeliveryReportFormat = Literal["html", "pdf", "xlsx", "csv"]


class DeliveryPdfRendererPort(Protocol):
    def render(self, html: str | bytes, *, expected_text: list[str] | None = None) -> bytes: ...


@dataclass(frozen=True)
class DeliveryRenderedArtifactV1:
    format: DeliveryReportFormat
    content: bytes
    media_type: str
    snapshot_content_hash: str
    render_input_hash: str


@dataclass(frozen=True)
class ReportDeliveryExportSetV1:
    snapshot: ReportSnapshot
    render_model: ReportRenderModel
    artifacts: tuple[DeliveryRenderedArtifactV1, ...]


class ReportDeliveryExportServiceV1:
    """Create all report files without source IO, retries, or recalculation."""

    def __init__(
        self,
        *,
        projector: ReportDeliverySnapshotProjectorPort,
        render_service: ReportRenderService | None = None,
        html_renderer: HtmlReportRenderer | None = None,
        xlsx_renderer: XlsxReportRenderer | None = None,
        pdf_renderer: DeliveryPdfRendererPort,
        max_rows: int = 100_000,
    ) -> None:
        self._projector = projector
        self._render_service = render_service or ReportRenderService()
        self._html_renderer = html_renderer or HtmlReportRenderer()
        self._xlsx_renderer = xlsx_renderer or XlsxReportRenderer(max_rows=max_rows)
        self._pdf_renderer = pdf_renderer
        self._max_rows = max_rows

    def render_all(
        self,
        view_model: AnswerViewModelV1,
        *,
        created_by: str,
        created_by_role: str,
        release_id: str | None = None,
    ) -> ReportDeliveryExportSetV1:
        snapshot = self._projector.project(
            view_model,
            created_by=created_by,
            created_by_role=created_by_role,
            release_id=release_id,
        )
        model = self._render_service.build(snapshot)
        html = self._html_renderer.render_export(model, max_detail_rows=self._max_rows)
        rendered = (
            ("html", html, "text/html; charset=utf-8"),
            (
                "pdf",
                self._pdf_renderer.render(
                    html,
                    expected_text=[model.report.title, snapshot.content_hash],
                ),
                "application/pdf",
            ),
            (
                "xlsx",
                self._xlsx_renderer.render(model),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            ("csv", render_business_csv(model), "text/csv; charset=utf-8"),
        )
        artifacts = tuple(
            DeliveryRenderedArtifactV1(
                format=report_format,
                content=content,
                media_type=media_type,
                snapshot_content_hash=snapshot.content_hash,
                render_input_hash=model.render_input_hash,
            )
            for report_format, content, media_type in rendered
        )
        return ReportDeliveryExportSetV1(
            snapshot=snapshot,
            render_model=model,
            artifacts=artifacts,
        )
