"""Execution-owned source projections, deterministic checks and actual XLSX inspection."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from hashlib import sha256

from openpyxl import load_workbook

from app.domain.query_routing.hashing import canonical_json
from app.domain.skill_runtime.workbook import (
    workbook_issue_explanation,
    OfficeWorkbookBindingV1,
    OfficeWorkbookInputBindingV1,
    OfficeWorkbookInspectionV1,
    WorkbookCellV1,
    WorkbookRowV1,
    WorkbookTableV1,
    WorkbookProjectionV1,
    WorkbookRowRefV1,
    WorkbookMatchV1,
    WorkbookChangeV1,
    WorkbookIssueV1,
    WORKBOOK_ISSUE_COLUMNS,
    WORKBOOK_ISSUE_SHEET,
    require_preservation_only_formulas,
)
from app.infrastructure.office_table_files import (
    MAX_BYTES,
    MAX_OUTPUT_CELLS,
    TableArea,
    read_csv_table,
    read_xlsx_table,
)
from app.infrastructure.office_table_operations import (
    SourceRow,
    Table,
    TableResult,
    concat_tables,
    left_enrich,
    reconcile_tables,
)
from app.infrastructure.storage.office_artifacts import inspect_office_bytes


def project_workbook_source(
    data: bytes, *, source_ref: str, selection, plan=None, structure_only=False
) -> str:
    area = TableArea(
        selection.header_row,
        selection.first_row,
        selection.last_row,
        selection.first_column,
        selection.last_column,
    )
    if selection.source_id != source_ref:
        raise ValueError("workbook_source_selection_mismatch")
    if plan is not None and selection not in plan.inputs:
        raise ValueError("workbook_source_selection_mismatch")
    if selection.csv_options is not None:
        if selection.sheet != "CSV":
            raise ValueError("workbook_csv_sheet_invalid")
        options = selection.csv_options
        selected = read_csv_table(
            data,
            source_ref=source_ref,
            area=area,
            encoding=options.encoding,
            delimiter={"comma": ",", "semicolon": ";", "tab": "\t"}[options.delimiter],
        )
    else:
        selected = read_xlsx_table(
            data,
            source_ref=source_ref,
            sheet=selection.sheet,
            area=area,
            structure_only=structure_only,
            preserve_formulas=plan is not None
            and plan.output_mode == "baseline_copy"
            and selection.role == "baseline",
        )
    rows = tuple(
        WorkbookRowV1(
            row_number=selection.first_row + i,
            physical_row_number=row.row_number if selection.csv_options else None,
            cells=tuple(
                WorkbookCellV1(type="formula_expression", value=row.values[c], number_format=fmt)
                if (row.row_number, c) in selected.formula_cells
                else WorkbookCellV1.from_value(row.values[c], fmt)
                for c, fmt in zip(selected.table.columns, selected.number_formats[i], strict=True)
            ),
        )
        for i, row in enumerate(selected.table.rows)
    )
    table = WorkbookTableV1(
        sheet=selection.sheet,
        columns=selected.table.columns,
        first_column=selection.first_column,
        rows=rows,
    )
    if plan is not None:
        require_preservation_only_formulas(plan, source_ref, table)
    return canonical_json(
        {"selection_sha256": selection.selection_sha256, "table": table.model_dump(mode="json")}
    )


def workbook_projections(plan, sources):
    by_id = {s.source_id: s for s in sources if s.source_kind == "owned_attachment"}
    if set(by_id) != {s.source_id for s in plan.inputs}:
        raise ValueError("workbook_source_set_mismatch")
    result = []
    for item in plan.inputs:
        source = by_id[item.source_id]
        data = json.loads(source.text)
        if (
            set(data) != {"selection_sha256", "table"}
            or data["selection_sha256"] != item.selection_sha256
        ):
            raise ValueError("workbook_source_projection_changed")
        result.append(
            WorkbookProjectionV1(
                source_id=source.source_id,
                source_ref=source.attachment_ref,
                source_version=source.source_version,
                content_sha256=source.content_sha256,
                selection_sha256=item.selection_sha256,
                table=WorkbookTableV1.model_validate(data["table"]),
            )
        )
    return tuple(result)


def bind_workbook(plan, sources):
    return OfficeWorkbookBindingV1(
        plan_sha256=plan.content_hash,
        inputs=tuple(
            OfficeWorkbookInputBindingV1(
                **p.model_dump(exclude={"table"}), projection_sha256=p.projection_sha256
            )
            for p in workbook_projections(plan, sources)
        ),
    )


def _row_ref(row):
    return WorkbookRowRefV1(source_id=row.source_ref, sheet=row.sheet, row_number=row.row_number)


def expected_workbook(plan, projections):
    for projection in projections:
        require_preservation_only_formulas(plan, projection.source_id, projection.table)
    tables = {
        p.source_id: Table(
            p.table.columns,
            tuple(
                SourceRow(
                    {
                        c: v.value if v.type == "formula_expression" else v.python_value()
                        for c, v in zip(p.table.columns, r.cells, strict=True)
                    },
                    p.source_id,
                    p.table.sheet,
                    r.row_number,
                )
                for r in p.table.rows
            ),
        )
        for p in projections
    }
    if plan.operation == "concat":
        result = concat_tables(
            [tables[i.source_id] for i in plan.inputs],
            mappings=[
                {c.source_column: c.output_column for c in plan.columns if c.source_id == source_id}
                for source_id in (i.source_id for i in plan.inputs)
            ],
        )
    else:
        baseline = next(i.source_id for i in plan.inputs if i.role == "baseline")
        if plan.output_mode == "baseline_copy" and any(
            c.output_column not in tables[baseline].columns for c in plan.columns
        ):
            raise ValueError("workbook_copy_target_column_missing")
        source_ids = [i.source_id for i in plan.inputs if i.role == "source"]
        source_id = source_ids[0]
        if plan.operation == "enrich":
            result = TableResult(tables[baseline])
            for source_id in source_ids:
                step = left_enrich(
                    result.table,
                    tables[source_id],
                    keys={
                        k.baseline_column: k.source_column
                        for k in plan.keys
                        if k.source_id == source_id
                    },
                    mapping={
                        c.source_column: c.output_column
                        for c in plan.columns
                        if c.source_id == source_id
                    },
                    mode=plan.write_mode,
                    key_baseline=tables[baseline],
                )
                offset = len(result.issues)
                issues = tuple(
                    replace(i, related_issue_index=i.related_issue_index + offset)
                    if i.related_issue_index is not None
                    else i
                    for i in step.issues
                )
                result = TableResult(
                    step.table,
                    result.issues + issues,
                    result.changes + step.changes,
                    result.matches + step.matches,
                )
        else:
            result = reconcile_tables(
                tables[baseline],
                tables[source_id],
                keys={k.baseline_column: k.source_column for k in plan.keys},
                mapping={c.baseline_column: c.source_column for c in plan.columns},
            )
    matches = tuple(
        WorkbookMatchV1(baseline=_row_ref(a), source=_row_ref(b)) for a, b in result.matches
    )
    formats = {
        (p.source_id, p.table.sheet, r.row_number, c): v.number_format
        for p in projections
        for r in p.table.rows
        for c, v in zip(p.table.columns, r.cells, strict=True)
    }
    changes = []
    for change in result.changes:
        target = (
            change.base.source_ref,
            change.base.sheet,
            change.base.row_number,
            change.target_field,
        )
        source = (
            change.source.source_ref,
            change.source.sheet,
            change.source.row_number,
            change.source_field,
        )
        old_format, new_format = formats.get(target, "General"), formats.get(source, "General")
        changes.append(
            WorkbookChangeV1(
                baseline=_row_ref(change.base),
                source=_row_ref(change.source),
                target_column=change.target_field,
                source_column=change.source_field,
                old_value=WorkbookCellV1.from_value(change.old_value, old_format),
                new_value=WorkbookCellV1.from_value(change.new_value, new_format),
            )
        )
        formats[target] = new_format
    issues = tuple(
        WorkbookIssueV1(
            issue_id=f"issue-{i}",
            code=x.code,
            side=x.side,
            rows=tuple(_row_ref(r) for r in x.rows),
            fields=x.fields,
            related_issue_id=f"issue-{x.related_issue_index}"
            if x.related_issue_index is not None
            else None,
        )
        for i, x in enumerate(result.issues)
    )
    renames = (
        {(c.source_id, c.output_column): c.source_column for c in plan.columns}
        if plan.operation == "concat"
        else {}
    )
    output_rows = []
    for index, row in enumerate(result.table.rows, 2):
        cells = []
        for c in result.table.columns:
            original = renames.get((row.source_ref, c), c)
            fmt = formats.get((row.source_ref, row.sheet, row.row_number, original), "General")
            value = row.values.get(c)
            # XLSX's blank cells cannot distinguish empty CSV strings from None.
            cells.append(WorkbookCellV1.from_value(None if value == "" else value, fmt))
        output_rows.append(WorkbookRowV1(row_number=index, cells=tuple(cells)))
    main = WorkbookTableV1(sheet="结果", columns=result.table.columns, rows=tuple(output_rows))
    issue_rows = []
    for issue in issues:
        for ref in issue.rows:
            values = (
                issue.issue_id,
                issue.code,
                issue.side,
                ref.source_id,
                ref.sheet,
                ref.row_number,
                issue.related_issue_id,
                *workbook_issue_explanation(issue.code),
            )
            issue_rows.append(
                WorkbookRowV1(
                    row_number=len(issue_rows) + 2,
                    cells=tuple(WorkbookCellV1.from_value(v) for v in values),
                )
            )
    issue_table = WorkbookTableV1(
        sheet=WORKBOOK_ISSUE_SHEET, columns=WORKBOOK_ISSUE_COLUMNS, rows=tuple(issue_rows)
    )
    return (main, issue_table), matches, tuple(changes), issues


def inspect_workbook_candidate(data, invocation):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("workbook_output_budget_exceeded")
    inspect_office_bytes(data, "xlsx")
    projections = workbook_projections(invocation.workbook_plan, invocation.sources)
    expected, matches, changes, issues = expected_workbook(invocation.workbook_plan, projections)
    book = load_workbook(io.BytesIO(data), data_only=False, keep_links=False)
    tables = []
    try:
        if book.sheetnames != [t.sheet for t in expected]:
            raise ValueError("workbook_output_sheets_mismatch")
        if sum(s.max_row * s.max_column for s in book) > MAX_OUTPUT_CELLS:
            raise ValueError("workbook_output_budget_exceeded")
        for sheet in book:
            if sheet.sheet_state != "visible" or sheet.merged_cells.ranges:
                raise ValueError("workbook_output_hidden_or_merged")
            if any(
                d.hidden
                for d in (*sheet.row_dimensions.values(), *sheet.column_dimensions.values())
            ):
                raise ValueError("workbook_output_hidden_or_merged")
            if sheet._charts or sheet._images or sheet.tables or sheet.data_validations.count:
                raise ValueError("workbook_output_unchecked_features")
            if any(
                c.data_type in {"f", "e"} or c.comment or c.hyperlink for row in sheet for c in row
            ):
                raise ValueError("workbook_output_formula_or_extra_content")
            columns = tuple(c.value for c in sheet[1])
            if any(not isinstance(c, str) or not c for c in columns):
                raise ValueError("workbook_output_headers_invalid")
            rows = (
                tuple(
                    WorkbookRowV1(
                        row_number=row[0].row,
                        cells=tuple(
                            WorkbookCellV1.from_value(c.value, c.number_format) for c in row
                        ),
                    )
                    for row in sheet.iter_rows(min_row=2)
                )
                if sheet.max_row > 1
                else ()
            )
            tables.append(WorkbookTableV1(sheet=sheet.title, columns=columns, rows=rows))
    finally:
        book.close()
    return OfficeWorkbookInspectionV1(
        output_sha256=sha256(data).hexdigest(),
        expected_tables=expected,
        tables=tuple(tables),
        matches=matches,
        changes=changes,
        issues=issues,
        input_rows=sum(len(p.table.rows) for p in projections),
        output_rows=len(tables[0].rows),
    )
