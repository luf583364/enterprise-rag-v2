from datetime import UTC, datetime

import pytest

from app.application.delivery.delivery_incremental_stream_v1 import delivery_chunks
from app.application.delivery.goal_delivery_projection import (
    project_goal_delivery_answer_view,
    render_goal_claim_text,
    render_goal_delivery_entry,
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


def test_same_table_aligns_permuted_fields_without_moving_row_references():
    first = "| 站点 | 温度 (℃) | 风速 (m/s) |\n| --- | --- | --- |\n| 东 | -3 | 1.20 |"
    second = "| 站点 | 风速 (m/s) | 温度 (℃) |\n| --- | --- | --- |\n| 西 | 0 | 7 |"
    sources = [{"file_id": "weather", "table_id": "stations"}] * 2
    view, text = project(first, second, sources=sources)
    (table,) = [b for b in view.blocks if b.kind == "data_table"]
    assert [[c.value for c in row.cells] for row in table.rows] == [
        ["东", "-3", "1.20"],
        ["西", "7", "0"],
    ]
    assert all(c.citation_ids == ("ref-2",) for c in table.rows[1].cells)
    assert text.count("| 站点 |") == 1 and "| 西 | 7 | 0 〔2〕 |" in text
    for other, query, source in (
        (second.replace("m/s", "km/h"), "查看数据", sources),
        (second, "按原顺序列出", sources),
        (second, "查看数据", None),
    ):
        split, _ = project(first, other, query=query, sources=source)
        assert sum(b.kind == "data_table" for b in split.blocks) == 2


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


def facts(*groups, query="项目情况", intent="answer", restrictions=()):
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
                    "GOAL_ANALYSIS_VERIFIED",
                    *(restrictions[i - 1] if restrictions else ()),
                )
                if ids
                else ("KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY",),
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


@pytest.mark.parametrize("measurement", [False, True])
def test_short_fact_table_shares_only_identical_verified_notices(measurement):
    scope = ("DOCUMENT_EXCERPT_FIELDS_VERIFIED",)
    if measurement:
        scope += ("DOCUMENT_MEASUREMENT_UNCONFIRMED",)
    projection = facts(["厂区为北岸。"], ["厂区为西岸。"], restrictions=(scope, scope))
    original = projection.model_dump_json()
    signed = render_goal_claim_text(projection, canonical=True)
    assert signed.count("未作全文比较") == 2 and "资料与时间限制" in signed
    text = render_goal_delivery_text(projection)
    assert text.count("未作全文比较") == text.count("业务日期未审核") == 1
    assert text.count("不能直接认定") == int(measurement)
    assert text.index("业务日期未审核") < text.index("| 查询主体 | 核验结果 |\n")
    assert "| 项目1 | 厂区为北岸。〔1〕 |\n| 项目2 | 厂区为西岸。〔2〕 |" in text
    view = project_goal_delivery_answer_view(projection, locale="zh-CN", timezone="Asia/Shanghai")
    assert view.blocks[0].body == text and view.blocks[0].citation_ids == ("ref-1", "ref-2")
    assert projection.model_dump_json() == original
    assert render_goal_claim_text(projection, canonical=True) == signed


def test_table_keeps_distinct_limits_and_gaps_on_their_own_rows():
    projection = facts(
        ["长12米。"], ["长9米。"], restrictions=((), ("DOCUMENT_MEASUREMENT_UNCONFIRMED",))
    )
    text = render_goal_delivery_text(projection)
    assert "| 查询主体 | 核验结果 | 资料与时间限制 |" in text
    first, second = text.splitlines()[-2:]
    assert "不能直接认定" not in first and "不能直接认定" in second
    first, missing = render_goal_delivery_text(facts(["长12米。"], [])).splitlines()[-2:]
    assert "业务日期未审核" in first and "资料不足以证明" in missing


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


@pytest.mark.parametrize("query,count", [("介绍服务", 3), ("分条介绍", 2), ("用一段话说明", 3)])
def test_flat_and_subject_answers_share_short_fact_layout(query, count):
    values = ["柜台九点开放。", "周末可预约。", "服务免费。"][:count]
    view, text = project(*values, query=query)
    expected = render_goal_delivery_text(facts(values, query=query))
    assert text == view.blocks[0].body == expected
    assert text.count("业务日期未审核") == 1
    assert text.count("〔") == count


def test_existing_numbering_and_multiline_steps_keep_their_own_structure():
    for steps in [(PROCEDURE,), ("1. 放入样本", "2. 扣紧盖子", "3. 开机")]:
        view, text = project(*steps, query="分点说明")
        assert text == view.blocks[0].body
        assert all(step in text and "- " + step not in text for step in steps)


def test_numeric_facts_are_not_confused_with_numbered_instructions():
    values = ["2022年开始运行。", "9.5% 为试验值。", "12台已完成检测。"]
    view, text = project(*values)
    assert text == view.blocks[0].body == render_goal_delivery_text(facts(values))
    assert all("- " + value in text for value in values)


def test_calculated_difference_is_not_a_list_instruction():
    sentence = "后一期比前一期高 2.5 个百分点。"
    projection = facts([sentence], query="后一期高多少个百分点？")
    text = render_goal_delivery_text(projection)
    assert text.endswith("\n\n" + sentence + "〔1〕")
    assert "业务日期未审核" in text


def test_repeated_fact_keeps_original_citations_and_signed_copy():
    projection = facts(["项目1已完成验收。", "项目1已完成验收", "项目1仅通过初审。"])
    original = projection.model_dump_json()
    signed = render_goal_claim_text(projection, canonical=True)
    assert signed.count("项目1已完成验收") == 2
    text = render_goal_delivery_text(projection)
    assert text.count("项目1已完成验收") == 1
    assert "项目1已完成验收。〔1〕〔2〕" in text and "项目1仅通过初审。〔3〕" in text
    view = project_goal_delivery_answer_view(projection, locale="zh-CN", timezone="Asia/Shanghai")
    assert view.blocks[0].body == text and view.blocks[0].citation_ids == (
        "ref-1",
        "ref-2",
        "ref-3",
    )
    assert projection.model_dump_json() == original
    assert render_goal_claim_text(projection, canonical=True) == signed


def test_common_relation_must_be_explicit_for_every_verified_subject():
    joint = "项目1与项目2共用同一座仓库。"
    text = render_goal_delivery_text(facts([joint], [joint]))
    assert text.count(joint) == 1 and joint + "〔1〕〔2〕" in text
    assert text.count("业务日期未审核") == 1
    for first, second in [
        ("仓库已建成。", "仓库已建成。"),
        ("项目1已建成。", "项目1已建成。"),
        (joint, "项目1与项目2未共用同一座仓库。"),
    ]:
        result = render_goal_delivery_text(facts([first], [second]))
        assert first + "〔1〕" in result and second + "〔2〕" in result
    comparison = render_goal_delivery_text(facts([joint], [joint], intent="comparison"))
    assert comparison.count(joint) == 2


def test_common_relation_keeps_independent_facts_and_bound_references():
    relation = "### 合作关系\n项目1与项目2共用同一座仓库。"
    date = "### 启用时间\n项目1于去年启用。"
    projection = facts([date, relation], [relation])
    signed = render_goal_claim_text(projection, canonical=True)
    text = render_goal_delivery_text(projection)
    assert signed.count("项目1与项目2共用同一座仓库。") == 2 and text.count(relation) == 1
    assert date + "\n\n〔1〕" in text and relation + "\n\n〔2〕〔3〕" in text
    assert "## 项目2" not in text and text.count("业务日期未审核") == 1
    view = project_goal_delivery_answer_view(projection, locale="zh-CN", timezone="Asia/Shanghai")
    assert view.blocks[0].body == text
    assert view.blocks[0].citation_ids == ("ref-1", "ref-2", "ref-3")
    assert render_goal_claim_text(projection, canonical=True) == signed
    for candidate in (
        facts([date, relation], [relation], query="按原顺序说明"),
        facts([date, relation], [relation], []),
        facts([date, relation], [relation], ["项目3单独持有仓库。"]),
    ):
        assert render_goal_delivery_text(candidate).count(relation) == 2


@pytest.mark.parametrize("query", ["按原顺序说明", "请先列依据再给结论"])
def test_user_order_overrides_conclusion_first(query):
    text = render_goal_delivery_text(
        facts(["依据：记录已关闭。", "结论：验收已完成。"], query=query)
    )
    assert text.index("依据：") < text.index("结论：")


def test_conclusion_precedes_support_without_moving_the_warning_or_renumbering_rows():
    conclusion = "### 核心结论\nB 的计量单位不同。"
    rows = [HEADER + "| A | 小时 |", HEADER + "| B | 半天 |"]
    projection = facts([*rows, conclusion])
    projected = project_goal_delivery_answer_view(
        projection, locale="zh-CN", timezone="Asia/Shanghai"
    )
    for view, text in [
        project(*rows, conclusion),
        (projected, render_goal_delivery_text(projection)),
    ]:
        assert text.index("业务日期未审核") < text.index(conclusion) < text.index("### 计量单位")
        assert text.count(conclusion) == 1 and text.index("〔3〕") < text.index("〔1〕")
        assert [b.kind for b in view.blocks] == ["summary", "data_table"]
        assert view.blocks[0].citation_ids == ("ref-3",)
        assert [r.cells[0].citation_ids for r in view.blocks[1].rows] == [("ref-1",), ("ref-2",)]


def test_expected_repetitions_conditions_and_procedure_order_are_not_discarded():
    values = [
        "限温 20℃。",
        "限温 20℉。",
        "限温 20℃，仅适用于甲类。",
        PROCEDURE,
        PROCEDURE,
        "结论：须审批。",
    ]
    text = render_goal_delivery_text(facts(values))
    assert all(v in text for v in values)
    assert text.count(PROCEDURE) == 2 and text.index(PROCEDURE) < text.index("结论：")
    assert text.count("〔") == len(values)


def test_priority_preserves_following_exception_and_signed_order():
    values = ["依据：登记信息已提交。", "结论：可以办理。", "例外：补录需另行审批。"]
    projection = facts(values)
    signed = render_goal_claim_text(projection, canonical=True)
    text = render_goal_delivery_text(projection)
    assert signed.index("依据：") < signed.index("结论：")
    assert text.index("结论：") < text.index("依据：") < text.index("例外：")
    assert all(v + f"〔{i}〕" in text for i, v in enumerate(values, 1))


def test_restatement_keeps_first_position_and_never_crosses_a_section_boundary():
    fact = "项目1在一月通过验收。"
    detail = "项目1在二月投入使用。"
    text = render_goal_delivery_text(facts([fact, detail, fact, PROCEDURE, fact]))
    assert text.count(fact) == 2
    assert text.index(fact + "〔1〕〔3〕") < text.index(detail + "〔2〕")
    assert text.index(PROCEDURE) < text.index(fact + "〔5〕")


def test_distinct_dimensions_and_repeated_business_rows_stay_separate():
    value = "型号：A，数量：5"
    first, second = facts([value, value]).entries[0].claims
    entry = GoalDeliveryEntryV2(
        ordinal=1,
        goal_id="g",
        requirement_id="req",
        standalone_query="查看明细",
        output_intent="answer",
        outcome="ready",
        reason_codes=("GOAL_DELIVERY_READY",),
        claims=(first, second),
        limitation_codes=("RECORD_RETRIEVAL_COVERAGE_LIMITED",),
    )
    numbers = {"ref-1": 1, "ref-2": 2}
    assert render_goal_delivery_entry(entry, numbers).count(value) == 2
    second = second.model_copy(update={"dimension_id": "other"})
    different = entry.model_copy(update={"claims": (first, second), "limitation_codes": ()})
    assert render_goal_delivery_entry(different, numbers).count(value) == 2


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
    view, text = project(
        "### 计量单位\n- 事假、病假：以小时为单位。\n- 年休假：半天（或4小时），另有约定的除外。",
        PROCEDURE,
    )
    (table,) = [block for block in view.blocks if block.kind == "data_table"]
    assert [row.cells[1].value for row in table.rows] == [
        "以小时为单位。",
        "半天（或4小时），另有约定的除外。",
    ]
    assert all(cell.citation_ids == ("ref-1",) for row in table.rows for cell in row.cells)
    assert (
        "| 项目 | 计量单位 |" in text
        and "| 年休假 | 半天（或4小时），另有约定的除外。 〔1〕 |" in text
    )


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


@pytest.mark.parametrize(
    ("outcome", "code", "kind", "reason"),
    [
        ("refused", "DATA_QUERY_RULE_FORBIDDEN", "refusal", "授权"),
        ("failed", "GOAL_EXECUTION_TIMEOUT", "limitations", "超时"),
    ],
)
def test_terminal_answer_preserves_status_without_repeating_question(outcome, code, kind, reason):
    entry = GoalDeliveryEntryV2(
        ordinal=1,
        goal_id="goal-1",
        requirement_id="req",
        standalone_query="查询上个月发货明细",
        output_intent="answer",
        outcome=outcome,
        reason_codes=(code,),
    )
    projection = GoalDeliveryProjectionV2.build(
        request_id="req",
        trace_id="req",
        actor_id="actor",
        release_id="release",
        delivery_request_hash="a" * 64,
        outcome=outcome,
        entries=(entry,),
        citation_catalog=(),
        projected_at=datetime.now(UTC),
        reason_codes=(f"GOAL_DELIVERY_{outcome.upper()}",),
    )
    view = project_goal_delivery_answer_view(projection, locale="zh-CN", timezone="Asia/Shanghai")
    assert AnswerViewModelV1.model_validate_json(view.model_dump_json()) == view
    assert view.status == outcome and not view.citations
    (block,) = view.blocks
    assert block.kind == kind
    message = block.message if kind == "refusal" else block.items[0].message
    assert reason in message and entry.standalone_query not in message
    assert "###" not in message
    assert any(
        reason in event.payload.model_dump_json()
        for event in delivery_chunks(view, version="delivery-stream.v2")
    )
