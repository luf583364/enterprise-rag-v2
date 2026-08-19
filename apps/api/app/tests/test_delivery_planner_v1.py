from datetime import timedelta

import pytest

from app.application.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.application.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.delivery_shadow_v1 import DeliveryShadowV1
from app.domain.agent_run.analysis_output import (
    VerifiedDataCellV1,
    VerifiedDataColumnV1,
    VerifiedDataRowV1,
    VerifiedDataViewV1,
)
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.claims import (
    CalculationLineageV2,
    ClaimScopeV2,
    EvidenceReferenceV2,
    VerifiedAnalysisSnapshotV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.delivery_ports import (
    AnalysisOutputAdapterPort,
    DeliveryPlannerPort,
    ServerCitationCatalogV1,
)
from app.domain.agent_run.delivery_v1 import (
    CitationCatalogItemV1,
    CitationCatalogV1,
    DeliveryPlanRequestV1,
    DeliveryRequestV1,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.observability.sink import NullSink
from app.tests.test_analysis_handoff_contract_v2 import _accepted_result_v2


def _delivery_case(
    kind: str = "rag",
    *,
    surface: str = "chat",
    chartable: bool = True,
):
    handoff = _accepted_result_v2()
    assert handoff.analysis_input is not None
    bundle = handoff.analysis_input.evidence
    evidence = bundle.items[0]
    evidence_ref = EvidenceReferenceV2(
        evidence_id=evidence.evidence_id,
        evidence_hash=evidence.evidence_hash,
        requirement_id=evidence.candidate.requirement_binding.requirement_id,
    )
    produced_at = handoff.decision.decided_at + timedelta(seconds=1)
    calculations = ()
    claim = VerifiedClaimV2(
        claim_id="claim-1",
        statement_kind="fact",
        text="经验证的业务事实。",
        scope=ClaimScopeV2(subject_refs=("subject-1",), data_as_of=produced_at),
        evidence_refs=(evidence_ref,),
    )
    views = ()
    if kind == "db":
        views = (_record_view(evidence.evidence_id),)
    elif kind == "analytics":
        calculations = (
            CalculationLineageV2(
                calculation_id="calculation-1",
                formula_id="metric.value.v1",
                input_evidence_ids=(evidence.evidence_id,),
                result=100,
                unit="CNY",
            ),
            CalculationLineageV2(
                calculation_id="calculation-2",
                formula_id="metric.value.v1",
                input_evidence_ids=(evidence.evidence_id,),
                result=120,
                unit="CNY",
            ),
        )
        claim = VerifiedClaimV2(
            claim_id="claim-1",
            statement_kind="calculation",
            text="经验证的指标为 100 CNY。",
            scope=ClaimScopeV2(subject_refs=("subject-1",), data_as_of=produced_at),
            evidence_refs=(evidence_ref,),
            calculation_ref="calculation-1",
        )
        views = (_metric_view(evidence.evidence_id, chartable=chartable),)

    snapshot = VerifiedAnalysisSnapshotV2.create(
        verified_snapshot_id=f"verified-snapshot-{kind}",
        request_ref=handoff.decision.request_ref,
        plan_ref=handoff.decision.plan_ref,
        evidence_bundle_ref=handoff.decision.evidence_bundle_ref,
        sufficiency_decision_ref=handoff.decision.sufficiency_decision_ref,
        directive_id=handoff.decision.directive_ref.directive_id,
        verified_claims=(claim,),
        calculations=calculations,
        evidence_refs=(evidence_ref,),
        data_as_of=produced_at,
    )
    snapshot_result = AnalysisSnapshotBuildResultV2(
        build_result_id=f"snapshot-build-{kind}",
        verification_result_ref=ArtifactRef(
            artifact_id="verification-1",
            revision=1,
            artifact_hash="a" * 64,
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    adapter = AnalysisOutputAdapterV1()
    output = adapter.adapt(
        handoff,
        snapshot_result,
        verified_data_views=views,
        produced_at=produced_at,
    )
    catalog = CitationCatalogV1(
        evidence_bundle_ref=snapshot.evidence_bundle_ref,
        items=(
            CitationCatalogItemV1(
                evidence_id=evidence.evidence_id,
                citation_id="citation-1",
                source_type="db_row" if kind == "db" else "chunk",
                file_id=None if kind == "db" else "file-1",
                file_name=None if kind == "db" else "source.md",
                table_id="sales-order" if kind == "db" else None,
                source_span="row:1" if kind == "db" else "lines:1-5",
                preview_text="经治理的证据摘要。",
            ),
        ),
    )
    delivery_surface = "report_preview" if surface == "report" else surface
    delivery_request = DeliveryRequestV1(
        delivery_request_id=f"delivery-request-{kind}-{delivery_surface}",
        request_ref=output.request_ref,
        surface=delivery_surface,
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        max_inline_rows=50,
        max_inline_blocks=16,
        requested_at=produced_at + timedelta(seconds=1),
    )
    request = DeliveryPlanRequestV1(
        idempotency_key=f"delivery-{kind}-{delivery_surface}",
        analysis_output=output,
        analysis_output_ref=output.to_ref(),
        delivery_request=delivery_request,
        citation_catalog=catalog,
    )
    result = DeterministicDeliveryPlannerV1().plan(request, snapshot)
    return handoff, snapshot, output, catalog, request, result


def _record_view(evidence_id: str) -> VerifiedDataViewV1:
    return VerifiedDataViewV1.create(
        data_view_id="order-view",
        kind="record_set",
        title_key="delivery.order_details",
        subject_refs=("order-1",),
        columns=(
            VerifiedDataColumnV1(
                column_id="order-id",
                semantic_field_id="sales.order_id",
                label_key="field.order_id",
                value_type="string",
                sensitivity="internal",
            ),
            VerifiedDataColumnV1(
                column_id="amount",
                semantic_field_id="sales.amount",
                label_key="field.amount",
                value_type="currency",
                unit="CNY",
                sensitivity="internal",
            ),
        ),
        rows=(
            VerifiedDataRowV1(
                row_id="order-row-1",
                subject_ref="order-1",
                cells=(
                    VerifiedDataCellV1(
                        column_id="order-id",
                        value="RD3601803140042",
                        status="supported",
                        evidence_ids=(evidence_id,),
                    ),
                    VerifiedDataCellV1(
                        column_id="amount",
                        value=100,
                        status="supported",
                        evidence_ids=(evidence_id,),
                    ),
                ),
            ),
        ),
    )


def _metric_view(evidence_id: str, *, chartable: bool) -> VerifiedDataViewV1:
    columns = []
    if chartable:
        columns.append(
            VerifiedDataColumnV1(
                column_id="period",
                semantic_field_id="analytics.period",
                label_key="field.period",
                value_type="string",
                sensitivity="internal",
            )
        )
    columns.append(
        VerifiedDataColumnV1(
            column_id="value",
            semantic_field_id="analytics.value",
            label_key="field.value",
            value_type="currency",
            unit="CNY",
            sensitivity="internal",
        )
    )
    rows = []
    for index, value in enumerate((100, 120), start=1):
        cells = []
        if chartable:
            cells.append(
                VerifiedDataCellV1(
                    column_id="period",
                    value=f"2026-Q{index}",
                    status="supported",
                    evidence_ids=(evidence_id,),
                )
            )
        cells.append(
            VerifiedDataCellV1(
                column_id="value",
                value=value,
                status="supported",
                evidence_ids=(evidence_id,),
                calculation_id=f"calculation-{index}",
            )
        )
        rows.append(
            VerifiedDataRowV1(
                row_id=f"metric-row-{index}",
                subject_ref=f"period-{index}",
                cells=tuple(cells),
            )
        )
    return VerifiedDataViewV1.create(
        data_view_id="metric-view",
        kind="metric_set",
        title_key="delivery.metrics",
        subject_refs=("period-1", "period-2"),
        columns=tuple(columns),
        rows=tuple(rows),
        source_calculation_ids=("calculation-1", "calculation-2"),
    )


def test_ports_are_replaceable_and_planning_is_deterministic() -> None:
    adapter = AnalysisOutputAdapterV1()
    planner = DeterministicDeliveryPlannerV1()
    assert isinstance(adapter, AnalysisOutputAdapterPort)
    assert isinstance(planner, DeliveryPlannerPort)

    *_, request, first = _delivery_case()
    second = planner.plan(request, _delivery_case()[1])
    assert first == second
    assert first.plan is not None
    assert first.plan.content_hash == second.plan.content_hash


@pytest.mark.parametrize(
    ("kind", "surface", "expected_outcome", "expected_sections"),
    [
        ("rag", "chat", "planned", {"summary", "key_findings", "citations"}),
        ("db", "chat", "planned", {"summary", "data_table", "citations"}),
        (
            "analytics",
            "chat",
            "planned",
            {"summary", "metric_grid", "chart", "data_table", "citations"},
        ),
        (
            "rag",
            "report",
            "planned_degraded",
            {"summary", "key_findings", "citations", "artifact", "actions"},
        ),
    ],
)
def test_planner_covers_supported_delivery_shapes(
    kind: str,
    surface: str,
    expected_outcome: str,
    expected_sections: set[str],
) -> None:
    *_, result = _delivery_case(kind, surface=surface)
    assert result.outcome == expected_outcome
    assert result.plan is not None
    assert {section.kind for section in result.plan.sections} == expected_sections


def test_optional_chart_degrades_without_removing_the_accessible_table() -> None:
    *_, result = _delivery_case("analytics", chartable=False)
    assert result.outcome == "planned_degraded"
    assert result.plan is not None
    kinds = {section.kind for section in result.plan.sections}
    assert "chart" not in kinds
    assert {"metric_grid", "data_table"} <= kinds
    assert "DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE" in result.reason_codes


def test_snapshot_or_citation_closure_failure_is_typed_refusal() -> None:
    _, snapshot, _, catalog, request, _ = _delivery_case()
    planner = DeterministicDeliveryPlannerV1()

    changed_snapshot = snapshot.model_copy(update={"verified_snapshot_id": "different-snapshot"})
    mismatch = planner.plan(request, changed_snapshot)
    assert mismatch.outcome == "refused"
    assert mismatch.reason_codes == ("DELIVERY_VERIFIED_SNAPSHOT_REF_HASH_MISMATCH",)

    empty_catalog = CitationCatalogV1(
        evidence_bundle_ref=catalog.evidence_bundle_ref,
        items=(),
    )
    missing_citation = planner.plan(
        request.model_copy(update={"citation_catalog": empty_catalog}),
        snapshot,
    )
    assert missing_citation.outcome == "refused"
    assert missing_citation.reason_codes == ("DELIVERY_CITATION_EVIDENCE_NOT_CLOSED",)


def test_adapter_rejects_data_view_with_undeclared_evidence() -> None:
    handoff, snapshot, _, _, _, _ = _delivery_case()
    bad_view = _record_view("undeclared-evidence")
    snapshot_result = AnalysisSnapshotBuildResultV2(
        build_result_id="snapshot-build-invalid-view",
        verification_result_ref=ArtifactRef(
            artifact_id="verification-1",
            revision=1,
            artifact_hash="a" * 64,
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )

    with pytest.raises(ValueError, match="undeclared Evidence"):
        AnalysisOutputAdapterV1().adapt(
            handoff,
            snapshot_result,
            verified_data_views=(bad_view,),
            produced_at=handoff.decision.decided_at + timedelta(seconds=1),
        )


def test_delivery_shadow_supports_governed_and_legacy_consumers() -> None:
    handoff, snapshot, *_ = _delivery_case()
    observed_at = handoff.decision.decided_at + timedelta(seconds=1)
    snapshot_result = AnalysisSnapshotBuildResultV2(
        build_result_id="snapshot-build-delivery-consumer",
        verification_result_ref=ArtifactRef(
            artifact_id="verification-delivery-consumer",
            revision=1,
            artifact_hash="f" * 64,
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    evidence = handoff.analysis_input.evidence
    legacy_views = []
    governed_publications: list[tuple[object, ServerCitationCatalogV1]] = []
    shadow = DeliveryShadowV1(observability_sink=NullSink())

    legacy = shadow.observe_best_effort(
        evidence=evidence,
        handoff=handoff,
        snapshot_result=snapshot_result,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=observed_at,
        view_model_consumer=lambda view: legacy_views.append(view),
    )
    governed = shadow.observe_best_effort(
        evidence=evidence,
        handoff=handoff,
        snapshot_result=snapshot_result,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=observed_at,
        server_catalog_consumer=lambda view, catalog: governed_publications.append((view, catalog)),
    )
    mutated = shadow.observe_best_effort(
        evidence=evidence,
        handoff=handoff,
        snapshot_result=snapshot_result,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=observed_at,
        server_catalog_consumer=lambda view, _catalog: view.model_copy(update={"citations": ()}),
    )

    assert legacy.outcome == "projected"
    assert governed.outcome == "projected"
    assert mutated.outcome == "failed"
    assert len(legacy_views) == 1
    assert len(governed_publications) == 1
    view, server_catalog = governed_publications[0]
    assert view == legacy_views[0]
    assert tuple(item.evidence_id for item in view.citations) == tuple(
        entry.citation.evidence_id for entry in server_catalog.entries
    )
    assert all("knowledge_base_lineage" not in item.model_dump() for item in view.citations)
