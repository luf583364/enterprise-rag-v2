import ast
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from app.domain.agent_run.answer_view_model import (
    AnswerBlockV1,
    AnswerViewModelV1,
    CitationItemV2,
    CitationsBlockV1,
    DataTableBlockV1,
    DataTableCellV1,
    DataTableColumnV1,
    DataTableRowV1,
    FindingItemV1,
    KeyFindingsBlockV1,
    SummaryBlockV1,
)
from app.tests._delivery_contract_fixtures import NOW, delivery_plan, order_binding


def _summary() -> SummaryBlockV1:
    return SummaryBlockV1(
        block_id="block-summary",
        order=0,
        binding=order_binding(),
        citation_ids=("citation-1", "citation-2"),
        body="订单 RD3601803140042 的金额为 100 元。",
    )


def _citations() -> tuple[CitationItemV2, ...]:
    return (
        CitationItemV2(
            citation_id="citation-1",
            evidence_id="evidence-1",
            source_type="db_row",
            table_id="sales-order",
        ),
        CitationItemV2(
            citation_id="citation-2",
            evidence_id="evidence-2",
            source_type="db_row",
            table_id="sales-order",
        ),
    )


def _view() -> AnswerViewModelV1:
    plan = delivery_plan()
    return AnswerViewModelV1.create(
        view_model_id="answer-view-1",
        delivery_plan_ref=plan.to_ref(),
        request_id="request-1",
        trace_id="request-1",
        status="ready",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        data_as_of=NOW,
        blocks=(
            _summary(),
            CitationsBlockV1(
                block_id="block-citations",
                order=1,
                binding=order_binding(),
                citation_ids=("citation-1", "citation-2"),
            ),
        ),
        citations=_citations(),
        reason_codes=("DELIVERY_READY",),
        created_at=NOW,
    )


def test_answer_view_round_trips_and_preserves_discriminated_blocks() -> None:
    view = _view()
    restored = AnswerViewModelV1.model_validate(view.model_dump(mode="json"))

    assert restored == view
    assert isinstance(restored.blocks[0], SummaryBlockV1)
    assert isinstance(restored.blocks[1], CitationsBlockV1)
    assert restored.to_ref().artifact_hash == restored.content_hash
    assert (
        TypeAdapter(AnswerBlockV1).validate_python(restored.blocks[0].model_dump(mode="json"))
        == restored.blocks[0]
    )


def test_answer_view_rejects_hash_and_citation_closure_tampering() -> None:
    view = _view()
    tampered = view.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        AnswerViewModelV1.model_validate(tampered)

    with pytest.raises(ValidationError, match="undeclared Citation"):
        AnswerViewModelV1.create(
            **{
                **view.model_dump(exclude={"schema_version", "content_hash", "blocks"}),
                "blocks": (_summary().model_copy(update={"citation_ids": ("citation-missing",)}),),
            }
        )


def test_finding_requires_exact_claim_citation_evidence_closure() -> None:
    view = _view()
    finding = FindingItemV1(
        finding_id="finding-1",
        text="订单事实",
        statement_kind="fact",
        claim_id="claim-1",
        citation_ids=("citation-1",),
        evidence_ids=("evidence-2",),
    )
    block = KeyFindingsBlockV1(
        block_id="block-findings",
        order=0,
        binding=order_binding(),
        citation_ids=("citation-1", "citation-2"),
        items=(finding,),
    )

    with pytest.raises(
        ValidationError,
        match="must resolve exactly to its Evidence IDs",
    ):
        AnswerViewModelV1.create(
            **{
                **view.model_dump(exclude={"schema_version", "content_hash", "blocks"}),
                "blocks": (block,),
            }
        )


def test_table_block_is_rectangular_and_requires_artifact_when_truncated() -> None:
    column = DataTableColumnV1(
        column_id="order-id",
        label="订单号",
        value_type="string",
    )
    row = DataTableRowV1(
        row_id="row-1",
        cells=(
            DataTableCellV1(
                column_id="order-id",
                value="RD3601803140042",
                formatted_value="RD3601803140042",
                status="supported",
                citation_ids=("citation-1",),
            ),
        ),
    )
    with pytest.raises(ValidationError, match="requires an Artifact"):
        DataTableBlockV1(
            block_id="table-1",
            order=0,
            binding=order_binding(),
            citation_ids=("citation-1",),
            data_view_id="data-view-1",
            columns=(column,),
            rows=(row,),
            row_count=2,
            preview_row_count=1,
        )


def test_refused_view_requires_one_refusal_block() -> None:
    view = _view()
    with pytest.raises(ValidationError, match="exactly one refusal"):
        AnswerViewModelV1.create(
            **{
                **view.model_dump(exclude={"schema_version", "content_hash", "status"}),
                "status": "refused",
            }
        )


def test_answer_view_contract_has_no_framework_or_open_payload_imports() -> None:
    path = Path(__file__).parents[1] / "domain" / "agent_run" / "answer_view_model.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert "Any" not in source
    assert "dict[" not in source
    assert not any(
        name.startswith(("fastapi", "sqlalchemy", "langgraph", "langchain", "app.infrastructure"))
        for name in imports
    )


def test_shared_types_publish_the_same_versions_and_block_kinds() -> None:
    root = Path(__file__).parents[4]
    analysis_ts = (root / "packages/shared-types/src/analysis-output.ts").read_text(
        encoding="utf-8"
    )
    delivery_ts = (root / "packages/shared-types/src/delivery.ts").read_text(encoding="utf-8")
    view_ts = (root / "packages/shared-types/src/answer-view-model.ts").read_text(encoding="utf-8")
    index_ts = (root / "packages/shared-types/src/index.ts").read_text(encoding="utf-8")

    assert '"analysis-output-envelope.v1"' in analysis_ts
    assert '"delivery-plan.v1"' in delivery_ts
    assert '"answer-view-model.v1"' in view_ts
    for kind in (
        "summary",
        "key_findings",
        "metric_grid",
        "data_table",
        "chart",
        "limitations",
        "citations",
        "artifact",
        "actions",
        "refusal",
    ):
        assert f'kind: "{kind}"' in view_ts
    assert 'export * from "./analysis-output"' in index_ts
    assert 'export * from "./delivery"' in index_ts
    assert 'export * from "./answer-view-model"' in index_ts
    assert "evidence_ids: string[];" in view_ts
