"""Pure four-format rendering from one ReportSnapshotV3 projection."""

from __future__ import annotations

from dataclasses import dataclass

from app.application.delivery.report_delivery_export_v1 import (
    DeliveryPdfRendererPort,
    DeliveryRenderedArtifactV1,
)
from app.application.delivery.report_snapshot_v3_projection import (
    ReportSnapshotV3RenderModelBuilder,
)
from app.domain.reporting.render_model import ReportRenderModel
from app.domain.reporting.snapshot_v3 import ReportSnapshotV3
from app.infrastructure.reporting.business_csv_renderer import render_business_csv
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.xlsx_renderer import XlsxReportRenderer


@dataclass(frozen=True)
class ReportSnapshotV3ExportSet:
    snapshot: ReportSnapshotV3
    render_model: ReportRenderModel
    artifacts: tuple[DeliveryRenderedArtifactV1, ...]


class ReportSnapshotV3ExportService:
    """Render HTML/PDF/XLSX/CSV without persistence, sending, or source IO."""

    def __init__(
        self,
        *,
        pdf_renderer: DeliveryPdfRendererPort,
        projector: ReportSnapshotV3RenderModelBuilder | None = None,
        html_renderer: HtmlReportRenderer | None = None,
        xlsx_renderer: XlsxReportRenderer | None = None,
        max_rows: int = 100_000,
    ) -> None:
        self._projector = projector or ReportSnapshotV3RenderModelBuilder()
        self._html_renderer = html_renderer or HtmlReportRenderer()
        self._xlsx_renderer = xlsx_renderer or XlsxReportRenderer(max_rows=max_rows)
        self._pdf_renderer = pdf_renderer
        self._max_rows = max_rows

    def render_all(self, snapshot: ReportSnapshotV3) -> ReportSnapshotV3ExportSet:
        """Project once, then fan the exact same model into all four renderers."""

        model = self._projector.build(snapshot)
        html = self._html_renderer.render_export(
            model,
            max_detail_rows=self._max_rows,
            include_technical_lineage=False,
        )
        rendered = (
            ("html", html, "text/html; charset=utf-8"),
            (
                "pdf",
                self._pdf_renderer.render(
                    html,
                    expected_text=[model.report.title],
                ),
                "application/pdf",
            ),
            (
                "xlsx",
                self._xlsx_renderer.render(model, include_technical_lineage=False),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            (
                "csv",
                render_business_csv(model, include_technical_lineage=False),
                "text/csv; charset=utf-8",
            ),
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
        return ReportSnapshotV3ExportSet(
            snapshot=snapshot,
            render_model=model,
            artifacts=artifacts,
        )


__all__ = [
    "ReportSnapshotV3ExportService",
    "ReportSnapshotV3ExportSet",
]
