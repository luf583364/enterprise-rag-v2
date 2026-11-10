"""Actual XLSX bytes; preservation is distinct from formula evaluation or live acceptance."""

from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace

from openpyxl import load_workbook
import pytest

from app.application.analysis.office_workbook_copy_verification import copy_requirement
from app.application.analysis.office_workbook_verification import (
    verify_workbook,
    WorkbookVerificationError,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.skill_runtime.office import OfficeSourceV1
from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1, WorkbookCellV1
from app.infrastructure.office_workbook_copy_check import apply_workbook_copy, CopyCellChange
from app.infrastructure.office_workbook_execution import (
    project_workbook_source,
    workbook_projections,
    bind_workbook,
)
from app.infrastructure.office_workbook_structure import WorkbookStructureExecutor
from app.tests.test_office_workbook_execution import xlsx, selection, run


def case(formula_in_middle=False):
    columns = (
        ["quantity", "total", "price"] if formula_in_middle else ["quantity", "price", "total"]
    )
    row = [2, "=A2*C2", 100] if formula_in_middle else [2, 100, "=A2*B2"]
    inputs = (selection("base", 3, 1, "baseline"), selection("source", 2, 1))
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        output_mode="baseline_copy",
        write_mode="overwrite",
        inputs=inputs,
        keys=({"source_id": "source", "baseline_column": "quantity", "source_column": "quantity"},),
        columns=({"source_id": "source", "source_column": "price", "output_column": "price"},),
    )
    raw = (xlsx(columns, [row]), xlsx(["quantity", "price"], [(2, 110)]))
    sources = []
    for selected, data in zip(inputs, raw, strict=True):
        text = project_workbook_source(
            data, source_ref=selected.source_id, selection=selected, plan=plan
        )
        sources.append(
            OfficeSourceV1(
                source_id=selected.source_id,
                source_kind="owned_attachment",
                attachment_ref=selected.source_id,
                source_version="v1",
                content_sha256=sha256(data).hexdigest(),
                text=text,
                text_sha256=sha256(text.encode()).hexdigest(),
                actor_id="user-1",
                session_id="session-1",
                locator=selected.source_id,
            )
        )
    return plan, raw, tuple(sources)


@pytest.mark.parametrize("middle", [False, True])
def test_original_full_selection_preserves_formula_and_absolute_write_coordinate(middle):
    plan, raw, sources = case(middle)
    result, inspection, selected_bytes, _ = run(plan, sources)
    assert result.changed_count == 1
    invocation = SimpleNamespace(workbook_plan=plan, sources=sources, content_hash="a" * 64)
    requirement = copy_requirement(invocation, SimpleNamespace(inspection=inspection))
    write = requirement.writes[0]
    assert write.column == (3 if middle else 2)
    assert (write.before.python_value(), write.after.python_value()) == (100, 110)
    coordinate, formula_cell = ("C2", "B2") if middle else ("B2", "C2")
    output, check = apply_workbook_copy(
        raw[0],
        original_sha256=sha256(raw[0]).hexdigest(),
        changes=(CopyCellChange("Sheet1", coordinate, 100, 110),),
    )
    assert check["formula_count"] == 1 and check["cache_state"] == "invalidated"
    assert check["recalculated"] is False
    original = load_workbook(BytesIO(raw[0]), data_only=False)
    copied = load_workbook(BytesIO(output), data_only=False)
    selected = load_workbook(BytesIO(selected_bytes), data_only=False)
    try:
        assert copied.active[coordinate].value == 110
        assert copied.active[formula_cell].data_type == "f"
        assert copied.active[formula_cell].value == original.active[formula_cell].value
        # The auxiliary selection file explicitly contains expression text, never a cached result.
        assert selected["结果"][formula_cell].data_type == "s"
        assert selected["结果"][formula_cell].value == original.active[formula_cell].value
    finally:
        original.close()
        copied.close()
        selected.close()


@pytest.mark.anyio
async def test_structure_inspection_accepts_same_formula_selection_without_evaluating_it():
    plan, raw, sources = case()
    executor = WorkbookStructureExecutor(
        lambda ref: (SimpleNamespace(created_at="v1"), raw[0 if ref == "base" else 1])
    )
    structures = await executor.inspect(
        SimpleNamespace(sources=sources, selections=plan.inputs),
        cancellation=ExecutionCancellation(),
    )
    assert structures[0].selection == plan.inputs[0]
    assert structures[0].columns == ("quantity", "price", "total")
    assert "=A2" not in structures[0].model_dump_json()


@pytest.mark.parametrize("use", ["key", "target", "new_values"])
def test_formula_cannot_become_a_key_target_or_value_output(use):
    plan, raw, _ = case()
    wire = plan.model_dump(mode="json")
    if use == "key":
        wire["keys"][0]["baseline_column"] = "total"
    elif use == "target":
        wire["columns"][0]["output_column"] = "total"
    else:
        wire["output_mode"] = "new_values"
    changed = OfficeWorkbookPlanV1.model_validate(wire)
    with pytest.raises(ValueError, match="formula"):
        project_workbook_source(
            raw[0], source_ref="base", selection=changed.inputs[0], plan=changed
        )


def test_source_formula_stays_refused_and_no_cache_is_used():
    plan, _, _ = case()
    with pytest.raises(ValueError, match="formula"):
        project_workbook_source(
            xlsx(["quantity", "price"], [(2, "=55*2")]),
            source_ref="source",
            selection=plan.inputs[1],
            plan=plan,
        )
    with pytest.raises(ValueError, match="no_verified_value"):
        WorkbookCellV1(type="formula_expression", value="=A2*B2").python_value()


def test_analysis_rejects_formula_repurposing_even_if_execution_is_bypassed():
    plan, _, sources = case()
    _, inspection, _, _ = run(plan, sources)
    projections = workbook_projections(plan, sources)
    wire = plan.model_dump(mode="json")
    wire["columns"][0]["output_column"] = "total"
    changed = OfficeWorkbookPlanV1.model_validate(wire)
    with pytest.raises(
        WorkbookVerificationError, match="formula_operation_requires_verified_values"
    ):
        verify_workbook(
            changed,
            bind_workbook(changed, sources),
            projections,
            inspection,
            output_sha256=inspection.output_sha256,
        )


def test_formula_identity_survives_projection_and_is_not_an_ordinary_string():
    _, _, sources = case()
    cell = json.loads(sources[0].text)["table"]["rows"][0]["cells"][2]
    assert cell["type"] == "formula_expression" and cell["value"] == "=A2*B2"
