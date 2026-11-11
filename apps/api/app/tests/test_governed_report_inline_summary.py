from __future__ import annotations

from app.application.orchestration.governed_analytics_chat_primary import (
    _answer_with_report_artifact,
)
from app.application.delivery.governed_sales_delivery import _report_request_lineage_matches
from app.domain.query_routing.analysis_directive_v2 import MetricRefV2
from app.domain.reporting.snapshot_v3 import CreatorProvenanceV3
from app.domain.reporting.snapshot_v4 import (
    ReportPresentationKpiV4,
    ReportPresentationSnapshotV4,
    ReportSnapshotRequestAssociationV1,
    ReportSnapshotV4,
)
from app.tests.test_answer_view_model_contract_v2 import _answer
from app.tests.test_report_snapshot_contract_v4 import _values


def test_v4_sales_report_renders_all_three_snapshot_kpis_inline() -> None:
    snapshot, output, catalog, _, plan, _, answer = _answer()
    values = _values()
    presentation = values["presentation_snapshot"]
    frozen_at = output.produced_at
    kpis = tuple(
        ReportPresentationKpiV4(
            metric_id=metric_id,
            label=label,
            raw_decimal_string=value,
            display_value=value,
            unit=unit,
        )
        for metric_id, label, value, unit in (
            ("sales_order_count", "销售订单数", "76", "count"),
            ("sales_amount_total", "销售总额", "45508950", "CNY"),
            ("sales_actual_payable_total", "实际应付总额", "45508950", "CNY"),
        )
    )
    values.update(
        request_ref=output.request_ref,
        runtime_ref=output.runtime_ref,
        analysis_output_refs=(output.to_ref(),),
        verified_analysis_snapshot_refs=(snapshot.to_ref(),),
        citation_catalog_refs=(catalog.to_ref(),),
        delivery_plan_refs=(plan.to_ref(),),
        metric_definition_versions=tuple(
            MetricRefV2(metric_id=item.metric_id, definition_version="v1") for item in kpis
        ),
        data_profile_refs=output.runtime_ref.runtime_data_profile_refs,
        source_binding_versions=output.runtime_ref.source_binding_versions,
        frozen_at=frozen_at,
        presentation_snapshot=ReportPresentationSnapshotV4(
            narratives=presentation.narratives,
            kpis=kpis,
            tables=presentation.tables,
            citation_ids=presentation.citation_ids,
        ),
        creator_provenance=CreatorProvenanceV3(
            actor_ref=output.request_ref.actor_id,
            role_id="analyst",
            role_version="role.v1",
            authorization_ref=output.scope_grant_ref,
            created_at=frozen_at,
        ),
    )
    report = ReportSnapshotV4.freeze(**values)

    rendered = _answer_with_report_artifact(
        answer=answer,
        delivery_plan=plan,
        analysis_output=output,
        citation_catalog=catalog,
        report=report,
    )

    assert rendered.report_summary is not None
    assert rendered.report_summary.snapshot_ref == report.to_ref()
    assert tuple(item.metric_id for item in rendered.report_summary.kpis) == tuple(
        item.metric_id for item in kpis
    )
    assert tuple(item.display_value for item in rendered.report_summary.kpis) == (
        "76",
        "45508950",
        "45508950",
    )
    assert "REPORT_ALL_CORE_KPIS_INLINE" in rendered.reason_codes
    assert "REPORT_THREE_KPI_INLINE_AWAITING_REPORT_LEVEL_DELIVERY_CONTRACT" not in (
        rendered.reason_codes
    )


def test_cross_request_inline_requires_exact_typed_snapshot_association() -> None:
    _, output, _, _, _, _, _ = _answer()
    report, *_ = _v4_report(output)
    current = output.request_ref.model_copy(
        update={
            "request_id": "request-reused",
            "trace_id": "request-reused",
            "agent_run_id": "agent-run-reused",
        }
    )
    association = ReportSnapshotRequestAssociationV1(
        request_id=current.request_id,
        actor_id=current.actor_id,
        report_snapshot_ref=report.to_ref(),
        associated_at=report.frozen_at,
    )

    assert _report_request_lineage_matches(report, current, association)
    assert not _report_request_lineage_matches(
        report,
        current,
        association.model_copy(update={"actor_id": "other-actor"}),
    )


def _v4_report(output):
    values = _values()
    values.update(
        request_ref=output.request_ref,
        runtime_ref=output.runtime_ref,
        data_profile_refs=output.runtime_ref.runtime_data_profile_refs,
        source_binding_versions=output.runtime_ref.source_binding_versions,
        frozen_at=output.produced_at,
        creator_provenance=CreatorProvenanceV3(
            actor_ref=output.request_ref.actor_id,
            role_id="analyst",
            role_version="role.v1",
            authorization_ref=output.scope_grant_ref,
            created_at=output.produced_at,
        ),
    )
    return (ReportSnapshotV4.freeze(**values),)
