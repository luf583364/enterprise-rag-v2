"""Application service for safe report previews and render provenance."""

from __future__ import annotations

from app.application.delivery.report_render_model_builder import ReportRenderModelBuilder
from app.application.delivery.report_snapshot_v3_projection import (
    ReportSnapshotV3RenderModelBuilder,
)
from app.application.delivery.report_snapshot_v4_projection import (
    ReportSnapshotV4RenderModelBuilder,
)
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.delivery_v2 import DeliveryPlanV2
from app.domain.agent_run.evidence_v3 import CitationCatalog
from app.domain.reporting.render_model import (
    PreviewDetailModel,
    PreviewExecutiveSummaryModel,
    ReportPreviewModel,
    ReportRenderModel,
)
from app.domain.reporting.snapshot import ReportSnapshot
from app.domain.reporting.snapshot_v3 import ReportSnapshotV3
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4


class ReportRenderService:
    def __init__(
        self,
        builder: ReportRenderModelBuilder | None = None,
        builder_v3: ReportSnapshotV3RenderModelBuilder | None = None,
        builder_v4: ReportSnapshotV4RenderModelBuilder | None = None,
    ) -> None:
        self._builder = builder or ReportRenderModelBuilder()
        self._builder_v3 = builder_v3 or ReportSnapshotV3RenderModelBuilder()
        self._builder_v4 = builder_v4 or ReportSnapshotV4RenderModelBuilder()

    def build(
        self,
        snapshot: ReportSnapshot | ReportSnapshotV3 | ReportSnapshotV4,
        *,
        analysis_outputs: tuple[AnalysisOutputEnvelopeV2, ...] = (),
        citation_catalogs: tuple[CitationCatalog, ...] = (),
        delivery_plans: tuple[DeliveryPlanV2, ...] = (),
    ) -> ReportRenderModel:
        if isinstance(snapshot, ReportSnapshotV4):
            return self._builder_v4.build(
                snapshot,
                analysis_outputs=analysis_outputs,
                citation_catalogs=citation_catalogs,
                delivery_plans=delivery_plans,
            )
        if isinstance(snapshot, ReportSnapshotV3):
            return self._builder_v3.build(snapshot)
        return self._builder.build(snapshot)

    def preview(
        self,
        snapshot: ReportSnapshot | ReportSnapshotV3 | ReportSnapshotV4,
        *,
        analysis_outputs: tuple[AnalysisOutputEnvelopeV2, ...] = (),
        citation_catalogs: tuple[CitationCatalog, ...] = (),
        delivery_plans: tuple[DeliveryPlanV2, ...] = (),
    ) -> ReportPreviewModel:
        model = (
            self.restore_v4(snapshot)
            if isinstance(snapshot, ReportSnapshotV4)
            and not analysis_outputs
            and not citation_catalogs
            and not delivery_plans
            else self.build(
                snapshot,
                analysis_outputs=analysis_outputs,
                citation_catalogs=citation_catalogs,
                delivery_plans=delivery_plans,
            )
        )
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

    def restore_v4(self, snapshot: ReportSnapshotV4) -> ReportRenderModel:
        """Restore only from the content-hashed Delivery presentation snapshot."""

        return self._builder_v4.restore(snapshot)
