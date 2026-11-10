"""Pure Evidence/Analysis checks over trusted byte inspections; no file/tool access."""

from collections import Counter
from dataclasses import dataclass

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.workbook import (
    workbook_issue_explanation,
    OfficeWorkbookBindingV1,
    OfficeWorkbookInspectionV1,
    OfficeWorkbookPlanV1,
    WorkbookCellV1,
    WorkbookProjectionV1,
    WORKBOOK_ISSUE_COLUMNS,
    WORKBOOK_ISSUE_SHEET,
    require_preservation_only_formulas,
)


class WorkbookVerificationError(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedWorkbookOperations:
    check_id: str
    output_sha256: str
    matched_count: int
    changed_count: int
    unresolved_count: int
    output_rows: int
    verification: str = "verified_workbook_operations"


def _require(condition, code):
    if not condition:
        raise WorkbookVerificationError(code)


def verify_workbook(
    plan: OfficeWorkbookPlanV1,
    binding: OfficeWorkbookBindingV1,
    projections: tuple[WorkbookProjectionV1, ...],
    inspection: OfficeWorkbookInspectionV1,
    *,
    output_sha256: str,
) -> VerifiedWorkbookOperations:
    """Validate inspected bytes, exact plan/source bindings and independently check operation rules.

    Expected layout is supplied by Execution. Values, matches, changes and issue
    completeness are independently checked against frozen original projections.
    No model success flag or inspector 'passed' field participates in acceptance.
    """
    _require(not inspection.unmodified_region_checks, "WORKBOOK_BASELINE_PRESERVATION_UNSUPPORTED")
    _require(binding.plan_sha256 == plan.content_hash, "WORKBOOK_PLAN_HASH_MISMATCH")
    _require(inspection.output_sha256 == output_sha256, "WORKBOOK_OUTPUT_HASH_MISMATCH")
    projected = {p.source_id: p for p in projections}
    bound = {p.source_id: p for p in binding.inputs}
    ids = {p.source_id for p in plan.inputs}
    _require(
        len(projected) == len(projections) == len(ids) == len(bound) == len(binding.inputs)
        and set(projected) == set(bound) == ids,
        "WORKBOOK_SOURCE_SET_MISMATCH",
    )
    rows, columns = {}, {}
    for selected in plan.inputs:
        p, b = projected[selected.source_id], bound[selected.source_id]
        try:
            require_preservation_only_formulas(plan, p.source_id, p.table)
        except ValueError as exc:
            raise WorkbookVerificationError(str(exc)) from exc
        _require(
            (
                p.source_ref,
                p.source_version,
                p.content_sha256,
                p.selection_sha256,
                p.projection_sha256,
            )
            == (
                b.source_ref,
                b.source_version,
                b.content_sha256,
                b.selection_sha256,
                b.projection_sha256,
            )
            and p.selection_sha256 == selected.selection_sha256,
            "WORKBOOK_SOURCE_BINDING_MISMATCH",
        )
        _require(
            p.source_id == p.source_ref
            and p.table.sheet == selected.sheet
            and p.table.first_column == selected.first_column
            and len(p.table.columns) == selected.last_column - selected.first_column + 1
            and tuple(r.row_number for r in p.table.rows)
            == tuple(range(selected.first_row, selected.last_row + 1)),
            "WORKBOOK_PROJECTION_RANGE_MISMATCH",
        )
        columns[p.source_id] = p.table.columns
        for row in p.table.rows:
            rows[(p.source_id, p.table.sheet, row.row_number)] = dict(
                zip(p.table.columns, row.cells)
            )
    _require(inspection.input_rows == len(rows), "WORKBOOK_INPUT_ROW_COUNT_MISMATCH")
    _require(inspection.tables == inspection.expected_tables, "WORKBOOK_ACTUAL_CONTENT_MISMATCH")
    _require(
        len({t.sheet for t in inspection.tables}) == len(inspection.tables),
        "WORKBOOK_OUTPUT_SHEET_DUPLICATE",
    )
    _require(len(inspection.tables) == 2, "WORKBOOK_OUTPUT_TABLE_SET_MISMATCH")
    primary, issue_table = inspection.tables
    _require(
        primary.first_column == 1
        and inspection.output_rows == len(primary.rows)
        and tuple(r.row_number for r in primary.rows) == tuple(range(2, len(primary.rows) + 2)),
        "WORKBOOK_OUTPUT_ROW_ORDER_MISMATCH",
    )

    def rowref(ref):
        key = (ref.source_id, ref.sheet, ref.row_number)
        _require(key in rows, "WORKBOOK_LINEAGE_OUTSIDE_SELECTION")
        return key

    def source_rows(source_id):
        p = projected[source_id]
        return [(source_id, p.table.sheet, r.row_number) for r in p.table.rows]

    def scalar(cell):
        return cell.type, cell.value

    def empty(cell):
        return cell.type == "none" or (cell.type == "str" and cell.value == "")

    def output_scalar(cell):
        # XLSX blank encoding alone loses empty-string identity; matching still uses strict scalar().
        if cell.type == "formula_expression":
            return "str", cell.value  # Explicit expression text; no cached or computed value.
        return ("none", None) if empty(cell) else scalar(cell)

    def issue_signature(code, side, refs, fields=(), related=None):
        return canonical_sha256(
            {"code": code, "side": side, "rows": refs, "fields": fields, "related": related}
        )

    expected_issues, expected_matches, expected_changes = Counter(), Counter(), Counter()

    def issue(code, side, refs, fields=(), related=None):
        signature = issue_signature(code, side, refs, fields, related)
        expected_issues[signature] += 1
        return signature

    def index(source_id, fields, side):
        _require(set(fields) <= set(columns[source_id]), "WORKBOOK_PLAN_COLUMN_MISSING")
        result = {}
        for ref in source_rows(source_id):
            cells = [rows[ref][f] for f in fields]
            if any(empty(c) for c in cells):
                issue("empty_key", side, (ref,), fields)
            else:
                result.setdefault(tuple(scalar(c) for c in cells), []).append(ref)
        duplicates = {}
        for key, refs in result.items():
            if len(refs) > 1:
                duplicates[key] = issue("duplicate_key", side, tuple(refs), fields)
        return result, duplicates

    def unmatched_type(key, types, side, refs, fields):
        if types and tuple(t for t, _ in key) not in types:
            issue("key_type_mismatch", side, refs, fields)

    def change_signature(base, source, target, source_column, old, new):
        return canonical_sha256(
            {
                "base": base,
                "source": source,
                "target": target,
                "source_column": source_column,
                "old": old.model_dump(mode="json"),
                "new": new.model_dump(mode="json"),
            }
        )

    output_columns, output_values = [], []
    null = WorkbookCellV1.from_value(None)
    if plan.operation == "concat":
        for selected in plan.inputs:
            rename = {
                c.source_column: c.output_column
                for c in plan.columns
                if c.source_id == selected.source_id
            }
            _require(
                set(rename) <= set(columns[selected.source_id]), "WORKBOOK_PLAN_COLUMN_MISSING"
            )
            names = {c: rename.get(c, c) for c in columns[selected.source_id]}
            _require(len(set(names.values())) == len(names), "WORKBOOK_COLUMN_COLLISION")
            output_columns.extend(c for c in names.values() if c not in output_columns)
            output_values.extend(
                {names[c]: value for c, value in rows[ref].items()}
                for ref in source_rows(selected.source_id)
            )
    else:
        base_id = next(i.source_id for i in plan.inputs if i.role == "baseline")
        base_refs = source_rows(base_id)
        output_columns = list(columns[base_id])
        output_values = [dict(rows[ref]) for ref in base_refs]
        for selected in (i for i in plan.inputs if i.role == "source"):
            sid = selected.source_id
            keys = [k for k in plan.keys if k.source_id == sid]
            left_fields, right_fields = (
                tuple(k.baseline_column for k in keys),
                tuple(k.source_column for k in keys),
            )
            mappings = [c for c in plan.columns if c.source_id == sid]
            _require(
                all(c.source_column in columns[sid] for c in mappings),
                "WORKBOOK_PLAN_COLUMN_MISSING",
            )
            is_enrich = plan.operation == "enrich"
            li, _ = index(base_id, left_fields, "base" if is_enrich else "left")
            ri, duplicates = index(sid, right_fields, "source" if is_enrich else "right")
            left_types = {tuple(t for t, _ in k) for k in li}
            right_types = {tuple(t for t, _ in k) for k in ri}
            if is_enrich:
                prior_columns = set(output_columns)
                output_columns.extend(
                    c.output_column for c in mappings if c.output_column not in output_columns
                )
                for ref, values in zip(base_refs, output_values):
                    key = tuple(scalar(rows[ref][f]) for f in left_fields)
                    if any(empty(rows[ref][f]) for f in left_fields):
                        continue
                    candidates = ri.get(key, [])
                    if not candidates:
                        issue("unmatched_key", "base", (ref,), left_fields)
                        unmatched_type(key, right_types, "base", (ref,), left_fields)
                    elif len(candidates) > 1:
                        issue("source_conflict", "base", (ref,), left_fields, duplicates[key])
                    else:
                        other = candidates[0]
                        expected_matches[(ref, other)] += 1
                        for c in mappings:
                            old, new = (
                                values.get(c.output_column, null),
                                rows[other][c.source_column],
                            )
                            if plan.write_mode == "append" and c.output_column in prior_columns:
                                issue(
                                    "existing_column_preserved",
                                    "both",
                                    (ref, other),
                                    (c.output_column, c.source_column),
                                )
                            elif plan.write_mode != "fill_empty" or empty(old):
                                if scalar(old) != scalar(new):
                                    expected_changes[
                                        change_signature(
                                            ref, other, c.output_column, c.source_column, old, new
                                        )
                                    ] += 1
                                    values[c.output_column] = new
            else:
                _require(
                    all(c.baseline_column in columns[base_id] for c in mappings),
                    "WORKBOOK_PLAN_COLUMN_MISSING",
                )
                for side, own, other, types, fields in (
                    ("left", li, ri, right_types, left_fields),
                    ("right", ri, li, left_types, right_fields),
                ):
                    for key, refs in own.items():
                        if key not in other:
                            issue(f"{side}_only", side, tuple(refs), fields)
                            unmatched_type(key, types, side, tuple(refs), fields)
                for key, refs in li.items():
                    other = ri.get(key, [])
                    if len(refs) != 1 or len(other) != 1:
                        continue
                    a, b = refs[0], other[0]
                    expected_matches[(a, b)] += 1
                    for c in mappings:
                        av, bv = rows[a][c.baseline_column], rows[b][c.source_column]
                        if scalar(av) != scalar(bv):
                            issue(
                                "type_mismatch" if av.type != bv.type else "value_difference",
                                "both",
                                (a, b),
                                (c.baseline_column, c.source_column),
                            )
    _require(
        tuple(output_columns) == primary.columns and len(output_values) == len(primary.rows),
        "WORKBOOK_OPERATION_SHAPE_MISMATCH",
    )
    for values, actual in zip(output_values, primary.rows):
        _require(
            tuple(output_scalar(values.get(c, null)) for c in output_columns)
            == tuple(output_scalar(c) for c in actual.cells),
            "WORKBOOK_OPERATION_VALUE_MISMATCH",
        )
    actual_matches = Counter((rowref(m.baseline), rowref(m.source)) for m in inspection.matches)
    _require(actual_matches == expected_matches, "WORKBOOK_MATCH_LINEAGE_MISMATCH")
    actual_changes = Counter(
        change_signature(
            rowref(c.baseline),
            rowref(c.source),
            c.target_column,
            c.source_column,
            c.old_value,
            c.new_value,
        )
        for c in inspection.changes
    )
    _require(actual_changes == expected_changes, "WORKBOOK_CHANGE_LINEAGE_MISMATCH")
    issue_ids = {i.issue_id: i for i in inspection.issues}
    _require(len(issue_ids) == len(inspection.issues), "WORKBOOK_ISSUE_ID_DUPLICATE")
    signatures = {}
    for item in inspection.issues:
        refs = tuple(rowref(r) for r in item.rows)
        if item.related_issue_id is None:
            signatures[item.issue_id] = issue_signature(item.code, item.side, refs, item.fields)
    for item in inspection.issues:
        if item.related_issue_id is not None:
            _require(
                item.code == "source_conflict" and item.related_issue_id in signatures,
                "WORKBOOK_ISSUE_REFERENCE_INVALID",
            )
            related = issue_ids[item.related_issue_id]
            _require(
                related.code == "duplicate_key" and related.side == "source",
                "WORKBOOK_ISSUE_REFERENCE_INVALID",
            )
            signatures[item.issue_id] = issue_signature(
                item.code,
                item.side,
                tuple(rowref(r) for r in item.rows),
                item.fields,
                signatures[item.related_issue_id],
            )
    _require(Counter(signatures.values()) == expected_issues, "WORKBOOK_ISSUE_COVERAGE_MISMATCH")
    _require(
        issue_table.sheet == WORKBOOK_ISSUE_SHEET
        and issue_table.columns == WORKBOOK_ISSUE_COLUMNS
        and issue_table.first_column == 1,
        "WORKBOOK_ISSUE_TABLE_SHAPE_MISMATCH",
    )
    issue_values = [
        (
            i.issue_id,
            i.code,
            i.side,
            r.source_id,
            r.sheet,
            r.row_number,
            i.related_issue_id,
            *workbook_issue_explanation(i.code),
        )
        for i in inspection.issues
        for r in i.rows
    ]
    _require(len(issue_table.rows) == len(issue_values), "WORKBOOK_ISSUE_TABLE_ROWS_MISMATCH")
    for index, (actual, values) in enumerate(zip(issue_table.rows, issue_values), 2):
        _require(
            actual.row_number == index
            and tuple(output_scalar(c) for c in actual.cells)
            == tuple(output_scalar(WorkbookCellV1.from_value(v)) for v in values),
            "WORKBOOK_ISSUE_TABLE_CONTENT_MISMATCH",
        )
    check_id = canonical_sha256(
        {
            "plan": plan.content_hash,
            "binding": binding.model_dump(mode="json"),
            "inspection": inspection.model_dump(mode="json"),
        }
    )
    unresolved = sum(
        not (plan.operation == "enrich" and i.code == "duplicate_key" and i.side == "base")
        for i in inspection.issues
    )
    return VerifiedWorkbookOperations(
        check_id,
        output_sha256,
        len(inspection.matches),
        len(inspection.changes),
        unresolved,
        inspection.output_rows,
    )
