from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.agent_run.analysis_output import AnalysisLimitationV1, VerifiedDataColumnV1
from app.domain.agent_run.analysis_output_v2 import (
    VerifiedDataCellV2,
    VerifiedDataRowV2,
    VerifiedDataViewV2,
)
from app.domain.agent_run.answer_view_model import (
    AnswerViewModelV1,
    DataTableColumnV1,
    FindingItemV1,
    KeyFindingsBlockV1,
    SummaryBlockV1,
)
from app.domain.agent_run.answer_view_model_v2 import (
    ANSWER_VIEW_MODEL_V2,
    AnswerViewModelV2,
    AnswerViewRefV2,
    ChartBlockV2,
    ChartSeriesV2,
    DataTableBlockV2,
    DataTableCellV2,
    DataTableRowV2,
    MetricGridBlockV2,
    MetricItemV2,
)
from app.domain.agent_run.claims import VerifiedClaimV2
from app.domain.agent_run.claims_v3 import (
    CalculationLineageV3,
    VerifiedAnalysisSnapshotV3,
)
from app.domain.agent_run.delivery_v1 import (
    ContentBindingV1,
    ChartOptionsV1,
    DataTableOptionsV1,
    DeliverySectionSpecV1,
    KeyFindingsOptionsV1,
    MetricGridOptionsV1,
)
from app.domain.agent_run.delivery_v2 import (
    DELIVERY_PLAN_V2,
    DeliveryContentInventoryV2,
    DeliveryPlanV2,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_answer_view_model_contract_v1 import _view as _view_v1
from app.tests.test_analysis_output_contract_v2 import _output
from app.tests.test_delivery_contract_v2 import _case


def _answer():
    snapshot, output, catalog, inventory, _, plan = _case()
    section = plan.sections[0]
    block = SummaryBlockV1(
        block_id=section.section_id,
        label="销售分析摘要",
        order=section.order,
        binding=section.binding,
        body="已按批准口径生成分析结果。",
    )
    answer = AnswerViewModelV2.create_from_plan(
        view_model_id="answer-view-sales-v2",
        revision=2,
        delivery_plan=plan,
        content_inventory=inventory,
        analysis_output=output,
        verified_snapshot=snapshot,
        citation_catalog=catalog,
        status="ready",
        blocks=(block,),
        reason_codes=("DELIVERY_READY",),
        created_at=plan.created_at,
    )
    return snapshot, output, catalog, inventory, plan, block, answer


def _replan(
    plan: DeliveryPlanV2,
    inventory: DeliveryContentInventoryV2,
    *sections: DeliverySectionSpecV1,
) -> DeliveryPlanV2:
    return DeliveryPlanV2.create(
        **{
            **plan.model_dump(
                exclude={
                    "schema_version",
                    "content_hash",
                    "content_inventory",
                    "sections",
                }
            ),
            "content_inventory": inventory,
            "sections": sections,
        }
    )


def _create_answer(
    *,
    snapshot: VerifiedAnalysisSnapshotV3,
    output,
    catalog,
    inventory: DeliveryContentInventoryV2,
    plan: DeliveryPlanV2,
    block,
) -> AnswerViewModelV2:
    blocks = block if isinstance(block, tuple) else (block,)
    return AnswerViewModelV2.create_from_plan(
        view_model_id="answer-view-closed-v2",
        delivery_plan=plan,
        content_inventory=inventory,
        analysis_output=output,
        verified_snapshot=snapshot,
        citation_catalog=catalog,
        status="ready",
        blocks=blocks,
        reason_codes=("DELIVERY_READY",),
        created_at=plan.created_at,
    )


def test_v2_derives_plan_ref_order_locale_timezone_data_as_of_and_citations() -> None:
    _, output, catalog, inventory, plan, block, answer = _answer()

    assert answer.delivery_plan_ref == plan.to_ref()
    assert answer.delivery_plan_ref.artifact_schema_version == DELIVERY_PLAN_V2
    assert answer.request_id == plan.request_ref.request_id == answer.trace_id
    assert answer.locale == plan.locale
    assert answer.timezone == plan.timezone
    assert answer.data_as_of == output.data_as_of
    assert answer.blocks == (block,)
    assert tuple(item.citation_id for item in answer.citations) == plan.citation_ids
    assert tuple(item.evidence_id for item in answer.citations) == inventory.evidence_ids
    assert len(answer.citations) == len(catalog.citations)


def test_v2_round_trips_and_has_revision_content_hash_and_explicit_ref() -> None:
    *_, answer = _answer()
    restored = AnswerViewModelV2.model_validate(answer.model_dump(mode="json"))

    assert restored == answer
    assert restored.schema_version == ANSWER_VIEW_MODEL_V2
    assert restored.revision == 2
    assert restored.to_ref() == AnswerViewRefV2(
        artifact_id=restored.view_model_id,
        artifact_schema_version=ANSWER_VIEW_MODEL_V2,
        revision=restored.revision,
        artifact_hash=restored.content_hash,
    )

    tampered = answer.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="v2 content hash mismatch"):
        AnswerViewModelV2.model_validate(tampered)


def _pre_summary_payload(answer):
    payload = answer.model_dump(mode="json", round_trip=True)
    payload.pop("report_summary")
    payload["content_hash"] = canonical_sha256(
        {
            key: value
            for key, value in payload.items()
            if key not in {"schema_version", "content_hash"}
        }
    )
    return payload


def test_v2_pre_summary_payload_preserves_exact_shape_and_original_hash() -> None:
    *_, answer = _answer()
    payload = _pre_summary_payload(answer)

    restored = AnswerViewModelV2.model_validate(payload)

    assert restored.report_summary is None
    assert restored.model_dump(mode="json", round_trip=True) == payload
    assert AnswerViewModelV2.model_validate_json(restored.model_dump_json()) == restored
    assert restored.to_ref().artifact_hash == payload["content_hash"]
    assert "report_summary" in answer.model_dump(mode="json")
    assert answer.model_dump(mode="json")["report_summary"] is None


@pytest.mark.parametrize(
    "fault",
    ["insert_null", "delete_current_null", "unknown", "nested_unknown", "body", "reference"],
)
def test_v2_pre_summary_compatibility_does_not_accept_tampering(fault) -> None:
    *_, answer = _answer()
    payload = _pre_summary_payload(answer)
    if fault == "insert_null":
        payload["report_summary"] = None
    elif fault == "delete_current_null":
        payload = answer.model_dump(mode="json")
        payload.pop("report_summary")
    elif fault == "unknown":
        payload["unrecognized"] = None
        payload["content_hash"] = canonical_sha256(
            {
                key: value
                for key, value in payload.items()
                if key not in {"schema_version", "content_hash"}
            }
        )
    elif fault == "nested_unknown":
        payload["blocks"][0]["unrecognized"] = None
    elif fault == "body":
        payload["blocks"][0]["body"] = "被篡改的合成内容。"
    else:
        payload["delivery_plan_ref"]["artifact_hash"] = "0" * 64
    with pytest.raises(ValidationError):
        AnswerViewModelV2.model_validate(payload)


@pytest.mark.parametrize(
    "fault", [None, "delete", "replace_null", "period", "unknown", "legacy_hash"]
)
def test_v2_nonnull_report_summary_remains_hash_bound(fault) -> None:
    from app.application.orchestration.governed_analytics_chat_primary import (
        _answer_with_report_artifact,
    )
    from app.tests.test_governed_report_inline_summary import _v4_report

    _, output, catalog, _, plan, _, answer = _answer()
    (report,) = _v4_report(output)
    view = _answer_with_report_artifact(
        answer=answer,
        delivery_plan=plan,
        analysis_output=output,
        citation_catalog=catalog,
        report=report,
    )
    payload = view.model_dump(mode="json")
    assert payload["report_summary"] is not None
    if fault is None:
        assert AnswerViewModelV2.model_validate(payload).model_dump(mode="json") == payload
        return
    if fault == "delete":
        payload.pop("report_summary")
    elif fault == "replace_null":
        payload["report_summary"] = None
    elif fault == "period":
        payload["report_summary"]["period_label"] = "被篡改的合成期间"
    elif fault == "legacy_hash":
        payload["content_hash"] = _pre_summary_payload(answer)["content_hash"]
    else:
        payload["report_summary"]["unrecognized"] = None
    with pytest.raises(ValidationError):
        AnswerViewModelV2.model_validate(payload)


def test_v2_constructor_rejects_inventory_or_plan_section_divergence() -> None:
    snapshot, output, catalog, inventory, plan, block, _ = _answer()
    wrong_inventory = inventory.model_copy(update={"claim_ids": ("claim-invented",)})
    with pytest.raises(ValueError, match="inventory must match"):
        AnswerViewModelV2.create_from_plan(
            view_model_id="answer-view-wrong-inventory",
            delivery_plan=plan,
            content_inventory=wrong_inventory,
            analysis_output=output,
            verified_snapshot=snapshot,
            citation_catalog=catalog,
            status="ready",
            blocks=(block,),
            reason_codes=("DELIVERY_READY",),
            created_at=plan.created_at,
        )

    invented = block.model_copy(
        update={"binding": block.binding.model_copy(update={"claim_ids": ("claim-invented",)})}
    )
    with pytest.raises(ValueError, match="preserve Delivery section"):
        AnswerViewModelV2.create_from_plan(
            view_model_id="answer-view-invented-claim",
            delivery_plan=plan,
            content_inventory=inventory,
            analysis_output=output,
            verified_snapshot=snapshot,
            citation_catalog=catalog,
            status="ready",
            blocks=(invented,),
            reason_codes=("DELIVERY_READY",),
            created_at=plan.created_at,
        )


def test_v2_constructor_rejects_reordered_or_new_blocks() -> None:
    snapshot, output, catalog, inventory, plan, block, _ = _answer()
    reordered = block.model_copy(update={"order": 1})

    with pytest.raises(ValueError, match="preserve Delivery section"):
        AnswerViewModelV2.create_from_plan(
            view_model_id="answer-view-reordered",
            delivery_plan=plan,
            content_inventory=inventory,
            analysis_output=output,
            verified_snapshot=snapshot,
            citation_catalog=catalog,
            status="ready",
            blocks=(reordered,),
            reason_codes=("DELIVERY_READY",),
            created_at=plan.created_at,
        )
    with pytest.raises(ValueError, match="one-to-one"):
        AnswerViewModelV2.create_from_plan(
            view_model_id="answer-view-extra-block",
            delivery_plan=plan,
            content_inventory=inventory,
            analysis_output=output,
            verified_snapshot=snapshot,
            citation_catalog=catalog,
            status="ready",
            blocks=(block, block.model_copy(update={"block_id": "extra"})),
            reason_codes=("DELIVERY_READY",),
            created_at=plan.created_at,
        )


def test_v2_requires_delivery_plan_v2_ref_and_v1_parser_rejects_v2() -> None:
    *_, answer = _answer()
    wrong_ref = VersionedArtifactRefV1(
        artifact_id=answer.delivery_plan_ref.artifact_id,
        artifact_schema_version="delivery-plan.v1",
        revision=answer.delivery_plan_ref.revision,
        artifact_hash=answer.delivery_plan_ref.artifact_hash,
    )
    payload = answer.model_dump(mode="json")
    payload["delivery_plan_ref"] = wrong_ref.model_dump(mode="json")
    payload["content_hash"] = answer.content_hash
    with pytest.raises(ValidationError, match="delivery-plan.v2"):
        AnswerViewModelV2.model_validate(payload)
    with pytest.raises(ValidationError):
        AnswerViewModelV1.model_validate(answer.model_dump(mode="json"))


def test_v1_answer_view_remains_compatible_and_cannot_form_v2_ref() -> None:
    v1 = _view_v1()
    assert AnswerViewModelV1.model_validate(v1.model_dump(mode="json")) == v1

    with pytest.raises(ValidationError):
        AnswerViewRefV2.model_validate(v1.to_ref().model_dump(mode="json"))


@pytest.mark.parametrize("invented_body", ("销售额为 999 元。", "销售表现明显改善。"))
def test_v2_rejects_factual_narrative_not_present_in_verified_content(
    invented_body: str,
) -> None:
    snapshot, output, catalog, inventory, plan, block, _ = _answer()
    tampered = block.model_copy(update={"body": invented_body})

    with pytest.raises(ValueError, match="factual narrative"):
        _create_answer(
            snapshot=snapshot,
            output=output,
            catalog=catalog,
            inventory=inventory,
            plan=plan,
            block=tampered,
        )


def test_v2_rejects_tampered_verified_claim_text() -> None:
    snapshot, output, catalog, inventory, plan, _, _ = _answer()
    claim = snapshot.verified_claims[0]
    evidence_ids = tuple(item.evidence_id for item in claim.evidence_refs)
    citation_ids = tuple(
        item.citation_id for item in catalog.citations if item.evidence_id in evidence_ids
    )
    binding = ContentBindingV1(
        claim_ids=(claim.claim_id,),
        evidence_ids=evidence_ids,
    )
    section = DeliverySectionSpecV1(
        section_id="findings-sales-v2",
        kind="key_findings",
        label_key="delivery.findings",
        order=0,
        binding=binding,
        options=KeyFindingsOptionsV1(),
    )
    findings_plan = _replan(plan, inventory, section)
    block = KeyFindingsBlockV1(
        block_id=section.section_id,
        label="关键发现",
        order=0,
        binding=binding,
        citation_ids=citation_ids,
        items=(
            FindingItemV1(
                finding_id="finding-sales-v2",
                text="被篡改的结论文本。",
                statement_kind=claim.statement_kind,
                claim_id=claim.claim_id,
                citation_ids=citation_ids,
                evidence_ids=evidence_ids,
            ),
        ),
    )

    with pytest.raises(ValueError, match="exact Verified Claim"):
        _create_answer(
            snapshot=snapshot,
            output=output,
            catalog=catalog,
            inventory=inventory,
            plan=findings_plan,
            block=block,
        )


def test_v2_rejects_tampered_analysis_limitation() -> None:
    snapshot, *_ = _answer()
    limitation = AnalysisLimitationV1(
        limitation_id="limitation-unit",
        code="ANALYSIS_UNIT_UNCONFIRMED",
        message="销售数量单位尚未确认。",
        severity="warning",
    )
    with pytest.raises(
        ValidationError,
        match="limitation codes must exactly equal Verified Analysis",
    ):
        _output(
            verified_snapshot=snapshot,
            verified_data_views=(),
            outcome="deliverable_with_limitations",
            limitations=(limitation,),
        )


def test_v2_rejects_tampered_decimal_metric_without_float_conversion() -> None:
    snapshot, _, catalog, _, plan, _, _ = _answer()
    evidence = snapshot.evidence_refs[0]
    calculation = CalculationLineageV3(
        calculation_id="calculation-sales-exact",
        formula_id="sales_order_count",
        input_evidence_ids=(evidence.evidence_id,),
        result_decimal=Decimal("100.123456789012345678900"),
        unit="UNCONFIRMED",
    )
    source_claim = snapshot.verified_claims[0]
    claim = VerifiedClaimV2.model_validate(
        {
            **source_claim.model_dump(),
            "claim_id": "claim-sales-exact",
            "statement_kind": "calculation",
            "text": "产品明细金额为计算值。",
            "calculation_ref": calculation.calculation_id,
        }
    )
    with pytest.raises(ValidationError, match="deterministic verification"):
        precise_snapshot = VerifiedAnalysisSnapshotV3.create(
            **{
                **snapshot.model_dump(
                    exclude={
                        "schema_version",
                        "content_hash",
                        "verified_claims",
                        "calculations",
                    }
                ),
                "verified_claims": (claim,),
                "calculations": (calculation,),
            }
        )
    return
    output = _output(
        verified_snapshot=precise_snapshot,
        verified_data_views=(),
    )
    inventory = DeliveryContentInventoryV2.from_sources(
        snapshot=precise_snapshot,
        analysis_output=output,
        citation_catalog=catalog,
    )
    binding = ContentBindingV1(
        claim_ids=(claim.claim_id,),
        calculation_ids=(calculation.calculation_id,),
        evidence_ids=(evidence.evidence_id,),
    )
    section = DeliverySectionSpecV1(
        section_id="metrics-sales-v2",
        kind="metric_grid",
        label_key="delivery.metrics",
        order=0,
        binding=binding,
        options=MetricGridOptionsV1(),
    )
    metric_plan = _replan(
        plan.model_copy(
            update={
                "analysis_output_ref": output.to_ref(),
                "analysis_output_hash": output.content_hash,
            }
        ),
        inventory,
        section,
    )
    block = MetricGridBlockV2(
        block_id=section.section_id,
        label="销售指标",
        order=0,
        binding=binding,
        items=(
            MetricItemV2(
                metric_id="calculated-line-sales-amount",
                label="计算明细金额",
                value_type="decimal",
                value=Decimal("999.123456789012345678900"),
                formatted_value="999.123456789012345678900 UNCONFIRMED",
                unit="UNCONFIRMED",
                claim_id=claim.claim_id,
                calculation_id=calculation.calculation_id,
                evidence_ids=(evidence.evidence_id,),
            ),
        ),
    )

    with pytest.raises(ValueError, match="raw value"):
        _create_answer(
            snapshot=precise_snapshot,
            output=output,
            catalog=catalog,
            inventory=inventory,
            plan=metric_plan,
            block=block,
        )

    with pytest.raises(ValidationError, match="forbids float"):
        MetricItemV2(
            metric_id="calculated-line-sales-amount",
            label="计算明细金额",
            value_type="decimal",
            value=100.1,
            formatted_value="100.1 UNCONFIRMED",
            unit="UNCONFIRMED",
            calculation_id=calculation.calculation_id,
            evidence_ids=(evidence.evidence_id,),
        )


def test_v2_table_and_chart_are_exact_decimal_data_view_projections() -> None:
    snapshot, _, catalog, _, plan, _, _ = _answer()
    evidence_id = snapshot.evidence_refs[0].evidence_id
    citation_id = catalog.citations[0].citation_id
    observation = snapshot.analysis_input.evidence.items[0].candidate.content.observation
    precise_value = observation.value_decimal
    formatted_value = f"{format(precise_value, 'f')} {observation.unit_code}"
    view = VerifiedDataViewV2.create(
        data_view_id="data-view-sales-precise",
        kind="record_set",
        title_key="delivery.sales.precise",
        columns=(
            VerifiedDataColumnV1(
                column_id="amount",
                semantic_field_id=observation.metric_id,
                label_key=f"metric.{observation.metric_id}",
                value_type="decimal",
                unit=observation.unit_code,
                sensitivity="internal",
            ),
        ),
        rows=(
            VerifiedDataRowV2(
                row_id="row-sales-precise",
                cells=(
                    VerifiedDataCellV2(
                        column_id="amount",
                        value_type="decimal",
                        value=precise_value,
                        status="supported",
                        evidence_ids=(evidence_id,),
                        metric_id=observation.metric_id,
                        metric_definition_version=observation.metric_definition_version,
                        period_start=observation.period_start,
                        period_end=observation.period_end,
                    ),
                ),
            ),
        ),
    )
    output = _output(
        verified_snapshot=snapshot,
        verified_data_views=(view,),
    )
    inventory = DeliveryContentInventoryV2.from_sources(
        snapshot=snapshot,
        analysis_output=output,
        citation_catalog=catalog,
    )
    binding = ContentBindingV1(
        data_view_ids=(view.data_view_id,),
        evidence_ids=(evidence_id,),
    )
    table_section = DeliverySectionSpecV1(
        section_id="table-sales-precise",
        kind="data_table",
        label_key="delivery.table",
        order=0,
        binding=binding,
        options=DataTableOptionsV1(),
    )
    chart_section = DeliverySectionSpecV1(
        section_id="chart-sales-precise",
        kind="chart",
        label_key="delivery.chart",
        order=1,
        binding=binding,
        options=ChartOptionsV1(chart_type="bar"),
    )
    precise_plan = _replan(
        plan.model_copy(
            update={
                "analysis_output_ref": output.to_ref(),
                "analysis_output_hash": output.content_hash,
            }
        ),
        inventory,
        table_section,
        chart_section,
    )
    table = DataTableBlockV2(
        block_id=table_section.section_id,
        label="销售明细",
        order=0,
        binding=binding,
        citation_ids=(citation_id,),
        data_view_id=view.data_view_id,
        columns=(
            DataTableColumnV1(
                column_id="amount",
                label="金额",
                value_type="decimal",
                unit=observation.unit_code,
            ),
        ),
        rows=(
            DataTableRowV2(
                row_id="row-sales-precise",
                cells=(
                    DataTableCellV2(
                        column_id="amount",
                        value_type="decimal",
                        value=precise_value,
                        formatted_value=formatted_value,
                        status="supported",
                        citation_ids=(citation_id,),
                    ),
                ),
            ),
        ),
        row_count=1,
        preview_row_count=1,
    )
    chart = ChartBlockV2(
        block_id=chart_section.section_id,
        label="销售图表",
        order=1,
        binding=binding,
        citation_ids=(citation_id,),
        chart_type="bar",
        title="销售金额",
        unit=observation.unit_code,
        categories=(formatted_value,),
        series=(
            ChartSeriesV2(
                series_id="series-sales-precise",
                label="金额",
                value_type="decimal",
                values=(precise_value,),
                data_view_id=view.data_view_id,
                evidence_ids=(evidence_id,),
            ),
        ),
        accessible_summary="图表数据与可访问表格一致。",
        accessible_table_block_id=table.block_id,
    )

    answer = _create_answer(
        snapshot=snapshot,
        output=output,
        catalog=catalog,
        inventory=inventory,
        plan=precise_plan,
        block=(table, chart),
    )
    restored = AnswerViewModelV2.model_validate(answer.model_dump(mode="json"))
    restored_table = restored.blocks[0]
    assert isinstance(restored_table, DataTableBlockV2)
    assert restored_table.rows[0].cells[0].value == precise_value
    assert isinstance(restored_table.rows[0].cells[0].value, Decimal)

    tampered_cell = (
        table.rows[0].cells[0].model_copy(update={"value": Decimal("999.123456789012345678900")})
    )
    tampered_row = table.rows[0].model_copy(update={"cells": (tampered_cell,)})
    tampered_table = table.model_copy(update={"rows": (tampered_row,)})
    with pytest.raises(ValueError, match="raw cell"):
        _create_answer(
            snapshot=snapshot,
            output=output,
            catalog=catalog,
            inventory=inventory,
            plan=precise_plan,
            block=(tampered_table, chart),
        )

    tampered_series = chart.series[0].model_copy(
        update={"values": (Decimal("999.123456789012345678900"),)}
    )
    tampered_chart = chart.model_copy(update={"series": (tampered_series,)})
    with pytest.raises(ValueError, match="resolve uniquely"):
        _create_answer(
            snapshot=snapshot,
            output=output,
            catalog=catalog,
            inventory=inventory,
            plan=precise_plan,
            block=(table, tampered_chart),
        )
