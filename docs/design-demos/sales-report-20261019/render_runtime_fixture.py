"""Render the production template from fake tool results through Evidence/Analysis.

Run from the repository root. No business database, model, or HTTP calls.
"""

import sys
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps/api"))

from app.application.governed_sales_delivery import GovernedStandardDeliveryCoordinator
from app.application.governed_standard_report_coordinator import _reporting_period, _unique_limitations
from app.application.report_snapshot_v4_projection import ReportSnapshotV4RenderModelBuilder, build_report_presentation_v4
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.reporting.request_plan_v2 import period_policy_v2
from app.domain.reporting.snapshot_v3 import CreatorProvenanceV3
from app.domain.reporting.snapshot_v4 import EffectiveReportSettingsV4, ReportSnapshotV4
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.tests.test_governed_sales_analysis import _coordinator
from app.tests.test_governed_sales_evidence_pipeline import _standard_result
from app.tests.test_sales_report_interaction_v1 import _compilation_v2


def main():
    with pytest.MonkeyPatch.context() as patch:
        compilation, request = _compilation_v2(patch, "最近三天销售报表")
        evidence = _standard_result(compilation)
    analyzer, _ = _coordinator()
    outputs = tuple(analyzer.analyze(item.analysis_input, produced_at=item.analysis_input.handoff_at) for item in evidence.metric_results)
    catalogs = tuple(item.citation_catalog for item in evidence.metric_results)
    plans = tuple(
        GovernedStandardDeliveryCoordinator().deliver(
            output,
            delivery_request=DeliveryRequestV1(delivery_request_id=f"visual:{output.analysis_output_id}", request_ref=output.request_ref, surface="chat", format="view_model", detail_level="standard", locale="zh-CN", timezone="Asia/Shanghai", requested_at=output.produced_at),
            citation_catalog=item.citation_catalog,
            analysis_directive=item.analysis_input.directive,
            frozen_at=output.produced_at,
        )[0].plan
        for output, item in zip(outputs, evidence.metric_results, strict=True)
    )
    metrics = tuple(item.analysis_input.directive.metric_refs[0] for item in evidence.metric_results)
    dimensions = tuple(dict.fromkeys(ref for item in evidence.metric_results for ref in item.analysis_input.directive.dimension_refs))
    period = _reporting_period(request.request, period_policy_v2(request.request))
    first = outputs[0]
    snapshot = ReportSnapshotV4.freeze(
        report_snapshot_id="report:offline-visual-verification",
        report_family="sales_standard_v1",
        report_profile_ref=request.request.report_profile_ref,
        reporting_period=period,
        effective_settings=EffectiveReportSettingsV4(locale="zh-CN", timezone="Asia/Shanghai", currency="XXX"),
        quality="limited",
        presentation_snapshot=build_report_presentation_v4(reporting_period=period, metric_definition_versions=metrics, dimension_definition_versions=dimensions, analysis_outputs=outputs, citation_catalogs=catalogs, delivery_plans=plans),
        creator_provenance=CreatorProvenanceV3(actor_ref=first.request_ref.actor_id, role_id="owner", role_version="identity-role.v1", authorization_ref=first.scope_grant_ref, created_at=first.produced_at),
        request_ref=first.request_ref,
        runtime_ref=first.runtime_ref,
        analysis_output_refs=tuple(item.to_ref() for item in outputs),
        verified_analysis_snapshot_refs=tuple(item.verified_snapshot_ref for item in outputs),
        citation_catalog_refs=tuple(item.to_ref() for item in catalogs),
        delivery_plan_refs=tuple(item.to_ref() for item in plans),
        metric_definition_versions=metrics,
        dimension_definition_versions=dimensions,
        data_profile_refs=first.runtime_ref.runtime_data_profile_refs,
        source_binding_versions=first.runtime_ref.source_binding_versions,
        limitations=_unique_limitations(outputs),
        data_as_of=first.data_as_of,
        frozen_at=first.produced_at,
    )
    model = ReportSnapshotV4RenderModelBuilder().build(snapshot, analysis_outputs=outputs, citation_catalogs=catalogs, delivery_plans=plans)
    assert model.charts, "The real daily evidence must produce a trend chart"
    renderer = HtmlReportRenderer()
    for name, html in (("runtime-preview", renderer.render(model)), ("runtime-export", renderer.render_export(model, max_detail_rows=1000))):
        text = html.decode("utf-8")
        banner = '<div style="padding:12px;text-align:center;color:#495f7b">自动化验收样例 · 非业务数据</div>'
        text = re.sub(r"(<body\b[^>]*>)", lambda match: match.group() + banner, text, count=1)
        assert "自动化验收样例" in text
        (Path(__file__).parent / f"{name}.html").write_text(text, encoding="utf-8")
    print("Production templates rendered from verified fake-tool evidence; no business queries.")


if __name__ == "__main__":
    main()
