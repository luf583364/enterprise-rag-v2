"""Copy feature/pin gates precede model and task creation; no Agent acceptance claim."""

from types import SimpleNamespace

import pytest

from app.domain.skill_runtime.managed import ManagedSkillError
from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
from app.schemas.chat import ChatRequest, OfficeSkillSelectionV1
from app.tests.test_office_skill_chat import rig, actor, model_context  # noqa: F401
from app.tests.test_office_workbook_execution import selection, sources_for, xlsx


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["disabled", "old_pin", "enabled"])
async def test_copy_enters_only_enabled_compatible_pin_before_model(rig, monkeypatch, case):  # noqa: F811
    version = rig.catalog.register_official(actor(rig, "admin"), "table_processing")
    if case != "old_pin":
        version = version.model_copy(
            update={"resource_hashes": {**version.resource_hashes, "office-copy-core.py": "a" * 64}}
        )
    monkeypatch.setattr(rig.catalog, "authorize", lambda *_: version)
    monkeypatch.setattr(rig.catalog, "health_reasons", lambda *_: ())
    rig.settings.flags.office_table_processing_v1 = True
    rig.settings.flags.office_workbook_copy_v1 = case != "disabled"
    inputs = (selection("base", 2, 1, "baseline"), selection("source", 2, 1))
    sources = sources_for(
        inputs, (xlsx(["id", "value"], [("001", 1)]), xlsx(["id", "value"], [("001", 2)]))
    )
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        output_mode="baseline_copy",
        write_mode="overwrite",
        inputs=inputs,
        keys=({"baseline_column": "id", "source_id": "source", "source_column": "id"},),
        columns=({"source_id": "source", "source_column": "value", "output_column": "value"},),
    )
    monkeypatch.setattr(rig.bridge, "materialize", lambda *_: sources)
    monkeypatch.setattr(
        rig.attachments,
        "read_owned_original",
        lambda *a, **k: (SimpleNamespace(file_name="base.xlsx"), b"original"),
    )
    request = ChatRequest(
        message="synthetic copy",
        session_id="chat-employee",
        skill_selection=OfficeSkillSelectionV1(
            pin=version.skill_pin, output_format="xlsx", title="copy", workbook_plan=plan
        ),
    )

    def stop_at_governed_model_sources(invocation):
        assert invocation.workbook_plan.output_mode == "baseline_copy"
        raise RuntimeError("COPY_INGRESS_REACHED_GOVERNED_MODEL_CHECK")

    async with model_context(rig, request, "employee") as context:
        governed = SimpleNamespace(
            context=context.envelope.network_context,
            office=True,
            require_office_inputs=stop_at_governed_model_sources,
        )
        exception, message = (
            (RuntimeError, "COPY_INGRESS_REACHED_GOVERNED_MODEL_CHECK")
            if case == "enabled"
            else (ManagedSkillError, "skill_workbook_copy_disabled")
        )
        with pytest.raises(exception, match=message):
            await rig.bridge.start(
                context.request,
                context.envelope,
                None,
                model_runtime=context.model_runtime,
                model_sources=governed,
            )
    assert rig.operations.calls == 0


def test_copy_agent_authoring_material_excludes_unselected_formula_and_data():
    import json
    from app.infrastructure.office_dsh_executor import authoring_material

    inputs = (selection("base", 2, 1, "baseline"), selection("source", 2, 1))
    sources = sources_for(
        inputs,
        (
            xlsx(["id", "value", "UNSELECTED_SECRET"], [("001", 0, "=999+888")]),
            xlsx(["id", "value"], [("001", 12)]),
        ),
    )
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        output_mode="baseline_copy",
        write_mode="overwrite",
        inputs=inputs,
        keys=({"baseline_column": "id", "source_id": "source", "source_column": "id"},),
        columns=({"source_id": "source", "source_column": "value", "output_column": "value"},),
    )
    wire = json.dumps(
        authoring_material(
            SimpleNamespace(
                kind="table_processing", title="copy", workbook_plan=plan, sources=sources
            )
        )
    )
    assert "UNSELECTED_SECRET" not in wire
    assert "999+888" not in wire
    assert '"001"' in wire
