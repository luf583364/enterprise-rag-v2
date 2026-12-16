"""Literal lookups must be complete, scoped, and insensitive to candidate order."""

from types import SimpleNamespace as NS

import pytest

from app.application.analysis.document_lookup import document_lookup, lookup_row_matches
from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV1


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
