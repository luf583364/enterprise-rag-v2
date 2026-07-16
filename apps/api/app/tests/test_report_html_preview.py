from __future__ import annotations

from copy import deepcopy

from fastapi.testclient import TestClient

from app.api.auth import require_authenticated_or_api_key
from app.application.container import get_container
from app.application.report_render_service import ReportRenderService
from app.domain.reporting.snapshot import report_governance_snapshot, snapshot_content_hash
from app.domain.reporting.chart_spec import NormalizedChartSeries, NormalizedChartSpec
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.reporting.chart_renderer import ChartRenderer
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.template_loader import ReportTemplateLoader
from app.main import create_app
from app.tests._report_export_fixtures import export_context, report_principal, sample_snapshot


def test_packaged_template_renders_formal_offline_html_without_json_paths():
    model = ReportRenderService().build(sample_snapshot())

    html = HtmlReportRenderer().render(model, max_detail_rows=20).decode("utf-8")

    assert "<!doctype html>" in html.lower()
    assert "33775.89" in html
    assert "unknown" in html
    assert model.executive_summary.narrative in html
    assert "items[0].rows" not in html
    assert "<pre>" not in html
    assert "http://" not in html
    assert "https://" not in html
    assert "<script" not in html.lower()
    assert ReportTemplateLoader().template_exists("sales_analysis_v1", "report.html.j2")


def test_template_escapes_snapshot_text_and_does_not_trust_svg_like_input():
    snapshot = sample_snapshot().model_copy(
        update={
            "narrative": '</style><script>alert("xss")</script><img src=x onerror=alert(1)>',
            "content_hash": "pending",
        }
    )
    snapshot = snapshot.model_copy(
        update={
            "content_hash": snapshot_content_hash(
                snapshot.metrics_snapshot,
                snapshot.charts_snapshot,
                snapshot.tables_snapshot,
                snapshot.narrative,
                report_governance_snapshot(snapshot),
            )
        }
    )

    html = HtmlReportRenderer().render(ReportRenderService().build(snapshot)).decode("utf-8")

    assert '<script>alert("xss")</script>' not in html
    assert "<img src=x onerror=alert(1)>" not in html
    assert "&lt;script&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html


def test_chart_renderer_returns_validated_local_svg_data_uri():
    snapshot = sample_snapshot()
    charts = [
        {
            "section_id": "trend",
            "items": [
                {
                    "chart_type": "line",
                    "series": [
                        {
                            "metric_id": "sales_amount_total",
                            "data": [["2025-12-01", "100.00"], ["2025-12-02", "200.00"]],
                        }
                    ],
                }
            ],
        }
    ]
    snapshot = snapshot.model_copy(update={"charts_snapshot": charts, "content_hash": "pending"})
    snapshot = snapshot.model_copy(
        update={
            "content_hash": snapshot_content_hash(
                snapshot.metrics_snapshot,
                snapshot.charts_snapshot,
                snapshot.tables_snapshot,
                snapshot.narrative,
                report_governance_snapshot(snapshot),
            )
        }
    )
    spec = ReportRenderService().build(snapshot).charts[0]

    rendered = ChartRenderer().render_data_uri(spec)

    assert rendered.startswith("data:image/svg+xml;base64,")
    assert "http" not in rendered


def test_chart_renderer_escapes_svg_labels_and_can_render_offline_png():
    spec = NormalizedChartSpec(
        chart_id="malicious-label",
        title="图表 </text><script>alert(1)</script>",
        chart_type="bar",
        labels=['<image href="https://attacker.invalid/a.png">'],
        series=[
            NormalizedChartSeries(
                name="销售额",
                decimal_values=["12.34"],
                display_values=["12.34"],
            )
        ],
    )
    renderer = ChartRenderer()

    svg = renderer.render_svg(spec)
    png = renderer.render_png(spec)

    assert b"<script" not in svg.lower()
    assert b"<!doctype" not in svg.lower()
    assert b"attacker.invalid" not in svg
    assert png.startswith(b"\x89PNG\r\n\x1a\n")


def test_chart_failure_degrades_to_frozen_data_table(monkeypatch):
    model = ReportRenderService().build(sample_snapshot())

    def fail_chart(*args, **kwargs):
        raise RuntimeError("chart backend unavailable")

    monkeypatch.setattr(ChartRenderer, "render_data_uri", fail_chart)
    html = HtmlReportRenderer().render(model).decode("utf-8")

    assert "33775.89" in html
    assert "unknown" in html
    assert "chart backend unavailable" not in html
    assert "图表暂不可用，已保留冻结数据表" in html


def test_pie_with_more_than_eight_categories_degrades_to_bar():
    snapshot = sample_snapshot()
    rows = [[f"region-{index}", f"{index + 1}.00", "10.00"] for index in range(9)]
    charts = [
        {
            "section_id": "distribution",
            "items": [{"chart_type": "pie", "series": [{"data": rows}]}],
        }
    ]
    tables = [
        {
            "section_id": "distribution",
            "items": [
                {
                    "title": "region distribution",
                    "columns": ["region", "sales_amount_total", "share_pct"],
                    "rows": rows,
                }
            ],
        }
    ]
    snapshot = snapshot.model_copy(
        update={"charts_snapshot": charts, "tables_snapshot": tables, "content_hash": "pending"}
    )
    snapshot = snapshot.model_copy(
        update={
            "content_hash": snapshot_content_hash(
                snapshot.metrics_snapshot,
                snapshot.charts_snapshot,
                snapshot.tables_snapshot,
                snapshot.narrative,
                report_governance_snapshot(snapshot),
            )
        }
    )

    spec = ReportRenderService().build(snapshot).charts[0]

    assert spec.chart_type == "bar"
    assert spec.labels == [f"region-{index}" for index in range(9)]
    assert spec.render_warning == "pie category count exceeds 8; degraded to bar"


def test_preview_html_is_authorized_audited_csp_protected_and_detail_limited(tmp_path):
    container, snapshot, sessions, outbox = export_context(tmp_path)
    rows = [[f"order-{index:03d}", f"{index}.01"] for index in range(25)]
    tables = [
        *deepcopy(snapshot.tables_snapshot),
        {
            "section_id": "details",
            "items": [{"title": "details", "columns": ["order_id", "amount"], "rows": rows}],
        },
    ]
    detailed = snapshot.model_copy(
        update={
            "report_id": "report-html-detail",
            "tables_snapshot": tables,
            "detail_projection": [{"columns": ["order_id", "amount"], "rows": rows}],
            "content_hash": "pending",
        }
    )
    detailed = detailed.model_copy(
        update={
            "content_hash": snapshot_content_hash(
                detailed.metrics_snapshot,
                detailed.charts_snapshot,
                detailed.tables_snapshot,
                detailed.narrative,
                report_governance_snapshot(detailed),
            )
        }
    )
    SqliteReportStore(sessions).save_snapshot(detailed)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal

    with TestClient(app) as client:
        owner = client.get("/api/reports/report-html-detail/preview.html")
        app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal(
            "other-user"
        )
        denied = client.get("/api/reports/report-html-detail/preview.html")

    assert owner.status_code == 200
    assert owner.headers["content-type"].startswith("text/html")
    assert owner.headers["content-security-policy"].startswith("default-src 'none'")
    assert owner.headers["cache-control"] == "no-store"
    assert "order-019" in owner.text
    assert "order-020" not in owner.text
    assert denied.status_code == 403
    assert [item["payload"]["query_type"] for item in outbox.pending()] == [
        "report.preview",
        "report.access_denied",
    ]


def test_html_export_api_persists_and_downloads_the_same_formal_report(tmp_path):
    container, snapshot, _, _ = export_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal

    with TestClient(app) as client:
        created = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "html", "created_by": "untrusted-client-value"},
        )
        artifact = created.json()
        downloaded = client.get(
            f"/api/reports/{snapshot.report_id}/export/{artifact['artifact_id']}/download"
        )

    assert created.status_code == 200
    assert "file_path" not in artifact
    assert artifact["artifact_requested_by"] == "owner"
    assert artifact["template_id"] == "sales_analysis_v1"
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"].startswith("text/html")
    assert "<pre>" not in downloaded.text
    assert "33775.89" in downloaded.text
    assert downloaded.content == next((tmp_path / "exports").glob("*.html")).read_bytes()
