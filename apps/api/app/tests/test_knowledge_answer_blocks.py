from datetime import UTC, datetime

import pytest

from app.application.delivery.delivery_incremental_stream_v1 import delivery_chunks
from app.application.delivery.goal_delivery_projection import (
    project_goal_delivery_answer_view,
    render_goal_delivery_text,
)
from app.application.delivery.knowledge_answer_blocks import (
    claim_with_references,
    knowledge_answer_blocks,
)
from app.domain.agent_run.answer_view_model import AnswerViewModelV1, CitationItemV2
from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1
from app.domain.agent_run.goal_delivery import (
    GoalDeliveryClaimV1,
    GoalDeliveryEntryV2,
    GoalDeliveryProjectionV2,
)


def project(*texts, query="介绍制度"):
    claims = tuple(
        GoalDeliveryClaimV1(
            claim_id=f"claim-{i}",
            text=text,
            evidence_ids=(f"ev-{i}",),
            citation_ids=(f"ref-{i}",),
        )
        for i, text in enumerate(texts, 1)
    )
    entry = GoalDeliveryEntryV2(
        ordinal=1,
        goal_id="goal-1",
        requirement_id="req-1",
        standalone_query=query,
        output_intent="answer",
        outcome="ready",
        reason_codes=("GOAL_DELIVERY_READY",),
        claims=claims,
        limitation_codes=("DOCUMENT_CONTENT_DATE_UNREVIEWED",),
    )
    projection = GoalDeliveryProjectionV2.build(
        request_id="r1",
        trace_id="r1",
        actor_id="actor",
        release_id="release",
        delivery_request_hash="a" * 64,
        outcome="partial",
        entries=(entry,),
        citation_catalog=tuple(
            CitationCatalogItemV1(
                evidence_id=c.evidence_ids[0],
                citation_id=c.citation_ids[0],
                source_type="chunk",
            )
            for c in claims
        ),
        projected_at=datetime.now(UTC),
        reason_codes=("GOAL_DELIVERY_PARTIAL",),
    )
    view = project_goal_delivery_answer_view(projection, locale="zh-CN", timezone="Asia/Shanghai")
    return view, render_goal_delivery_text(projection)


HEADER = "### 计量单位\n| 类型 | 单位 |\n| --- | --- |\n"
PROCEDURE = "### 办理流程\n1. 提交申请。\n2. 等待审批。"


def test_verified_rows_share_one_table_keep_sources_and_roundtrip_through_delivery():
    view, plain = project(
        "按以下单位办理。", HEADER + "| A | >= 4 小时 |", HEADER + "| B | [半天] |", PROCEDURE
    )
    assert [block.kind for block in view.blocks] == ["summary", "data_table", "summary"]
    before, table, after = view.blocks
    assert "业务日期未审核" in before.body and before.citation_ids == ("ref-1",)
    assert after.body.startswith(PROCEDURE) and after.citation_ids == ("ref-4",)
    assert table.label == "计量单位"
    assert [column.label for column in table.columns] == ["类型", "单位"]
    assert [[cell.formatted_value for cell in row.cells] for row in table.rows] == [
        ["A", ">= 4 小时"],
        ["B", "[半天]"],
    ]
    assert [row.cells[1].citation_ids for row in table.rows] == [("ref-2",), ("ref-3",)]
    assert table.binding.claim_ids == ("claim-2", "claim-3")
    assert table.binding.evidence_ids == ("ev-2", "ev-3")
    assert ">= 4 小时" in plain and "〔2〕" in plain
    assert AnswerViewModelV1.model_validate_json(view.model_dump_json()) == view
    chunks = [event.payload for event in delivery_chunks(view, version="delivery-stream.v2")]
    assert [chunk.row for chunk in chunks if chunk.operation == "row"] == list(table.rows)


def test_verified_legacy_lookup_rows_preserve_complete_values_and_exceptions():
    view, _ = project(
        "### 计量单位\n- 事假、病假：以小时为单位。\n- 年休假：半天（或4小时），另有约定的除外。",
        PROCEDURE,
    )
    (table,) = [block for block in view.blocks if block.kind == "data_table"]
    assert [row.cells[1].value for row in table.rows] == [
        "以小时为单位。",
        "半天（或4小时），另有约定的除外。",
    ]
    assert all(cell.citation_ids == ("ref-1",) for row in table.rows for cell in row.cells)


def test_legacy_table_with_multiple_sources_keeps_table_level_references():
    text = HEADER + "| A | 一小时 |\n| B | 两小时 |"
    citations = tuple(
        CitationItemV2(citation_id=f"c{i}", evidence_id=f"e{i}", source_type="chunk")
        for i in (1, 2)
    )
    claim = GoalDeliveryClaimV1(
        claim_id="claim", text=text, evidence_ids=("e1", "e2"), citation_ids=("c1", "c2")
    )
    entry = GoalDeliveryEntryV2(
        ordinal=1,
        goal_id="g",
        requirement_id="r",
        standalone_query="说明",
        output_intent="answer",
        outcome="ready",
        reason_codes=("GOAL_DELIVERY_READY",),
        claims=(claim,),
    )
    body = claim_with_references(claim, {"c1": 1, "c2": 2})
    (block,) = knowledge_answer_blocks(body, [entry], citations, "a" * 64)
    assert block.kind == "summary" and block.body == body
    assert block.citation_ids == ("c1", "c2")


@pytest.mark.parametrize(
    ("query", "text"),
    [
        ("用列表解释", "### 分组\n- A：一小时\n- B：两小时"),
        ("介绍制度", "### 办理步骤\n- 首先：申请\n- 然后：审批"),
        ("介绍制度", "### 分组\n- A：一小时\n  - B：两小时"),
        ("介绍制度", HEADER + "| A | **特殊** |"),
        ("介绍制度", HEADER + "| A | |"),
        ("介绍制度", HEADER + "| A | B | C |"),
    ],
)
def test_explicit_lists_procedures_rich_or_ambiguous_values_keep_the_verified_body(query, text):
    view, plain = project(text, query=query)
    assert [b.kind for b in view.blocks] == ["summary"]
    assert view.blocks[0].body == plain
    assert text in plain
