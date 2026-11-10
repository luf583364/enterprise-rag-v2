from __future__ import annotations

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app.api.auth import get_authorization_context_or_api_key, require_authenticated_or_api_key
from app.api.reports import require_report_export, require_report_read
from app.application.bootstrap.container import get_container
from app.application.reporting.report_render_service import ReportRenderService
from app.domain.reporting.snapshot import (
    ReportNarrativeSnapshotV1,
    report_governance_snapshot,
    snapshot_content_hash,
)
from app.domain.reporting.chart_spec import NormalizedChartSeries, NormalizedChartSpec
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.reporting.chart_renderer import ChartRenderer
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.template_loader import (
    ReportTemplateLoader,
    ReportTemplateResourceError,
)
from app.main import create_app
from app.tests._report_export_fixtures import (
    export_context,
    report_authorization,
    report_principal,
    sample_snapshot,
)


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


def test_formal_template_uses_the_approved_governed_enterprise_cover():
    model = ReportRenderService().build(sample_snapshot())

    html = HtmlReportRenderer().render_export(model, max_detail_rows=1000).decode("utf-8")

    assert 'class="cover-brand-logo"' in html
    assert 'src="data:image/png;base64,' in html
    assert "内部资料 · 受控分发" in html
    assert "企业专题分析报告" in html
    assert "报告 / 01" in html
    assert "结构化交付" in html
    assert "管理摘要" in html
    assert "关键发现" in html
    assert "数据视图" in html
    assert "证据与限制" in html
    assert "报告范围" in html
    assert "数据截至" in html
    assert "报告版本" in html
    assert "报告编号将由系统自动生成" not in html
    assert model.report.report_id in html
    assert "ENTERPRISE INTELLIGENCE" not in html
    assert "MANAGEMENT PERFORMANCE REPORT" not in html
    assert "管理层决策版" not in html
    assert "file://" not in html


def test_report_brand_asset_is_packaged_and_path_allowlisted():
    loader = ReportTemplateLoader()

    data_uri = loader.read_data_uri(
        "sales_analysis_v1",
        "dhe-brand-seal-transparent.png",
    )

    assert data_uri.startswith("data:image/png;base64,iVBOR")
    with pytest.raises(ReportTemplateResourceError):
        loader.read_data_uri("sales_analysis_v1", "../../untrusted.png")


def test_formal_template_skips_unavailable_analysis_pages_without_empty_placeholders():
    snapshot = sample_snapshot().model_copy(
        update={
            "metrics_snapshot": [],
            "charts_snapshot": [],
            "tables_snapshot": [],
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

    model = ReportRenderService().build(snapshot)
    html = HtmlReportRenderer().render(model).decode("utf-8")

    assert model.template_version == "2.7.0"
    # Cover, executive summary, and the combined appendix remain; KPI/trend/
    # dimension and detail pages are omitted rather than rendered as blanks.
    assert html.count('class="report-page') == 2
    assert "数据口径与附录" in html
    assert "产品组合" not in html
    assert "客户与区域" not in html
    assert "明细附录" not in html


def test_formal_template_expands_from_frozen_sections_without_inventing_pages():
    snapshot = sample_snapshot()
    charts = [
        *snapshot.charts_snapshot,
        {
            "section_id": "product",
            "items": [
                {
                    "title": "产品销售结构",
                    "chart_type": "bar",
                    "series": [{"data": [["产品 A", "20.00"], ["产品 B", "10.00"]]}],
                }
            ],
        },
        {
            "section_id": "customer_region",
            "items": [
                {
                    "title": "客户区域分布",
                    "chart_type": "bar",
                    "series": [{"data": [["华东", "15.00"], ["华南", "15.00"]]}],
                }
            ],
        },
    ]
    tables = [
        *snapshot.tables_snapshot,
        {
            "section_id": "product",
            "items": [
                {
                    "title": "产品销售结构",
                    "columns": ["产品", "sales_amount_total"],
                    "rows": [["产品 A", "20.00"], ["产品 B", "10.00"]],
                }
            ],
        },
        {
            "section_id": "customer_region",
            "items": [
                {
                    "title": "客户区域分布",
                    "columns": ["区域", "sales_amount_total"],
                    "rows": [["华东", "15.00"], ["华南", "15.00"]],
                }
            ],
        },
        {
            "section_id": "details",
            "items": [
                {
                    "title": "订单明细",
                    "columns": ["order_id", "amount"],
                    "rows": [["SO-1", "20.00"]],
                }
            ],
        },
    ]
    source = {
        "source_name": "frozen-sales",
        "citations": [
            {"citation_id": "CIT-001", "evidence_id": "evidence-summary"},
            {"citation_id": "CIT-002", "evidence_id": "evidence-trend"},
        ],
        "anomaly_observations": [
            {"label": "结构偏离", "fact": "产品 A 占比发生变化。", "evidence": "product-0"}
        ],
        "management_follow_ups": [
            {
                "priority": "中",
                "fact": "产品 A 占比发生变化。",
                "evidence": "product-0",
                "confirmation": "请业务确认产品结构变化的业务背景。",
            }
        ],
    }
    expanded = snapshot.model_copy(
        update={
            "charts_snapshot": charts,
            "tables_snapshot": tables,
            "source_snapshot": source,
            "content_hash": "pending",
        }
    )
    expanded = expanded.model_copy(
        update={
            "content_hash": snapshot_content_hash(
                expanded.metrics_snapshot,
                expanded.charts_snapshot,
                expanded.tables_snapshot,
                expanded.narrative,
                report_governance_snapshot(expanded),
            )
        }
    )

    html = (
        HtmlReportRenderer()
        .render_export(ReportRenderService().build(expanded), max_detail_rows=1000)
        .decode("utf-8")
    )

    assert "产品组合" in html
    assert "客户与区域" in html
    assert "异常观察" not in html
    assert "管理层后续关注" not in html
    assert "请业务确认产品结构变化的业务背景。" not in html
    assert "明细附录" in html
    assert "产品 A 占比发生变化。" not in html
    assert "核心经营表现" in html
    assert html.count('class="report-page') == 7


def test_formal_template_renders_only_sealed_optional_narratives_in_declared_slots():
    snapshot = sample_snapshot()
    source = {
        "source_name": "frozen-sales",
        "management_follow_ups": [
            {
                "priority": "高",
                "fact": "内部事实",
                "confirmation": "内部补数任务不得进入正式报告。",
            }
        ],
    }
    enriched = snapshot.model_copy(
        update={
            "source_snapshot": source,
            "narratives_snapshot": [
                ReportNarrativeSnapshotV1(
                    narrative_id="narrative-executive",
                    placement="executive",
                    title="本期经营脉络",
                    body="收入结果与盈利质量需要联合阅读。",
                    claim_text_hash=canonical_sha256(
                        {"claim_id": "claim-summary", "text": "收入结果与盈利质量需要联合阅读。"}
                    ),
                    claim_ids=("claim-summary",),
                    citation_ids=("CIT-001",),
                    evidence_ids=("evidence-summary",),
                ),
                ReportNarrativeSnapshotV1(
                    narrative_id="narrative-performance",
                    placement="performance",
                    title="趋势解读",
                    body="本段只描述冻结趋势，不解释变化原因。",
                    claim_text_hash=canonical_sha256(
                        {"claim_id": "claim-trend", "text": "本段只描述冻结趋势，不解释变化原因。"}
                    ),
                    claim_ids=("claim-trend",),
                    data_view_ids=("chart:revenue-trend",),
                    citation_ids=("CIT-002",),
                    evidence_ids=("evidence-trend",),
                ),
                ReportNarrativeSnapshotV1(
                    narrative_id="narrative-governance",
                    placement="governance",
                    title="指标阅读说明",
                    body="收入和毛利率承担不同的解释职责。",
                    claim_text_hash=canonical_sha256(
                        {"claim_id": "claim-summary", "text": "收入和毛利率承担不同的解释职责。"}
                    ),
                    claim_ids=("claim-summary",),
                    citation_ids=("CIT-001",),
                    evidence_ids=("evidence-summary",),
                ),
            ],
            "content_hash": "pending",
        }
    )
    enriched = enriched.model_copy(
        update={
            "content_hash": snapshot_content_hash(
                enriched.metrics_snapshot,
                enriched.charts_snapshot,
                enriched.tables_snapshot,
                enriched.narrative,
                report_governance_snapshot(enriched),
            )
        }
    )

    html = (
        HtmlReportRenderer()
        .render_export(ReportRenderService().build(enriched), max_detail_rows=1000)
        .decode("utf-8")
    )

    assert "收入结果与盈利质量需要联合阅读。" in html
    assert "本段只描述冻结趋势，不解释变化原因。" in html
    assert "收入和毛利率承担不同的解释职责。" in html
    assert "内部补数任务不得进入正式报告。" not in html
    assert html.count('class="report-page') == 5


def test_optional_narrative_text_is_escaped_like_all_other_snapshot_content():
    snapshot = sample_snapshot()
    source = dict(snapshot.source_snapshot)
    source["citations"] = [{"citation_id": "CIT-001", "evidence_id": "evidence-summary"}]
    enriched = snapshot.model_copy(
        update={
            "source_snapshot": source,
            "narratives_snapshot": [
                ReportNarrativeSnapshotV1(
                    narrative_id="narrative-xss",
                    placement="executive",
                    title="<img src=x onerror=alert(1)>",
                    body="</style><script>alert('narrative')</script>",
                    claim_text_hash=canonical_sha256(
                        {
                            "claim_id": "claim-xss",
                            "text": "</style><script>alert('narrative')</script>",
                        }
                    ),
                    claim_ids=("claim-xss",),
                    citation_ids=("CIT-001",),
                    evidence_ids=("evidence-summary",),
                )
            ],
            "content_hash": "pending",
        }
    )
    enriched = enriched.model_copy(
        update={
            "content_hash": snapshot_content_hash(
                enriched.metrics_snapshot,
                enriched.charts_snapshot,
                enriched.tables_snapshot,
                enriched.narrative,
                report_governance_snapshot(enriched),
            )
        }
    )

    html = HtmlReportRenderer().render(ReportRenderService().build(enriched)).decode("utf-8")

    assert "<img src=x onerror=alert(1)>" not in html
    assert "<script>alert('narrative')</script>" not in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "&lt;script&gt;alert(&#39;narrative&#39;)&lt;/script&gt;" in html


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
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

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
    assert "order-009" in owner.text
    assert "order-010" not in owner.text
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
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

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
