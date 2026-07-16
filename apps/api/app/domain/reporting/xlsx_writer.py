"""Dynamic multi-sheet XLSX writer backed only by snapshot content."""

from __future__ import annotations

import io
import re
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app.domain.reporting.csv_writer import iter_snapshot_fields
from app.domain.reporting.snapshot import ReportSnapshot

_INVALID_SHEET_CHARS = re.compile(r"[\\/*?:\[\]]")


def render_xlsx(snapshot: ReportSnapshot) -> bytes:
    workbook = Workbook()
    summary = workbook.active
    summary.title = "摘要"
    summary.append(("字段", "值"))
    summary.append(("报告 ID", snapshot.report_id))
    summary.append(("报告类型", snapshot.report_type))
    summary.append(
        ("周期", f"{snapshot.period_start.isoformat()} 至 {snapshot.period_end.isoformat()}")
    )
    summary.append(("数据截止", snapshot.data_as_of.isoformat()))
    summary.append(("快照哈希", snapshot.content_hash))
    summary.append(("报告叙述", snapshot.narrative))
    _style(summary)

    grouped: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for section, section_id, path, value in iter_snapshot_fields(snapshot):
        if section != "narrative":
            grouped[(section, section_id)].append((path, value))
    used = {"摘要"}
    for (section, section_id), rows in grouped.items():
        if not rows:
            continue
        sheet = workbook.create_sheet(_sheet_name(section, section_id, used))
        sheet.append(("路径", "值"))
        for row in rows:
            sheet.append(row)
        _style(sheet)

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def _sheet_name(section: str, section_id: str, used: set[str]) -> str:
    prefixes = {
        "metrics": "KPI",
        "charts": "图表",
        "tables": "表格",
        "knowledge": "知识证据",
        "trace": "分析轨迹",
    }
    base = _INVALID_SHEET_CHARS.sub("_", f"{prefixes[section]}-{section_id}")[:31] or "数据"
    candidate = base
    counter = 2
    while candidate in used:
        suffix = f"-{counter}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        counter += 1
    used.add(candidate)
    return candidate


def _style(sheet) -> None:
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="167D6B")
    sheet.freeze_panes = "A2"
    sheet.column_dimensions["A"].width = 42
    sheet.column_dimensions["B"].width = 72
