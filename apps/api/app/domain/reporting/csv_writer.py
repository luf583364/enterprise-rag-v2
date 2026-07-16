"""Deterministic CSV projection of an immutable report snapshot."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from typing import Any

from app.domain.reporting.snapshot import ReportSnapshot

CSV_HEADERS = ("section", "section_id", "path", "value")


def iter_snapshot_fields(snapshot: ReportSnapshot) -> Iterator[tuple[str, str, str, str]]:
    """Yield every persisted snapshot field without deriving new business values."""

    for section, groups in (
        ("metrics", snapshot.metrics_snapshot),
        ("charts", snapshot.charts_snapshot),
        ("tables", snapshot.tables_snapshot),
    ):
        for group_index, group in enumerate(groups):
            section_id = str(group.get("section_id", group_index))
            yield from _flatten(section, section_id, "", group)
    for section, key in (
        ("knowledge", "knowledge_enrichment"),
        ("trace", "analysis_trace"),
    ):
        value = snapshot.source_snapshot.get(key)
        if value:
            yield from _flatten(section, key, "", value)
    yield ("narrative", "narrative", "narrative", snapshot.narrative)


def snapshot_row_count(snapshot: ReportSnapshot) -> int:
    return sum(1 for _ in iter_snapshot_fields(snapshot))


def render_csv(snapshot: ReportSnapshot) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(CSV_HEADERS)
    writer.writerows(iter_snapshot_fields(snapshot))
    return stream.getvalue().encode("utf-8-sig")


def _flatten(
    section: str,
    section_id: str,
    path: str,
    value: Any,
) -> Iterator[tuple[str, str, str, str]]:
    if isinstance(value, dict):
        if not value:
            yield (section, section_id, path or "$", "{}")
            return
        for key in sorted(value):
            child_path = f"{path}.{key}" if path else str(key)
            yield from _flatten(section, section_id, child_path, value[key])
        return
    if isinstance(value, list):
        if not value:
            yield (section, section_id, path or "$", "[]")
            return
        for index, item in enumerate(value):
            yield from _flatten(section, section_id, f"{path}[{index}]", item)
        return
    if value is None:
        rendered = ""
    elif isinstance(value, bool):
        rendered = "true" if value else "false"
    elif isinstance(value, (str, int, float)):
        rendered = str(value)
    else:
        rendered = json.dumps(value, ensure_ascii=False, default=str)
    yield (section, section_id, path or "$", rendered)
