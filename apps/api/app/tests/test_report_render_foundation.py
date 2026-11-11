from __future__ import annotations

import sqlite3
from copy import deepcopy

from app.application.delivery.report_render_model_builder import ReportRenderModelBuilder
from app.application.reporting.report_render_service import ReportRenderService
from app.domain.reporting.snapshot import report_governance_snapshot, snapshot_content_hash
from app.tests._report_export_fixtures import sample_snapshot


def test_parallel_chart_requests_preserve_each_frozen_series():
    from concurrent.futures import ThreadPoolExecutor
    from app.infrastructure.reporting.chart_renderer import ChartRenderer

    specs = ReportRenderService().build(sample_snapshot()).charts[:2]
    assert specs
    renderer = ChartRenderer()
    expected = [renderer.render_svg(spec) for spec in specs]
    with ThreadPoolExecutor(max_workers=2) as workers:
        rendered = list(workers.map(renderer.render_svg, [*specs, *specs]))
    assert rendered == [*expected, *expected]


def test_same_snapshot_builds_identical_render_model_without_mutation(monkeypatch):
    snapshot = sample_snapshot()
    original = snapshot.model_dump(mode="json")

    def forbidden_connect(*args, **kwargs):
        raise AssertionError("render builder must not query a database")

    monkeypatch.setattr(sqlite3, "connect", forbidden_connect)
    builder = ReportRenderModelBuilder()
    first = builder.build(snapshot)
    second = builder.build(snapshot)

    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    assert snapshot.model_dump(mode="json") == original
    assert first.report.snapshot_content_hash == snapshot.content_hash
    assert first.template_version == "2.7.0"
    assert first.kpis[0].raw_decimal_string == "33775.89"
    assert first.detail.available is False
    assert not hasattr(builder, "_sql_executor")
    assert not hasattr(builder, "_analytics")
    assert not hasattr(builder, "_llm")
    assert not hasattr(builder, "_retrieval_service")


def test_render_input_hash_is_versioned_but_does_not_change_snapshot_hash():
    snapshot = sample_snapshot()
    builder = ReportRenderModelBuilder()

    default_model = builder.build(snapshot)
    alternate_model = builder.build(snapshot, render_options={"density": "compact"})

    assert default_model.render_input_hash != alternate_model.render_input_hash
    assert default_model.report.snapshot_content_hash == snapshot.content_hash
    assert alternate_model.report.snapshot_content_hash == snapshot.content_hash


def test_frozen_detail_is_complete_in_render_model_but_preview_is_limited_to_20():
    snapshot = sample_snapshot()
    rows = [[f"order-{index:03d}", f"{index}.01"] for index in range(25)]
    tables = [
        *deepcopy(snapshot.tables_snapshot),
        {
            "section_id": "details",
            "items": [{"title": "订单明细", "columns": ["order_id", "amount"], "rows": rows}],
        },
    ]
    detail_projection = [{"columns": ["order_id", "amount"], "rows": rows, "total_rows": 25}]
    updated = snapshot.model_copy(
        update={
            "tables_snapshot": tables,
            "detail_projection": detail_projection,
            "content_hash": "pending",
        }
    )
    updated = updated.model_copy(
        update={
            "content_hash": snapshot_content_hash(
                updated.metrics_snapshot,
                updated.charts_snapshot,
                updated.tables_snapshot,
                updated.narrative,
                report_governance_snapshot(updated),
            )
        }
    )

    service = ReportRenderService()
    render_model = service.build(updated)
    preview = service.preview(updated)

    assert render_model.detail.available is True
    assert render_model.detail.frozen_row_count == 25
    assert render_model.detail.rows == rows
    assert preview.detail.frozen_row_count == 25
    assert len(preview.detail.preview_rows) == 20
    assert all(not table.is_detail for table in preview.tables)
    assert "plans_snapshot" not in preview.model_dump(mode="json")
