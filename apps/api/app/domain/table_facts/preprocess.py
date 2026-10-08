"""Table preprocessing (TM-1): raw matrix → structured headers + rows.

Pure function. Turns a matrix-first `ParsedTable` (openpyxl/OCR style) into the
post-preprocess view (`headers`, `rows`, `header_row_indices`, `data_row_start`),
applying:
  - merged-range forward-fill, so a model name spanning several spec rows is
    inherited instead of left blank (the ZT7 case);
  - title-row detection (a row merged across all columns / a lone non-empty
    cell) → `title_candidates`, never mistaken for a data row;
  - header-row detection (first multi-value row after leading titles), retaining
    multiple rows when explicit merge geometry proves a header spans them.

If the table already carries structured `rows` and no `raw_matrix`, it is
returned unchanged — existing structured fixtures/parsers keep working.
"""

from __future__ import annotations

from app.domain.ingestion.parsers.base import MergedRange, ParsedTable, ParsedTableRow
from app.domain.table_facts.normalize import normalize_header, normalize_text


def preprocess_table(table: ParsedTable) -> ParsedTable:
    if not table.raw_matrix:
        return table  # already structured (or empty) — nothing to rebuild

    ncols = max((len(r) for r in table.raw_matrix), default=0)
    matrix = [list(row) + [""] * (ncols - len(row)) for row in table.raw_matrix]
    matrix = [[normalize_text(c) for c in row] for row in matrix]
    _forward_fill_merges(matrix, table.merged_ranges, ncols)

    title_rows, titles = _detect_title_rows(matrix, table.merged_ranges, ncols)
    header_idx = _detect_header_row(matrix, title_rows)
    if header_idx is None:
        return table.model_copy(update={"title_candidates": _merge_titles(table, titles)})

    header_indices = _header_rows(header_idx, matrix, table.merged_ranges)
    headers = [
        " / ".join(
            dict.fromkeys(normalize_header(matrix[r][c]) for r in header_indices if matrix[r][c])
        )
        for c in range(ncols)
    ]
    headers = _dedupe_headers(headers)

    span_prefix = _span_prefix(table)
    rows: list[ParsedTableRow] = []
    data_row_start = header_indices[-1] + 1
    for r in range(data_row_start, len(matrix)):
        if r in title_rows or _is_blank_row(matrix[r]):
            continue
        cells = {headers[c]: matrix[r][c] for c in range(ncols) if headers[c]}
        rows.append(
            ParsedTableRow(
                row_id=f"r{r}",
                cells=cells,
                source_span=f"{span_prefix}:r{r}",
                page=table.page,
            )
        )

    return table.model_copy(
        update={
            "headers": headers,
            "rows": rows,
            "header_row_indices": header_indices,
            "data_row_start": data_row_start,
            "title_candidates": _merge_titles(table, titles),
        }
    )


def _forward_fill_merges(matrix: list[list[str]], merges: list[MergedRange], ncols: int) -> None:
    for m in merges:
        if m.row_start >= len(matrix) or m.col_start >= ncols:
            continue
        anchor = matrix[m.row_start][m.col_start]
        if not anchor:
            continue
        for r in range(m.row_start, min(m.row_end, len(matrix) - 1) + 1):
            for c in range(m.col_start, min(m.col_end, ncols - 1) + 1):
                if not matrix[r][c]:
                    matrix[r][c] = anchor


def _detect_title_rows(
    matrix: list[list[str]], merges: list[MergedRange], ncols: int
) -> tuple[set[int], list[str]]:
    """Only leading captions are table titles, including expanded OCR merges.

    A sparse row inside the body is still source data, never a new global title.
    Some OCR providers expand a full-width caption into identical cell values
    without preserving its merge geometry.
    """
    full_width_rows = {
        m.row_start
        for m in merges
        if m.row_start == m.row_end and m.col_start == 0 and m.col_end >= ncols - 1
    }
    title_rows: set[int] = set()
    titles: list[str] = []
    for r, row in enumerate(matrix):
        non_empty = [c for c in row if c]
        if not non_empty:
            continue
        if r in full_width_rows or len(set(non_empty)) == 1:
            if non_empty:
                title_rows.add(r)
                titles.append(non_empty[0])
        else:
            break
    return title_rows, titles


def _header_rows(first: int, matrix: list[list[str]], merges: list[MergedRange]) -> list[int]:
    """Keep explicit vertical header spans; do not guess from business words.

    A header cell spanning two rows proves that the adjacent cells on both rows
    belong to the header. Repeated values from a merge are deduplicated per
    column, while hierarchical names retain their original reading order.
    """
    last = first
    while True:
        extended = max([last] + [m.row_end for m in merges if first <= m.row_start <= last])
        extended = min(extended, len(matrix) - 1)
        if extended == last:
            return list(range(first, last + 1))
        last = extended


def _detect_header_row(matrix: list[list[str]], title_rows: set[int]) -> int | None:
    for r, row in enumerate(matrix):
        if r in title_rows or _is_blank_row(row):
            continue
        if sum(1 for c in row if c) >= 2:
            return r
    return None


def _is_blank_row(row: list[str]) -> bool:
    return not any(c.strip() for c in row)


def _dedupe_headers(headers: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for h in headers:
        if not h:
            out.append(h)
            continue
        if h in seen:
            seen[h] += 1
            out.append(f"{h}#{seen[h]}")
        else:
            seen[h] = 0
            out.append(h)
    return out


def _span_prefix(table: ParsedTable) -> str:
    ctx = table.context
    if ctx and ctx.sheet_name:
        return ctx.sheet_name
    if table.page is not None:
        return f"p{table.page}"
    return table.table_id


def _merge_titles(table: ParsedTable, detected: list[str]) -> list[str]:
    out = list(table.title_candidates)
    for t in detected:
        if t not in out:
            out.append(t)
    return out
