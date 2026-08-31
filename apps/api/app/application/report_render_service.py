"""Application service for safe report previews and render provenance."""

from __future__ import annotations

from app.application.report_render_model_builder import ReportRenderModelBuilder
from app.application.report_snapshot_v3_projection import ReportSnapshotV3RenderModelBuilder
from app.domain.reporting.render_model import (
    PreviewDetailModel,
    PreviewExecutiveSummaryModel,
    ReportPreviewModel,
    ReportRenderModel,
)
from app.domain.reporting.snapshot import ReportSnapshot
from app.domain.reporting.snapshot_v3 import ReportSnapshotV3


class ReportRenderService:
    def __init__(
        self,
        builder: ReportRenderModelBuilder | None = None,
        builder_v3: ReportSnapshotV3RenderModelBuilder | None = None,
    ) -> None:
        self._builder = builder or ReportRenderModelBuilder()
        self._builder_v3 = builder_v3 or ReportSnapshotV3RenderModelBuilder()

    def build(self, snapshot: ReportSnapshot | ReportSnapshotV3) -> ReportRenderModel:
        if isinstance(snapshot, ReportSnapshotV3):
            return self._builder_v3.build(snapshot)
        return self._builder.build(snapshot)

    def preview(self, snapshot: ReportSnapshot | ReportSnapshotV3) -> ReportPreviewModel:
        model = self.build(snapshot)
        detail = PreviewDetailModel(
            available=model.detail.available,
            unavailable_reason=model.detail.unavailable_reason,
            frozen_row_count=model.detail.frozen_row_count,
            columns=list(model.detail.columns),
            preview_rows=[list(row) for row in model.detail.rows[:20]],
        )
        safe_source = {
            key: value
            for key, value in model.lineage.source_snapshot.items()
            if key
            in {
                "source_profile",
                "source_name",
                "source_version",
                "data_as_of",
                "production_binding_enabled",
            }
        }
        return ReportPreviewModel(
            schema_version=model.schema_version,
            template_id=model.template_id,
            template_version=model.template_version,
            renderer_version=model.renderer_version,
            render_input_hash=model.render_input_hash,
            report=model.report,
            executive_summary=PreviewExecutiveSummaryModel(
                narrative=model.executive_summary.narrative,
                limitations=list(model.executive_summary.limitations),
            ),
            kpis=model.kpis,
            charts=model.charts,
            tables=[table for table in model.tables if not table.is_detail],
            detail=detail,
            data_as_of=model.report.data_as_of,
            source=safe_source,
            limitations=list(model.executive_summary.limitations),
        )
