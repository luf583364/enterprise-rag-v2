"""Conservative linking for logical tables continued across PDF pages.

Physical PDF extractors correctly emit one matrix per page.  A logical table,
however, may span several pages and repeat the same header under a marker such
as ``表 2（续）``.  This module keeps the physical rows and page provenance but
assigns one stable table identity to explicitly continued fragments.

The linker is deliberately fail-closed: adjacency, an explicit continuation
marker, and an identical normalized header schema are all required.
"""

from __future__ import annotations

import re
from collections import defaultdict

from app.domain.ingestion.parsers.base import ParsedBlock, ParsedTable, ParsedTableRow

_TABLE_MARKER_RE = re.compile(
    r"表\s*(?P<number>\d+)\s*"
    r"(?P<continuation>[（(]\s*续\s*[）)]|续表)?"
)


def link_continued_tables(
    tables: list[ParsedTable],
    blocks: list[ParsedBlock],
) -> list[ParsedTable]:
    """Return page fragments with shared logical IDs for explicit continuations."""

    if len(tables) < 2:
        return tables

    markers_by_page = _markers_by_page(blocks)
    linked = list(tables)
    roots: dict[tuple[str, tuple[str, ...], str], int] = {}
    ordered_indices = sorted(
        range(len(linked)),
        key=lambda index: (
            linked[index].page if linked[index].page is not None else 10**9,
            index,
        ),
    )

    for index in ordered_indices:
        table = linked[index]
        if table.page is None or not table.headers or not table.rows:
            continue
        markers = markers_by_page.get(table.page, ())
        schema = tuple(table.headers)
        parser_name = table.parser_name or ""
        main_numbers = [number for number, continued in markers if not continued]
        continuation_numbers = [number for number, continued in markers if continued]

        for number in main_numbers:
            roots.setdefault((number, schema, parser_name), index)

        for number in continuation_numbers:
            key = (number, schema, parser_name)
            root_index = roots.get(key)
            if root_index is None:
                root_index = _adjacent_schema_root(linked, index, ordered_indices)
            if root_index is None:
                continue
            root = linked[root_index]
            if root.page is None or root.page + 1 != table.page:
                continue
            logical_id = root.table_id
            canonical_title = f"表{number}"
            linked[root_index] = _as_logical_fragment(
                root,
                logical_id=logical_id,
                canonical_title=canonical_title,
            )
            linked[index] = _as_logical_fragment(
                table,
                logical_id=logical_id,
                canonical_title=canonical_title,
            )
            # Track the latest physical fragment so a table continued across
            # three or more pages remains adjacency-checked at every hop.
            roots[key] = index

    return linked


def _markers_by_page(
    blocks: list[ParsedBlock],
) -> dict[int, tuple[tuple[str, bool], ...]]:
    grouped: dict[int, list[tuple[str, bool]]] = defaultdict(list)
    for block in blocks:
        if block.page is None:
            continue
        for match in _TABLE_MARKER_RE.finditer(block.text):
            marker = (
                match.group("number"),
                bool(match.group("continuation")),
            )
            if marker not in grouped[block.page]:
                grouped[block.page].append(marker)
    return {page: tuple(markers) for page, markers in grouped.items()}


def _adjacent_schema_root(
    tables: list[ParsedTable],
    index: int,
    ordered_indices: list[int],
) -> int | None:
    current = tables[index]
    if current.page is None:
        return None
    candidates = [
        candidate_index
        for candidate_index in ordered_indices
        if candidate_index != index
        and tables[candidate_index].page == current.page - 1
        and tuple(tables[candidate_index].headers) == tuple(current.headers)
        and (tables[candidate_index].parser_name or "") == (current.parser_name or "")
    ]
    return candidates[-1] if len(candidates) == 1 else None


def _as_logical_fragment(
    table: ParsedTable,
    *,
    logical_id: str,
    canonical_title: str,
) -> ParsedTable:
    page = table.page
    rows = [_with_physical_page(row, page=page) for row in table.rows]
    return table.model_copy(
        update={
            "table_id": logical_id,
            "title_candidates": [canonical_title],
            "rows": rows,
        }
    )


def _with_physical_page(row: ParsedTableRow, *, page: int | None) -> ParsedTableRow:
    if page is None:
        return row
    prefix = f"p{page}:"
    row_id = row.row_id if row.row_id.startswith(prefix) else f"{prefix}{row.row_id}"
    return row.model_copy(update={"row_id": row_id, "page": page})
