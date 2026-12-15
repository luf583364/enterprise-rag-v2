"""Pure projection of a version-closed ReportSnapshotV4 artifact graph."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.application.delivery.report_render_model_builder import (
    REPORT_RENDERER_VERSION,
    RENDER_MODEL_SCHEMA_VERSION,
    report_render_input_hash,
)
from app.domain.agent_run.analysis_output import merge_analysis_limitations
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.delivery_v2 import DeliveryPlanV2
from app.domain.agent_run.evidence_v3 import CitationCatalog, revalidate_citation_catalog
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.analysis_directive_v2 import DimensionRefV2, MetricRefV2
from app.domain.reporting.render_model import (
    REPORT_LIMITATION_MESSAGES,
    REPORT_PERIOD_TABLE_TITLES,
    ExecutiveSummaryModel,
    FrozenDetailModel,
    RenderKpi,
    RenderTable,
    ReportHeaderModel,
    ReportLineageModel,
    ReportRenderModel,
    is_standard_report_family,
)
from app.domain.reporting.snapshot import ReportNarrativeSnapshotV1
from app.domain.reporting.snapshot_v4 import (
    ReportPresentationKpiV4,
    ReportPresentationSnapshotV4,
    ReportPresentationTableV4,
    ReportSnapshotV4,
    ReportingPeriodV4,
)
from app.domain.reporting.template_models import ReportRenderTemplateRegistry
from app.domain.reporting.chart_spec import NormalizedChartSpec, NormalizedChartSeries

_LABELS = {
    "sales_order_count": "销售订单数",
    "sales_amount_total": "销售总额",
    "sales_actual_payable_total": "实际应付金额",
    "shipment_count": "物流运单数",
    "delivery_quantity_total": "实际出库吨数",
    "sales_day": "销售日期",
    "sales_week": "销售周",
    "sales_month": "销售月份",
    "shipment_day": "出库日期",
    "shipment_week": "出库周",
    "shipment_leave_out_month": "出库月份",
}


def business_display_label(value: str) -> str:
    """Reuse the governed report labels on the compatible Chat surface."""
    namespace, separator, key = value.partition(".")
    return _LABELS.get(key, value) if separator and namespace in {"metric", "dimension"} else value


_TITLES = {
    "sales_standard_v1": "销售经营报告",
    "logistics_standard_v1": "物流经营报告",
    "ad_hoc": "分析结果报告",
}
_TABLE_TITLES = {
    **{f"analysis.report.{role}": title for role, title in REPORT_PERIOD_TABLE_TITLES.items()},
    "analysis.report.trend": "趋势数据",
    "analysis.p0_monthly_sales": "月度销售数据",
    "analysis.sales_order_count_by_month": "销售订单数月度数据",
    "analysis.sales_amount_total_by_month": "销售总额月度数据",
    "analysis.sales_actual_payable_total_by_month": "实际应付金额月度数据",
    "analysis.shipment_count_by_month": "物流运单数月度数据",
    "analysis.delivery_quantity_total_by_month": "实际出库吨数月度数据",
}
_TIME_DIMENSION_IDS = {
    "sales_day",
    "sales_week",
    "sales_month",
    "shipment_day",
    "shipment_week",
    "shipment_leave_out_month",
}
_PERIOD_COLUMN_LABEL = "统计周期"


class ReportSnapshotV4RenderModelBuilder:
    """Build one render model without source IO, calculation, or citation remapping."""

    def __init__(
        self,
        templates: ReportRenderTemplateRegistry | None = None,
        *,
        renderer_version: str = REPORT_RENDERER_VERSION,
    ) -> None:
        self._templates = templates or ReportRenderTemplateRegistry()
        self._renderer_version = renderer_version

    def build(
        self,
        snapshot: ReportSnapshotV4,
        *,
        analysis_outputs: tuple[AnalysisOutputEnvelopeV2, ...],
        citation_catalogs: tuple[CitationCatalog, ...],
        delivery_plans: tuple[DeliveryPlanV2, ...],
    ) -> ReportRenderModel:
        resolved = ReportSnapshotV4.model_validate(snapshot.model_dump())
        outputs, catalogs, plans = _validate_closure(
            resolved,
            analysis_outputs=analysis_outputs,
            citation_catalogs=citation_catalogs,
            delivery_plans=delivery_plans,
        )
        expected_presentation = build_report_presentation_v4(
            reporting_period=resolved.reporting_period,
            metric_definition_versions=resolved.metric_definition_versions,
            dimension_definition_versions=resolved.dimension_definition_versions,
            analysis_outputs=outputs,
            citation_catalogs=catalogs,
            delivery_plans=plans,
        )
        if expected_presentation != resolved.presentation_snapshot:
            raise ValueError("Report Snapshot v4 presentation closure mismatch")
        return self.restore(resolved)

    def restore(self, snapshot: ReportSnapshotV4) -> ReportRenderModel:
        """Restore a render model from the content-hashed Delivery snapshot only."""

        resolved = ReportSnapshotV4.model_validate(snapshot.model_dump())
        template = self._templates.for_report_type(resolved.report_family)
        presentation = resolved.presentation_snapshot
        narratives = list(presentation.narratives)
        period = resolved.reporting_period
        local_end = period.primary_window.end_at_exclusive.astimezone(
            period.primary_window.start_at.tzinfo
        ) - timedelta(microseconds=1)
        limitations = [
            (
                REPORT_LIMITATION_MESSAGES.get(item.code, item.message)
                if item.message == item.code
                else item.message
            )
            for item in resolved.limitations
        ]
        summary = "\n\n".join(item.body for item in narratives)
        if is_standard_report_family(resolved.report_family):
            summary = (
                "；".join(
                    f"{item.label}：{item.display_value}{(' ' + item.unit) if item.unit else ''}"
                    for item in presentation.kpis
                )
                + "。"
            )
        title = _TITLES[resolved.report_family]
        return ReportRenderModel(
            schema_version=RENDER_MODEL_SCHEMA_VERSION,
            template_id=template.template_id,
            template_version=template.template_version,
            renderer_version=self._renderer_version,
            render_input_hash=report_render_input_hash(
                resolved.content_hash,
                template,
                self._renderer_version,
                {},
            ),
            report=ReportHeaderModel(
                report_id=resolved.report_snapshot_id,
                title=title,
                subtitle=period.period_label,
                report_type=resolved.report_family,
                period_label=period.period_label,
                period_start=period.primary_window.start_at.date(),
                period_end=local_end.date(),
                data_as_of=resolved.data_as_of.astimezone(
                    ZoneInfo(resolved.effective_settings.timezone)
                ),
                source_name=_source_name(resolved.report_family),
                source_version=", ".join(resolved.source_binding_versions),
                snapshot_content_hash=resolved.content_hash,
                trace_id=resolved.request_ref.trace_id,
                report_created_at=resolved.frozen_at,
                report_created_by=resolved.creator_provenance.actor_ref,
                report_created_by_role=resolved.creator_provenance.role_id,
            ),
            executive_summary=ExecutiveSummaryModel(
                narrative=summary,
                limitations=limitations,
            ),
            narratives=narratives,
            kpis=[RenderKpi.model_validate(item.model_dump()) for item in presentation.kpis],
            charts=[
                NormalizedChartSpec(
                    chart_id=table.table_id,
                    title=table.title,
                    chart_type="line",
                    labels=[str(row[0]) for row in table.rows],
                    series=[
                        NormalizedChartSeries(
                            name=table.columns[1],
                            decimal_values=[str(row[1]) for row in table.rows],
                        )
                    ],
                )
                for table in presentation.tables
                if table.title == _TABLE_TITLES["analysis.report.trend"]
                and len(table.columns) == 2
                and table.rows
                and all(row[1] is not None for row in table.rows)
            ],
            tables=[RenderTable.model_validate(item.model_dump()) for item in presentation.tables],
            detail=FrozenDetailModel(
                available=False,
                unavailable_reason="report_contains_only_verified_governed_views",
            ),
            lineage=ReportLineageModel(
                source_query_ids=[],
                metric_versions={
                    item.metric_id: item.definition_version
                    for item in resolved.metric_definition_versions
                },
                source_snapshot={
                    "source_name": _source_name(resolved.report_family),
                    "source_version": ", ".join(resolved.source_binding_versions),
                    "data_as_of": resolved.data_as_of.isoformat(),
                    "timezone": resolved.effective_settings.timezone,
                },
                source_template_id=resolved.report_profile_ref.artifact_id,
                source_template_version=str(resolved.report_profile_ref.revision),
                release_id=resolved.runtime_ref.release_id,
            ),
        )


def build_report_presentation_v4(
    *,
    reporting_period: ReportingPeriodV4,
    metric_definition_versions: tuple[MetricRefV2, ...],
    dimension_definition_versions: tuple[DimensionRefV2, ...],
    analysis_outputs: tuple[AnalysisOutputEnvelopeV2, ...],
    citation_catalogs: tuple[CitationCatalog, ...],
    delivery_plans: tuple[DeliveryPlanV2, ...],
) -> ReportPresentationSnapshotV4:
    """Freeze the allowlisted presentation values after upstream closure verification."""

    metric_ids = {item.metric_id for item in metric_definition_versions}
    dimension_ids = {item.dimension_id for item in dimension_definition_versions}
    narratives = _narratives(analysis_outputs, citation_catalogs, delivery_plans, metric_ids)
    kpis = _kpis(reporting_period, analysis_outputs, metric_ids)
    tables = _tables(analysis_outputs, metric_ids | dimension_ids)
    citation_ids = tuple(
        dict.fromkeys(
            citation_id for narrative in narratives for citation_id in narrative.citation_ids
        )
    )
    return ReportPresentationSnapshotV4(
        narratives=tuple(narratives),
        kpis=tuple(ReportPresentationKpiV4.model_validate(item.model_dump()) for item in kpis),
        tables=tuple(
            ReportPresentationTableV4.model_validate(item.model_dump()) for item in tables
        ),
        citation_ids=citation_ids,
    )


def _validate_closure(
    snapshot: ReportSnapshotV4,
    *,
    analysis_outputs: tuple[AnalysisOutputEnvelopeV2, ...],
    citation_catalogs: tuple[CitationCatalog, ...],
    delivery_plans: tuple[DeliveryPlanV2, ...],
) -> tuple[
    tuple[AnalysisOutputEnvelopeV2, ...],
    tuple[CitationCatalog, ...],
    tuple[DeliveryPlanV2, ...],
]:
    outputs = tuple(
        AnalysisOutputEnvelopeV2.model_validate(item.model_dump()) for item in analysis_outputs
    )
    catalogs = tuple(revalidate_citation_catalog(item) for item in citation_catalogs)
    plans = tuple(DeliveryPlanV2.model_validate(item.model_dump()) for item in delivery_plans)
    if not (len(outputs) == len(catalogs) == len(plans) == len(snapshot.analysis_output_refs)):
        raise ValueError("Report Snapshot v4 projection requires one aligned artifact closure")
    if tuple(_ref_payload(item.to_ref()) for item in outputs) != tuple(
        _ref_payload(item) for item in snapshot.analysis_output_refs
    ):
        raise ValueError("Report Snapshot v4 AnalysisOutput closure mismatch")
    if tuple(_ref_payload(item.to_ref()) for item in catalogs) != tuple(
        _ref_payload(item) for item in snapshot.citation_catalog_refs
    ):
        raise ValueError("Report Snapshot v4 Citation Catalog closure mismatch")
    if tuple(_ref_payload(item.to_ref()) for item in plans) != tuple(
        _ref_payload(item) for item in snapshot.delivery_plan_refs
    ):
        raise ValueError("Report Snapshot v4 DeliveryPlan closure mismatch")
    limited = False
    for output, catalog, plan, snapshot_ref in zip(
        outputs,
        catalogs,
        plans,
        snapshot.verified_analysis_snapshot_refs,
        strict=True,
    ):
        if output.outcome not in {"deliverable", "deliverable_with_limitations"}:
            raise ValueError("Report Snapshot v4 cannot project non-deliverable AnalysisOutput")
        if output.verified_snapshot is None or output.verified_snapshot_ref != snapshot_ref:
            raise ValueError("Report Snapshot v4 Verified Analysis closure mismatch")
        historical_ad_hoc = snapshot.report_family == "ad_hoc"
        if output.runtime_ref != snapshot.runtime_ref:
            raise ValueError("Report Snapshot v4 request/runtime/authorization closure mismatch")
        if not historical_ad_hoc and (
            output.request_ref != snapshot.request_ref
            or output.scope_grant_ref != snapshot.creator_provenance.authorization_ref
        ):
            raise ValueError("Report Snapshot v4 request/runtime/authorization closure mismatch")
        if historical_ad_hoc and (
            snapshot.creator_provenance.authorization_ref.grant_version
            != "authorized-scope-grant.v2"
        ):
            raise ValueError("ad hoc Report Snapshot v4 requires current V2 authorization")
        if (
            output.verified_snapshot.evidence_bundle_ref != catalog.bundle_ref
            or output.verified_snapshot.analysis_input.evidence != catalog.bundle
            or plan.analysis_output_ref != output.to_ref()
            or plan.content_inventory.verified_snapshot_ref != snapshot_ref
            or plan.content_inventory.evidence_bundle_ref != catalog.bundle_ref
            or plan.locale != snapshot.effective_settings.locale
            or plan.timezone != snapshot.effective_settings.timezone
        ):
            raise ValueError("Report Snapshot v4 Delivery closure mismatch")
        if output.produced_at > snapshot.frozen_at:
            raise ValueError("Report Snapshot v4 cannot predate Analysis output")
        limited = limited or output.outcome == "deliverable_with_limitations"
    try:
        merged_limitations = merge_analysis_limitations(
            item for output in outputs for item in output.limitations
        )
    except ValueError as exc:
        raise ValueError("Report Snapshot v4 conflicting limitation closure") from exc
    if snapshot.limitations != merged_limitations:
        raise ValueError("Report Snapshot v4 Analysis limitation closure mismatch")
    if limited != (snapshot.quality == "limited"):
        raise ValueError("Report Snapshot v4 quality does not match Analysis outcomes")
    return outputs, catalogs, plans


def _narratives(
    outputs: tuple[AnalysisOutputEnvelopeV2, ...],
    catalogs: tuple[CitationCatalog, ...],
    plans: tuple[DeliveryPlanV2, ...],
    metric_ids: set[str],
) -> list[ReportNarrativeSnapshotV1]:
    result: list[ReportNarrativeSnapshotV1] = []
    for output, catalog, plan in zip(outputs, catalogs, plans, strict=True):
        snapshot = output.verified_snapshot
        assert snapshot is not None
        evidence = {item.evidence_id: item for item in snapshot.analysis_input.evidence.items}
        citation_by_evidence = {item.evidence_id: item.citation_id for item in catalog.citations}
        allowed_claims = (
            {key for section in plan.sections for key in section.binding.claim_ids}
            if output.findings
            else set(plan.content_inventory.claim_ids)
        )
        allowed_citations = set(plan.citation_ids)
        for claim in (*snapshot.verified_claims, *output.findings):
            evidence_ids = tuple(item.evidence_id for item in claim.evidence_refs)
            claim_metrics = {
                evidence[item].candidate.content.observation.metric_id
                for item in evidence_ids
                if item in evidence
            }
            if claim.claim_id not in allowed_claims or not claim_metrics <= metric_ids:
                continue
            try:
                citation_ids = tuple(citation_by_evidence[item] for item in evidence_ids)
            except KeyError as exc:
                raise ValueError("Report Snapshot v4 Claim lacks an Evidence citation") from exc
            if not set(citation_ids) <= allowed_citations:
                raise ValueError("Report Snapshot v4 Claim citation is outside DeliveryPlan")
            result.append(
                ReportNarrativeSnapshotV1(
                    narrative_id=f"narrative:{claim.claim_id}",
                    placement="executive",
                    title="已验证结论",
                    body=claim.text,
                    claim_text_hash=canonical_sha256(
                        {"claim_id": claim.claim_id, "text": claim.text}
                    ),
                    claim_ids=(claim.claim_id,),
                    citation_ids=citation_ids,
                    evidence_ids=evidence_ids,
                )
            )
    return result


def _kpis(
    reporting_period: ReportingPeriodV4,
    outputs: tuple[AnalysisOutputEnvelopeV2, ...],
    metric_ids: set[str],
) -> list[RenderKpi]:
    period = reporting_period.primary_window
    expected_start = period.start_at.date()
    expected_end = (period.end_at_exclusive - timedelta(microseconds=1)).date()
    found: dict[str, tuple[object, object]] = {}
    for output in outputs:
        primary_views = tuple(
            view
            for view in output.verified_data_views
            if view.title_key == "analysis.report.primary"
        )
        if not primary_views:
            primary_views = tuple(
                view
                for view in output.verified_data_views
                if view.title_key in {"analysis.summary." + key for key in metric_ids}
            )
        for view in primary_views or output.verified_data_views:
            columns = {item.column_id: item for item in view.columns}
            for row in view.rows:
                for cell in row.cells:
                    if cell.metric_id not in metric_ids:
                        continue
                    if cell.period_start != expected_start or cell.period_end != expected_end:
                        continue
                    if cell.status != "supported" or cell.value is None:
                        raise ValueError("Report Snapshot v4 core KPI is not supported")
                    if cell.metric_id in found:
                        raise ValueError("Report Snapshot v4 core KPI resolves more than once")
                    found[cell.metric_id] = (cell, columns[cell.column_id])
    if set(found) != metric_ids:
        raise ValueError("Report Snapshot v4 core KPI set is incomplete")
    comparison_values = {}
    comparison_rates = {}
    for output in outputs:
        if output.verified_snapshot is None or not any(
            getattr(item.candidate.content.observation.report_window, "schema_version", None)
            == "analytics-report-window.v2"
            for item in output.verified_snapshot.analysis_input.evidence.items
        ):
            continue
        for view in output.verified_data_views:
            if view.title_key in {
                "analysis.report.previous_period",
                "analysis.report.year_over_year",
            }:
                for row in view.rows:
                    for cell in row.cells:
                        if cell.metric_id in metric_ids and cell.status == "supported":
                            comparison_values[cell.metric_id] = _exact_text(cell.value)
        if output.verified_snapshot is not None:
            for calculation in output.verified_snapshot.calculations:
                if calculation.formula_id == "period_percent_change":
                    for metric in output.verified_snapshot.analysis_input.directive.metric_refs:
                        comparison_rates[metric.metric_id] = _exact_text(calculation.result_decimal)
    return [
        RenderKpi(
            metric_id=metric_id,
            label=_LABELS.get(metric_id, metric_id),
            raw_decimal_string=_exact_text(found[metric_id][0].value),
            display_value=_display(metric_id, found[metric_id][0].value),
            unit=found[metric_id][1].unit,
            status="ready",
            comparison_value=comparison_values.get(metric_id),
            comparison_rate=comparison_rates.get(metric_id),
        )
        for metric_id in sorted(metric_ids, key=_metric_order)
    ]


def _tables(
    outputs: tuple[AnalysisOutputEnvelopeV2, ...],
    allowed_semantics: set[str],
) -> list[RenderTable]:
    result: list[RenderTable] = []
    for output in outputs:
        for view in output.verified_data_views:
            if view.title_key.startswith("analysis.summary."):
                continue
            columns = [item for item in view.columns if item.semantic_field_id in allowed_semantics]
            if not columns:
                continue
            value_columns = [
                item for item in columns if item.semantic_field_id not in _TIME_DIMENSION_IDS
            ]
            rows: list[tuple[date, date, list[str | int | bool | None]]] = []
            for row in view.rows:
                periods = {(cell.period_start, cell.period_end) for cell in row.cells}
                if len(periods) != 1:
                    raise ValueError("Report Snapshot v4 table row has inconsistent periods")
                period_start, period_end = next(iter(periods))
                if period_start is None or period_end is None:
                    raise ValueError("Report Snapshot v4 table row requires a verified period")
                cells = {cell.column_id: cell for cell in row.cells}
                rows.append(
                    (
                        period_start,
                        period_end,
                        [
                            _period_label(period_start, period_end),
                            *(
                                _stable_presentation_cell(cells[column.column_id].value)
                                for column in value_columns
                            ),
                        ],
                    )
                )
            rows.sort(key=lambda item: (item[0], item[1]))
            result.append(
                RenderTable(
                    table_id=view.data_view_id,
                    title=_TABLE_TITLES.get(view.title_key, "数据表"),
                    columns=[
                        _PERIOD_COLUMN_LABEL,
                        *(
                            _LABELS.get(item.semantic_field_id, item.label_key)
                            for item in value_columns
                        ),
                    ],
                    rows=[item[2] for item in rows],
                    total_rows=len(rows),
                    is_detail=False,
                )
            )
    return result


def _period_label(period_start: date, period_end: date) -> str:
    if period_start == period_end:
        return period_start.isoformat()
    return f"{period_start.isoformat()} 至 {period_end.isoformat()}"


def _metric_order(metric_id: str) -> tuple[int, str]:
    preferred = (
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
        "shipment_count",
        "delivery_quantity_total",
    )
    return (preferred.index(metric_id) if metric_id in preferred else len(preferred), metric_id)


def _display(metric_id: str, value: object) -> str:
    if isinstance(value, Decimal):
        return f"{value:,.0f}" if metric_id.endswith("count") else f"{value:,.2f}"
    return str(value)


def _exact_text(value: object) -> str:
    return format(value, "f") if isinstance(value, Decimal) else str(value)


def _stable_presentation_cell(value: object) -> str | int | bool | None:
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Report Snapshot v4 presentation decimals must be finite")
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat(timespec="microseconds")
    if isinstance(value, date):
        return value.isoformat()
    raise ValueError("Report Snapshot v4 presentation cells require stable scalar values")


def _source_name(family: str) -> str:
    return {
        "sales_standard_v1": "受治理销售数据源",
        "logistics_standard_v1": "受治理物流数据源",
        "ad_hoc": "受治理分析结果",
    }[family]


def _ref_payload(ref: object) -> dict[str, object]:
    return ref.model_dump(mode="json", round_trip=True)


__all__ = ["ReportSnapshotV4RenderModelBuilder", "build_report_presentation_v4"]
