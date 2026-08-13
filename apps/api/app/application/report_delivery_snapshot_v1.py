"""Pure AnswerViewModelV1 -> immutable ReportSnapshot projection.

The projector is intentionally framework-neutral and performs no IO.  It only
repackages values already safe for the chat surface, so report exports inherit
the same masking and citation boundary without querying or recalculating data.
"""

from __future__ import annotations

from datetime import date, datetime

from app.domain.agent_run.answer_view_model import (
    AnswerViewModelV1,
    ChartBlockV1,
    DataTableBlockV1,
    DataTableCellV1,
    KeyFindingsBlockV1,
    LimitationsBlockV1,
    MetricGridBlockV1,
    SummaryBlockV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.snapshot import (
    ReportNarrativeSnapshotV1,
    ReportSnapshot,
    report_governance_snapshot,
    snapshot_content_hash,
)

REPORT_DELIVERY_SNAPSHOT_V1 = "report-delivery-snapshot.v1"
REPORT_DELIVERY_SNAPSHOT_V2 = "report-delivery-snapshot.v2"


class ReportDeliveryProjectionError(ValueError):
    """The answer view cannot be represented as a complete report snapshot."""


class ReportDeliverySnapshotProjectorV1:
    """Freeze one governed Answer View into the existing report contract."""

    def __init__(self, *, governed_narratives_enabled: bool = False) -> None:
        self._governed_narratives_enabled = governed_narratives_enabled

    def project(
        self,
        view_model: AnswerViewModelV1,
        *,
        created_by: str,
        created_by_role: str,
        release_id: str | None = None,
    ) -> ReportSnapshot:
        if view_model.status not in {"ready", "partial"}:
            raise ReportDeliveryProjectionError(
                "only ready or partial Answer Views can become report snapshots"
            )
        incomplete = tuple(
            block.block_id
            for block in view_model.blocks
            if isinstance(block, DataTableBlockV1) and block.preview_row_count != block.row_count
        )
        if incomplete:
            raise ReportDeliveryProjectionError(
                "report snapshot requires complete governed table rows; "
                f"truncated blocks: {', '.join(incomplete)}"
            )

        metrics = _metric_groups(view_model)
        tables = _table_groups(view_model)
        charts = _chart_groups(view_model)
        narrative = _narrative(view_model)
        narratives = (
            _governed_narratives(view_model) if self._governed_narratives_enabled else []
        )
        limitations = _limitations(view_model)
        effective_at = view_model.data_as_of or view_model.created_at
        source_snapshot = {
            "source_profile": "delivery_answer_view",
            "source_name": "Delivery Answer View",
            "source_version": view_model.schema_version,
            "data_as_of": effective_at.isoformat(),
            "answer_view_model_id": view_model.view_model_id,
            "answer_view_model_hash": view_model.content_hash,
            "delivery_plan_ref": view_model.delivery_plan_ref.model_dump(mode="json"),
            "projection_schema_version": (
                REPORT_DELIVERY_SNAPSHOT_V2
                if self._governed_narratives_enabled
                else REPORT_DELIVERY_SNAPSHOT_V1
            ),
            "period_semantics": "answer_view_data_as_of_only",
            "permission_basis": "answer_view_owner_projection",
            "masking_basis": "inherited_from_answer_view",
            "limitations": limitations,
            "citations": [
                {
                    "citation_id": item.citation_id,
                    "evidence_id": item.evidence_id,
                    "source_type": item.source_type,
                    "file_id": item.file_id,
                    "file_name": item.file_name,
                    "page": item.page,
                    "table_id": item.table_id,
                    "source_span": item.source_span,
                }
                for item in view_model.citations
            ],
        }
        report = ReportSnapshot(
            report_id=_report_id(view_model),
            report_type="analysis_result",
            period_type="custom",
            period_start=_date(effective_at),
            period_end=_date(effective_at),
            data_as_of=effective_at,
            template_id="delivery_answer_view_v1",
            template_version="1.0.0",
            metrics_snapshot=metrics,
            charts_snapshot=charts,
            tables_snapshot=tables,
            narrative=narrative,
            source_query_ids=[],
            narratives_snapshot=narratives,
            source_snapshot=source_snapshot,
            trace_id=view_model.trace_id,
            release_id=release_id,
            created_at=view_model.created_at,
            created_by=created_by,
            created_by_role=created_by_role,
            content_hash="pending",
        )
        return report.model_copy(
            update={
                "content_hash": snapshot_content_hash(
                    metrics,
                    charts,
                    tables,
                    narrative,
                    report_governance_snapshot(report),
                )
            }
        )


def _metric_groups(view_model: AnswerViewModelV1) -> list[dict]:
    result: list[dict] = []
    for block in view_model.blocks:
        if not isinstance(block, MetricGridBlockV1):
            continue
        result.append(
            {
                "section_id": block.block_id,
                "items": [
                    {
                        "metric_id": item.metric_id,
                        "label": item.label,
                        "value": item.value,
                        "display_value": item.formatted_value,
                        "unit": item.unit,
                        "comparison_text": item.comparison_text,
                        "status": "ready",
                    }
                    for item in block.items
                ],
            }
        )
    return result


def _table_groups(view_model: AnswerViewModelV1) -> list[dict]:
    result: list[dict] = []
    for block in view_model.blocks:
        if not isinstance(block, DataTableBlockV1):
            continue
        columns = [_column_label(item.label, item.unit) for item in block.columns]
        rows = []
        for row in block.rows:
            cells = {item.column_id: item for item in row.cells}
            rows.append([_safe_cell_value(cells[column.column_id]) for column in block.columns])
        result.append(
            {
                "section_id": block.data_view_id,
                "items": [
                    {
                        "title": block.label or "数据表",
                        "columns": columns,
                        "rows": rows,
                        "row_count": block.row_count,
                        "source_block_id": block.block_id,
                    }
                ],
            }
        )
    return result


def _chart_groups(view_model: AnswerViewModelV1) -> list[dict]:
    table_section_by_block = {
        block.block_id: block.data_view_id
        for block in view_model.blocks
        if isinstance(block, DataTableBlockV1)
    }
    result: list[dict] = []
    for block in view_model.blocks:
        if not isinstance(block, ChartBlockV1):
            continue
        section_id = table_section_by_block.get(
            block.accessible_table_block_id,
            block.block_id,
        )
        result.append(
            {
                "section_id": section_id,
                "items": [
                    {
                        "title": block.title,
                        "chart_type": "pie" if block.chart_type == "donut" else block.chart_type,
                        "labels": list(block.categories),
                        "series": [
                            {
                                "name": item.label,
                                "values": list(item.values),
                            }
                            for item in block.series
                        ],
                        "unit": block.unit,
                        "source_block_id": block.block_id,
                    }
                ],
            }
        )
    return result


def _narrative(view_model: AnswerViewModelV1) -> str:
    sections: list[str] = []
    for block in view_model.blocks:
        if isinstance(block, SummaryBlockV1):
            if block.headline:
                sections.append(block.headline)
            sections.append(block.body)
        elif isinstance(block, KeyFindingsBlockV1):
            sections.extend(item.text for item in block.items)
    return "\n\n".join(dict.fromkeys(item for item in sections if item.strip()))


def _governed_narratives(
    view_model: AnswerViewModelV1,
) -> list[ReportNarrativeSnapshotV1]:
    """Place existing Answer View prose without rewriting or adding claims."""

    evidence_by_citation = {
        item.citation_id: item.evidence_id for item in view_model.citations
    }
    data_blocks = tuple(
        block
        for block in view_model.blocks
        if isinstance(block, (ChartBlockV1, DataTableBlockV1))
        and block.binding.data_view_ids
    )
    findings = tuple(
        (block, item)
        for block in view_model.blocks
        if isinstance(block, KeyFindingsBlockV1)
        for item in block.items
    )
    narratives: list[ReportNarrativeSnapshotV1] = []
    covered_claims: set[str] = set()
    for block, item in findings:
        if item.claim_id not in block.binding.claim_ids or not item.citation_ids:
            continue
        evidence_ids = _closed_evidence_ids(item.citation_ids, evidence_by_citation)
        if (
            evidence_ids is None
            or set(evidence_ids) != set(item.evidence_ids)
            or not set(evidence_ids) <= set(block.binding.evidence_ids)
        ):
            continue
        placement, data_view_ids = _narrative_placement(evidence_ids, data_blocks)
        narratives.append(
            ReportNarrativeSnapshotV1(
                narrative_id=f"report-narrative-{canonical_sha256({'block_id': block.block_id, 'claim_id': item.claim_id})[:24]}",
                placement=placement,
                title=_finding_title(item.statement_kind),
                body=item.text,
                claim_text_hash=canonical_sha256(
                    {"claim_id": item.claim_id, "text": item.text}
                ),
                claim_ids=(item.claim_id,),
                data_view_ids=data_view_ids,
                citation_ids=item.citation_ids,
                evidence_ids=evidence_ids,
            )
        )
        covered_claims.add(item.claim_id)

    # SummaryBlockV1 binds the whole section, not the exact subset selected into
    # its prose. Only a single-claim summary is therefore safe to project when
    # no claim-level finding survived the closure checks above.
    if narratives:
        return narratives[:8]
    for block in view_model.blocks:
        if not isinstance(block, SummaryBlockV1):
            continue
        claim_ids = block.binding.claim_ids
        if len(claim_ids) != 1 or not block.citation_ids:
            continue
        evidence_ids = _closed_evidence_ids(block.citation_ids, evidence_by_citation)
        if evidence_ids is None or not set(evidence_ids) <= set(block.binding.evidence_ids):
            continue
        narratives.append(
            ReportNarrativeSnapshotV1(
                narrative_id=f"report-narrative-{canonical_sha256({'block_id': block.block_id, 'claim_ids': claim_ids})[:24]}",
                placement="executive",
                title=block.headline or block.label or "管理摘要",
                body=block.body,
                claim_text_hash=canonical_sha256(
                    {"claim_id": claim_ids[0], "text": block.body}
                ),
                claim_ids=claim_ids,
                citation_ids=block.citation_ids,
                evidence_ids=evidence_ids,
            )
        )
    return narratives[:8]


def _closed_evidence_ids(
    citation_ids: tuple[str, ...],
    evidence_by_citation: dict[str, str],
) -> tuple[str, ...] | None:
    if any(item not in evidence_by_citation for item in citation_ids):
        return None
    return tuple(dict.fromkeys(evidence_by_citation[item] for item in citation_ids))


def _narrative_placement(evidence_ids, data_blocks) -> tuple[str, tuple[str, ...]]:
    evidence = set(evidence_ids)
    matching = {
        data_view_id
        for block in data_blocks
        if evidence <= set(block.binding.evidence_ids)
        for data_view_id in block.binding.data_view_ids
    }
    if len(matching) != 1:
        return "executive", ()
    data_view_id = next(iter(matching))
    chart_blocks = tuple(
        block
        for block in data_blocks
        if isinstance(block, ChartBlockV1) and data_view_id in block.binding.data_view_ids
    )
    if any(block.chart_type == "line" for block in chart_blocks):
        return "performance", (data_view_id,)
    return "dimension", (data_view_id,)


def _finding_title(statement_kind: str) -> str:
    return {
        "fact": "经验证事实",
        "calculation": "指标解读",
        "comparison": "对比结论",
        "inference": "受证据约束的判断",
        "recommendation": "管理建议",
    }.get(statement_kind, "经验证结论")


def _limitations(view_model: AnswerViewModelV1) -> list[str]:
    return [
        item.message
        for block in view_model.blocks
        if isinstance(block, LimitationsBlockV1)
        for item in block.items
    ]


def _safe_cell_value(cell: DataTableCellV1) -> object:
    if cell.status == "supported":
        return cell.formatted_value
    if cell.status == "masked":
        return "已脱敏"
    if cell.status == "conflicted":
        return "存在冲突"
    return "缺失"


def _column_label(label: str, unit: str | None) -> str:
    return f"{label}（{unit}）" if unit else label


def _report_id(view_model: AnswerViewModelV1) -> str:
    ready_report = next(
        (item.artifact_id for item in view_model.artifacts if item.kind == "report"),
        None,
    )
    if ready_report is not None:
        return ready_report
    fingerprint = {
        "view_model_id": view_model.view_model_id,
        "view_model_hash": view_model.content_hash,
    }
    return f"delivery-report-{canonical_sha256(fingerprint)[:24]}"


def _date(value: datetime) -> date:
    return value.date()
