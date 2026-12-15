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

import re
from bisect import bisect_right
from collections.abc import Sequence
from typing import Literal

from openpyxl.utils.cell import get_column_letter

from app.domain.ingestion.parsers.base import (
    MergedRange,
    ParsedTable,
    ParsedTableRow,
    XlsxTableBoundaryError,
    XlsxTableBoundaryReview,
)
from app.domain.table_facts.normalize import normalize_header, normalize_text

_NUMBER_CELL = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?%?")


def preprocess_table(table: ParsedTable) -> ParsedTable:
    if not table.raw_matrix:
        return table  # already structured (or empty) — nothing to rebuild
    return _preprocess_matrix(table, _prepare_matrix(table))


def preprocess_xlsx_sheet(table: ParsedTable) -> list[ParsedTable]:
    if not table.raw_matrix:
        return [table]
    if table.xlsx_table_ranges:
        return _preprocess_declared_xlsx_tables(table)
    return _preprocess_ordinary_xlsx_sheet(table)


def _preprocess_declared_xlsx_tables(table: ParsedTable) -> list[ParsedTable]:
    height, width = len(table.raw_matrix), len(table.raw_matrix[0])
    covered = [bytearray(width) for _ in range(height)]
    tables: list[ParsedTable] = []
    areas = sorted(table.xlsx_table_ranges, key=lambda area: (area.row_start, area.col_start))
    for area in areas:
        top, left = area.row_start, area.col_start
        bottom, right = min(area.row_end + 1, height), min(area.col_end + 1, width)
        if top >= bottom or left >= right:
            continue
        for row in covered[top:bottom]:
            if any(row[left:right]):
                raise ValueError("XLSX_DECLARED_TABLE_RANGES_OVERLAP")
            row[left:right] = b"\x01" * (right - left)
        whole_sheet = len(areas) == 1 and (top, bottom, left, right) == (0, height, 0, width)
        table_id = table.table_id if whole_sheet else f"{table.table_id}:row{top + 1}:col{left + 1}"
        region = _slice_xlsx_region(table, top, bottom, left, right, table_id=table_id)
        tables.append(
            _preprocess_matrix(
                region,
                _prepare_matrix(region),
                row_offset=top,
                column_offset=None if whole_sheet else left,
                declared_header=area.has_header,
            )
        )

    remaining = [
        ["" if taken else cell for taken, cell in zip(mask, row, strict=True)]
        for mask, row in zip(covered, table.raw_matrix, strict=True)
    ]
    if any(cell.strip() for row in remaining for cell in row):
        unclaimed = table.model_copy(
            update={
                "table_id": f"{table.table_id}:outside-tables",
                "raw_matrix": remaining,
                "xlsx_table_ranges": [],
                "merged_ranges": [
                    merge
                    for merge in table.merged_ranges
                    if not any(
                        any(mask[merge.col_start : merge.col_end + 1])
                        for mask in covered[merge.row_start : merge.row_end + 1]
                    )
                ],
            }
        )
        tables.extend(_preprocess_ordinary_xlsx_sheet(unclaimed, outside_declared=True))
    return tables


def _preprocess_ordinary_xlsx_sheet(
    table: ParsedTable,
    *,
    outside_declared: bool = False,
) -> list[ParsedTable]:
    matrix = _prepare_matrix(table)
    starts = _worksheet_table_starts(table, matrix)
    if len(starts) == 1:
        return _preprocess_xlsx_row_band(table, matrix, 0, outside_declared=outside_declared)

    region_merges: list[list[MergedRange]] = [[] for _ in starts]
    for merged in table.merged_ranges:
        region_index = bisect_right(starts, merged.row_start) - 1
        start = starts[region_index]
        region_merges[region_index].append(
            merged.model_copy(
                update={
                    "row_start": merged.row_start - start,
                    "row_end": merged.row_end - start,
                }
            )
        )
    tables: list[ParsedTable] = []
    for start, stop, merges in zip(starts, [*starts[1:], len(matrix)], region_merges, strict=True):
        rows = matrix[start:stop]
        width = max(
            max((col for row in rows for col, cell in enumerate(row, 1) if cell), default=0),
            max((merged.col_end + 1 for merged in merges), default=0),
        )
        region = table.model_copy(
            update={
                "table_id": f"{table.table_id}:row{start + 1}" if start else table.table_id,
                "raw_matrix": [row[:width] for row in table.raw_matrix[start:stop]],
                "merged_ranges": merges,
                "xlsx_bold_columns": _slice_bold_columns(table, start, stop, 0, width),
            }
        )
        tables.extend(
            _preprocess_xlsx_row_band(
                region,
                [row[:width] for row in rows],
                start,
                outside_declared=outside_declared,
            )
        )
    return tables


def _preprocess_xlsx_row_band(
    table: ParsedTable,
    matrix: list[list[str]],
    row_offset: int,
    *,
    outside_declared: bool,
) -> list[ParsedTable]:
    runs = _occupied_column_runs(matrix)
    regions: list[tuple[int, ParsedTable, list[list[str]]]] = []
    suspected = 0
    if len(runs) > 1:
        for left, right in runs:
            crosses_merge = any(
                merge.col_start < right
                and merge.col_end >= left
                and (merge.col_start < left or merge.col_end >= right)
                for merge in table.merged_ranges
            )
            region = _slice_xlsx_region(
                table,
                0,
                len(matrix),
                left,
                right,
                table_id=f"{table.table_id}:col{left + 1}",
            )
            rows = [row[left:right] for row in matrix]
            evidence = _xlsx_band_evidence(region, rows)
            if evidence is not None:
                suspected += 1
            if evidence == "confirmed" and not crosses_merge:
                regions.append((left, region, rows))
        if len(regions) == len(runs):
            return [
                _preprocess_matrix(region, rows, row_offset=row_offset, column_offset=left)
                for left, region, rows in regions
            ]
        if suspected >= 2:
            top = next(index for index, row in enumerate(matrix) if any(row))
            bottom = len(matrix) - next(
                index for index, row in enumerate(reversed(matrix)) if any(row)
            )
            _require_xlsx_boundary_review(
                table,
                row_offset + top,
                row_offset + bottom,
                runs[0][0],
                runs[-1][1],
            )

    if not outside_declared:
        width = max(
            runs[-1][1] if runs else 0,
            max((merge.col_end + 1 for merge in table.merged_ranges), default=0),
        )
        if 0 < width < len(matrix[0]):
            table = _slice_xlsx_region(table, 0, len(matrix), 0, width, table_id=table.table_id)
            matrix = [row[:width] for row in matrix]
        return [_preprocess_matrix(table, matrix, row_offset=row_offset)]
    if not runs:
        return []
    left, right = runs[0][0], runs[-1][1]
    region = _slice_xlsx_region(table, 0, len(matrix), left, right, table_id=table.table_id)
    rows = [row[left:right] for row in matrix]
    parsed = _preprocess_matrix(region, rows, row_offset=row_offset, column_offset=left)
    if not parsed.rows:
        # Cells outside the declared rectangles can be notes without a header.
        parsed = _preprocess_matrix(
            region,
            rows,
            row_offset=row_offset,
            column_offset=left,
            declared_header=False,
        )
    return [parsed]


def _slice_xlsx_region(
    table: ParsedTable,
    top: int,
    bottom: int,
    left: int,
    right: int,
    *,
    table_id: str,
) -> ParsedTable:
    return table.model_copy(
        update={
            "table_id": table_id,
            "raw_matrix": [row[left:right] for row in table.raw_matrix[top:bottom]],
            "xlsx_table_ranges": [],
            "xlsx_bold_columns": _slice_bold_columns(table, top, bottom, left, right),
            "merged_ranges": [
                MergedRange(
                    row_start=merge.row_start - top,
                    row_end=merge.row_end - top,
                    col_start=merge.col_start - left,
                    col_end=merge.col_end - left,
                )
                for merge in table.merged_ranges
                if top <= merge.row_start <= merge.row_end < bottom
                and left <= merge.col_start <= merge.col_end < right
            ],
        }
    )


def _slice_bold_columns(
    table: ParsedTable,
    top: int,
    bottom: int,
    left: int,
    right: int,
) -> dict[int, frozenset[int]]:
    if not table.xlsx_bold_columns:
        return {}
    return {
        row - top: frozenset(
            col - left for col in table.xlsx_bold_columns[row] if left <= col < right
        )
        for row in range(top, bottom)
        if row in table.xlsx_bold_columns
    }


def _occupied_column_runs(matrix: list[list[str]]) -> list[tuple[int, int]]:
    occupied = bytearray(len(matrix[0]))
    for row in matrix:
        for column, value in enumerate(row):
            if value:
                occupied[column] = 1
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for column, present in enumerate(occupied + b"\x00"):
        if present and start is None:
            start = column
        elif not present and start is not None:
            runs.append((start, column))
            start = None
    return runs


def _xlsx_band_evidence(
    table: ParsedTable,
    matrix: list[list[str]],
) -> Literal["confirmed", "suspected"] | None:
    titles, _ = _detect_title_rows(matrix, table.merged_ranges, len(matrix[0]))
    first = _detect_header_row(matrix, titles)
    if first is None or not _looks_like_xlsx_header(matrix[first]):
        return None
    end = _header_end(first, _header_merge_ends(matrix, table.merged_ranges))
    body = next((row for row in range(end + 1, len(matrix)) if any(matrix[row])), None)
    if body is None:
        return None
    aligned = _aligned_xlsx_values(matrix, first, end, matrix[body])
    if not aligned:
        return None
    if len(aligned) >= 2 and (
        any(_NUMBER_CELL.fullmatch(value) for value in aligned)
        or _is_styled_xlsx_header(table, matrix, first, body)
    ):
        return "confirmed"
    return "suspected"


def _worksheet_table_starts(table: ParsedTable, matrix: list[list[str]]) -> list[int]:
    """Find stacked ranges with a separator, a new header and aligned data."""
    merges = table.merged_ranges
    starts = [0]
    title_rows, _ = _detect_title_rows(matrix, merges, len(matrix[0]))
    first = _detect_header_row(matrix, title_rows)
    if first is None:
        return starts

    current_header = tuple(map(normalize_header, matrix[first]))
    current_region_start = min(title_rows, default=first)
    header_merges = _header_merge_ends(matrix, merges)
    current_header_end = _header_end(first, header_merges)
    caption_merges = {
        merge.row_start: merge
        for merge in merges
        if merge.row_start == merge.row_end and merge.col_start < merge.col_end
    }
    merge_ends: dict[int, int] = {}
    for merged in merges:
        merge_ends[merged.row_start] = max(merge_ends.get(merged.row_start, -1), merged.row_end)
    merged_through = -1
    previous_nonempty = -1
    current_has_numeric_data = False
    for index, row in enumerate(matrix):
        crosses_merge = index <= merged_through
        merged_through = max(merged_through, merge_ends.get(index, -1))
        if not any(row):
            continue
        previous = previous_nonempty
        after_data_gap = previous > current_header_end and index > previous + 1
        previous_nonempty = index
        if index > current_header_end and not current_has_numeric_data:
            current_has_numeric_data = any(
                label and _NUMBER_CELL.fullmatch(value)
                for label, value in zip(current_header, row, strict=True)
            )
        if crosses_merge or not after_data_gap:
            continue
        caption = _has_xlsx_section_caption(matrix, index, caption_merges.get(index))
        header = index + 1 if caption else index
        if not _looks_like_xlsx_header(matrix[header]):
            continue
        candidate = tuple(map(normalize_header, matrix[header]))
        end = _header_end(header, header_merges)
        if end + 1 == len(matrix):
            continue
        aligned = _aligned_xlsx_values(matrix, header, end, matrix[end + 1])
        if not aligned:
            continue
        numeric_body = any(_NUMBER_CELL.fullmatch(value) for value in aligned)
        changed_header = candidate != current_header
        if caption or (
            changed_header
            and (
                (len(aligned) >= 2 and numeric_body)
                or _is_styled_xlsx_header(table, matrix, header, end + 1)
            )
        ):
            starts.append(index)
            current_header = candidate
            current_region_start = index
            current_header_end = end
            current_has_numeric_data = False
            continue
        wider_header = any(
            label and not original
            for label, original in zip(candidate, current_header, strict=True)
        )
        if numeric_body or (current_has_numeric_data and not wider_header):
            continue
        # An exact repeat of a preceding record is evidence of continuation.
        if changed_header and row == matrix[previous]:
            continue
        bottom = next(
            (r for r in range(end + 2, len(matrix)) if not any(matrix[r])),
            len(matrix),
        )
        runs = _occupied_column_runs(matrix[current_region_start:bottom])
        _require_xlsx_boundary_review(
            table,
            current_region_start,
            bottom,
            runs[0][0],
            runs[-1][1],
        )
    return starts


def _has_xlsx_section_caption(
    matrix: list[list[str]],
    row: int,
    merge: MergedRange | None,
) -> bool:
    if merge is None or row + 1 >= len(matrix):
        return False
    left, right = merge.col_start, merge.col_end
    title, header = matrix[row], matrix[row + 1]
    return bool(
        0 <= left < right < len(title)
        and title[left]
        and header[left]
        and header[right]
        and not any(title[:left] + title[right + 1 :])
        and not any(header[:left] + header[right + 1 :])
    )


def _looks_like_xlsx_header(row: list[str]) -> bool:
    labels = {cell for cell in row if cell}
    return len(labels) >= 2 and all(
        any(char.isalpha() for char in label)
        and not _NUMBER_CELL.fullmatch(label)
        and not label.startswith("#")
        and label.casefold() != "n/a"
        for label in labels
    )


def _aligned_xlsx_values(
    matrix: list[list[str]],
    first: int,
    end: int,
    data: Sequence[str],
) -> list[str]:
    return [
        value
        for column, value in enumerate(data)
        if value and any(matrix[r][column] for r in range(first, end + 1))
    ]


def _is_styled_xlsx_header(
    table: ParsedTable,
    matrix: list[list[str]],
    header: int,
    body: int,
) -> bool:
    header_bold = table.xlsx_bold_columns.get(header)
    if not header_bold or any(
        label and column not in header_bold for column, label in enumerate(matrix[header])
    ):
        return False
    body_bold = table.xlsx_bold_columns.get(body, frozenset())
    return any(value and column not in body_bold for column, value in enumerate(matrix[body]))


def _require_xlsx_boundary_review(
    table: ParsedTable,
    top: int,
    bottom: int,
    left: int,
    right: int,
) -> None:
    context = table.context
    raise XlsxTableBoundaryError(
        XlsxTableBoundaryReview(
            file_name=context.file_name if context else table.table_id,
            sheet_name=context.sheet_name if context and context.sheet_name else "工作表",
            cell_range=f"{get_column_letter(left + 1)}{top + 1}:{get_column_letter(right)}{bottom}",
        )
    )


def _prepare_matrix(table: ParsedTable) -> list[list[str]]:
    ncols = max((len(r) for r in table.raw_matrix), default=0)
    matrix = [
        [normalize_text(cell) for cell in row] + [""] * (ncols - len(row))
        for row in table.raw_matrix
    ]
    _forward_fill_merges(matrix, table.merged_ranges, ncols)
    return matrix


def _preprocess_matrix(
    table: ParsedTable,
    matrix: list[list[str]],
    *,
    row_offset: int = 0,
    column_offset: int | None = None,
    declared_header: bool | None = None,
) -> ParsedTable:
    ncols = len(matrix[0])
    if declared_header is None:
        title_rows, titles = _detect_title_rows(matrix, table.merged_ranges, ncols)
        header_idx = _detect_header_row(matrix, title_rows)
        if header_idx is None:
            return table.model_copy(update={"title_candidates": _merge_titles(table, titles)})
        header_end = _header_end(header_idx, _header_merge_ends(matrix, table.merged_ranges))
        header_indices = list(range(header_idx, header_end + 1))
    else:
        title_rows, titles = set(), []
        header_indices = [0] if declared_header else []
    headers = [
        " / ".join(
            dict.fromkeys(normalize_header(matrix[r][c]) for r in header_indices if matrix[r][c])
        )
        for c in range(ncols)
    ]
    headers = _dedupe_headers(headers)

    span_prefix = _span_prefix(table)
    rows: list[ParsedTableRow] = []
    data_row_start = header_indices[-1] + 1 if header_indices else 0
    first_column = column_offset or 0
    if column_offset is not None:
        left = get_column_letter(first_column + 1)
        right = get_column_letter(first_column + ncols)
    for r in range(data_row_start, len(matrix)):
        if r in title_rows or _is_blank_row(matrix[r]):
            continue
        row_id = f"r{row_offset + r}"
        source_span = f"{span_prefix}:{row_id}"
        if column_offset is not None:
            sheet_row = row_offset + r + 1
            source_span = f"{span_prefix}!{left}{sheet_row}:{right}{sheet_row}"
        cells = {headers[c]: matrix[r][c] for c in range(ncols) if headers[c]}
        rows.append(
            ParsedTableRow(
                row_id=row_id,
                cells=cells,
                unnamed_cells={
                    first_column + c + 1: matrix[r][c] for c in range(ncols) if not headers[c]
                },
                source_span=source_span,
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


def _header_merge_ends(matrix: list[list[str]], merges: list[MergedRange]) -> dict[int, int]:
    ends: dict[int, int] = {}
    for merged in merges:
        row, col = merged.row_start, merged.col_start
        if 0 <= row < len(matrix) and 0 <= col < len(matrix[row]) and matrix[row][col]:
            ends[row] = max(ends.get(row, row), min(merged.row_end, len(matrix) - 1))
    return ends


def _header_end(first: int, merge_ends: dict[int, int]) -> int:
    """Keep explicit vertical header spans; do not guess from business words.

    A header cell spanning two rows proves that the adjacent cells on both rows
    belong to the header. Repeated values from a merge are deduplicated per
    column, while hierarchical names retain their original reading order.
    """
    row = first
    last = first
    while row <= last:
        last = max(last, merge_ends.get(row, row))
        row += 1
    return last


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
    reserved = set(headers)
    out: list[str] = []
    for h in headers:
        if not h:
            out.append(h)
            continue
        if h in seen:
            seen[h] += 1
            while f"{h}#{seen[h]}" in reserved:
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
