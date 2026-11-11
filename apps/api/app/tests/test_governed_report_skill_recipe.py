"""The offline recipe reuses production renderers and cannot imply online authority."""

from __future__ import annotations

import importlib.util
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from app.application.delivery.report_render_model_builder import ReportRenderHashMismatch

PACKAGE = Path(__file__).resolve().parents[4] / "packages/report-skills/report-generate-governed"
spec = importlib.util.spec_from_file_location(
    "report_skill_recipe", PACKAGE / "scripts/render_report.py"
)
recipe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recipe)


def test_demo_is_deterministic_and_question_drives_five_pages():
    snapshot = recipe.build_demo_snapshot()
    assert snapshot == recipe.build_demo_snapshot()
    model, content = recipe.render_demo_html(snapshot)
    html = content.decode()
    assert set(re.findall(r"第 \d+ / (\d+) 页", html)) == {"5"}
    assert html.count('class="report-page') == 5
    assert recipe.DEMO_NOTICE in html
    assert "客户与区域" not in html and "产品组合" in html
    assert "收入增长20%，毛利额仅增长8%" in html
    for narrative in snapshot.narratives_snapshot:
        assert html.count(narrative.body) == 1  # no narrative loss or repeated filler
    assert "trace-report-skill-audit" not in html
    assert "script-src 'none'" in html
    assert model.report.source_name == recipe.DEMO_NOTICE
    assert "比较值 20.0 %" in html
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    assert set(re.findall(r'aria-labelledby="([^"]+)"', html)) <= ids


def test_every_demo_chart_matches_its_explicit_table_columns():
    model, _ = recipe.render_demo_html(recipe.build_demo_snapshot())
    tables = {table.table_id: table for table in model.tables}
    assert len(model.charts) == 2
    for chart in model.charts:
        table = tables[chart.chart_id]
        assert chart.labels == [row[0] for row in table.rows]
        columns = (1, 2) if chart.chart_id == "trend-0" else (4, 5)
        for series, column in zip(chart.series, columns, strict=True):
            assert list(map(Decimal, series.decimal_values)) == [
                Decimal(row[column]) for row in table.rows
            ]
    assert model.charts[0].unit == "指数（6月=100）"
    assert model.charts[1].unit == "万元"


def test_synthetic_comparisons_contributions_and_bridge_reconcile():
    snapshot = recipe.build_demo_snapshot()
    previous, current = snapshot.tables_snapshot[0]["items"][0]["rows"]
    products = snapshot.tables_snapshot[1]["items"][0]["rows"]
    for column, expected in (
        (1, "1000"),
        (2, "1200"),
        (3, "200"),
        (4, "200"),
        (5, "216"),
        (6, "16"),
    ):
        assert sum(Decimal(row[column]) for row in products) == Decimal(expected)
    for row in products:
        assert Decimal(row[2]) - Decimal(row[1]) == Decimal(row[3])
        assert Decimal(row[5]) - Decimal(row[4]) == Decimal(row[6])
    for row in (previous, current):
        assert Decimal(row[1]) == Decimal(row[3]) / Decimal(previous[3]) * 100
        assert Decimal(row[2]) == Decimal(row[4]) / Decimal(previous[4]) * 100
        assert Decimal(row[5]) == Decimal(row[4]) / Decimal(row[3]) * 100
    scale = (Decimal(current[3]) - Decimal(previous[3])) * Decimal(previous[5]) / 100
    margin = Decimal(current[3]) * (Decimal(current[5]) - Decimal(previous[5])) / 100
    assert (scale, margin, scale + margin) == (Decimal("40"), Decimal("-24"), Decimal("16"))


def test_not_marked_demo_is_rejected():
    snapshot = recipe.build_audit_scenarios()["01-complete"]
    with pytest.raises(ValueError, match="只接受合成演示"):
        recipe.render_demo_html(snapshot)


def test_tampered_snapshot_is_rejected_not_resealed():
    snapshot = recipe.build_demo_snapshot().model_copy(update={"narrative": "tampered"})
    with pytest.raises(ReportRenderHashMismatch):
        recipe.render_demo_html(snapshot)


def test_html_only_and_input_roundtrip(tmp_path):
    output = tmp_path / "demo"
    snapshot = recipe.build_demo_snapshot()
    result = recipe.render_bundle(snapshot, output, html_only=True)
    assert result["status"] == "html_only"
    assert result["pdf_pages"] is None
    assert result["online_skill_registered"] is False
    assert not (output / "report.pdf").exists()
    assert recipe.load_demo_snapshot(output / "snapshot.json") == snapshot


def test_existing_output_is_never_overwritten(tmp_path):
    output = tmp_path / "demo"
    output.mkdir()
    marker = output / "report.html"
    marker.write_text("user-owned", encoding="utf-8")
    with pytest.raises(FileExistsError):
        recipe.render_bundle(recipe.build_demo_snapshot(), output, html_only=True)
    assert marker.read_text() == "user-owned"
    assert not (output / "manifest.json").exists()


def test_pdf_failure_has_failure_manifest_not_success(tmp_path, monkeypatch):
    class Unavailable:
        def __init__(self, **kwargs):
            pass

        def render(self, *args, **kwargs):
            raise RuntimeError("browser unavailable")

    monkeypatch.setattr(recipe, "PdfReportRenderer", Unavailable)
    output = tmp_path / "failed"
    with pytest.raises(RuntimeError, match="unavailable"):
        recipe.render_bundle(recipe.build_demo_snapshot(), output)
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed"
    assert manifest["pdf_pages"] is None
    assert not (output / "report.pdf").exists()


def test_wrong_physical_page_count_is_rejected():
    import fitz

    with fitz.open() as document:
        document.new_page()
        pdf = document.tobytes()
    with pytest.raises(ValueError, match="分页校验失败"):
        recipe.validate_pdf(pdf, 6)


def test_one_page_without_demo_notice_is_rejected():
    import fitz

    with fitz.open() as document:
        document.new_page()
        pdf = document.tobytes()
    with pytest.raises(ValueError, match="缺少演示标记"):
        recipe.validate_pdf(pdf, 1)


def test_skill_resources_are_complete():
    content = (PACKAGE / "SKILL.md").read_text(encoding="utf-8")
    for target in re.findall(r"\]\(([^)]+)\)", content):
        assert (PACKAGE / target).is_file()
    assert recipe.SKILL_ID in content
    assert "不是 Codex 插件" in content
    assert "六页" in content
