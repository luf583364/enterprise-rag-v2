"""Deterministically render canonical table-text evidence as a table answer."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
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
_NORMALIZE_RE = re.compile(r"[^0-9a-z\u3400-\u9fff]+", re.IGNORECASE)
_MAX_ROWS = 50
_MAX_COLUMNS = 12
_MIN_TITLE_OVERLAP = 0.2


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
) -> EvidenceTableProjection | None:
    """Select one closed canonical table without reconstructing rows with an LLM.

    Query wording is only a ranking hint. Callers may relax query matching once
    Evidence/Analysis has admitted canonical table rows; single-table isolation
    and row validation remain mandatory.
    """

    explicit_table_request = any(token in query for token in _EXPLICIT_TABLE_TOKENS)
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
    if not require_query_match:
        return best
    if not explicit_table_request and best.title_overlap < _MIN_TITLE_OVERLAP:
        return None
    return best


def _validated_groups(
    query: str,
    items: Iterable[Any],
    *,
    min_rows: int,
) -> list[EvidenceTableProjection]:
    parsed = [row for item in items if (row := _parse_item(item)) is not None]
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


def _parse_item(item: Any) -> EvidenceTableRow | None:
    content = getattr(getattr(item, "candidate", None), "content", None)
    source = content if content is not None else item
    text = str(getattr(source, "text", "") or "")
    file_id = str(getattr(source, "file_id", "") or "").strip()
    table_id = str(getattr(source, "table_id", "") or "").strip()
    row_id = str(getattr(source, "row_id", "") or "").strip()
    if not text or not file_id or not table_id or not row_id:
        return None

    title = _prefixed_line(text, _TITLE_PREFIX)
    header_text = _prefixed_line(text, _HEADERS_PREFIX)
    row_text = _prefixed_line(text, _ROW_PREFIX)
    headers = tuple(part.strip() for part in header_text.split(" / ") if part.strip())
    if not title or not 2 <= len(headers) <= _MAX_COLUMNS or len(set(headers)) != len(headers):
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
        value = row_text[match.end() : end].strip()
        if not value:
            return None
        values[header] = value
    if set(values) != set(headers):
        return None
    return tuple(values[header] for header in headers)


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
