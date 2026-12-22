"""Literal lookups must be complete, scoped, and insensitive to candidate order."""

from types import SimpleNamespace as NS

import pytest

from app.application.analysis.document_lookup import document_lookup, lookup_row_matches
from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV1
from app.domain.query_routing.hashing import resolved_slot_ref


def evidence(text, *, row=None, table=None, page=None, name="月刊.docx"):
    return NS(
        goal_id="g",
        requirement_id="r",
        subject_refs=("s",),
        evidence_id="e" + str(row),
        content=NS(
            text=text,
            file_id="file",
            file_name=name,
            knowledge_base_id="library",
            knowledge_base_lineage=NS(document_revision_id="rev"),
            table_id=table,
            row_id=row,
            page=page,
            source_span="section",
        ),
    )


def request_for(query, items, label="月刊.docx"):
    goal = NS(
        goal_type="knowledge.question_answer",
        goal_id="g",
        requirement_id="r",
        output_intent="answer",
        document_answer_purpose="document_content",
        subjects=(NS(display_label=label, subject_id="s"),),
        constraint_refs=(),
        standalone_query=query,
        depends_on_goal_ids=(),
    )
    entry = NS(goal=goal, directive=NS(time_scope=None, dimension_ids=()))
    return GoalAnalysisRequestV1.model_construct(entries=(entry,), evidence_view=NS(items=items))


def test_historical_comparison_projects_only_original_sentences_in_request_order():
    query = "2021年全球材料市场报告中，船舶和航空两个市场相较2020年分别怎样变化？"
    first = "2021年，船舶市场比2020年同比增长了3%"
    second = "航空市场2021年全球数据与2020年保持零增长"
    passage = evidence(f"{second}。{first}。其他行业预测。")
    assert document_lookup(request_for(query, [passage])) == ((passage, first), (passage, second))
    assert not document_lookup(request_for(query, [passage, evidence(first)]))
    assert not document_lookup(
        request_for(query, [passage, evidence(passage.content.text.replace("3%", "4%"))])
    )


def parts():
    def row(code, n):
        return evidence(
            "table_title: 无关标题\nheaders: 型号 / 长度(mm) / 宽度(mm) / 备注\n"
            f"row: 型号={code}; 长度(mm)=120; 宽度(mm)={n}; 备注=保留",
            table="t",
            row="r" + str(n),
        )

    return request_for(
        "按零件库，Z32和A25的宽度、长度分别是多少？", [row("A25", 4), row("Z32", 8)], "零件库"
    )


def test_table_keeps_original_units_in_query_order_and_binds_exactly_one_row():
    req = parts()
    for _ in range(2):
        rows = [row for _, row in document_lookup(req)]
        assert [row.cells for row in rows] == [("Z32", "8", "120"), ("A25", "4", "120")]
        assert [row.evidence_ids for row in rows] == [("er8",), ("er4",)]
        assert all(
            row.title == "零件库" and row.columns == ("型号", "宽度(mm)", "长度(mm)")
            for row in rows
        )
        req.evidence_view.items.reverse()


@pytest.mark.parametrize("mismatch", ["caption", "row_id", "evidence_id"])
def test_identified_rows_require_one_context_and_distinct_bindings(mismatch):
    req = parts()
    left, right = req.evidence_view.items
    if mismatch == "caption":
        left.content.text = left.content.text.replace("无关标题", "低温条件")
    elif mismatch == "row_id":
        left.content.row_id = right.content.row_id
    else:
        left.evidence_id = right.evidence_id
    assert not document_lookup(req)


def test_repeated_metric_does_not_make_duplicate_verified_claim_ids():
    item = evidence("2023年6月1日\n本月良品率为95%。", page=1)
    assert not document_lookup(
        request_for("按《月刊》，首页日期是哪天？良品率和良品率是多少？", [item])
    )


def test_cell_recheck_rejects_numeric_prefixes_and_swapped_bindings():
    (item, row), (other, _) = document_lookup(parts())
    assert lookup_row_matches(item, row)
    assert not lookup_row_matches(item, row.model_copy(update={"cells": ("Z32", "8", "12")}))
    assert not lookup_row_matches(
        item, row.model_copy(update={"evidence_ids": (other.evidence_id,)})
    )
    assert not lookup_row_matches(item, row.model_copy(update={"subject_id": "elsewhere"}))


@pytest.mark.parametrize(
    "reason",
    [
        "field",
        "missing",
        "conflict",
        "cross_table",
        "cross_doc",
        "revision",
        "different_subject",
        "freshness",
        "excluded",
        "units",
        "time_scope",
        "dependency",
        "unsupported_number",
    ],
)
def test_no_partial_projection_or_cross_source_fill(reason):
    req = parts()
    goal = req.entries[0].goal
    items = req.evidence_view.items
    if reason == "field":
        goal.standalone_query = goal.standalone_query.replace("长度", "重量")
    elif reason == "missing":
        items.pop()
    elif reason == "conflict":
        items.append(parts().evidence_view.items[0])
    elif reason == "cross_table":
        items[0].content.table_id = "other"
    elif reason == "cross_doc":
        items[0].content.file_id = "other"
    elif reason == "revision":
        items[1].content.knowledge_base_lineage.document_revision_id = "other"
    elif reason == "different_subject":
        items[1].subject_refs = ("other",)
    elif reason == "freshness":
        goal.document_answer_purpose = "business_validity"
    elif reason == "excluded":
        goal.standalone_query = "不要" + goal.standalone_query
    elif reason == "units":
        goal.standalone_query = goal.standalone_query.replace("长度", "长度(cm)")
    elif reason == "time_scope":
        req.entries[0].directive.time_scope = "2020"
    elif reason == "dependency":
        goal.depends_on_goal_ids = ("parent",)
    elif reason == "unsupported_number":
        items[1].content.text = items[1].content.text.replace("=120", "=预估120")
    assert document_lookup(req) == ()


def test_entity_projection_has_no_unsolicited_details_or_conflicting_match():
    item = evidence("甲厂建成于1982年，工厂位于南城，总部位于北城，后迁至郊区。")
    query = "按《月刊》，甲厂建成于哪年？工厂和总部各在哪里？"
    req = request_for(query, [item, evidence("乙厂建成于1983年，工厂位于东城，总部位于西城。")])
    assert document_lookup(req) == ((item, "甲厂建成于1982年，工厂位于南城，总部位于北城"),)
    req.evidence_view.items.append(evidence("甲厂建成于1990年。"))
    assert not document_lookup(req)


def test_first_page_requires_unique_printed_date_and_each_explicit_observation():
    query = "按《月刊》，第一页的报告日期是哪天？良品率和缺陷率各是多少？"
    text = "2023年6月1日\n本月良品率为95%（-1%）。缺陷率为5%。"
    item = evidence(text, page=1)
    req = request_for(query, [item, evidence(text, page=12)])
    assert [v for _, v in document_lookup(req)] == ["2023年6月1日", "良品率为95%", "缺陷率为5%"]
    for bad in (
        text.replace("缺陷率", "预计缺陷率"),
        text + "\n2023年5月1日",
        text + "良品率为80%。",
        text.replace("5%。", "5%至8%。"),
    ):
        item.content.text = bad
        assert not document_lookup(req)


def specifications():
    def row(model, group, strength, index):
        item = evidence(
            "table_title: 北厂\nheaders: 牌号 / 系列 / 拉伸强度 MPa / 备注\n"
            f"row: 牌号={model}; 系列={group}; 拉伸强度 MPa={strength}; 备注=未请求",
            name="测试表.xlsx",
            table="t",
            row=f"r{index}",
        )
        item.content.sheet_name = "北厂"
        return item

    req = request_for(
        "只查北厂牌号 ZA32，列出《测试表》中它的所有系列和各自拉伸强度。",
        [row("ZA32", "大", "900", 10), row("ZA32", "小", "600", 2), row("ZA32S", "大", "970", 4)],
        label="测试表.xlsx",
    )
    goal = req.entries[0].goal
    goal.constraint_refs = (
        NS(
            kind="business_identifier",
            origin_requirement_id="r",
            resolved_ref=resolved_slot_ref("business_identifier", "ZA32"),
        ),
    )
    goal.output_intent = "list"
    return req


def test_specification_projection_is_exact_in_source_order_with_units_and_scoped_caption():
    req = specifications()
    for intent in ("answer", "list"):
        req.entries[0].goal.output_intent = intent
        pairs = document_lookup(req)
        assert [row.cells for _, row in pairs] == [("ZA32", "小", "600"), ("ZA32", "大", "900")]
        assert [row.evidence_ids for _, row in pairs] == [("er2",), ("er10",)]
        for item, row in pairs:
            assert row.columns == ("牌号", "系列", "拉伸强度 MPa")
            assert "北厂" in row.title and "检索" in row.title and "所有" not in row.title
            assert lookup_row_matches(item, row)
        req.evidence_view.items.reverse()


def test_verified_specification_list_keeps_date_warning_and_one_table_without_model_io():
    from app.application.analysis.goal_document_analysis import _analyze_subjects
    from app.application.delivery.goal_delivery_projection import (
        project_goal_delivery_answer_view,
        render_goal_delivery_text,
    )
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.domain.agent_run.execution_result import Freshness, TemporalScope
    from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED
    from app.tests.test_knowledge_answer_blocks import facts

    req = specifications()
    entry = req.entries[0]
    entry.goal.ordinal = 1
    for index, item in enumerate(req.evidence_view.items):
        item.freshness = Freshness(status="unknown", reason_code=DOCUMENT_CONTENT_DATE_UNREVIEWED)
        item.temporal_scope = TemporalScope()
        item.entity_refs = ()
        item.evidence_hash = str(index) * 64
    status = NS(
        entries=(
            NS(
                goal_id="g",
                evidence_ids=tuple(i.evidence_id for i in req.evidence_view.items),
                citation_ids=("c10", "c2", "c4"),
            ),
        )
    )
    req = req.model_copy(update={"status_batch": status})
    result = _analyze_subjects(
        req,
        entry,
        AnalysisBudget(
            max_claims=2, max_comparison_cells=6, max_output_tokens=1024, max_duration_ms=1000
        ),
        None,
        None,
        monotonic_clock_ns=lambda: 0,
    )
    assert result.outcome == "verified" and result.limitation_codes == (
        DOCUMENT_CONTENT_DATE_UNREVIEWED,
    )
    assert [c.evidence_refs[0].evidence_id for c in result.verified_claims] == ["er2", "er10"]
    projection = facts(
        [c.text for c in result.verified_claims],
        query=result.standalone_query,
        intent=result.output_intent,
    )
    view = project_goal_delivery_answer_view(projection, locale="zh-CN", timezone="Asia/Shanghai")
    notice, table = view.blocks
    assert "业务日期未审核" in notice.body
    assert table.kind == "data_table" and len(table.rows) == 2
    assert [r.cells[2].citation_ids for r in table.rows] == [("ref-1",), ("ref-2",)]
    assert render_goal_delivery_text(projection).count("拉伸强度 MPa") == 1


@pytest.mark.parametrize(
    "reason",
    [
        "duplicate",
        "unit",
        "sheet",
        "table",
        "missing_id",
        "other_model",
        "binding",
        "missing_field",
        "revision",
        "ambiguous",
        "suffix",
        "unit_conflict",
        "unbounded",
        "other_book",
        "other_sheet",
        "condition",
        "generic_list",
    ],
)
def test_ambiguous_or_unbound_specifications_do_not_auto_project(reason):
    req = specifications()
    goal = req.entries[0].goal
    row = req.evidence_view.items[0].content
    if reason == "duplicate":
        row.text = row.text.replace("大", "小")
    elif reason == "unit":
        for item in req.evidence_view.items:
            item.content.text = item.content.text.replace(" MPa", "")
    elif reason == "sheet":
        row.sheet_name = "南厂"
    elif reason == "table":
        row.table_id = "other"
    elif reason == "missing_id":
        row.row_id = None
    elif reason == "other_model":
        req.evidence_view.items[:] = req.evidence_view.items[-1:]
    elif reason == "binding":
        goal.constraint_refs[0].resolved_ref = resolved_slot_ref("business_identifier", "ZA32S")
    elif reason == "missing_field":
        row.text = row.text.replace("900", "")
    elif reason == "revision":
        row.knowledge_base_lineage.document_revision_id = "new"
    elif reason == "unit_conflict":
        row.text = row.text.replace("900", "900%")
    elif reason in {"ambiguous", "suffix"}:
        conflicting = "拉伸强度 GPa" if reason == "ambiguous" else "拉伸强度 MPa#2"
        for item in req.evidence_view.items:
            item.content.text = item.content.text.replace("备注", conflicting)
    else:
        goal.standalone_query = {
            "unbounded": "列出所有产品和性能。",
            "other_book": goal.standalone_query.replace("测试表", "其他表"),
            "other_sheet": goal.standalone_query.replace("北厂", "南厂"),
            "condition": goal.standalone_query.replace("所有", "最新"),
            "generic_list": "按《测试表》，甲厂成立于哪年？工厂和总部在哪里？",
        }[reason]
    assert not document_lookup(req)
