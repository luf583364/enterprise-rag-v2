"""One synthetic verified result feeds the existing chat/report consumers."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.application.delivery.report_snapshot_v4_projection import (
    ReportSnapshotV4RenderModelBuilder,
    build_report_presentation_v4,
)
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.agent_run.delivery_v2 import DeliveryContentInventoryV2, DeliveryPlanRequestV2
from app.domain.agent_run.evidence_v3 import EvidenceCitationCatalogV3
from app.domain.agent_run.evidence_v2 import EvidenceSafeCitationV2
from app.domain.reporting.snapshot_v3 import CreatorProvenanceV3
from app.domain.reporting.snapshot_v2 import ReportSnapshotV2
from app.domain.reporting.snapshot_v4 import (
    EffectiveReportSettingsV4,
    ReportingPeriodV4,
    ReportingWindowV4,
    ReportSnapshotV4,
)
from app.tests.test_analysis_input_contract_v3 import _input
from app.tests.test_governed_sales_analysis import _coordinator
from app.tests.test_governed_sales_delivery import _request
from app.tests.test_report_snapshot_v4_projection import _v4


def _closed(monkeypatch, *, year=2024, adaptive_delivery=True, **updates):
    analysis_input = _input(monkeypatch, year=year, **updates)
    coordinator, _ = _coordinator()
    output = coordinator.analyze(
        analysis_input,
        produced_at=analysis_input.handoff_at,
        monthly_summary=True,
        adaptive_delivery=adaptive_delivery,
    )
    bundle = analysis_input.evidence
    catalog = EvidenceCitationCatalogV3.create(
        catalog_id="catalog:delivery-multi-source",
        bundle_ref=bundle.to_ref(),
        bundle=bundle,
        citations=tuple(
            EvidenceSafeCitationV2(
                citation_id=f"citation:{item.evidence_id}",
                evidence_id=item.evidence_id,
                source_label_key="sales_order_analytics",
            )
            for item in bundle.items
        ),
    )
    inventory = DeliveryContentInventoryV2.from_sources(
        snapshot=output.verified_snapshot,
        analysis_output=output,
        citation_catalog=catalog,
    )
    DeliveryPlanRequestV2(
        idempotency_key="multi-source-validated",
        analysis_output=output,
        analysis_output_ref=output.to_ref(),
        delivery_request=_request(output),
        citation_catalog=catalog,
        content_inventory=inventory,
    )
    request = _request(output).model_copy(update={"surface": "chat"})
    result, answer, report = GovernedSalesDeliveryCoordinator(compose_chat=True).deliver(
        output,
        delivery_request=request,
        citation_catalog=catalog,
        analysis_directive=analysis_input.directive,
        frozen_at=output.produced_at,
    )
    assert result.plan is not None and answer is not None and report is not None, (
        result.reason_codes
    )
    assert ReportSnapshotV2.model_validate_json(report.model_dump_json()) == report
    return output, catalog, result.plan, answer


def test_existing_delivery_answer_and_history_keep_the_same_verified_source(monkeypatch):
    output, catalog, plan, answer = _closed(monkeypatch)
    assert answer.citations == catalog.citations
    assert plan.content_inventory.evidence_bundle_ref == catalog.bundle_ref
    assert len(answer.citations) == 12
    assert answer.delivery_plan_ref == plan.to_ref()
    assert plan.analysis_output_ref == output.to_ref()
    assert AnswerViewModelV2.model_validate_json(answer.model_dump_json()) == answer


def test_alias_is_not_a_second_chart_or_citation_fact(monkeypatch):
    output, catalog, _, answer = _closed(
        monkeypatch, windows=((1, 13), (10, 11)), alias_warning=True
    )
    assert len(output.verified_snapshot.analysis_input.evidence.original_items) == 13
    assert len(catalog.citations) == len(answer.citations) == 12
    assert any("ALIAS_SOURCE_WARNING" in item.code for item in output.limitations)


def test_delivery_cannot_pair_a_valid_snapshot_with_another_valid_catalog(monkeypatch):
    output, _, _, _ = _closed(monkeypatch)
    _, other, _, _ = _closed(monkeypatch, windows=((1, 13), (10, 11)))
    with pytest.raises(ValueError, match="Catalog"):
        DeliveryContentInventoryV2.from_sources(
            snapshot=output.verified_snapshot,
            analysis_output=output,
            citation_catalog=other,
        )


def test_direct_delivery_request_rejects_catalog_swap_even_with_matching_inventory_ref(monkeypatch):
    output, _, plan, _ = _closed(monkeypatch)
    other_output, other, other_plan, _ = _closed(monkeypatch, windows=((1, 13), (10, 11)))
    assert other_output.to_ref() != output.to_ref()
    forged_inventory = plan.content_inventory.model_copy(
        update={"evidence_bundle_ref": other.bundle_ref}
    )
    with pytest.raises(ValueError, match="Catalog"):
        DeliveryPlanRequestV2(
            idempotency_key="wrong-catalog",
            analysis_output=output,
            analysis_output_ref=output.to_ref(),
            delivery_request=_request(output),
            citation_catalog=other,
            content_inventory=forged_inventory,
        )


def _report(monkeypatch, *, output_shapes=("answer", "table", "chart")):
    output, catalog, plan, _ = _closed(monkeypatch, output_shapes=output_shapes)
    original, _, _, _ = _v4()
    timezone = ZoneInfo("Asia/Shanghai")
    period = ReportingPeriodV4(
        granularity="month",
        period_mode="exact",
        period_label="2024",
        timezone="Asia/Shanghai",
        primary_window=ReportingWindowV4(
            start_at=datetime(2024, 1, 1, tzinfo=timezone),
            end_at_exclusive=datetime(2025, 1, 1, tzinfo=timezone),
        ),
    )
    directive = output.verified_snapshot.analysis_input.directive
    presentation = build_report_presentation_v4(
        reporting_period=period,
        metric_definition_versions=directive.metric_refs,
        dimension_definition_versions=directive.dimension_refs,
        analysis_outputs=(output,),
        citation_catalogs=(catalog,),
        delivery_plans=(plan,),
    )
    values = original.model_dump(exclude={"schema_version", "content_hash"}) | dict(
        report_snapshot_id="report:multi-source",
        reporting_period=period,
        effective_settings=EffectiveReportSettingsV4(
            locale=plan.locale, timezone=plan.timezone, currency="CNY"
        ),
        presentation_snapshot=presentation,
        request_ref=output.request_ref,
        runtime_ref=output.runtime_ref,
        creator_provenance=CreatorProvenanceV3(
            actor_ref=output.request_ref.actor_id,
            role_id="owner",
            role_version="role.v1",
            authorization_ref=output.scope_grant_ref,
            created_at=output.produced_at,
        ),
        analysis_output_refs=(output.to_ref(),),
        verified_analysis_snapshot_refs=(output.verified_snapshot_ref,),
        citation_catalog_refs=(catalog.to_ref(),),
        delivery_plan_refs=(plan.to_ref(),),
        metric_definition_versions=directive.metric_refs,
        dimension_definition_versions=directive.dimension_refs,
        data_profile_refs=output.runtime_ref.runtime_data_profile_refs,
        source_binding_versions=output.runtime_ref.source_binding_versions,
        limitations=output.limitations,
        quality="limited" if output.limitations else "complete",
        data_as_of=output.data_as_of,
        frozen_at=output.produced_at,
    )
    return ReportSnapshotV4.freeze(**values), output, catalog, plan


def test_existing_report_v4_projection_and_restore_share_one_verified_snapshot(monkeypatch):
    report, output, catalog, plan = _report(monkeypatch)
    projector = ReportSnapshotV4RenderModelBuilder()
    rendered = projector.build(
        report, analysis_outputs=(output,), citation_catalogs=(catalog,), delivery_plans=(plan,)
    )
    assert rendered == projector.restore(report)
    assert report.citation_catalog_refs == (catalog.to_ref(),)
    assert ReportSnapshotV4.model_validate_json(report.model_dump_json()) == report


def test_report_projection_rejects_cross_source_catalog(monkeypatch):
    report, output, _, plan = _report(monkeypatch)
    _, wrong, _, _ = _closed(monkeypatch, windows=((1, 13), (10, 11)))
    with pytest.raises(ValueError, match="Catalog"):
        ReportSnapshotV4RenderModelBuilder().build(
            report,
            analysis_outputs=(output,),
            citation_catalogs=(wrong,),
            delivery_plans=(plan,),
        )


def test_old_report_wrapper_rejects_mixed_input_and_catalog_versions():
    from app.tests.test_report_snapshot_contract_v2 import _freeze

    payload = _freeze().model_dump()
    payload["analysis_input_ref"]["artifact_schema_version"] = "analysis-input.v3"
    with pytest.raises(ValueError, match="matching Analysis Input"):
        ReportSnapshotV2.model_validate(payload)
