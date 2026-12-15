import pytest

from app.application.delivery.answer_view_projector_v1 import (
    DeterministicAnswerViewProjectorV1,
    _document_text,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.domain.agent_run.delivery_ports import AnswerViewProjectorPort
from app.tests.test_delivery_planner_v1 import _delivery_case


def test_attachment_projection_preserves_explicit_steps_and_unordered_facts():
    steps = AttachmentDocumentContentV2(
        slot="finding",
        items=[
            {"text": "3. 核对批次", "children": ["缺单则暂停"]},
            "4. 登记实收数量",
        ],
    )
    assert _document_text(steps.claim_text) == "3. 核对批次\n   - 缺单则暂停\n4. 登记实收数量"
    facts = AttachmentDocumentContentV2(slot="finding", items=["室内试用", "先检查外观"])
    assert _document_text(facts.claim_text) == "- 室内试用\n- 先检查外观"


def test_projector_port_is_replaceable_and_projection_is_deterministic() -> None:
    projector = DeterministicAnswerViewProjectorV1()
    assert isinstance(projector, AnswerViewProjectorPort)
    _, snapshot, output, catalog, _, result = _delivery_case()

    first = projector.project(result, output, snapshot, catalog)
    second = projector.project(result, output, snapshot, catalog)
    assert first == second
    assert first.content_hash == second.content_hash


@pytest.mark.parametrize(
    ("kind", "surface", "expected_status", "expected_blocks"),
    [
        ("rag", "chat", "ready", {"summary", "citations"}),
        ("db", "chat", "ready", {"summary", "data_table", "citations"}),
        (
            "analytics",
            "chat",
            "ready",
            {"summary", "metric_grid", "chart", "data_table", "citations"},
        ),
        (
            "rag",
            "report",
            "partial",
            {"summary", "citations", "artifact", "actions"},
        ),
    ],
)
def test_projector_covers_supported_frontend_shapes(
    kind: str,
    surface: str,
    expected_status: str,
    expected_blocks: set[str],
) -> None:
    _, snapshot, output, catalog, _, result = _delivery_case(
        kind,
        surface=surface,
    )
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )
    assert view.status == expected_status
    assert {block.kind for block in view.blocks} == expected_blocks
    assert tuple(item.citation_id for item in view.citations) == ("citation-1",)
    if kind == "rag":
        summary = next(block for block in view.blocks if block.kind == "summary")
        assert summary.binding.claim_ids == ("claim-1",)
        assert summary.body == "经验证的业务事实。"
        assert summary.citation_ids == ("citation-1",)


def test_table_preserves_full_values_and_frontend_overflow_contract() -> None:
    _, snapshot, output, catalog, _, result = _delivery_case("db")
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )
    table = next(block for block in view.blocks if block.kind == "data_table")
    assert table.overflow == "horizontal_scroll"
    assert table.wrap_cells is True
    assert table.sticky_header is True
    assert table.rows[0].cells[0].formatted_value == "RD3601803140042"


def test_chart_points_to_the_same_accessible_table() -> None:
    _, snapshot, output, catalog, _, result = _delivery_case("analytics")
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )
    chart = next(block for block in view.blocks if block.kind == "chart")
    table = next(block for block in view.blocks if block.kind == "data_table")
    assert chart.accessible_table_block_id == table.block_id
    assert chart.series[0].values == (100, 120)


def test_report_projection_is_explicitly_partial_until_runtime_wiring() -> None:
    _, snapshot, output, catalog, _, result = _delivery_case(
        "rag",
        surface="report",
    )
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )
    assert view.status == "partial"
    assert view.artifacts[0].status == "pending"
    actions = next(block for block in view.blocks if block.kind == "actions")
    export_actions = [
        action for action in actions.actions if action.action_type.startswith("export_")
    ]
    assert export_actions
    assert all(not action.enabled for action in export_actions)
    assert all(
        action.disabled_reason == "DELIVERY_REPORT_RUNTIME_NOT_WIRED" for action in export_actions
    )


def test_projector_rejects_tampered_analysis_output() -> None:
    _, snapshot, output, catalog, _, result = _delivery_case()
    tampered = output.model_copy(update={"analysis_output_id": "other-output"})

    with pytest.raises(ValueError, match="Analysis output"):
        DeterministicAnswerViewProjectorV1().project(
            result,
            tampered,
            snapshot,
            catalog,
        )
