"""Pure P0 Delivery coordinator for one governed sales Analysis output."""

from __future__ import annotations

from app.domain.analytics.monthly_summary import HALF_PREFIX, PREFIX as MONTHLY_SUMMARY_PREFIX
from app.domain.agent_run.analytics_explanation import (
    output_narrative,
    output_narrative_sections,
)

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import TypeAlias, Protocol, Literal

from pydantic import ValidationError

from app.domain.agent_run.analysis_output_v2 import (
    AnalysisOutputEnvelopeV2,
    P0_MONTHLY_SALES_TITLE_KEY,
    VerifiedDataViewV2,
    canonical_p0_sales_column_label_key,
    is_p0_monthly_sales_view,
)
from app.domain.agent_run.answer_view_model import (
    ActionsBlockV1,
    ArtifactBlockV1,
    ArtifactDescriptorV1,
    DeliveryActionV1,
    CitationsBlockV1,
    DataTableColumnV1,
    LimitationItemV1,
    LimitationsBlockV1,
    SummaryBlockV1,
    KeyFindingsBlockV1,
    FindingItemV1,
)
from app.domain.agent_run.answer_view_model_v2 import (
    ReportInlineKpiV1,
    ReportInlineSummaryV1,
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
    ActionOptionsV1,
    ArtifactOptionsV1,
    ChartOptionsV1,
    CitationsOptionsV1,
    ContentBindingV1,
    DataTableOptionsV1,
    DeliveryRequestV1,
    DeliverySectionSpecV1,
    LimitationsOptionsV1,
    MetricGridOptionsV1,
    SummaryOptionsV1,
    KeyFindingsOptionsV1,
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
from app.domain.agent_run.evidence_v3 import CitationCatalog, revalidate_citation_catalog
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.snapshot_v2 import ReportSnapshotV2
from app.domain.reporting.snapshot_v4 import ReportSnapshotRequestAssociationV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.reporting.render_model import REPORT_LIMITATION_MESSAGES

DeliveryArtifactsV2: TypeAlias = tuple[
    DeliveryPlanResultV2,
    AnswerViewModelV2 | None,
    ReportSnapshotV2 | None,
]


class ReportDeliveryObserverV1(Protocol):
    """Declared Delivery-to-orchestrator handoff, never an Execution callback."""

    def publish(self, view: AnswerViewModelV2) -> None: ...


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
    "build_report_answer_view",
    "ReportDeliveryObserverV1",
]

_AMOUNT_METRICS = frozenset({"sales_amount_total", "sales_actual_payable_total"})
_SOURCE_CURRENCY_UNCONFIRMED = "SOURCE_CURRENCY_UNCONFIRMED"
_SAFE_CALCULATION_BLOCK_KINDS = frozenset(
    {"summary", "key_findings", "metric_grid", "data_table", "chart", "limitations", "citations"}
)


class GovernedSalesDeliveryCoordinator:
    """Project one Analysis artifact through the existing V2 Delivery chain."""

    def __init__(self, *, compose_chat: bool = False) -> None:
        self._compose_chat = compose_chat

    def deliver(
        self,
        analysis_output: AnalysisOutputEnvelopeV2,
        *,
        delivery_request: DeliveryRequestV1,
        citation_catalog: CitationCatalog,
        analysis_directive: AnalysisDirectiveV2,
        frozen_at: datetime,
    ) -> DeliveryArtifactsV2:
        citation_catalog = revalidate_citation_catalog(citation_catalog)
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

        sections, blocks, degraded_reasons = project_governed_answer_blocks_v2(
            analysis_output,
            delivery_request=delivery_request,
            citation_catalog=citation_catalog,
            compose_chat=self._compose_chat,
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


def _supports_chat_trend(view: VerifiedDataViewV2) -> bool:
    """Only join adjacent, aligned verified periods. Never infer dates from labels."""
    if view.kind != "time_series" or len(view.rows) < 2:
        return False
    units = {column.unit for column in view.columns if column.value_type in _NUMERIC_TYPES}
    # The governed monthly view has an existing per-metric chart selector.
    if len(units) > 1 and not is_p0_monthly_sales_view(view):
        return False
    previous_end = None
    for row in view.rows:
        periods = {(cell.period_start, cell.period_end) for cell in row.cells}
        if len(periods) != 1:
            return False
        start, end = periods.pop()
        if start is None or end is None or start > end:
            return False
        # Observation ends are inclusive, unlike query windows.
        if previous_end is not None and (start - previous_end).days != 1:
            return False
        previous_end = end
    return True


def _chat_reading_order(
    pairs: list[tuple[DeliverySectionSpecV1, AnswerBlockV2]],
    request: DeliveryRequestV1,
    degraded: list[str],
    *,
    legacy_chat: bool,
) -> list[tuple[DeliverySectionSpecV1, AnswerBlockV2]]:
    """Select optional visuals after reserving all facts, limitations and sources."""
    chart_slots = max(0, request.max_inline_blocks - sum(b.kind != "chart" for _, b in pairs))
    charts = [b for _, b in pairs if b.kind == "chart"]
    if not legacy_chat and len(charts) > chart_slots:
        omitted = {b.block_id for b in charts[chart_slots:]}
        pairs = [pair for pair in pairs if pair[1].block_id not in omitted]
        degraded.append("DELIVERY_OPTIONAL_CHART_BUDGET_EXCEEDED")

    has_chart = any(b.kind == "chart" for _, b in pairs)

    def priority(pair: tuple[DeliverySectionSpecV1, AnswerBlockV2]) -> int:
        block = pair[1]
        if block.kind in {"summary", "limitations"}:
            return 0
        if block.kind in {"chart", "data_table"}:
            return 2 if has_chart else 1
        if block.kind == "metric_grid":
            if block.visibility == "details":
                return 4
            return 1 if has_chart else 2
        return 5 if block.kind == "citations" else 3

    if not legacy_chat:
        pairs.sort(key=priority)
    for label, anchor_kind, anchor_label in (
        ("补充指标说明", "metric_grid", "delivery.metrics.supplementary"),
        ("季度对照说明", "metric_grid", "delivery.metrics.quarters"),
        ("月度走势说明", "chart" if has_chart else "data_table", None),
    ):
        explanation = next(
            (p for p in pairs if p[1].kind == "summary" and p[1].label == label), None
        )
        anchor = next(
            (
                p
                for p in pairs
                if p[1].kind == anchor_kind and (anchor_label is None or p[1].label == anchor_label)
            ),
            None,
        )
        if explanation is not None and anchor is not None:
            pairs.remove(explanation)
            pairs.insert(pairs.index(anchor) + 1, explanation)
    return pairs


def _project_sections(
    output: AnalysisOutputEnvelopeV2,
    request: DeliveryRequestV1,
    catalog: CitationCatalog,
    *,
    include_period_sums: bool = False,
    compose_chat: bool = False,
    legacy_chat: bool = False,
    comparison_lead: bool = False,
) -> tuple[tuple[DeliverySectionSpecV1, ...], tuple[AnswerBlockV2, ...], tuple[str, ...]]:
    sections: list[DeliverySectionSpecV1] = []
    blocks: list[AnswerBlockV2] = []
    degraded: list[str] = []
    citation_by_evidence = {item.evidence_id: item.citation_id for item in catalog.citations}
    compose_chat = compose_chat and request.surface == "chat"
    shapes = (
        output.verified_snapshot.analysis_input.directive.requested_output_shapes
        if compose_chat
        else ()
    )
    concise = compose_chat and shapes == ("answer",)

    if include_period_sums:
        snapshot = output.verified_snapshot
        narrative = output_narrative(output)
        if output.explanation is not None and output.explanation.outcome != "verified":
            degraded.append(output.explanation.reason_code)
        if (
            concise
            and not legacy_chat
            and not comparison_lead
            and snapshot.analysis_input.directive.period_comparison == "calendar_halves"
        ):
            # Previously frozen short comparisons used the original monthly heading.
            comparison_label = "月度走势说明" if output.findings else "核心发现"
            narrative_sections = tuple(
                section
                for section in output_narrative_sections(output)
                if section[0] == comparison_label
            )
        elif compose_chat:
            narrative_sections = output_narrative_sections(
                output, concise=concise, comparison_lead=comparison_lead
            )
        else:
            narrative_sections = (("结果解读", narrative),) if narrative is not None else ()
        for label, body in narrative_sections:
            if (
                compose_chat
                and output.findings
                and label == "核心发现"
                and (output.explanation is None or output.explanation.outcome == "degraded")
            ):
                continue
            evidence_ids = tuple(
                dict.fromkeys(
                    key for item in snapshot.calculations for key in item.input_evidence_ids
                )
            )
            section = _section(
                kind="summary",
                label_key=label,
                binding=ContentBindingV1(
                    claim_ids=tuple(
                        item.claim_id
                        for item in output.findings
                        if item.statement_kind != "calculation" and item.text in body
                    ),
                    calculation_ids=tuple(item.calculation_id for item in snapshot.calculations),
                    evidence_ids=evidence_ids,
                ),
                options=SummaryOptionsV1(),
                suffix=label if compose_chat else None,
            ).model_copy(update={"order": len(sections)})
            sections.append(section)
            blocks.append(
                SummaryBlockV1(
                    block_id=section.section_id,
                    label=section.label_key,
                    headline=label if compose_chat else None,
                    order=section.order,
                    binding=section.binding,
                    citation_ids=_citation_ids(evidence_ids, citation_by_evidence),
                    body=body,
                )
            )
        display_findings = tuple(
            item for item in output.findings if item.statement_kind == "calculation"
        )
        if compose_chat and not concise and display_findings:
            finding_evidence = tuple(
                dict.fromkeys(
                    ref.evidence_id for item in display_findings for ref in item.evidence_refs
                )
            )
            finding_calculations = tuple(item.calculation_ref for item in display_findings)
            finding_views = tuple(
                view.data_view_id
                for view in output.verified_data_views
                if any(key in finding_calculations for key in view.source_calculation_ids)
            )
            section = _section(
                kind="key_findings",
                label_key="核心发现",
                binding=ContentBindingV1(
                    claim_ids=tuple(item.claim_id for item in display_findings),
                    calculation_ids=finding_calculations,
                    data_view_ids=finding_views,
                    evidence_ids=finding_evidence,
                ),
                options=KeyFindingsOptionsV1(),
            ).model_copy(update={"order": len(sections)})
            sections.append(section)
            blocks.append(
                KeyFindingsBlockV1(
                    block_id=section.section_id,
                    label=section.label_key,
                    order=section.order,
                    binding=section.binding,
                    citation_ids=_citation_ids(finding_evidence, citation_by_evidence),
                    items=tuple(
                        FindingItemV1(
                            finding_id=item.claim_id,
                            claim_id=item.claim_id,
                            text=item.text,
                            statement_kind=item.statement_kind,
                            evidence_ids=tuple(ref.evidence_id for ref in item.evidence_refs),
                            citation_ids=_citation_ids(
                                tuple(ref.evidence_id for ref in item.evidence_refs),
                                citation_by_evidence,
                            ),
                        )
                        for item in display_findings
                    ),
                )
            )
        _append_calculation_metric_grid(
            output,
            citation_by_evidence,
            sections=sections,
            blocks=blocks,
            concise=concise,
            legacy_chat=legacy_chat,
            compose_chat=compose_chat,
        )

    # Without a calculation the source table can be the only verified answer.
    # An answer-only directive still excludes an unsolicited chart.
    for view in output.verified_data_views:
        if (
            compose_chat
            and include_period_sums
            and (
                view.title_key.startswith("analysis.summary.")
                or not {"table", "chart"}.intersection(shapes)
            )
        ):
            continue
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
        wants_chart = not compose_chat or "chart" in shapes
        chart = None
        if wants_chart and (not compose_chat or legacy_chat or _supports_chat_trend(view)):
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
        elif wants_chart:
            degraded.append("DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE")
        table_section = table_section.model_copy(update={"order": len(sections)})
        table = table.model_copy(update={"order": len(sections)})
        if not compose_chat and request.surface == "chat" and chart is not None:
            table = table.model_copy(update={"visibility": "details"})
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
    if compose_chat:
        pairs = _chat_reading_order(
            list(zip(sections, blocks, strict=True)), request, degraded, legacy_chat=legacy_chat
        )
        folded = {
            block.accessible_table_block_id
            for _, block in pairs
            if block.kind == "chart" and (legacy_chat or request.detail_level != "detailed")
        }
        if comparison_lead and request.detail_level != "detailed":
            # Only collapse a restatement of exactly the same calculations and sources.
            primary = next(
                (b for _, b in pairs if b.kind == "metric_grid" and b.visibility == "primary"),
                None,
            )
            if primary and primary.binding.calculation_ids:
                folded.update(
                    b.block_id
                    for _, b in pairs
                    if b.kind == "key_findings"
                    and b.binding.calculation_ids == primary.binding.calculation_ids
                    and b.binding.evidence_ids == primary.binding.evidence_ids
                )
        sections = [
            section.model_copy(update={"order": order}) for order, (section, _) in enumerate(pairs)
        ]
        blocks = [
            block.model_copy(
                update={
                    "order": index,
                    **({"visibility": "details"} if block.block_id in folded else {}),
                }
            )
            for index, (_, block) in enumerate(pairs)
        ]
    return tuple(sections), tuple(blocks), tuple(dict.fromkeys(degraded))


def project_governed_answer_blocks_v2(
    output: AnalysisOutputEnvelopeV2,
    *,
    delivery_request: DeliveryRequestV1,
    citation_catalog: CitationCatalog,
    compose_chat: bool = False,
    frozen_sections: tuple[DeliverySectionSpecV1, ...] | None = None,
) -> tuple[tuple[DeliverySectionSpecV1, ...], tuple[AnswerBlockV2, ...], tuple[str, ...]]:
    """Pure V2 projection; it performs no transport, persistence, or Report work."""

    if output.verified_snapshot is None:
        raise ValueError("governed delivery requires a verified snapshot")
    has_calculations = bool(output.verified_snapshot.calculations)
    # Only use the new heading for a verified comparison. A frozen plan can select
    # its original template, never supply text or change the comparison itself.
    comparison_lead = (
        output.verified_snapshot.analysis_input.directive.period_comparison == "calendar_halves"
        and not (
            frozen_sections
            and frozen_sections[0].label_key in {"一句话结论", "月度走势说明", "核心发现"}
        )
    )
    sections, blocks, degraded = _project_sections(
        output,
        delivery_request,
        citation_catalog,
        include_period_sums=has_calculations,
        compose_chat=compose_chat,
        comparison_lead=comparison_lead,
    )
    if compose_chat and frozen_sections is not None and sections != frozen_sections:
        # Reproduce the previous policy, never copy an arbitrary saved order or binding.
        # The historical report coordinator still requires exact section equality.
        sections, blocks, degraded = _project_sections(
            output,
            delivery_request,
            citation_catalog,
            include_period_sums=has_calculations,
            compose_chat=has_calculations,
            legacy_chat=True,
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
    concise: bool = False,
    legacy_chat: bool = False,
    compose_chat: bool = False,
) -> None:
    snapshot = output.verified_snapshot
    if snapshot is None or not snapshot.calculations:
        return
    calculations = snapshot.calculations
    changes = {PERIOD_ABSOLUTE_CHANGE_FORMULA_ID, PERIOD_PERCENT_CHANGE_FORMULA_ID}
    summary_labels = {
        "calendar_half.baseline": "上半年合计（基准）",
        "calendar_half.current": "下半年合计",
        "calendar_half.difference": "下半年较上半年差额",
        "calendar_half.rate": "下半年较上半年变化率",
    }
    approved_registered = changes.union(summary_labels)
    if concise:
        # Keep the verified comparison when it is the answer. Monthly statistics
        # are supplemental and must not displace the requested operands or delta.
        if (
            not legacy_chat
            and snapshot.analysis_input.directive.period_comparison == "calendar_halves"
        ):
            calculations = tuple(c for c in calculations if c.formula_id in summary_labels)
        else:
            calculations = tuple(
                c
                for c in calculations
                if c.calculation_kind == "period_sum"
                or (not legacy_chat and c.formula_id in changes)
            )
    anchors = tuple(item for item in calculations if item.calculation_kind == "period_sum")
    if any(item.formula_id.startswith(MONTHLY_SUMMARY_PREFIX) for item in calculations):
        (anchor,) = anchors
        evidence = {item.evidence_id: item for item in snapshot.analysis_input.evidence.items}
        observations = tuple(
            evidence[key].candidate.content.observation for key in anchor.input_evidence_ids
        )
        months = tuple(f"{item.period_start:%Y-%m}" for item in observations)
        names = {
            "mean": "月均",
            "peak": "最高月份",
            "low": "最低月份",
            "latest": "末月",
            "half_change": "期间变化",
            "latest_change": "末月环比",
            "peak_vs_mean": "最高月较月均",
            "low_vs_mean": "最低月较月均",
            "peak_share": "最高月占期间合计",
            "largest_decline": "最大月度回落",
        }
        for item in calculations:
            if not item.formula_id.startswith(MONTHLY_SUMMARY_PREFIX):
                continue
            key = item.formula_id.removeprefix(MONTHLY_SUMMARY_PREFIX)
            period = ""
            if key in {"peak", "low"}:
                period = next(
                    month
                    for month, observation in zip(months, observations, strict=True)
                    if observation.value_decimal == item.result_decimal
                )
            elif key == "latest":
                period = months[-1]
            elif key == "latest_change":
                period = f"{months[-1]} 较 {months[-2]}"
            elif key == "half_change":
                period = (
                    f"后 {len(months) // 2} 个月较前 {len(months) // 2} 个月"
                    if len(months) % 2 == 0
                    else "末月较上月（所选月份数为奇数）"
                )
            elif key.startswith("largest_decline."):
                current = key.split(".", 1)[1]
                period = f"{current} 较 {months[months.index(current) - 1]}"
            elif key.startswith("quarter."):
                period = key.split(".", 1)[1]
            elif key.startswith("quarter_change."):
                period = key.split(".", 1)[1] + " 较上个完整季度"
            name = (
                "季度合计"
                if key.startswith("quarter.")
                else "季度变化"
                if key.startswith("quarter_change.")
                else "最大月度回落"
                if key.startswith("largest_decline.")
                else names[key]
            )
            summary_labels[item.formula_id] = f"{name} · {period}" if period else name
        approved_registered.update(summary_labels)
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
    if any(item.formula_id in _AMOUNT_METRICS and item.unit is None for item in calculations) and (
        _SOURCE_CURRENCY_UNCONFIRMED not in limitation_codes
    ):
        raise ValueError("amount period_sum requires the source currency limitation")
    for item in calculations:
        if item.formula_id in _AMOUNT_METRICS and item.unit not in {None, "CNY"}:
            raise ValueError("unconfirmed amount period_sum cannot expose a currency unit")
        if item.formula_id == "delivery_quantity_total" and item.unit != "tonne":
            raise ValueError("delivery quantity period_sum must be presented in tonne")
    metric_views = (
        {
            cell.calculation_id: (view, cell)
            for view in output.verified_data_views
            if view.kind == "metric_set" and view.title_key.startswith("analysis.summary.")
            for row in view.rows
            for cell in row.cells
        }
        if compose_chat
        else {}
    )
    groups = (("delivery.period_sum_metrics", calculations),)
    if metric_views:
        if any(item.calculation_id not in metric_views for item in calculations):
            raise ValueError("adaptive metric requires its verified DataView")
        primary = {"monthly_summary.mean", "monthly_summary.peak", "monthly_summary.low"}
        quarters = tuple(
            item
            for item in calculations
            if item.formula_id.startswith(
                ("monthly_summary.quarter.", "monthly_summary.quarter_change.")
            )
        )
        core = tuple(
            item
            for item in calculations
            if not item.formula_id.startswith(MONTHLY_SUMMARY_PREFIX) or item.formula_id in primary
        )
        if snapshot.analysis_input.directive.period_comparison == "calendar_halves":
            core = tuple(item for item in calculations if item.formula_id.startswith(HALF_PREFIX))
        groups = (
            ("delivery.metrics.primary", core),
            (
                "delivery.metrics.supplementary",
                tuple(item for item in calculations if item not in core and item not in quarters),
            ),
            ("delivery.metrics.quarters", quarters),
        )
    for label, selected in groups:
        if not selected:
            continue
        evidence_ids = tuple(
            dict.fromkeys(
                evidence_id
                for calculation in selected
                for evidence_id in calculation.input_evidence_ids
            )
        )
        binding = ContentBindingV1(
            calculation_ids=tuple(item.calculation_id for item in selected),
            evidence_ids=evidence_ids,
            data_view_ids=tuple(
                metric_views[item.calculation_id][0].data_view_id for item in selected
            )
            if metric_views
            else (),
        )
        section = _section(
            kind="metric_grid",
            label_key=label,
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
                visibility="details"
                if label in {"delivery.metrics.supplementary", "delivery.metrics.quarters"}
                else "primary",
                items=tuple(
                    MetricItemV2(
                        metric_id=item.formula_id,
                        label=summary_labels.get(item.formula_id, f"metric.{item.formula_id}"),
                        value_type="decimal",
                        value=metric_views[item.calculation_id][1].value
                        if metric_views
                        else item.result_decimal,
                        formatted_value=_format_calculation(item),
                        unit=item.unit,
                        calculation_id=item.calculation_id,
                        evidence_ids=item.input_evidence_ids,
                    )
                    for item in selected
                ),
            )
        )


def _format_calculation(item) -> str:
    if item.unit == "percent":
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
        unit="CNY" if {column.unit for column in value_columns} == {"CNY"} else None,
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


def build_report_answer_view(
    *,
    answer: AnswerViewModelV2,
    delivery_plan: DeliveryPlanV2,
    analysis_output,
    citation_catalog,
    report,
    request_association: ReportSnapshotRequestAssociationV1 | None = None,
    artifact_status: Literal["pending", "ready", "failed"] = "ready",
    report_only: bool = False,
    error_type=ValueError,
) -> AnswerViewModelV2:
    family = getattr(report, "report_family", "sales_standard_v1")
    family_label = "物流报告" if family == "logistics_standard_v1" else "销售报告"
    report_title = f"{report.reporting_period.period_label}{family_label}"
    if getattr(report, "schema_version", None) == "report-snapshot.v4":
        if not _report_request_lineage_matches(
            report,
            analysis_output.request_ref,
            request_association,
        ):
            raise error_type("REPORT_INLINE_REQUEST_LINEAGE_MISMATCH")
    verified_snapshot = analysis_output.verified_snapshot
    if verified_snapshot is None:
        raise error_type("LF_SALES_REPORT_VERIFIED_ANALYSIS_MISSING")
    next_order = max(item.order for item in delivery_plan.sections) + 1
    if next_order + 1 > 31:
        raise error_type("LF_SALES_REPORT_DELIVERY_BLOCK_LIMIT")
    artifact_id = report.report_snapshot_id
    artifact_binding = delivery_plan.sections[0].binding
    artifact_section = DeliverySectionSpecV1(
        section_id=f"section:lf-sales-report:{report.content_hash[:20]}",
        kind="artifact",
        label_key=family_label,
        order=next_order,
        binding=artifact_binding,
        options=ArtifactOptionsV1(open_mode="drawer"),
    )
    actions_section = DeliverySectionSpecV1(
        section_id=f"section:lf-sales-report-actions:{report.content_hash[:20]}",
        kind="actions",
        label_key="报告操作",
        order=next_order + 1,
        binding=ContentBindingV1(),
        options=ActionOptionsV1(
            allowed_actions=(
                "open_artifact",
                "export_pdf",
                "export_xlsx",
                "export_csv",
            )
        ),
    )
    sections = (*(() if report_only else delivery_plan.sections), artifact_section, actions_section)
    augmented_plan = DeliveryPlanV2.create(
        delivery_plan_id=(
            "delivery-plan:lf-sales-report:"
            f"{canonical_sha256({'delivery_plan_ref': delivery_plan.to_ref().model_dump(mode='json'), 'report_ref': report.to_ref().model_dump(mode='json')})[:24]}"
        ),
        revision=1,
        analysis_output_ref=analysis_output.to_ref(),
        analysis_output_hash=analysis_output.content_hash,
        request_ref=analysis_output.request_ref,
        content_inventory=delivery_plan.content_inventory,
        surface=delivery_plan.surface,
        format=delivery_plan.format,
        detail_level=delivery_plan.detail_level,
        locale=delivery_plan.locale,
        timezone=delivery_plan.timezone,
        sections=sections,
        citation_ids=delivery_plan.citation_ids,
        artifact_policy=delivery_plan.artifact_policy,
        created_at=report.frozen_at,
    )
    artifact = ArtifactDescriptorV1(
        artifact_id=artifact_id,
        kind="report",
        version=report.schema_version,
        title=report_title,
        status=artifact_status,
        snapshot_ref=ArtifactRef(
            artifact_id=artifact_id,
            revision=report.revision,
            artifact_hash=report.content_hash,
        ),
        available_formats=("html", "pdf", "xlsx", "csv") if artifact_status == "ready" else (),
        created_at=report.frozen_at,
    )
    artifact_block = ArtifactBlockV1(
        block_id=artifact_section.section_id,
        label=family_label,
        order=artifact_section.order,
        binding=artifact_binding,
        artifact_id=artifact_id,
        title=artifact.title,
        status=artifact_status,
        open_mode="drawer",
    )
    actions_block = ActionsBlockV1(
        block_id=actions_section.section_id,
        label="报告操作",
        order=actions_section.order,
        binding=ContentBindingV1(),
        actions=tuple(
            DeliveryActionV1(
                action_id=f"action:{action_type}:{report.content_hash[:20]}",
                action_type=action_type,
                label=label,
                enabled=artifact_status == "ready",
                disabled_reason=None
                if artifact_status == "ready"
                else "报告尚未生成，请等待任务完成或重新生成。",
                target_artifact_id=artifact_id,
            )
            for action_type, label in (
                ("open_artifact", "打开 HTML 预览"),
                ("export_pdf", "下载 PDF"),
                ("export_xlsx", "下载 XLSX"),
                ("export_csv", "下载 CSV"),
            )
        ),
    )
    return AnswerViewModelV2.create_from_plan(
        view_model_id=f"answer-view:lf-sales-report:{report.content_hash[:24]}:{artifact_status}",
        delivery_plan=augmented_plan,
        content_inventory=augmented_plan.content_inventory,
        analysis_output=analysis_output,
        verified_snapshot=verified_snapshot,
        citation_catalog=citation_catalog,
        status="partial"
        if artifact_status == "failed" or getattr(report, "quality", None) == "limited"
        else answer.status,
        blocks=(*(() if report_only else answer.blocks), artifact_block, actions_block),
        reason_codes=tuple(
            dict.fromkeys(
                (
                    *answer.reason_codes,
                    (
                        f"GOVERNED_STANDARD_REPORT_V4_{artifact_status.upper()}"
                        if getattr(report, "schema_version", None) == "report-snapshot.v4"
                        else "SALES_MONTHLY_REPORT_READY"
                    ),
                    *(
                        ("REPORT_ALL_CORE_KPIS_INLINE",)
                        if getattr(report, "schema_version", None) == "report-snapshot.v4"
                        else ()
                    ),
                )
            )
        ),
        created_at=report.frozen_at,
        artifacts=(artifact,),
        capabilities=answer.capabilities,
        report_summary=(
            _report_inline_summary(report)
            if not report_only and getattr(report, "schema_version", None) == "report-snapshot.v4"
            else None
        ),
    )


def _report_request_lineage_matches(
    report,
    current_request_ref,
    association: ReportSnapshotRequestAssociationV1 | None,
) -> bool:
    if report.request_ref == current_request_ref:
        return True
    return (
        isinstance(association, ReportSnapshotRequestAssociationV1)
        and association.request_id == current_request_ref.request_id
        and association.actor_id == current_request_ref.actor_id
        and association.report_snapshot_ref == report.to_ref()
    )


def _report_inline_summary(report) -> ReportInlineSummaryV1:
    return ReportInlineSummaryV1(
        snapshot_ref=report.to_ref(),
        report_family=report.report_family,
        period_label=report.reporting_period.period_label,
        quality=report.quality,
        kpis=tuple(
            ReportInlineKpiV1.model_validate(item.model_dump())
            for item in report.presentation_snapshot.kpis
        ),
        limitations=tuple(
            item.model_copy(
                update={"message": REPORT_LIMITATION_MESSAGES.get(item.code, item.message)}
            )
            if item.message == item.code
            else item
            for item in report.limitations
        ),
    )
