from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.application.analysis.governed_sales_analysis import with_period_sum_calculation
from app.application.delivery.governed_sales_delivery import project_governed_answer_blocks_v2
from app.domain.agent_run.analysis_output import AnalysisLimitationV1
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.answer_view_model_v2 import (
    AnswerViewModelV2,
    MetricGridBlockV2,
)
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.delivery_v2 import DeliveryContentInventoryV2, DeliveryPlanV2
from app.domain.agent_run.evidence_v2 import (
    EvidenceCitationCatalogV2,
    EvidenceSafeCitationV2,
)
from app.tests.test_verified_analysis_snapshot_v3 import _snapshot_values


def _case():
    base = VerifiedAnalysisSnapshotV3.create(**_snapshot_values())
    snapshot = with_period_sum_calculation(base, metric_id="sales_order_count")
    evidence_ids = snapshot.calculations[0].input_evidence_ids
    limitation = AnalysisLimitationV1(
        limitation_id="limitation-partial-evidence",
        code="PARTIAL_EVIDENCE",
        message="PARTIAL_EVIDENCE",
        severity="warning",
        evidence_ids=evidence_ids,
    )
    output = AnalysisOutputEnvelopeV2.create_from_verified_snapshot(
        verified_snapshot=snapshot,
        analysis_output_id="analysis-output-period-sum",
        outcome="deliverable_with_limitations",
        limitations=(limitation,),
        reason_codes=("ANALYSIS_PERIOD_SUM_VERIFIED",),
        produced_at=snapshot.analysis_input.handoff_at,
    )
    bundle = snapshot.analysis_input.evidence
    catalog = EvidenceCitationCatalogV2.create(
        catalog_id="citation-catalog-period-sum",
        bundle_ref=bundle.to_ref(),
        bundle=bundle,
        citations=tuple(
            EvidenceSafeCitationV2(
                citation_id=f"citation-{item.evidence_id}",
                evidence_id=item.evidence_id,
                source_label_key="sales_order_analytics",
            )
            for item in bundle.items
        ),
    )
    request = DeliveryRequestV1(
        delivery_request_id="delivery-request-period-sum",
        request_ref=output.request_ref,
        surface="report_preview",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        requested_at=output.produced_at,
    )
    return snapshot, output, catalog, request


def test_period_sum_lineage_and_answer_projection_preserve_exact_decimal() -> None:
    snapshot, output, catalog, request = _case()
    calculation = snapshot.calculations[0]

    assert calculation.calculation_kind == "period_sum"
    assert calculation.result_decimal == Decimal("2")
    assert calculation.input_observation_kind == "source_fact"
    assert len(calculation.input_evidence_ids) == len(calculation.input_observation_refs) == 1
    assert len(calculation.input_observation_hashes) == 1

    sections, blocks, degraded = project_governed_answer_blocks_v2(
        output,
        delivery_request=request,
        citation_catalog=catalog,
    )
    assert degraded == ()
    assert {item.kind for item in blocks} <= {
        "metric_grid",
        "data_table",
        "chart",
        "limitations",
        "citations",
    }
    grid = next(item for item in blocks if isinstance(item, MetricGridBlockV2))
    metric = grid.items[0]
    assert metric.value is calculation.result_decimal
    assert metric.formatted_value == "2 count"
    assert metric.evidence_ids == calculation.input_evidence_ids

    inventory = DeliveryContentInventoryV2.from_sources(
        snapshot=snapshot,
        analysis_output=output,
        citation_catalog=catalog,
    )
    plan = DeliveryPlanV2.create(
        delivery_plan_id="delivery-plan-period-sum",
        analysis_output_ref=output.to_ref(),
        analysis_output_hash=output.content_hash,
        request_ref=output.request_ref,
        content_inventory=inventory,
        surface=request.surface,
        format=request.format,
        detail_level=request.detail_level,
        locale=request.locale,
        timezone=request.timezone,
        sections=sections,
        citation_ids=inventory.citation_ids,
        created_at=request.requested_at,
    )
    answer = AnswerViewModelV2.create_from_plan(
        view_model_id="answer-view-period-sum",
        delivery_plan=plan,
        content_inventory=inventory,
        analysis_output=output,
        verified_snapshot=snapshot,
        citation_catalog=catalog,
        status="partial",
        blocks=blocks,
        reason_codes=("DELIVERY_ANALYSIS_OUTPUT_LIMITED",),
        created_at=request.requested_at,
    )
    restored = AnswerViewModelV2.model_validate(answer.model_dump(mode="json"))
    restored_grid = next(item for item in restored.blocks if isinstance(item, MetricGridBlockV2))
    assert type(restored_grid.items[0].value) is Decimal
    assert restored_grid.items[0].value == Decimal("2")


def test_period_sum_snapshot_rejects_tampered_result() -> None:
    snapshot, *_ = _case()
    forged = snapshot.calculations[0].model_copy(update={"result_decimal": Decimal("2.1")})
    values = snapshot.model_dump(
        mode="python",
        round_trip=True,
        exclude={"schema_version", "content_hash", "calculations"},
    )
    with pytest.raises(ValidationError, match="exact Decimal observation sum"):
        VerifiedAnalysisSnapshotV3.create(**values, calculations=(forged,))


def test_period_sum_identity_is_deterministic() -> None:
    first, *_ = _case()
    second, *_ = _case()
    assert first.calculations == second.calculations
    assert first.content_hash == second.content_hash
