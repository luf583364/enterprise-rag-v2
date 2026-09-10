"""Readable CSV export from one immutable ReportRenderModel."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator

from app.domain.reporting.render_model import ReportRenderModel

BUSINESS_CSV_HEADERS = (
    "内容类型",
    "区块标题",
    "行号",
    "字段",
    "值",
    "单位",
    "快照哈希",
)
SAFE_BUSINESS_CSV_HEADERS = BUSINESS_CSV_HEADERS[:-1]


def render_business_csv(
    model: ReportRenderModel,
    *,
    include_technical_lineage: bool = True,
) -> bytes:
    """Render stable Chinese columns without recalculating snapshot values."""

    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(
        BUSINESS_CSV_HEADERS if include_technical_lineage else SAFE_BUSINESS_CSV_HEADERS
    )
    writer.writerows(_rows(model, include_technical_lineage=include_technical_lineage))
    return stream.getvalue().encode("utf-8-sig")


def _rows(
    model: ReportRenderModel,
    *,
    include_technical_lineage: bool,
) -> Iterator[tuple[object, ...]]:
    snapshot_hash = model.report.snapshot_content_hash
    yield _safe_row(
        (
            "报告摘要",
            model.report.title,
            1,
            "摘要",
            model.executive_summary.narrative,
            "",
            snapshot_hash,
        ),
        include_technical_lineage,
    )
    for row_number, narrative in enumerate(model.business_narratives(), start=1):
        yield _safe_row(
            (
                "受治理叙事",
                narrative.title,
                row_number,
                narrative.placement,
                narrative.body,
                (
                    "依据：" + " + ".join(narrative.citation_ids)
                    if include_technical_lineage
                    else ""
                ),
                snapshot_hash,
            ),
            include_technical_lineage,
        )
    for row_number, item in enumerate(model.kpis, start=1):
        yield _safe_row(
            (
                "指标",
                "核心指标",
                row_number,
                item.label,
                item.display_value,
                item.unit or "",
                snapshot_hash,
            ),
            include_technical_lineage,
        )
    for table in model.tables:
        for row_number, row in enumerate(table.rows, start=1):
            for column_index, column in enumerate(table.columns):
                value = row[column_index] if column_index < len(row) else ""
                yield _safe_row(
                    ("表格", table.title, row_number, column, value, "", snapshot_hash),
                    include_technical_lineage,
                )
    for row_number, item in enumerate(model.executive_summary.limitations, start=1):
        yield _safe_row(
            ("限制说明", "数据范围与限制", row_number, "限制", item, "", snapshot_hash),
            include_technical_lineage,
        )


def _safe_row(
    row: tuple[object, ...],
    include_technical_lineage: bool,
) -> tuple[object, ...]:
    return row if include_technical_lineage else row[:-1]
