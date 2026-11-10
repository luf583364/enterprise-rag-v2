from datetime import date, datetime, time

import pytest
from pydantic import ValidationError

from app.application.analysis.office_workbook_verification import (
    WorkbookVerificationError,
    verify_workbook,
)
from app.domain.skill_runtime.workbook import (
    OfficeWorkbookBindingV1,
    OfficeWorkbookInputBindingV1,
    OfficeWorkbookInputV1,
    OfficeWorkbookInspectionV1,
    OfficeWorkbookPlanV1,
    WorkbookCellV1,
    WorkbookChangeV1,
    WorkbookIssueV1,
    WorkbookMatchV1,
    WorkbookProjectionV1,
    WorkbookRowRefV1,
    WorkbookRowV1,
    WorkbookTableV1,
    WORKBOOK_ISSUE_COLUMNS,
    workbook_issue_explanation,
)


def table(values, columns=("id", "value"), sheet="Sheet1"):
    return WorkbookTableV1(
        sheet=sheet,
        columns=columns,
        rows=tuple(
            WorkbookRowV1(row_number=i + 2, cells=tuple(WorkbookCellV1.from_value(v) for v in row))
            for i, row in enumerate(values)
        ),
    )


def ref(source_id, row):
    return WorkbookRowRefV1(source_id=source_id, sheet="Sheet1", row_number=row)


def audit_table(issues):
    return table(
        [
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
            for i in issues
            for r in i.rows
        ],
        WORKBOOK_ISSUE_COLUMNS,
        "异常",
    )


def fixture(operation="enrich"):
    selections = tuple(
        OfficeWorkbookInputV1(
            source_id=s,
            role=role,
            sheet="Sheet1",
            header_row=1,
            first_row=2,
            last_row=3,
            first_column=1,
            last_column=2,
        )
        for s, role in (("a", "baseline"), ("b", "source"))
    )
    plan = OfficeWorkbookPlanV1(
        operation=operation,
        inputs=selections,
        keys=()
        if operation == "concat"
        else ({"baseline_column": "id", "source_id": "b", "source_column": "id"},),
        columns=()
        if operation == "concat"
        else (
            {
                "source_id": "b",
                "source_column": "value",
                "output_column": "added",
                "baseline_column": "value" if operation == "reconcile" else None,
            },
        ),
    )
    projections = tuple(
        WorkbookProjectionV1(
            source_id=s.source_id,
            source_ref=s.source_id,
            source_version="1",
            content_sha256=s.source_id * 64,
            selection_sha256=s.selection_sha256,
            table=t,
        )
        for s, t in zip(selections, (table([("A", 1), ("B", 2)]), table([("A", 10), ("C", 30)])))
    )
    binding = OfficeWorkbookBindingV1(
        plan_sha256=plan.content_hash,
        inputs=tuple(
            OfficeWorkbookInputBindingV1(
                **p.model_dump(exclude={"table"}), projection_sha256=p.projection_sha256
            )
            for p in projections
        ),
    )
    matches = (
        ()
        if operation == "concat"
        else (WorkbookMatchV1(baseline=ref("a", 2), source=ref("b", 2)),)
    )
    if operation == "concat":
        output, changes, issues = (
            table([("A", 1), ("B", 2), ("A", 10), ("C", 30)], sheet="Result"),
            (),
            (),
        )
    elif operation == "enrich":
        output = table([("A", 1, 10), ("B", 2, None)], ("id", "value", "added"), "Result")
        changes = (
            WorkbookChangeV1(
                baseline=ref("a", 2),
                source=ref("b", 2),
                target_column="added",
                source_column="value",
                old_value=WorkbookCellV1.from_value(None),
                new_value=WorkbookCellV1.from_value(10),
            ),
        )
        issues = (
            WorkbookIssueV1(
                issue_id="missing",
                code="unmatched_key",
                side="base",
                rows=(ref("a", 3),),
                fields=("id",),
            ),
        )
    else:
        output, changes = table([("A", 1), ("B", 2)], sheet="Result"), ()
        issues = (
            WorkbookIssueV1(
                issue_id="left", code="left_only", side="left", rows=(ref("a", 3),), fields=("id",)
            ),
            WorkbookIssueV1(
                issue_id="right",
                code="right_only",
                side="right",
                rows=(ref("b", 3),),
                fields=("id",),
            ),
            WorkbookIssueV1(
                issue_id="diff",
                code="value_difference",
                side="both",
                rows=(ref("a", 2), ref("b", 2)),
                fields=("value", "value"),
            ),
        )
    tables = (output, audit_table(issues))
    inspection = OfficeWorkbookInspectionV1(
        output_sha256="f" * 64,
        expected_tables=tables,
        tables=tables,
        matches=matches,
        changes=changes,
        issues=issues,
        input_rows=4,
        output_rows=len(output.rows),
    )
    return plan, binding, projections, inspection


@pytest.mark.parametrize("operation", ["concat", "enrich", "reconcile"])
def test_three_operations_verify_actual_values_and_preserve_partial_limitations(operation):
    plan, binding, projections, inspection = fixture(operation)
    result = verify_workbook(plan, binding, projections, inspection, output_sha256="f" * 64)
    assert result.verification == "verified_workbook_operations"
    assert result.matched_count == len(inspection.matches)
    assert result.unresolved_count == len(inspection.issues)
    assert len(result.check_id) == 64


@pytest.mark.parametrize(
    "value",
    [
        None,
        False,
        0,
        1,
        1.0,
        "001",
        " x ",
        date(2026, 1, 1),
        datetime(2026, 1, 1, 12, 30),
        time(12, 30),
    ],
)
def test_cell_roundtrip_preserves_python_type(value):
    original = WorkbookCellV1.from_value(value, "000")
    restored = WorkbookCellV1.model_validate_json(original.model_dump_json())
    assert type(restored.python_value()) is type(value)
    assert restored.python_value() == value and restored.number_format == "000"


@pytest.mark.parametrize(
    "kind,value",
    [
        ("int", True),
        ("bool", 1),
        ("int", "1"),
        ("float", 1),
        ("float", float("nan")),
        ("date", "20260101"),
    ],
)
def test_cell_never_coerces_or_accepts_noncanonical_value(kind, value):
    with pytest.raises(ValidationError):
        WorkbookCellV1(type=kind, value=value)


@pytest.mark.parametrize(
    "tamper",
    [
        "output_hash",
        "plan_hash",
        "source_hash",
        "projection_hash",
        "rows",
        "order",
        "actual",
        "expected_and_actual",
        "matches",
        "changes",
        "issues",
        "source_ref",
    ],
)
def test_tampering_fails_closed_even_if_expected_and_actual_agree(tamper):
    plan, binding, projections, inspection = fixture()
    output_hash = "f" * 64
    if tamper == "output_hash":
        output_hash = "e" * 64
    elif tamper == "plan_hash":
        binding = binding.model_copy(update={"plan_sha256": "e" * 64})
    elif tamper in {"source_hash", "projection_hash"}:
        field = "content_sha256" if tamper == "source_hash" else "projection_sha256"
        b = binding.inputs[0].model_copy(update={field: "e" * 64})
        binding = binding.model_copy(update={"inputs": (b, binding.inputs[1])})
    elif tamper == "rows":
        inspection = inspection.model_copy(update={"output_rows": 1})
    elif tamper in {"matches", "changes", "issues"}:
        inspection = inspection.model_copy(update={tamper: ()})
    elif tamper == "source_ref":
        change = inspection.changes[0].model_copy(update={"source": ref("b", 9)})
        inspection = inspection.model_copy(update={"changes": (change,)})
    else:
        output = table([("A", 1, 999), ("B", 2, None)], ("id", "value", "added"), "Result")
        if tamper == "order":
            output = output.model_copy(update={"rows": tuple(reversed(output.rows))})
        inspection = inspection.model_copy(update={"tables": (output, inspection.tables[1])})
        if tamper in {"expected_and_actual", "order"}:
            inspection = inspection.model_copy(
                update={"expected_tables": (output, inspection.tables[1])}
            )
    with pytest.raises(WorkbookVerificationError):
        verify_workbook(plan, binding, projections, inspection, output_sha256=output_hash)


def test_plan_refuses_implicit_source_duplicates_and_normalization():
    plan, *_ = fixture()
    for update in (
        {"inputs": [plan.inputs[0].model_dump()] * 2},
        {"normalization": "trim"},
        {"write_mode": "guess"},
    ):
        with pytest.raises(ValidationError):
            OfficeWorkbookPlanV1.model_validate({**plan.model_dump(), **update})


def test_switching_to_baseline_copy_invalidates_the_frozen_plan_binding():
    plan, binding, projections, inspection = fixture()
    plan = plan.model_copy(update={"output_mode": "baseline_copy"})
    with pytest.raises(WorkbookVerificationError, match="PLAN_HASH_MISMATCH"):
        verify_workbook(plan, binding, projections, inspection, output_sha256="f" * 64)


def test_no_self_reported_pass_field_is_accepted():
    *_, inspection = fixture()
    with pytest.raises(ValidationError):
        OfficeWorkbookInspectionV1.model_validate({**inspection.model_dump(), "passed": True})


def rebind(plan, projections):
    return OfficeWorkbookBindingV1(
        plan_sha256=plan.content_hash,
        inputs=tuple(
            OfficeWorkbookInputBindingV1(
                **p.model_dump(exclude={"table"}), projection_sha256=p.projection_sha256
            )
            for p in projections
        ),
    )


def test_multiple_source_matches_use_original_baseline_keys_after_overwrite():
    plan, _, projections, inspection = fixture()
    third = plan.inputs[1].model_copy(update={"source_id": "c"})
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        write_mode="overwrite",
        inputs=(*plan.inputs, third),
        keys=(*plan.keys, {"baseline_column": "id", "source_id": "c", "source_column": "id"}),
        columns=(
            {"source_id": "b", "source_column": "value", "output_column": "id"},
            {"source_id": "c", "source_column": "value", "output_column": "added"},
        ),
    )
    projections = (
        *projections,
        WorkbookProjectionV1(
            source_id="c",
            source_ref="c",
            source_version="1",
            content_sha256="c" * 64,
            selection_sha256=third.selection_sha256,
            table=table([("A", 100), ("B", 200)]),
        ),
    )
    output = table([(10, 1, 100), ("B", 2, 200)], ("id", "value", "added"), "Result")
    changes = tuple(
        WorkbookChangeV1(
            baseline=ref("a", ar),
            source=ref(sid, sr),
            target_column=target,
            source_column="value",
            old_value=WorkbookCellV1.from_value(old),
            new_value=WorkbookCellV1.from_value(new),
        )
        for ar, sid, sr, target, old, new in [
            (2, "b", 2, "id", "A", 10),
            (2, "c", 2, "added", None, 100),
            (3, "c", 3, "added", None, 200),
        ]
    )
    tables = (output, audit_table(inspection.issues))
    inspection = inspection.model_copy(
        update={
            "tables": tables,
            "expected_tables": tables,
            "input_rows": 6,
            "matches": (
                *inspection.matches,
                WorkbookMatchV1(baseline=ref("a", 2), source=ref("c", 2)),
                WorkbookMatchV1(baseline=ref("a", 3), source=ref("c", 3)),
            ),
            "changes": changes,
        }
    )
    result = verify_workbook(
        plan, rebind(plan, projections), projections, inspection, output_sha256="f" * 64
    )
    assert result.matched_count == 3 and result.changed_count == 3


def test_shared_duplicate_evidence_is_required_and_conflicts_never_write():
    plan, _, projections, inspection = fixture()
    projections = (
        projections[0].model_copy(update={"table": table([("A", 1), ("A", 2)])}),
        projections[1].model_copy(update={"table": table([("A", 10), ("A", 20)])}),
    )
    output = table([("A", 1, None), ("A", 2, None)], ("id", "value", "added"), "Result")
    issues = (
        WorkbookIssueV1(
            issue_id="dup_source",
            code="duplicate_key",
            side="source",
            rows=(ref("b", 2), ref("b", 3)),
            fields=("id",),
        ),
        WorkbookIssueV1(
            issue_id="dup_base",
            code="duplicate_key",
            side="base",
            rows=(ref("a", 2), ref("a", 3)),
            fields=("id",),
        ),
        *(
            WorkbookIssueV1(
                issue_id=f"conflict_{i}",
                code="source_conflict",
                side="base",
                rows=(ref("a", i),),
                fields=("id",),
                related_issue_id="dup_source",
            )
            for i in (2, 3)
        ),
    )
    tables = (output, audit_table(issues))
    inspection = inspection.model_copy(
        update={
            "tables": tables,
            "expected_tables": tables,
            "matches": (),
            "changes": (),
            "issues": issues,
        }
    )
    binding = rebind(plan, projections)
    result = verify_workbook(plan, binding, projections, inspection, output_sha256="f" * 64)
    assert result.matched_count == 0 and result.unresolved_count == 3
    missing = inspection.model_copy(update={"issues": issues[1:]})
    with pytest.raises(WorkbookVerificationError):
        verify_workbook(plan, binding, projections, missing, output_sha256="f" * 64)


def test_actual_format_cannot_change_without_expected_layout_and_false_change_origin_is_rejected():
    plan, binding, projections, inspection = fixture()
    changed = inspection.changes[0].model_copy(
        update={"new_value": WorkbookCellV1.from_value(10, "000")}
    )
    with pytest.raises(WorkbookVerificationError, match="CHANGE_LINEAGE"):
        verify_workbook(
            plan,
            binding,
            projections,
            inspection.model_copy(update={"changes": (changed,)}),
            output_sha256="f" * 64,
        )
    output = inspection.tables[0]
    row = output.rows[0].model_copy(
        update={"cells": (*output.rows[0].cells[:2], WorkbookCellV1.from_value(10, "000"))}
    )
    output = output.model_copy(update={"rows": (row, output.rows[1])})
    with pytest.raises(WorkbookVerificationError, match="ACTUAL_CONTENT"):
        verify_workbook(
            plan,
            binding,
            projections,
            inspection.model_copy(update={"tables": (output,)}),
            output_sha256="f" * 64,
        )


def test_empty_string_output_can_use_xlsx_blank_without_normalizing_source_key():
    plan, _, projections, inspection = fixture()
    source = projections[1].table
    row = source.rows[0].model_copy(
        update={"cells": (source.rows[0].cells[0], WorkbookCellV1.from_value("", "@"))}
    )
    source = source.model_copy(update={"rows": (row, source.rows[1])})
    projections = (projections[0], projections[1].model_copy(update={"table": source}))
    output = inspection.tables[0]
    row = output.rows[0].model_copy(
        update={"cells": (*output.rows[0].cells[:2], WorkbookCellV1.from_value(None, "@"))}
    )
    output = output.model_copy(update={"rows": (row, output.rows[1])})
    tables = (output, inspection.tables[1])
    changes = (
        inspection.changes[0].model_copy(update={"new_value": WorkbookCellV1.from_value("", "@")}),
    )
    inspection = inspection.model_copy(
        update={"tables": tables, "expected_tables": tables, "changes": changes}
    )
    result = verify_workbook(
        plan, rebind(plan, projections), projections, inspection, output_sha256="f" * 64
    )
    assert result.matched_count == 1 and result.changed_count == 1


@pytest.mark.parametrize("column", [0, -1])
def test_extra_sheet_cannot_publish_unbound_text_even_when_inspector_expected_agrees(column):
    plan, binding, projections, inspection = fixture()
    audit = inspection.tables[1]
    cells = list(audit.rows[0].cells)
    cells[column] = WorkbookCellV1.from_value("invented statement")
    row = audit.rows[0].model_copy(update={"cells": tuple(cells)})
    audit = audit.model_copy(update={"rows": (row,)})
    tables = (inspection.tables[0], audit)
    with pytest.raises(WorkbookVerificationError, match="ISSUE_TABLE_CONTENT"):
        verify_workbook(
            plan,
            binding,
            projections,
            inspection.model_copy(update={"tables": tables, "expected_tables": tables}),
            output_sha256="f" * 64,
        )
