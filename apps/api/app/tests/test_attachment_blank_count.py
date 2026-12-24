"""Whole-column questions require a reversible table and full row citations."""

import openpyxl
import pytest

from app.application.analysis.attachment_calculation import AttachmentBlankCountStrategy
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.domain.context.attachment_analysis import (
    MANIFEST_SCHEMA,
    TABLE_MANIFEST_SCHEMA,
    AttachmentAnalysisManifestV1,
    project_attachment_manifest,
)
from app.domain.context.temporary_attachment_scope import TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
from app.domain.ingestion.parsers.xlsx_parser import XlsxParser
from app.tests.test_attachment_sales_report import _sales_store
from app.tests.test_p6_attachment_chat_recovery import _chat_case
from app.tests.test_route_plan_cutover import _answer_text

QUERY = "请统计附件中“接收人”和“备注”两列分别有多少个空值？"
ROWS = "备注,编号,接收人\n,1,0\n待核,2,\n ,3,NULL\n,4,\n,,\n"


def _run(tmp_path, monkeypatch, content=ROWS, **kwargs):
    path = tmp_path / "deliveries.csv"
    path.write_text(content, encoding="utf8")
    store, _ = _sales_store(tmp_path, path)
    monkeypatch.setattr("app.tests.test_p6_attachment_chat_recovery._store", lambda _: store)
    return _chat_case(tmp_path, monkeypatch, question=QUERY, targeted=True, **kwargs)


def test_full_table_verified_count_in_request_order(tmp_path, monkeypatch):
    observations = []
    propose = AttachmentBlankCountStrategy.propose

    def record(strategy, request):
        candidates = propose(strategy, request)
        observations.append((strategy, request.evidence, candidates))
        return candidates

    monkeypatch.setattr(AttachmentBlankCountStrategy, "propose", record)
    events, _, plans, calls, results, views = _run(tmp_path, monkeypatch, malformed=True)
    assert len(plans) == len(calls) == len(results) == len(views) == 1, _answer_text(events)
    assert plans[0].plan.goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
    result = results[0]
    answer = result.compatibility_text
    assert answer in _answer_text(events)
    assert answer.index("「接收人」空白 3 格") < answer.index("「备注」空白 4 格")
    assert "5 行" in answer
    assert len(result.citations) == 6
    assert all(c.source_type == "temporary_attachment" for c in result.citations)
    for row, citation in enumerate(result.citations, 1):
        assert f"rows:{row}-{row} " in citation.source_span
    ((strategy, evidence, candidates),) = observations
    (calc,) = candidates.calculations
    assert set(calc.input_evidence_ids) == {item.evidence_id for item in evidence.items}
    assert len(calc.input_evidence_ids) == 6
    assert strategy.verify(calc, evidence).outcome == "supported"
    partial = evidence.model_copy(update={"items": evidence.items[:-1]})
    assert strategy.verify(calc, partial).outcome == "unsupported"
    refusal, limited = strategy._calculate(partial)
    assert limited and "完整连续的数据行" in refusal.result
    for edit in (
        {"input_evidence_ids": calc.input_evidence_ids[:-1]},
        {"result": calc.result.replace("3 格", "0 格")},
        {"formula_id": "other"},
    ):
        assert strategy.verify(calc.model_copy(update=edit), evidence).outcome == "unsupported"


def test_delivery_requires_the_exact_registered_formula(tmp_path, monkeypatch):
    observed = []
    plan = DeterministicDeliveryPlannerV1.plan

    def record(planner, request, snapshot):
        result = plan(planner, request, snapshot)
        observed.append(result.reason_codes)
        return result

    monkeypatch.setattr(AttachmentBlankCountStrategy, "formula_id", "table.blank_count.unknown")
    monkeypatch.setattr(DeterministicDeliveryPlannerV1, "plan", record)
    events, _, _, _, results, views = _run(tmp_path, monkeypatch)
    assert observed == [("DELIVERY_ATTACHMENT_CLAIM_PROFILE_UNSUPPORTED",)]
    assert not results and not views and "「备注」空白" not in _answer_text(events)


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("编号,备注\n1,\n", "缺少要统计的列"),
        ("接收人,接收人,备注\nA,B,C\n", "列名重复"),
        ("接收人,备注\n", "完整连续的数据行"),
        ("接收人,备注\nA,B\nC\n", "行列边界"),
        ("接收人,备注\nA | B\n", "行列边界"),
        ("接收人,备注\nA,B\n\n", "行列边界"),
    ],
)
def test_unverifiable_table_never_returns_partial_counts(tmp_path, monkeypatch, data, expected):
    events, _, _, _, results, _ = _run(tmp_path, monkeypatch, data)
    assert results, _answer_text(events)
    answer = results[0].compatibility_text
    assert expected in answer and "「备注」空白" not in answer, answer
    assert results[0].outcome == "delivered_with_limitations"


def test_unauthorized_table_is_never_read(tmp_path, monkeypatch):
    _, _, _, calls, results, views = _run(tmp_path, monkeypatch, owner_denied=True)
    assert not calls and not results and not views


def test_xlsx_projection_binds_reversibility_and_preserves_formula_and_edges(tmp_path):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["工序", "件数", "备注"])
    sheet.append([None, 0, None])
    sheet.append(['=IF(B3=0,"","OK")', 0, " "])
    path = tmp_path / "sheet.xlsx"

    def project(**kwargs):
        book.save(path)
        parsed = XlsxParser().parse(
            str(path),
            file_id="sheet",
            file_name=path.name,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            preserve_formulas=True,
        )
        return project_attachment_manifest(
            parsed, attachment_ref="sheet", source_truncated=False, **kwargs
        )

    manifest = project()
    assert manifest.schema_version == TABLE_MANIFEST_SCHEMA
    assert manifest.segments[1].text == " | 0 | "
    assert manifest.segments[2].text.startswith("[公式：=IF(")
    old = manifest.model_dump(mode="json")
    old["schema_version"] = MANIFEST_SCHEMA
    legacy = AttachmentAnalysisManifestV1.model_validate(old)
    assert legacy.manifest_hash != manifest.manifest_hash
    assert project(max_chars=5).schema_version == MANIFEST_SCHEMA
    sheet.merge_cells("A2:B2")
    assert project().schema_version == MANIFEST_SCHEMA
    sheet.unmerge_cells("A2:B2")
    book.create_sheet("other").append(["工序"])
    assert project().schema_version == MANIFEST_SCHEMA
    book.close()
