"""Deterministically render canonical table-text evidence as a table answer."""

from __future__ import annotations

import re

from app.domain.context.requested_fields import (
    NORMALIZE_FIELD_RE as _NORMALIZE_RE,
    output_clause as _output_clause,
    requested_output_fields,
)
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

_TITLE_PREFIX = "table_title:"
_HEADERS_PREFIX = "headers:"
_ROW_PREFIX = "row:"
_TABLE_QUERY_TOKENS = (
    "哪些",
    "有哪些",
    "分别",
    "列出",
    "清单",
    "明细",
    "事项",
    "条目",
    "各项",
    "一览",
    "对比",
    "汇总",
    "表格",
    "几种",
    "情形",
    "记录",
    "逐条",
)
_EXPLICIT_TABLE_TOKENS = ("表格", "表形式", "表的形式")
_NATURAL_PART_RE = re.compile(r"(\d+)")
_MAX_ROWS = 50
_MAX_OUTPUT_COLUMNS = 12
_MAX_SOURCE_COLUMNS = 32
_MIN_TITLE_OVERLAP = 0.2
_ASCII_UNIT_SUFFIX_RE = re.compile(r"\s+[a-z]{1,8}$", re.IGNORECASE)
_EXCEL_SERIAL_RE = re.compile(r"^(?P<serial>\d{5})(?:\.0+)?$")
_EXCEL_EPOCH = date(1899, 12, 30)
_MIN_EXCEL_DATE_SERIAL = 20_000
_MAX_EXCEL_DATE_SERIAL = 100_000


@dataclass(frozen=True)
class EvidenceTableRow:
    file_id: str
    table_id: str
    row_id: str
    title: str
    headers: tuple[str, ...]
    cells: tuple[str, ...]
    score: float
    evidence_id: str | None = None


@dataclass(frozen=True)
class EvidenceTableProjection:
    file_id: str
    table_id: str
    title: str
    headers: tuple[str, ...]
    rows: tuple[EvidenceTableRow, ...]
    title_overlap: float
    evidence_score: float


def render_evidence_table_answer(query: str, items: Iterable[Any]) -> str | None:
    """Render one validated table group without asking a model to rebuild columns."""

    if not _is_table_shaped_query(query):
        return None

    best = project_evidence_table(query, items)
    if best is None:
        return None
    return _render_markdown(best)


def project_evidence_table(
    query: str,
    items: Iterable[Any],
    *,
    require_query_match: bool = True,
    require_all_fields: bool = False,
) -> EvidenceTableProjection | None:
    """Select one closed canonical table without reconstructing rows with an LLM.

    Query wording is only a ranking hint. Callers may relax query matching once
    Evidence/Analysis has admitted canonical table rows; single-table isolation
    and row validation remain mandatory.
    """

    explicit_table_request = (
        any(token in query for token in _EXPLICIT_TABLE_TOKENS) or _output_clause(query) is not None
    )
    groups = _validated_groups(
        query,
        items,
        min_rows=1 if explicit_table_request or not require_query_match else 2,
    )
    if not groups:
        return None
    best = max(
        groups,
        key=lambda group: (
            group.title_overlap,
            group.evidence_score,
            len(group.rows),
            group.file_id,
            group.table_id,
        ),
    )
    if require_query_match and (
        not explicit_table_request and best.title_overlap < _MIN_TITLE_OVERLAP
    ):
        return None
    return _project_requested_columns(query, best, require_all_fields=require_all_fields)


def _validated_groups(
    query: str,
    items: Iterable[Any],
    *,
    min_rows: int,
) -> list[EvidenceTableProjection]:
    parsed = [
        row
        for ordinal, item in enumerate(items, start=1)
        if (
            row := parse_evidence_table_row(
                item,
                fallback_row_id=f"retrieval-{ordinal:04d}",
            )
        )
        is not None
    ]
    buckets: dict[tuple[str, str, tuple[str, ...]], list[EvidenceTableRow]] = defaultdict(list)
    for row in parsed:
        buckets[(row.file_id, row.table_id, row.headers)].append(row)

    groups: list[EvidenceTableProjection] = []
    for (file_id, table_id, headers), rows in buckets.items():
        unique_rows = _unique_naturally_sorted_rows(rows)
        if not min_rows <= len(unique_rows) <= _MAX_ROWS:
            continue
        titles = {row.title for row in unique_rows}
        if len(titles) != 1:
            continue
        title = unique_rows[0].title
        groups.append(
            EvidenceTableProjection(
                file_id=file_id,
                table_id=table_id,
                title=title,
                headers=headers,
                rows=tuple(unique_rows),
                title_overlap=_text_overlap(query, title),
                evidence_score=max(row.score for row in unique_rows),
            )
        )
    return groups


def parse_evidence_table_row(item: Any, *, fallback_row_id: str = "row") -> EvidenceTableRow | None:
    content = getattr(getattr(item, "candidate", None), "content", None) or getattr(
        item, "content", None
    )
    source = content if content is not None else item
    text = str(getattr(source, "text", "") or "")
    file_id = str(getattr(source, "file_id", "") or "").strip()
    table_id = str(getattr(source, "table_id", "") or "").strip()
    row_id = (
        str(getattr(source, "row_id", "") or "").strip()
        or str(getattr(source, "source_span", "") or "").strip()
        or fallback_row_id
    )
    if not text or not file_id or not table_id:
        return None

    title = _prefixed_line(text, _TITLE_PREFIX) or _fallback_table_title(
        source,
        item,
        table_id=table_id,
    )
    header_text = _prefixed_line(text, _HEADERS_PREFIX)
    row_text = _prefixed_line(text, _ROW_PREFIX)
    headers = tuple(part.strip() for part in header_text.split(" / ") if part.strip())
    if (
        not title
        or not 2 <= len(headers) <= _MAX_SOURCE_COLUMNS
        or len(set(headers)) != len(headers)
    ):
        return None
    cells = _parse_cells(row_text, headers)
    if cells is None:
        return None
    return EvidenceTableRow(
        file_id=file_id,
        table_id=table_id,
        row_id=row_id,
        title=title,
        headers=headers,
        cells=cells,
        score=float(getattr(source, "retrieval_score", None) or getattr(item, "score", 0.0)),
        evidence_id=str(getattr(item, "evidence_id", "") or "").strip() or None,
    )


def spreadsheet_section_anchor(source: Any) -> tuple[str, str] | None:
    """Return the single-cell section label and the next physical row ID."""
    row = parse_evidence_table_row(source)
    if row is None:
        return None
    sheet = source.sheet_name
    if (
        not sheet
        or not re.fullmatch(r"r(?:0|[1-9]\d*)", row.row_id)
        or source.source_span != f"{sheet}:{row.row_id}"
        or not row.cells[0]
        or not any(char.isalpha() for char in row.cells[0])
        or any(row.cells[1:])
    ):
        return None
    return row.cells[0], f"r{int(row.row_id[1:]) + 1}"


def spreadsheet_section_for_row(heading: Any, data: Any) -> str | None:
    """Recognize a fully populated row immediately below a heading in the pinned sheet."""
    anchor = spreadsheet_section_anchor(heading)
    if anchor is None or not heading.knowledge_base_lineage or not data.knowledge_base_lineage:
        return None
    label, row_id = anchor
    if (
        data.row_id != row_id
        or data.sheet_name != heading.sheet_name
        or data.source_span != f"{heading.sheet_name}:{row_id}"
        or data.table_id != heading.table_id
        or data.source_type != heading.source_type
        or heading.source_type != "chunk"
        or heading.knowledge_base_lineage.model_dump(exclude={"chunk_id"})
        != data.knowledge_base_lineage.model_dump(exclude={"chunk_id"})
    ):
        return None
    row = parse_evidence_table_row(data)
    if (
        row is None
        or not all(row.cells)
        or _prefixed_line(data.text, _HEADERS_PREFIX)
        != _prefixed_line(heading.text, _HEADERS_PREFIX)
    ):
        return None
    return label


def _prefixed_line(text: str, prefix: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped[len(prefix) :].strip()
    return ""


def _parse_cells(row_text: str, headers: tuple[str, ...]) -> tuple[str, ...] | None:
    if not row_text:
        return None
    alternatives = "|".join(re.escape(header) for header in sorted(headers, key=len, reverse=True))
    pattern = re.compile(rf"(?:^|; )(?P<header>{alternatives})=")
    matches = list(pattern.finditer(row_text))
    if len(matches) != len(headers):
        return None

    values: dict[str, str] = {}
    for index, match in enumerate(matches):
        header = match.group("header")
        if header in values:
            return None
        end = matches[index + 1].start() if index + 1 < len(matches) else len(row_text)
        values[header] = row_text[match.end() : end].strip()
    if set(values) != set(headers):
        return None
    return tuple(_normalize_cell_value(header, values[header]) for header in headers)


def _normalize_cell_value(header: str, value: str) -> str:
    """Normalize display-only spreadsheet dates without changing other evidence."""

    normalized_header = _NORMALIZE_RE.sub("", header.casefold())
    if not (
        normalized_header.endswith("日期")
        or normalized_header in {"交期", "date", "deliverydate", "orderdate", "salesdate"}
    ):
        return value
    match = _EXCEL_SERIAL_RE.fullmatch(value.strip())
    if match is None:
        return value
    serial = int(match.group("serial"))
    if not _MIN_EXCEL_DATE_SERIAL <= serial <= _MAX_EXCEL_DATE_SERIAL:
        return value
    return (_EXCEL_EPOCH + timedelta(days=serial)).isoformat()


def _fallback_table_title(source: Any, item: Any, *, table_id: str) -> str:
    file_name = str(
        getattr(source, "file_name", "") or getattr(item, "file_name", "") or ""
    ).strip()
    if file_name:
        return file_name.rsplit(".", 1)[0].strip() or file_name
    return table_id.rsplit(":", 1)[-1].strip() or "检索结果"


def _project_requested_columns(
    query: str,
    group: EvidenceTableProjection,
    *,
    require_all_fields: bool = False,
) -> EvidenceTableProjection | None:
    clause = _output_clause(query)
    if clause is None:
        return group if len(group.headers) <= _MAX_OUTPUT_COLUMNS else None

    requested_fields = requested_output_fields(query)
    matches: list[tuple[int, int]] = []
    for index, header in enumerate(group.headers):
        candidates = {_NORMALIZE_RE.sub("", header.casefold())}
        without_unit = _ASCII_UNIT_SUFFIX_RE.sub("", header).strip()
        candidates.add(_NORMALIZE_RE.sub("", without_unit.casefold()))
        positions = [
            position
            for candidate in candidates
            for position, requested_field in enumerate(requested_fields)
            if candidate and candidate == requested_field
        ]
        if positions:
            matches.append((min(positions), index))

    if require_all_fields and (
        len(matches) != len(requested_fields)
        or {position for position, _ in matches} != set(range(len(requested_fields)))
    ):
        return None
    if not matches:
        return group if len(group.headers) <= _MAX_OUTPUT_COLUMNS else None
    matches.sort()
    selected_indexes = tuple(index for _, index in matches)
    if len(selected_indexes) > _MAX_OUTPUT_COLUMNS:
        return None
    return replace(
        group,
        headers=tuple(group.headers[index] for index in selected_indexes),
        rows=tuple(
            replace(
                row,
                headers=tuple(row.headers[index] for index in selected_indexes),
                cells=tuple(row.cells[index] for index in selected_indexes),
            )
            for row in group.rows
        ),
    )


def _unique_naturally_sorted_rows(rows: list[EvidenceTableRow]) -> list[EvidenceTableRow]:
    by_id: dict[str, EvidenceTableRow] = {}
    for row in rows:
        existing = by_id.get(row.row_id)
        if existing is not None and existing.cells != row.cells:
            return []
        by_id[row.row_id] = row
    return sorted(by_id.values(), key=lambda row: _natural_key(row.row_id))


def _natural_key(value: str) -> tuple[tuple[int, int | str], ...]:
    parts = _NATURAL_PART_RE.split(value.casefold())
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts if part)


def _is_table_shaped_query(query: str) -> bool:
    normalized = query.strip()
    return bool(normalized) and any(token in normalized for token in _TABLE_QUERY_TOKENS)


def _text_overlap(query: str, title: str) -> float:
    query_grams = _bigrams(query)
    title_grams = _bigrams(title)
    if not query_grams or not title_grams:
        return 0.0
    return len(query_grams & title_grams) / len(title_grams)


def _bigrams(value: str) -> set[str]:
    normalized = _NORMALIZE_RE.sub("", value.casefold())
    if len(normalized) < 2:
        return {normalized} if normalized else set()
    return {normalized[index : index + 2] for index in range(len(normalized) - 1)}


def _render_markdown(group: EvidenceTableProjection) -> str:
    lines = [
        f"根据知识库“{_markdown_cell(group.title)}”，相关内容如下：",
        "",
        "| " + " | ".join(_markdown_cell(header) for header in group.headers) + " |",
        "| " + " | ".join("---" for _ in group.headers) + " |",
    ]
    lines.extend(
        "| " + " | ".join(_markdown_cell(cell) for cell in row.cells) + " |" for row in group.rows
    )
    return "\n".join(lines)


def _markdown_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r", " ").replace("\n", "；").strip()
