"""Four-format rendering from one validated ReportSnapshotV4 projection."""

from __future__ import annotations

from dataclasses import dataclass

from app.application.delivery.report_delivery_export_v1 import (
    DeliveryPdfRendererPort,
    DeliveryRenderedArtifactV1,
)
from app.application.delivery.report_snapshot_v4_projection import (
    ReportSnapshotV4RenderModelBuilder,
)
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.delivery_v2 import DeliveryPlanV2
from app.domain.agent_run.evidence_v3 import CitationCatalog
from app.domain.reporting.render_model import ReportRenderModel
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.infrastructure.reporting.business_csv_renderer import render_business_csv
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.xlsx_renderer import XlsxReportRenderer


@dataclass(frozen=True)
class ReportSnapshotV4ExportSet:
    snapshot: ReportSnapshotV4
    render_model: ReportRenderModel
    artifacts: tuple[DeliveryRenderedArtifactV1, ...]

    @property
    def canonical_html(self) -> DeliveryRenderedArtifactV1:
        return self.artifacts[0]


class ReportSnapshotV4ExportService:
    def __init__(
        self,
        *,
        pdf_renderer: DeliveryPdfRendererPort,
        projector: ReportSnapshotV4RenderModelBuilder | None = None,
        html_renderer: HtmlReportRenderer | None = None,
        xlsx_renderer: XlsxReportRenderer | None = None,
        max_rows: int = 100_000,
    ) -> None:
        self._projector = projector or ReportSnapshotV4RenderModelBuilder()
        self._html_renderer = html_renderer or HtmlReportRenderer()
        self._xlsx_renderer = xlsx_renderer or XlsxReportRenderer(max_rows=max_rows)
        self._pdf_renderer = pdf_renderer
        self._max_rows = max_rows

    def render_all(
        self,
        snapshot: ReportSnapshotV4,
        *,
        analysis_outputs: tuple[AnalysisOutputEnvelopeV2, ...],
        citation_catalogs: tuple[CitationCatalog, ...],
        delivery_plans: tuple[DeliveryPlanV2, ...],
    ) -> ReportSnapshotV4ExportSet:
        model = self._projector.build(
            snapshot,
            analysis_outputs=analysis_outputs,
            citation_catalogs=citation_catalogs,
            delivery_plans=delivery_plans,
        )
        return self._render(snapshot, model)

    def render_frozen(self, snapshot: ReportSnapshotV4) -> ReportSnapshotV4ExportSet:
        """Render a hash-validated durable V4 without rebuilding its closed lineage."""

        return self._render(snapshot, self._projector.restore(snapshot))

    def _render(
        self,
        snapshot: ReportSnapshotV4,
        model: ReportRenderModel,
    ) -> ReportSnapshotV4ExportSet:
        html = self._html_renderer.render_export(
            model,
            max_detail_rows=self._max_rows,
            include_technical_lineage=False,
        )
        rendered = (
            ("html", html, "text/html; charset=utf-8"),
            (
                "pdf",
                self._pdf_renderer.render(html, expected_text=[model.report.title]),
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
        return ReportSnapshotV4ExportSet(snapshot=snapshot, render_model=model, artifacts=artifacts)


__all__ = ["ReportSnapshotV4ExportService", "ReportSnapshotV4ExportSet"]
