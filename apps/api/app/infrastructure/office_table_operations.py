"""Pure, unverified table candidates; no file I/O, authorization, coercion or publication."""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from math import isfinite
from typing import Literal, Mapping, Sequence


@dataclass(frozen=True)
class SourceRow:
    values: dict[str, object]
    source_ref: str
    sheet: str
    row_number: int


@dataclass(frozen=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[SourceRow, ...]


@dataclass(frozen=True)
class Issue:
    code: str
    side: str
    rows: tuple[SourceRow, ...]
    fields: tuple[str, ...] = ()
    related_issue_index: int | None = None


@dataclass(frozen=True)
class Change:
    base: SourceRow
    source: SourceRow
    target_field: str
    source_field: str
    old_value: object
    new_value: object


@dataclass(frozen=True)
class TableResult:
    table: Table
    issues: tuple[Issue, ...] = ()
    changes: tuple[Change, ...] = ()
    matches: tuple[tuple[SourceRow, SourceRow], ...] = ()
    verification_state: Literal["unverified"] = field(default="unverified", init=False)


def _validate(table: Table) -> None:
    if len(set(table.columns)) != len(table.columns) or any(
        not isinstance(c, str) or not c for c in table.columns
    ):
        raise ValueError("table_columns_invalid")
    for row in table.rows:
        if (
            not row.source_ref
            or not row.sheet
            or type(row.row_number) is not int
            or row.row_number < 1
            or set(row.values) - set(table.columns)
        ):
            raise ValueError("table_row_invalid")


def _copy(row: SourceRow, values: dict[str, object] | None = None) -> SourceRow:
    return SourceRow(
        dict(row.values) if values is None else values, row.source_ref, row.sheet, row.row_number
    )


def _empty(value: object) -> bool:
    return value is None or (type(value) is str and value == "")


def _same(left: object, right: object) -> bool:
    return type(left) is type(right) and left == right


def _mapping(mapping: Mapping[str, str], source: Table, target: Table | None = None) -> None:
    if (
        not mapping
        or set(mapping) - set(source.columns)
        or len(set(mapping.values())) != len(mapping)
        or any(not isinstance(v, str) or not v for v in mapping.values())
        or (target is not None and set(mapping.values()) - set(target.columns))
    ):
        raise ValueError("table_mapping_invalid")


def _index(table: Table, columns: Sequence[str], side: str, issues: list[Issue]):
    index: dict[tuple, list[SourceRow]] = {}
    for row in table.rows:
        values = [row.values.get(c) for c in columns]
        if any(_empty(v) for v in values):
            issues.append(Issue("empty_key", side, (_copy(row),), tuple(columns)))
            continue
        if any(
            type(v) not in (str, bool, int, float, Decimal, date, datetime, time)
            or (type(v) is float and not isfinite(v))
            or (type(v) is Decimal and not v.is_finite())
            for v in values
        ):
            issues.append(Issue("invalid_key_type", side, (_copy(row),), tuple(columns)))
            continue
        key = tuple((type(v), v) for v in values)
        index.setdefault(key, []).append(row)
    duplicate_issues: dict[tuple, int] = {}
    for key, rows in index.items():
        if len(rows) > 1:
            duplicate_issues[key] = len(issues)
            issues.append(
                Issue("duplicate_key", side, tuple(_copy(r) for r in rows), tuple(columns))
            )
    return index, duplicate_issues


def _key_types(index: Mapping[tuple, object]) -> set[tuple[type, ...]]:
    return {tuple(t for t, _ in key) for key in index}


def _type_issue(
    key: tuple,
    other_types: set[tuple[type, ...]],
    side: str,
    rows: Sequence[SourceRow],
    fields: Sequence[str],
    issues: list[Issue],
) -> None:
    # A missing type signature is not evidence that differently typed keys identify the same entity.
    if other_types and tuple(t for t, _ in key) not in other_types:
        issues.append(
            Issue("key_type_mismatch", side, tuple(_copy(r) for r in rows), tuple(fields))
        )


def concat_tables(
    tables: Sequence[Table], *, mappings: Sequence[Mapping[str, str]] | None = None
) -> TableResult:
    """Union columns in first-seen order; explicit source→output renames only."""
    if mappings is None:
        mappings = [{} for _ in tables]
    if len(mappings) != len(tables):
        raise ValueError("table_mapping_count_invalid")
    columns: list[str] = []
    renamed = []
    for table, mapping in zip(tables, mappings):
        _validate(table)
        if mapping:
            _mapping(mapping, table)
        names = {c: mapping.get(c, c) for c in table.columns}
        if len(set(names.values())) != len(names):
            raise ValueError("table_column_collision")
        renamed.append(names)
        columns.extend(c for c in names.values() if c not in columns)
    rows = []
    for table, names in zip(tables, renamed):
        for row in table.rows:
            values = dict.fromkeys(columns)
            values.update({names[c]: row.values.get(c) for c in table.columns})
            rows.append(_copy(row, values))
    return TableResult(Table(tuple(columns), tuple(rows)))


def left_enrich(
    base: Table,
    source: Table,
    *,
    keys: Mapping[str, str],
    mapping: Mapping[str, str],
    mode: Literal["append", "fill_empty", "overwrite"] = "append",
    key_baseline: Table | None = None,
) -> TableResult:
    """Exact left enrichment. Ambiguous source keys never choose a row or expand the base."""
    _validate(base)
    _validate(source)
    original = base if key_baseline is None else key_baseline
    _validate(original)
    if len(original.rows) != len(base.rows) or any(
        (a.source_ref, a.sheet, a.row_number) != (b.source_ref, b.sheet, b.row_number)
        for a, b in zip(original.rows, base.rows)
    ):
        raise ValueError("table_key_baseline_identity_mismatch")
    _mapping(keys, base, source)
    _mapping(keys, original, source)
    _mapping(mapping, source)
    if mode not in ("append", "fill_empty", "overwrite"):
        raise ValueError("table_write_mode_invalid")
    issues: list[Issue] = []
    source_index, source_duplicates = _index(source, tuple(keys.values()), "source", issues)
    base_index, _ = _index(original, tuple(keys), "base", issues)
    original_keys = {id(row): key for key, rows in base_index.items() for row in rows}
    row_keys = {
        id(current): original_keys.get(id(frozen))
        for current, frozen in zip(base.rows, original.rows)
    }
    source_types = _key_types(source_index)
    columns = (*base.columns, *(c for c in mapping.values() if c not in base.columns))
    rows, changes, matches = [], [], []
    for row in base.rows:
        values = {c: row.values.get(c) for c in columns}
        key = row_keys.get(id(row))
        candidates = source_index.get(key, [])
        if key is not None and not candidates:
            issues.append(Issue("unmatched_key", "base", (_copy(row),), tuple(keys)))
            _type_issue(key, source_types, "base", (row,), tuple(keys), issues)
        if len(candidates) > 1:
            # Shared conflict evidence avoids base-count × source-count row copies.
            issues.append(
                Issue("source_conflict", "base", (_copy(row),), tuple(keys), source_duplicates[key])
            )
        if len(candidates) == 1:
            candidate = candidates[0]
            matches.append((_copy(row), _copy(candidate)))
            for src, target in mapping.items():
                old, new = values[target], candidate.values.get(src)
                if mode == "append" and target in base.columns:
                    issues.append(
                        Issue(
                            "existing_column_preserved",
                            "both",
                            (_copy(row), _copy(candidate)),
                            (target, src),
                        )
                    )
                    continue
                if mode == "fill_empty" and not _empty(old):
                    continue
                if not _same(old, new):
                    changes.append(Change(_copy(row), _copy(candidate), target, src, old, new))
                    values[target] = new
        rows.append(_copy(row, values))
    return TableResult(
        Table(tuple(columns), tuple(rows)), tuple(issues), tuple(changes), tuple(matches)
    )


def reconcile_tables(
    left: Table, right: Table, *, keys: Mapping[str, str], mapping: Mapping[str, str]
) -> TableResult:
    """Return an unchanged copy of left plus issues; never guess pairs for ambiguous keys.

    key_type_mismatch means that key's type signature is absent from the other
    table; it does not infer that differently typed keys represent the same entity.
    """
    _validate(left)
    _validate(right)
    _mapping(keys, left, right)
    _mapping(mapping, left, right)
    issues: list[Issue] = []
    li, _ = _index(left, tuple(keys), "left", issues)
    ri, _ = _index(right, tuple(keys.values()), "right", issues)
    for side, own, other, fields in (
        ("left", li, ri, tuple(keys)),
        ("right", ri, li, tuple(keys.values())),
    ):
        other_types = _key_types(other)
        for key, rows in own.items():
            if key not in other:
                issues.append(Issue(f"{side}_only", side, tuple(_copy(r) for r in rows), fields))
                _type_issue(key, other_types, side, rows, fields, issues)
    matches = []
    for key, left_rows in li.items():
        right_rows = ri.get(key, [])
        if len(left_rows) != 1 or len(right_rows) != 1:
            continue
        a, b = left_rows[0], right_rows[0]
        matches.append((_copy(a), _copy(b)))
        for lc, rc in mapping.items():
            av, bv = a.values.get(lc), b.values.get(rc)
            if not _same(av, bv):
                code = "type_mismatch" if type(av) is not type(bv) else "value_difference"
                issues.append(Issue(code, "both", (_copy(a), _copy(b)), (lc, rc)))
    return TableResult(
        Table(left.columns, tuple(_copy(r) for r in left.rows)),
        tuple(issues),
        matches=tuple(matches),
    )
