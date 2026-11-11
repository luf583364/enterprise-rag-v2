"""Actual synthetic XLSX/CSV byte plumbing; not an Agent or authorized-download acceptance."""

import io
from hashlib import sha256
from types import SimpleNamespace

from openpyxl import Workbook, load_workbook
import pytest

from app.application.analysis.office_workbook_verification import (
    WorkbookVerificationError,
    verify_workbook,
)
from app.application.orchestration.office_skill_runtime import (
    admit_office_candidate,
    verify_office_evidence,
)
from app.domain.skill_runtime.office import (
    OFFICE_MEDIA_TYPES,
    OfficeArtifactCandidateV1,
    OfficeCandidateSourceRefV1,
    OfficeSkillInvocationV1,
    OfficeSourceV1,
    OfficeWorkbookCandidatePayloadV1,
)
from app.domain.skill_runtime.workbook import OfficeWorkbookInputV1, OfficeWorkbookPlanV1
from app.infrastructure.office_workbook_execution import (
    bind_workbook,
    expected_workbook,
    inspect_workbook_candidate,
    project_workbook_source,
    workbook_projections,
)


def xlsx(columns, values, formats=None):
    book = Workbook()
    sheet = book.active
    sheet.title = "Sheet1"
    sheet.append(columns)
    for row in values:
        sheet.append(row)
    for (row, col), fmt in (formats or {}).items():
        sheet.cell(row, col).number_format = fmt
    buffer = io.BytesIO()
    book.save(buffer)
    book.close()
    return buffer.getvalue()


def selection(ref, columns, row_count, role="source", csv=False):
    return OfficeWorkbookInputV1(
        source_id=ref,
        role=role,
        sheet="CSV" if csv else "Sheet1",
        header_row=1,
        first_row=2,
        last_row=row_count + 1,
        first_column=1,
        last_column=columns,
        csv_options={} if csv else None,
    )


def sources_for(inputs, data):
    sources = []
    for selected, raw in zip(inputs, data, strict=True):
        text = project_workbook_source(raw, source_ref=selected.source_id, selection=selected)
        sources.append(
            OfficeSourceV1(
                source_id=selected.source_id,
                source_kind="owned_attachment",
                attachment_ref=selected.source_id,
                source_version="2026-10-23T00:00:00Z",
                content_sha256=sha256(raw).hexdigest(),
                text=text,
                text_sha256=sha256(text.encode()).hexdigest(),
                actor_id="user-1",
                session_id="session-1",
                locator=selected.source_id,
            )
        )
    return tuple(sources)


def candidate_bytes(tables):
    book = Workbook()
    book.remove(book.active)
    for table in tables:
        sheet = book.create_sheet(table.sheet)
        sheet.append(table.columns)
        for row in table.rows:
            for col, typed in enumerate(row.cells, 1):
                cell = sheet.cell(row.row_number, col)
                cell.value = typed.python_value()
                if typed.type == "str":
                    cell.data_type = "s"
                cell.number_format = typed.number_format
    buffer = io.BytesIO()
    book.save(buffer)
    book.close()
    return buffer.getvalue()


def run(plan, sources):
    projections = workbook_projections(plan, sources)
    binding = bind_workbook(plan, sources)
    expected, matches, changes, issues = expected_workbook(plan, projections)
    data = candidate_bytes(expected)
    invocation = SimpleNamespace(workbook_plan=plan, sources=sources)
    inspection = inspect_workbook_candidate(data, invocation)
    result = verify_workbook(
        plan, binding, projections, inspection, output_sha256=sha256(data).hexdigest()
    )
    return result, inspection, data, invocation


def test_candidate_size_budget_is_checked_before_parsing(monkeypatch):
    from app.infrastructure import office_workbook_execution as execution

    monkeypatch.setattr(execution, "MAX_BYTES", 4)
    with pytest.raises(ValueError, match="workbook_output_budget_exceeded"):
        inspect_workbook_candidate(b"12345", None)


def test_actual_xlsx_multisource_keeps_frozen_keys_and_explicit_column_formats():
    inputs = (
        selection("base", 2, 1, "baseline"),
        selection("first", 3, 1),
        selection("second", 2, 1),
    )
    data = (
        xlsx(["id", "amount"], [("A", 1)], {(2, 1): "@", (2, 2): "000"}),
        xlsx(["id", "new_id", "value"], [("A", "Z", 5.5)], {(2, 2): "@", (2, 3): "0.0"}),
        xlsx(["id", "value"], [("A", 9.25)], {(2, 2): "0.00"}),
    )
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        write_mode="overwrite",
        inputs=inputs,
        keys=tuple(
            {"baseline_column": "id", "source_id": sid, "source_column": "id"}
            for sid in ("first", "second")
        ),
        columns=(
            {"source_id": "first", "source_column": "new_id", "output_column": "id"},
            {"source_id": "first", "source_column": "value", "output_column": "amount"},
            {"source_id": "second", "source_column": "value", "output_column": "other_amount"},
        ),
    )
    sources = sources_for(inputs, data)
    result, inspection, output, _ = run(plan, sources)
    assert result.matched_count == 2 and result.changed_count == 3 and result.unresolved_count == 0
    assert [(c.old_value.number_format, c.new_value.number_format) for c in inspection.changes] == [
        ("@", "@"),
        ("000", "0.0"),
        ("General", "0.00"),
    ]
    book = load_workbook(io.BytesIO(output))
    assert book["结果"]["A2"].value == "Z"
    assert book["结果"]["B2"].value == 5.5 and book["结果"]["B2"].number_format == "0.0"
    assert book["结果"]["C2"].value == 9.25 and book["结果"]["C2"].number_format == "0.00"
    book.close()
    assert [sha256(raw).hexdigest() for raw in data] == [s.content_sha256 for s in sources]


@pytest.mark.parametrize("mode", ["append", "fill_empty", "overwrite"])
def test_multisource_same_target_requires_explicit_resolution_before_execution(mode):
    inputs = (
        selection("base", 2, 1, "baseline"),
        selection("first", 2, 1),
        selection("second", 2, 1),
    )
    with pytest.raises(ValueError, match="workbook_enrich_target_ambiguous"):
        OfficeWorkbookPlanV1(
            operation="enrich",
            write_mode=mode,
            inputs=inputs,
            keys=tuple(
                {"baseline_column": "id", "source_id": sid, "source_column": "id"}
                for sid in ("first", "second")
            ),
            columns=tuple(
                {"source_id": sid, "source_column": "value", "output_column": "amount"}
                for sid in ("first", "second")
            ),
        )


def test_actual_csv_empty_string_remains_source_string_and_output_blank():
    inputs = (selection("base", 1, 1, "baseline"), selection("csv", 2, 1, csv=True))
    data = (xlsx(["id"], [("001",)]), b"id,text\r\n001,\r\n")
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        inputs=inputs,
        keys=({"baseline_column": "id", "source_id": "csv", "source_column": "id"},),
        columns=({"source_id": "csv", "source_column": "text", "output_column": "added"},),
    )
    sources = sources_for(inputs, data)
    result, inspection, _, _ = run(plan, sources)
    assert result.matched_count == 1
    projection = workbook_projections(plan, sources)[1]
    assert projection.table.rows[0].cells[1].value == ""
    assert inspection.tables[0].rows[0].cells[1].type == "none"
    assert inspection.tables[0].rows[0].cells[1].number_format == "@"
    assert (
        inspection.changes[0].new_value.type == "str"
        and inspection.changes[0].new_value.value == ""
    )


def test_actual_xlsx_duplicate_empty_keys_and_candidate_tamper_are_not_hidden():
    inputs = (selection("base", 2, 4, "baseline"), selection("source", 2, 3))
    data = (
        xlsx(["id", "keep"], [("A", 1), ("A", 2), (None, 3), ("B", 4)]),
        xlsx(["id", "value"], [("A", 10), ("A", 20), ("C", 30)]),
    )
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        inputs=inputs,
        keys=({"baseline_column": "id", "source_id": "source", "source_column": "id"},),
        columns=({"source_id": "source", "source_column": "value", "output_column": "added"},),
    )
    sources = sources_for(inputs, data)
    result, inspection, output, invocation = run(plan, sources)
    assert result.output_rows == 4 and result.matched_count == 0
    assert {i.code for i in inspection.issues} == {
        "duplicate_key",
        "source_conflict",
        "empty_key",
        "unmatched_key",
    }
    groups = {i.issue_id: i for i in inspection.issues}
    assert all(
        groups[i.related_issue_id].side == "source"
        for i in inspection.issues
        if i.code == "source_conflict"
    )
    book = load_workbook(io.BytesIO(output))
    book["结果"]["C2"] = 999
    buffer = io.BytesIO()
    book.save(buffer)
    book.close()
    tampered = buffer.getvalue()
    parsed = inspect_workbook_candidate(tampered, invocation)
    with pytest.raises(WorkbookVerificationError, match="ACTUAL_CONTENT"):
        verify_workbook(
            plan,
            bind_workbook(plan, sources),
            workbook_projections(plan, sources),
            parsed,
            output_sha256=sha256(tampered).hexdigest(),
        )


def test_actual_workbook_baseline_copy_is_never_silently_downgraded():
    inputs = (selection("a", 1, 1, "baseline"), selection("b", 1, 1))
    with pytest.raises(ValueError, match="workbook_copy_requires_existing_column_update"):
        OfficeWorkbookPlanV1(operation="concat", output_mode="baseline_copy", inputs=inputs)


def test_actual_concat_keeps_input_order_renamed_formats_and_missing_columns():
    inputs = (selection("a", 2, 1), selection("b", 2, 1))
    data = (
        xlsx(["id", "amount"], [("001", 1)], {(2, 1): "@", (2, 2): "000"}),
        xlsx(["key", "label"], [("002", "new")], {(2, 1): "@"}),
    )
    plan = OfficeWorkbookPlanV1(
        operation="concat",
        inputs=inputs,
        columns=({"source_id": "b", "source_column": "key", "output_column": "id"},),
    )
    result, inspection, _, _ = run(plan, sources_for(inputs, data))
    assert result.output_rows == 2
    assert inspection.tables[0].columns == ("id", "amount", "label")
    assert [[c.value for c in row.cells] for row in inspection.tables[0].rows] == [
        ["001", 1, None],
        ["002", None, "new"],
    ]
    assert inspection.tables[0].rows[0].cells[1].number_format == "000"
    assert inspection.tables[0].rows[1].cells[0].number_format == "@"


def test_actual_reconcile_distinguishes_typed_differences_and_preserves_baseline():
    inputs = (selection("base", 2, 2, "baseline"), selection("other", 2, 2))
    data = (
        xlsx(["id", "amount"], [("A", 1), ("B", 5)], {(2, 2): "000"}),
        xlsx(["key", "value"], [("A", True), ("C", 5)]),
    )
    plan = OfficeWorkbookPlanV1(
        operation="reconcile",
        inputs=inputs,
        keys=({"baseline_column": "id", "source_id": "other", "source_column": "key"},),
        columns=(
            {
                "source_id": "other",
                "source_column": "value",
                "baseline_column": "amount",
                "output_column": "amount",
            },
        ),
    )
    result, inspection, _, _ = run(plan, sources_for(inputs, data))
    assert result.matched_count == 1 and result.changed_count == 0 and result.unresolved_count == 3
    assert {i.code for i in inspection.issues} == {"type_mismatch", "left_only", "right_only"}
    assert [[c.value for c in row.cells] for row in inspection.tables[0].rows] == [
        ["A", 1],
        ["B", 5],
    ]
    assert inspection.tables[0].rows[0].cells[1].number_format == "000"


def test_later_source_conflict_references_its_own_duplicate_group():
    inputs = (
        selection("base", 2, 2, "baseline"),
        selection("first", 2, 2),
        selection("second", 2, 2),
    )
    data = (
        xlsx(["id", "keep"], [("A", 1), (None, 2)]),
        xlsx(["id", "value"], [("A", 1), ("A", 2)]),
        xlsx(["id", "value"], [("A", 3), ("A", 4)]),
    )
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        inputs=inputs,
        keys=tuple(
            {"baseline_column": "id", "source_id": sid, "source_column": "id"}
            for sid in ("first", "second")
        ),
        columns=tuple(
            {"source_id": sid, "source_column": "value", "output_column": sid}
            for sid in ("first", "second")
        ),
    )
    _, inspection, _, _ = run(plan, sources_for(inputs, data))
    groups = {i.issue_id: i for i in inspection.issues}
    conflicts = [i for i in inspection.issues if i.code == "source_conflict"]
    assert [groups[i.related_issue_id].rows[0].source_id for i in conflicts] == ["first", "second"]


def payload(invocation, data):
    inspection = inspect_workbook_candidate(data, invocation)
    extracted = inspection.model_dump_json(include={"tables"})
    return OfficeWorkbookCandidatePayloadV1(
        invocation_hash=invocation.content_hash,
        plan_sha256=invocation.workbook_plan.content_hash,
        pin=invocation.pin,
        publication_revision=invocation.publication_revision,
        source_refs=tuple(
            OfficeCandidateSourceRefV1(
                **s.model_dump(
                    include={
                        "source_id",
                        "source_kind",
                        "source_version",
                        "content_sha256",
                        "text_sha256",
                    }
                )
            )
            for s in invocation.sources
        ),
        artifacts=(
            OfficeArtifactCandidateV1(
                artifact_id="synthetic-workbook",
                format="xlsx",
                media_type=OFFICE_MEDIA_TYPES["xlsx"],
                byte_size=len(data),
                sha256=sha256(data).hexdigest(),
                extracted_text=extracted,
                extracted_text_sha256=sha256(extracted.encode()).hexdigest(),
            ),
        ),
        inspection=inspection,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("tamper", [False, True])
async def test_actual_workbook_bytes_reach_only_verified_five_layer_delivery(tamper, monkeypatch):
    from app.application.orchestration.office_skill_primary import (
        OfficeSkillError,
        OfficeSkillPrimary,
    )
    from app.application.execution.plan_executor import PlanExecutor
    from app.tests.test_office_skill_runtime import request

    batches = []
    execute = PlanExecutor.execute

    async def observed_execute(self, *args, **kwargs):
        batch = await execute(self, *args, **kwargs)
        batches.append(batch)
        return batch

    monkeypatch.setattr(PlanExecutor, "execute", observed_execute)

    inputs = (selection("base", 1, 1, "baseline"), selection("source", 2, 1))
    sources = sources_for(inputs, (xlsx(["id"], [("A",)]), xlsx(["id", "value"], [("A", 3)])))
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        inputs=inputs,
        keys=({"baseline_column": "id", "source_id": "source", "source_column": "id"},),
        columns=({"source_id": "source", "source_column": "value", "output_column": "added"},),
    )
    initial = request(sources=sources)
    invocation = OfficeSkillInvocationV1.model_validate(
        {
            **initial.invocation.model_dump(),
            "kind": "table_processing",
            "title": "合成表格补列",
            "output_format": "xlsx",
            "workbook_plan": plan,
            "workbook_binding": bind_workbook(plan, sources),
        }
    )
    data = candidate_bytes(expected_workbook(plan, workbook_projections(plan, sources))[0])
    if tamper:
        book = load_workbook(io.BytesIO(data))
        book["结果"]["B2"] = 999
        buffer = io.BytesIO()
        book.save(buffer)
        book.close()
        data = buffer.getvalue()
    produced = payload(invocation, data)
    evidence = admit_office_candidate(invocation, produced)
    if tamper:
        with pytest.raises(OfficeSkillError, match="ACTUAL_CONTENT"):
            verify_office_evidence(invocation, evidence)
    else:
        verified = verify_office_evidence(invocation, evidence)
        assert verified.verification == "verified_workbook_operations"
        assert (
            verified.workbook_summary.matched_count == verified.workbook_summary.changed_count == 1
        )

    class ByteExecutor:
        calls = 0

        async def execute(self, current, *, binding, cancellation):
            self.calls += 1
            assert current == invocation and binding.invocation_hash == invocation.content_hash
            return payload(current, data)

    executor = ByteExecutor()
    result = await OfficeSkillPrimary(
        executor, require_access=lambda *args: None, enabled=lambda: True
    ).run(initial.model_copy(update={"invocation": invocation}))
    assert executor.calls == 1
    assert len(batches) == 1
    assert batches[0].results[0].payload.payload_kind == "office_workbook_candidate.v1"
    assert {item.source_id for item in batches[0].results[0].provenance} == {"base", "source"}
    if tamper:
        assert result.delivery is None and result.state.lifecycle == "refused"
        assert "ACTUAL_CONTENT" in result.state.safe_errors[-1].code
    else:
        assert result.state.lifecycle == "delivery_ready", result.state.safe_errors
        assert result.delivery.verification == "verified_workbook_operations"
        assert result.delivery.artifacts[0].sha256 == sha256(data).hexdigest()
        assert result.delivery.workbook_summary.output_rows == 1
        assert "OFFICE_WORKBOOK_VALUES_ONLY" in result.delivery.limitation_codes
