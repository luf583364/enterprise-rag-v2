"""Pure P0 Delivery coordinator for one governed sales Analysis output."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import TypeAlias

from pydantic import ValidationError

from app.domain.agent_run.analysis_output_v2 import (
    AnalysisOutputEnvelopeV2,
    P0_MONTHLY_SALES_TITLE_KEY,
    VerifiedDataViewV2,
    canonical_p0_sales_column_label_key,
    is_p0_monthly_sales_view,
)
from app.domain.agent_run.answer_view_model import (
    CitationsBlockV1,
    DataTableColumnV1,
    LimitationItemV1,
    LimitationsBlockV1,
)
from app.domain.agent_run.answer_view_model_v2 import (
    AnswerBlockV2,
    AnswerViewModelV2,
    ChartBlockV2,
    ChartSeriesV2,
    DataTableBlockV2,
    DataTableCellV2,
    DataTableRowV2,
    MetricGridBlockV2,
    MetricItemV2,
)
from app.domain.agent_run.delivery_v1 import (
    ChartOptionsV1,
    CitationsOptionsV1,
    ContentBindingV1,
    DataTableOptionsV1,
    DeliveryRequestV1,
    DeliverySectionSpecV1,
    LimitationsOptionsV1,
    MetricGridOptionsV1,
)
from app.domain.agent_run.delivery_v2 import (
    DeliveryContentInventoryV2,
    DeliveryPlanRequestV2,
    DeliveryPlanResultV2,
    DeliveryPlanV2,
)
from app.domain.agent_run.claims_v3 import (
    PERIOD_ABSOLUTE_CHANGE_FORMULA_ID,
    PERIOD_PERCENT_CHANGE_FORMULA_ID,
)
from app.domain.agent_run.evidence_v2 import EvidenceCitationCatalogV2
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.snapshot_v2 import ReportSnapshotV2

DeliveryArtifactsV2: TypeAlias = tuple[
    DeliveryPlanResultV2,
    AnswerViewModelV2 | None,
    ReportSnapshotV2 | None,
]

_NUMERIC_TYPES = frozenset({"integer", "decimal", "percentage", "currency"})
_CATEGORY_TYPES = frozenset({"string", "date", "datetime", "status"})
_CHART_ACCESSIBLE_SUMMARY = (
    "\u56fe\u8868\u6570\u636e\u4e0e\u53ef\u8bbf\u95ee\u8868\u683c\u4e00\u81f4\u3002"
)

__all__ = [
    "DeliveryArtifactsV2",
    "GovernedSalesDeliveryCoordinator",
    "GovernedStandardDeliveryCoordinator",
    "project_governed_answer_blocks_v2",
]

_AMOUNT_METRICS = frozenset({"sales_amount_total", "sales_actual_payable_total"})
_SOURCE_CURRENCY_UNCONFIRMED = "SOURCE_CURRENCY_UNCONFIRMED"
_SAFE_CALCULATION_BLOCK_KINDS = frozenset(
    {"metric_grid", "data_table", "chart", "limitations", "citations"}
)


class GovernedSalesDeliveryCoordinator:
    """Project one Analysis artifact through the existing V2 Delivery chain."""

    def deliver(
        self,
        analysis_output: AnalysisOutputEnvelopeV2,
        *,
        delivery_request: DeliveryRequestV1,
        citation_catalog: EvidenceCitationCatalogV2,
        analysis_directive: AnalysisDirectiveV2,
        frozen_at: datetime,
    ) -> DeliveryArtifactsV2:
        if delivery_request.request_ref != analysis_output.request_ref:
            return (
                _terminal_result(
                    analysis_output,
                    delivery_request,
                    outcome="refused",
                    reason_codes=("DELIVERY_REQUEST_LINEAGE_MISMATCH",),
                ),
                None,
                None,
            )
        if frozen_at.tzinfo is None or frozen_at.utcoffset() is None:
            raise ValueError("Report frozen_at must be timezone-aware")
        if frozen_at < delivery_request.requested_at or frozen_at < analysis_output.produced_at:
            raise ValueError("Report cannot be frozen before its request or Analysis output")
        grant = analysis_output.scope_grant_ref
        if not grant.issued_at <= frozen_at < grant.expires_at:
            raise ValueError("Report freeze requires an active ScopeGrant")
        if analysis_output.outcome == "not_ready":
            return (
                _terminal_result(
                    analysis_output,
                    delivery_request,
                    outcome="not_deliverable",
                    reason_codes=("DELIVERY_ANALYSIS_OUTPUT_NOT_READY",),
                ),
                None,
                None,
            )
        if analysis_output.outcome == "refused":
            return (
                _terminal_result(
                    analysis_output,
                    delivery_request,
                    outcome="refused",
                    reason_codes=("DELIVERY_ANALYSIS_OUTPUT_REFUSED",),
                ),
                None,
                None,
            )
        snapshot = analysis_output.verified_snapshot
        if snapshot is None:
            return (
                _terminal_result(
                    analysis_output,
                    delivery_request,
                    outcome="refused",
                    reason_codes=("DELIVERY_VERIFIED_SNAPSHOT_MISSING",),
                ),
                None,
                None,
            )
        try:
            if (
                snapshot.analysis_directive_ref.model_dump()
                != analysis_directive.to_ref().model_dump()
            ):
                raise ValueError("Analysis Directive lineage mismatch")
            inventory = DeliveryContentInventoryV2.from_sources(
                snapshot=snapshot,
                analysis_output=analysis_output,
                citation_catalog=citation_catalog,
            )
            DeliveryPlanRequestV2(
                idempotency_key=_stable_id(
                    "delivery-idempotency",
                    {
                        "analysis_output_ref": analysis_output.to_ref().model_dump(mode="json"),
                        "delivery_request": delivery_request.model_dump(mode="json"),
                    },
                ),
                analysis_output=analysis_output,
                analysis_output_ref=analysis_output.to_ref(),
                delivery_request=delivery_request,
                citation_catalog=citation_catalog,
                content_inventory=inventory,
            )
        except (ValueError, ValidationError):
            return (
                _terminal_result(
                    analysis_output,
                    delivery_request,
                    outcome="refused",
                    reason_codes=("DELIVERY_INPUT_CLOSURE_REFUSED",),
                ),
                None,
                None,
            )

        if snapshot.calculations:
            sections, blocks, degraded_reasons = project_governed_answer_blocks_v2(
                analysis_output,
                delivery_request=delivery_request,
                citation_catalog=citation_catalog,
            )
        else:
            sections, blocks, degraded_reasons = _project_sections(
                analysis_output,
                delivery_request,
                citation_catalog,
            )
        if not sections or len(sections) > delivery_request.max_inline_blocks:
            return (
                _terminal_result(
                    analysis_output,
                    delivery_request,
                    outcome="refused",
                    reason_codes=("DELIVERY_INLINE_BLOCK_BUDGET_EXCEEDED",),
                ),
                None,
                None,
            )

        limited = analysis_output.outcome == "deliverable_with_limitations"
        reasons = tuple(
            dict.fromkeys(
                (
                    "DELIVERY_PLAN_DEGRADED"
                    if limited or degraded_reasons
                    else "DELIVERY_PLAN_READY",
                    *(("DELIVERY_ANALYSIS_OUTPUT_LIMITED",) if limited else ()),
                    *degraded_reasons,
                )
            )
        )
        outcome = "planned_degraded" if limited or degraded_reasons else "planned"
        plan = DeliveryPlanV2.create(
            delivery_plan_id=_stable_id(
                "delivery-plan",
                {
                    "analysis_output_ref": analysis_output.to_ref().model_dump(mode="json"),
                    "delivery_request": delivery_request.model_dump(mode="json"),
                    "sections": tuple(item.model_dump(mode="json") for item in sections),
                },
            ),
            analysis_output_ref=analysis_output.to_ref(),
            analysis_output_hash=analysis_output.content_hash,
            request_ref=analysis_output.request_ref,
            content_inventory=inventory,
            surface=delivery_request.surface,
            format=delivery_request.format,
            detail_level=delivery_request.detail_level,
            locale=delivery_request.locale,
            timezone=delivery_request.timezone,
            sections=sections,
            citation_ids=inventory.citation_ids,
            created_at=delivery_request.requested_at,
        )
        result = DeliveryPlanResultV2.create(
            result_id=_stable_id(
                "delivery-plan-result",
                {
                    "plan_ref": plan.to_ref().model_dump(mode="json"),
                    "outcome": outcome,
                    "reason_codes": reasons,
                },
            ),
            outcome=outcome,
            plan=plan,
            reason_codes=reasons,
        )
        answer = AnswerViewModelV2.create_from_plan(
            view_model_id=_stable_id(
                "answer-view",
                {
                    "delivery_result_ref": result.to_ref().model_dump(mode="json"),
                    "blocks": tuple(item.model_dump(mode="json") for item in blocks),
                },
            ),
            delivery_plan=plan,
            content_inventory=inventory,
            analysis_output=analysis_output,
            verified_snapshot=snapshot,
            citation_catalog=citation_catalog,
            status="partial" if outcome == "planned_degraded" else "ready",
            blocks=blocks,
            reason_codes=reasons,
            created_at=delivery_request.requested_at,
        )
        report = ReportSnapshotV2.freeze(
            report_snapshot_id=_stable_id(
                "report-snapshot",
                {"answer_view_ref": answer.to_ref().model_dump(mode="json")},
            ),
            answer_view=answer,
            delivery_plan=plan,
            analysis_output=analysis_output,
            verified_analysis_snapshot=snapshot,
            citation_catalog=citation_catalog,
            analysis_directive=analysis_directive,
            frozen_at=frozen_at,
        )
        return result, answer, report


def _project_sections(
    output: AnalysisOutputEnvelopeV2,
    request: DeliveryRequestV1,
    catalog: EvidenceCitationCatalogV2,
    *,
    include_period_sums: bool = False,
) -> tuple[tuple[DeliverySectionSpecV1, ...], tuple[AnswerBlockV2, ...], tuple[str, ...]]:
    sections: list[DeliverySectionSpecV1] = []
    blocks: list[AnswerBlockV2] = []
    degraded: list[str] = []
    citation_by_evidence = {item.evidence_id: item.citation_id for item in catalog.citations}

    if include_period_sums:
        _append_calculation_metric_grid(
            output,
            citation_by_evidence,
            sections=sections,
            blocks=blocks,
        )

    for view in output.verified_data_views:
        if len(view.rows) > request.max_inline_rows:
            degraded.append("DELIVERY_FULL_TABLE_EXCEEDS_INLINE_ROW_BUDGET")
            continue
        if not _table_is_representable(view):
            degraded.append("DELIVERY_FULL_TABLE_NOT_REPRESENTABLE")
            continue
        binding = _view_binding(view)
        table_section = _section(
            kind="data_table",
            label_key=_view_label(view),
            binding=binding,
            options=DataTableOptionsV1(max_inline_rows=request.max_inline_rows),
            suffix=view.data_view_id,
        )
        table = _table_block(table_section, view, citation_by_evidence)
        chart = _chart_block(view, table, binding)
        if chart is not None:
            chart_section = _section(
                kind="chart",
                label_key=_view_label(view),
                binding=binding,
                options=ChartOptionsV1(chart_type="line"),
                suffix=view.data_view_id,
            )
            chart = chart.model_copy(
                update={
                    "block_id": chart_section.section_id,
                    "order": len(sections),
                }
            )
            chart_section = chart_section.model_copy(update={"order": len(sections)})
            sections.append(chart_section)
            blocks.append(chart)
        else:
            degraded.append("DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE")
        table_section = table_section.model_copy(update={"order": len(sections)})
        table = table.model_copy(update={"order": len(sections)})
        sections.append(table_section)
        blocks.append(table)

    if output.limitations:
        evidence_ids = tuple(
            dict.fromkeys(
                evidence_id for item in output.limitations for evidence_id in item.evidence_ids
            )
        )
        section = _section(
            kind="limitations",
            label_key="delivery.limitations",
            binding=ContentBindingV1(
                limitation_ids=tuple(item.limitation_id for item in output.limitations),
                evidence_ids=evidence_ids,
            ),
            options=LimitationsOptionsV1(),
        ).model_copy(update={"order": len(sections)})
        sections.append(section)
        blocks.append(
            LimitationsBlockV1(
                block_id=section.section_id,
                label=section.label_key,
                order=section.order,
                binding=section.binding,
                citation_ids=_citation_ids(evidence_ids, citation_by_evidence),
                items=tuple(
                    LimitationItemV1(
                        limitation_id=item.limitation_id,
                        code=item.code,
                        message=item.message,
                        severity=item.severity,
                    )
                    for item in output.limitations
                ),
                visibility="secondary",
            )
        )

    evidence_ids = tuple(item.evidence_id for item in catalog.citations)
    if evidence_ids:
        section = _section(
            kind="citations",
            label_key="delivery.citations",
            binding=ContentBindingV1(evidence_ids=evidence_ids),
            options=CitationsOptionsV1(),
        ).model_copy(update={"order": len(sections)})
        sections.append(section)
        blocks.append(
            CitationsBlockV1(
                block_id=section.section_id,
                label=section.label_key,
                order=section.order,
                binding=section.binding,
                citation_ids=_citation_ids(evidence_ids, citation_by_evidence),
                display="capsules",
                visibility="details",
            )
        )
    return tuple(sections), tuple(blocks), tuple(dict.fromkeys(degraded))


def project_governed_answer_blocks_v2(
    output: AnalysisOutputEnvelopeV2,
    *,
    delivery_request: DeliveryRequestV1,
    citation_catalog: EvidenceCitationCatalogV2,
) -> tuple[tuple[DeliverySectionSpecV1, ...], tuple[AnswerBlockV2, ...], tuple[str, ...]]:
    """Pure V2 projection; it performs no transport, persistence, or Report work."""

    sections, blocks, degraded = _project_sections(
        output,
        delivery_request,
        citation_catalog,
        include_period_sums=True,
    )
    if any(block.kind not in _SAFE_CALCULATION_BLOCK_KINDS for block in blocks):
        raise ValueError("governed calculation projection emitted an unsupported Answer block")
    if any(isinstance(block, ChartBlockV2) and block.chart_type != "line" for block in blocks):
        raise ValueError("governed period_sum projection only permits line charts")
    return sections, blocks, degraded


def _append_calculation_metric_grid(
    output: AnalysisOutputEnvelopeV2,
    citation_by_evidence: dict[str, str],
    *,
    sections: list[DeliverySectionSpecV1],
    blocks: list[AnswerBlockV2],
) -> None:
    snapshot = output.verified_snapshot
    if snapshot is None or not snapshot.calculations:
        return
    calculations = snapshot.calculations
    approved_registered = {
        PERIOD_ABSOLUTE_CHANGE_FORMULA_ID,
        PERIOD_PERCENT_CHANGE_FORMULA_ID,
    }
    if any(
        item.calculation_kind != "period_sum"
        and (
            item.calculation_kind != "registered_formula"
            or item.formula_id not in approved_registered
        )
        for item in calculations
    ):
        raise ValueError("safe Answer projection received an unapproved calculation")
    limitation_codes = {item.code for item in output.limitations}
    if any(item.formula_id in _AMOUNT_METRICS for item in calculations) and (
        _SOURCE_CURRENCY_UNCONFIRMED not in limitation_codes
    ):
        raise ValueError("amount period_sum requires the source currency limitation")
    for item in calculations:
        if item.formula_id in _AMOUNT_METRICS and item.unit is not None:
            raise ValueError("unconfirmed amount period_sum cannot expose a currency unit")
        if item.formula_id == "delivery_quantity_total" and item.unit != "tonne":
            raise ValueError("delivery quantity period_sum must be presented in tonne")
    evidence_ids = tuple(
        dict.fromkeys(
            evidence_id
            for calculation in calculations
            for evidence_id in calculation.input_evidence_ids
        )
    )
    binding = ContentBindingV1(
        calculation_ids=tuple(item.calculation_id for item in calculations),
        evidence_ids=evidence_ids,
    )
    section = _section(
        kind="metric_grid",
        label_key="delivery.period_sum_metrics",
        binding=binding,
        options=MetricGridOptionsV1(),
        suffix=canonical_sha256(binding),
    ).model_copy(update={"order": len(sections)})
    sections.append(section)
    blocks.append(
        MetricGridBlockV2(
            block_id=section.section_id,
            label=section.label_key,
            order=section.order,
            binding=binding,
            citation_ids=_citation_ids(evidence_ids, citation_by_evidence),
            items=tuple(
                MetricItemV2(
                    metric_id=item.formula_id,
                    label=f"metric.{item.formula_id}",
                    value_type="decimal",
                    value=item.result_decimal,
                    formatted_value=_format_calculation(item),
                    unit=item.unit,
                    calculation_id=item.calculation_id,
                    evidence_ids=item.input_evidence_ids,
                )
                for item in calculations
            ),
        )
    )


def _format_calculation(item) -> str:
    if item.formula_id == PERIOD_PERCENT_CHANGE_FORMULA_ID:
        displayed = item.result_decimal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return f"{format(displayed, 'f')}%"
    return _format_value(item.result_decimal, item.unit) or ""


def _table_is_representable(view: VerifiedDataViewV2) -> bool:
    return bool(view.rows) and all(
        cell.status == "supported" and cell.value is not None
        for row in view.rows
        for cell in row.cells
    )


def _view_binding(view: VerifiedDataViewV2) -> ContentBindingV1:
    return ContentBindingV1(
        data_view_ids=(view.data_view_id,),
        comparison_matrix_ids=(
            (view.source_matrix_ref,) if view.source_matrix_ref is not None else ()
        ),
        calculation_ids=view.source_calculation_ids,
        evidence_ids=tuple(
            dict.fromkeys(
                evidence_id
                for row in view.rows
                for cell in row.cells
                for evidence_id in cell.evidence_ids
            )
        ),
    )


def _table_block(
    section: DeliverySectionSpecV1,
    view: VerifiedDataViewV2,
    citation_by_evidence: dict[str, str],
) -> DataTableBlockV2:
    units = {item.column_id: item.unit for item in view.columns}
    return DataTableBlockV2(
        block_id=section.section_id,
        label=_view_label(view),
        order=section.order,
        binding=section.binding,
        citation_ids=_citation_ids(section.binding.evidence_ids, citation_by_evidence),
        data_view_id=view.data_view_id,
        columns=tuple(
            DataTableColumnV1(
                column_id=item.column_id,
                label=_column_label(view, item.semantic_field_id, item.label_key),
                value_type=item.value_type,
                unit=item.unit,
            )
            for item in view.columns
        ),
        rows=tuple(
            DataTableRowV2(
                row_id=row.row_id,
                cells=tuple(
                    DataTableCellV2(
                        column_id=cell.column_id,
                        value_type=cell.value_type,
                        value=cell.value,
                        formatted_value=_format_value(cell.value, units[cell.column_id]),
                        status=cell.status,
                        citation_ids=_citation_ids(cell.evidence_ids, citation_by_evidence),
                    )
                    for cell in row.cells
                ),
            )
            for row in view.rows
        ),
        row_count=len(view.rows),
        preview_row_count=len(view.rows),
    )


def _chart_block(
    view: VerifiedDataViewV2,
    table: DataTableBlockV2,
    binding: ContentBindingV1,
) -> ChartBlockV2 | None:
    if view.kind != "time_series":
        return None
    category_columns = tuple(item for item in view.columns if item.value_type in _CATEGORY_TYPES)
    value_columns = tuple(item for item in view.columns if item.value_type in _NUMERIC_TYPES)
    if len(category_columns) != 1 or not value_columns:
        return None
    category = category_columns[0]
    categories = tuple(
        next(cell for cell in row.cells if cell.column_id == category.column_id).formatted_value
        or ""
        for row in table.rows
    )
    if not categories or any(not item for item in categories):
        return None
    series = []
    for column in value_columns:
        cells = tuple(
            next(cell for cell in row.cells if cell.column_id == column.column_id)
            for row in view.rows
        )
        if any(cell.status != "supported" or cell.value is None for cell in cells):
            return None
        series.append(
            ChartSeriesV2(
                series_id=_stable_id(
                    "chart-series",
                    {"data_view_id": view.data_view_id, "column_id": column.column_id},
                ),
                label=_column_label(view, column.semantic_field_id, column.label_key),
                value_type=column.value_type,
                values=tuple(cell.value for cell in cells),
                data_view_id=view.data_view_id,
                evidence_ids=tuple(
                    dict.fromkeys(
                        evidence_id for cell in cells for evidence_id in cell.evidence_ids
                    )
                ),
            )
        )
    return ChartBlockV2(
        block_id="chart-placeholder",
        label=_view_label(view),
        order=0,
        binding=binding,
        citation_ids=table.citation_ids,
        chart_type="line",
        title=_view_label(view),
        categories=categories,
        series=tuple(series),
        accessible_summary=_CHART_ACCESSIBLE_SUMMARY,
        accessible_table_block_id=table.block_id,
    )


def _section(
    *,
    kind: str,
    label_key: str,
    binding: ContentBindingV1,
    options: object,
    suffix: str | None = None,
) -> DeliverySectionSpecV1:
    return DeliverySectionSpecV1(
        section_id=_stable_id(
            "delivery-section",
            {"kind": kind, "label_key": label_key, "suffix": suffix},
        ),
        kind=kind,
        label_key=label_key,
        order=0,
        binding=binding,
        options=options,
    )


def _view_label(view: VerifiedDataViewV2) -> str:
    return P0_MONTHLY_SALES_TITLE_KEY if is_p0_monthly_sales_view(view) else view.title_key


def _column_label(view: VerifiedDataViewV2, semantic_field_id: str, label_key: str) -> str:
    return (
        canonical_p0_sales_column_label_key(semantic_field_id)
        if is_p0_monthly_sales_view(view)
        else label_key
    )


def _citation_ids(
    evidence_ids: Iterable[str],
    citation_by_evidence: dict[str, str],
) -> tuple[str, ...]:
    return tuple(citation_by_evidence[item] for item in dict.fromkeys(evidence_ids))


def _format_value(value: object, unit: str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, float):
        raise ValueError("governed Delivery presentation forbids float values")
    rendered = format(value, "f") if isinstance(value, Decimal) else str(value)
    return f"{rendered} {unit}" if unit is not None else rendered


def _terminal_result(
    output: AnalysisOutputEnvelopeV2,
    request: DeliveryRequestV1,
    *,
    outcome: str,
    reason_codes: tuple[str, ...],
) -> DeliveryPlanResultV2:
    return DeliveryPlanResultV2.create(
        result_id=_stable_id(
            "delivery-plan-result",
            {
                "analysis_output_id": output.analysis_output_id,
                "analysis_output_hash": output.content_hash,
                "delivery_request": request.model_dump(mode="json"),
                "outcome": outcome,
                "reason_codes": reason_codes,
            },
        ),
        outcome=outcome,
        reason_codes=reason_codes,
    )


def _stable_id(prefix: str, value: object) -> str:
    return f"{prefix}-{canonical_sha256(value)[:24]}"


# Neutral public name for additional governed standard report families.
GovernedStandardDeliveryCoordinator = GovernedSalesDeliveryCoordinator
