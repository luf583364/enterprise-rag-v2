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
from app.domain.agent_run.goal_analysis_result import SubjectFactResultV1
from app.domain.agent_run.goal_delivery import (
    GoalDeliveryClaimV1,
    GoalDeliveryEntryV2,
    GoalDeliveryEntryV3,
    GoalDeliveryProjectionV2,
    GoalDeliveryProjectionV3,
)


def project(*texts, query="介绍制度", sources=None):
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
                **(sources[i] if sources else {}),
            )
            for i, c in enumerate(claims)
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
    assert plain.count("### 计量单位") == plain.count("| 类型 | 单位 |") == 1
    assert "| A | >= 4 小时 〔2〕 |" in plain and "| B | [半天] 〔3〕 |" in plain
    assert AnswerViewModelV1.model_validate_json(view.model_dump_json()) == view
    chunks = [event.payload for event in delivery_chunks(view, version="delivery-stream.v2")]
    assert [chunk.row for chunk in chunks if chunk.operation == "row"] == list(table.rows)


def test_distinct_conditions_keep_separate_headers_in_text_and_view():
    view, plain = project(
        HEADER + "| A | 1 |", HEADER.replace("计量单位", "换算单位") + "| B | 2 |"
    )
    assert plain.count("| 类型 | 单位 |") == 2
    assert [b.label for b in view.blocks if b.kind == "data_table"] == ["计量单位", "换算单位"]


@pytest.mark.parametrize(
    "source",
    [
        {"file_id": "other", "table_id": "t"},
        {"file_id": "same", "table_id": "other"},
        {},
    ],
)
def test_matching_headers_cannot_bridge_different_source_tables(source):
    view, plain = project(
        HEADER + "| A | 1 |",
        HEADER + "| B | 2 |",
        sources=[{"file_id": "same", "table_id": "t"}, source],
    )
    assert plain.count("| 类型 | 单位 |") == 2
    assert [b.citation_ids for b in view.blocks if b.kind == "data_table"] == [
        ("ref-1",),
        ("ref-2",),
    ]


@pytest.mark.parametrize("query", ["分点说明", "不要用表格", "请用纯文字回答"])
def test_verified_rows_can_be_read_as_text_without_losing_units_or_citations(query):
    view, plain = project(HEADER + "| A | 4 小时 |", HEADER + "| B | 半天 |", query=query)
    assert "|" not in plain and plain.count("计量单位") == 1
    assert "类型：A，单位：4 小时〔1〕" in plain and "类型：B，单位：半天〔2〕" in plain
    assert [b.kind for b in view.blocks] == ["summary"]
    assert view.blocks[0].body == plain
    assert view.blocks[0].citation_ids == ("ref-1", "ref-2")
    assert ("- 类型" in plain) == ("分点" in query)


def facts(*groups, query="项目情况", intent="answer"):
    claims = []
    subjects = []
    for i, group in enumerate(groups, 1):
        ids = []
        for text in group:
            key = str(len(claims) + 1)
            ids.append("claim-" + key)
            claims.append(
                GoalDeliveryClaimV1(
                    claim_id=ids[-1],
                    text=text,
                    subject_ids=(f"s{i}",),
                    evidence_ids=("ev-" + key,),
                    citation_ids=("ref-" + key,),
                )
            )
        subjects.append(
            SubjectFactResultV1(
                subject_id=f"s{i}",
                display_label=f"项目{i}",
                outcome="verified" if ids else "insufficient",
                verified_claim_ids=tuple(ids),
                reason_codes=(
                    "GOAL_ANALYSIS_VERIFIED" if ids else "KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY",
                ),
            )
        )
    entry = GoalDeliveryEntryV3(
        ordinal=1,
        goal_id="g",
        requirement_id="req",
        standalone_query=query,
        output_intent=intent,
        outcome="ready" if all(groups) else "partial",
        reason_codes=("GOAL_SUBJECT_FACTS_ASSESSED",),
        subject_results=tuple(subjects),
        subject_ids=tuple(s.subject_id for s in subjects),
        claims=tuple(claims),
        limitation_codes=("DOCUMENT_CONTENT_DATE_UNREVIEWED",),
    )
    return GoalDeliveryProjectionV3.build(
        request_id="r1",
        trace_id="r1",
        actor_id="actor",
        release_id="release",
        delivery_request_hash="a" * 64,
        outcome="partial",
        entries=(entry,),
        citation_catalog=tuple(
            CitationCatalogItemV1(
                evidence_id=c.evidence_ids[0], citation_id=c.citation_ids[0], source_type="chunk"
            )
            for c in claims
        ),
        projected_at=datetime.now(UTC),
        reason_codes=("GOAL_DELIVERY_PARTIAL",),
    )


def test_fact_layout_respects_reading_order_and_handles_missing_subjects():
    projection = facts(["### 条件\n项目1适用。", PROCEDURE], ["项目2另有规定。"], [])
    text = render_goal_delivery_text(projection)
    assert "部分完成" in text and "资料不足以证明" in text
    assert "查询主体 |" not in text and text.count("业务日期未审核") == 1
    assert text.index("项目1") < text.index(PROCEDURE) < text.index("项目2") < text.index("项目3")
    assert text.count("〔") == 3
    view = project_goal_delivery_answer_view(projection, locale="zh-CN", timezone="Asia/Shanghai")
    assert view.blocks[0].body == text
    assert "GOAL_DELIVERY_DOCUMENT_DATE_ONLY" not in view.reason_codes


def test_single_short_fact_vs_parallel_facts_and_explicit_prose():
    values = ["日期为昨天", "合格率为96%", "不良率为4%"]
    assert "- 日期" not in render_goal_delivery_text(facts(values[:1]))
    projection = facts(values)
    before = projection.model_dump_json()
    text = render_goal_delivery_text(projection)
    assert "- 日期为昨天〔1〕\n- 合格率为96%〔2〕\n- 不良率为4%〔3〕" in text
    assert render_goal_delivery_text(projection) == text and projection.model_dump_json() == before
    assert "- 日期" not in render_goal_delivery_text(facts(values, query="纯文字说明"))
    assert "| 查询主体 |" in render_goal_delivery_text(facts(["甲"], ["乙"], intent="comparison"))
    assert "|" not in render_goal_delivery_text(
        facts(["甲"], ["乙"], query="分点比较", intent="comparison")
    )


def test_calculated_difference_is_not_a_list_instruction():
    sentence = "后一期比前一期高 2.5 个百分点。"
    projection = facts([sentence], query="后一期高多少个百分点？")
    text = render_goal_delivery_text(projection)
    assert text.endswith("\n\n" + sentence + "〔1〕")
    assert "业务日期未审核" in text


def test_nested_rows_stay_with_their_subject_and_never_occupy_an_outer_cell():
    projection = facts(
        [HEADER + "| A | 4 小时 |", HEADER + "| B | 8 小时 |"],
        [HEADER + "| C | 12 小时 |"],
        intent="comparison",
    )
    view = project_goal_delivery_answer_view(projection, locale="zh-CN", timezone="Asia/Shanghai")
    text = render_goal_delivery_text(projection)
    assert text.count("| 类型 | 单位 |") == 2 and "| 查询主体 |" not in text
    assert [b.kind for b in view.blocks] == ["summary", "data_table", "summary", "data_table"]
    assert [b.binding.claim_ids for b in view.blocks if b.kind == "data_table"] == [
        ("claim-1", "claim-2"),
        ("claim-3",),
    ]
    assert (
        text.index("项目1")
        < text.index("〔1〕")
        < text.index("〔2〕")
        < text.index("项目2")
        < text.index("〔3〕")
    )
    assert AnswerViewModelV1.model_validate_json(view.model_dump_json()) == view


def test_request_for_a_list_does_not_change_a_verified_procedure():
    text = render_goal_delivery_text(facts([PROCEDURE], query="分点说明办理流程"))
    assert PROCEDURE in text and text.endswith("〔1〕")
    no_list = render_goal_delivery_text(facts(["甲", "乙", "丙"], query="不要分点，用一段话说明"))
    assert no_list.endswith("甲〔1〕 乙〔2〕 丙〔3〕")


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
