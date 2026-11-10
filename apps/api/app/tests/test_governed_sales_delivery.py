from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.domain.agent_run.analysis_output_v2 import (
    P0_MONTHLY_SALES_TITLE_KEY,
    AnalysisOutputEnvelopeV2,
    VerifiedDataViewV2,
)
from app.domain.agent_run.answer_view_model import CitationsBlockV1, LimitationsBlockV1
from app.domain.agent_run.answer_view_model_v2 import (
    AnswerViewModelV2,
    ChartBlockV2,
    DataTableBlockV2,
)
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.evidence_v2 import (
    EvidenceCitationCatalogV2,
    EvidenceSafeCitationV2,
)
from app.tests.test_governed_analysis_v2 import _analysis_input
from app.tests.test_governed_sales_analysis import _coordinator, _partial_period_input


_LABEL_BY_GRAIN = {
    "sales_order_head": "sales_order_analytics",
    "sales_order_item": "sales_order_item_analytics",
    "logistics_shipment": "logistics_shipment_analytics",
    "order_shipment_relation": "order_shipment_bridge_analytics",
}


def _analysis_output(*, months: int = 1):
    analysis_input = _analysis_input(months=months)
    coordinator, _ = _coordinator()
    return coordinator.analyze(analysis_input, produced_at=analysis_input.handoff_at)


def _catalog(output: AnalysisOutputEnvelopeV2) -> EvidenceCitationCatalogV2:
    assert output.verified_snapshot is not None
    bundle = output.verified_snapshot.analysis_input.evidence
    return EvidenceCitationCatalogV2.create(
        catalog_id=f"citation-catalog-{output.analysis_output_id}",
        bundle_ref=bundle.to_ref(),
        bundle=bundle,
        citations=tuple(
            EvidenceSafeCitationV2(
                citation_id=f"citation-{item.evidence_id}",
                evidence_id=item.evidence_id,
                source_label_key=_LABEL_BY_GRAIN[item.candidate.content.observation.fact_grain],
            )
            for item in bundle.items
        ),
    )


def _request(
    output: AnalysisOutputEnvelopeV2,
    *,
    max_inline_rows: int = 200,
) -> DeliveryRequestV1:
    return DeliveryRequestV1(
        delivery_request_id=f"delivery-request-{output.analysis_output_id}",
        request_ref=output.request_ref,
        surface="report_preview",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        max_inline_rows=max_inline_rows,
        requested_at=output.produced_at,
    )


def _deliver(
    output: AnalysisOutputEnvelopeV2,
    *,
    catalog: EvidenceCitationCatalogV2 | None = None,
    max_inline_rows: int = 200,
):
    assert output.verified_snapshot is not None
    return GovernedSalesDeliveryCoordinator().deliver(
        output,
        delivery_request=_request(output, max_inline_rows=max_inline_rows),
        citation_catalog=catalog or _catalog(output),
        analysis_directive=output.verified_snapshot.analysis_input.directive,
        frozen_at=output.produced_at,
    )


def test_deliverable_output_closes_one_plan_answer_and_frozen_report_chain() -> None:
    output = _analysis_output()
    catalog = _catalog(output)

    result, answer, report = _deliver(output, catalog=catalog)

    assert result.outcome == "planned_degraded"
    assert result.plan is not None
    assert answer is not None
    assert report is not None
    assert result.plan.analysis_output_ref == output.to_ref()
    assert answer.delivery_plan_ref == result.plan.to_ref()
    assert report.answer_view_ref == answer.to_ref()
    assert report.analysis_output_ref == output.to_ref()
    assert report.answer_view == answer
    assert answer.citations == catalog.citations
    assert "DELIVERY_ANALYSIS_OUTPUT_LIMITED" in result.reason_codes

    table = next(item for item in answer.blocks if isinstance(item, DataTableBlockV2))
    chart = next(item for item in answer.blocks if isinstance(item, ChartBlockV2))
    source_view = output.verified_data_views[0]
    assert table.data_view_id == source_view.data_view_id
    assert table.row_count == table.preview_row_count == len(source_view.rows)
    assert chart.accessible_table_block_id == table.block_id
    assert chart.categories == tuple(row.cells[0].formatted_value for row in table.rows)
    assert all(type(cell.value) is Decimal for row in table.rows for cell in row.cells[1:])
    assert not any(isinstance(cell.value, float) for row in table.rows for cell in row.cells)
    assert table.label == P0_MONTHLY_SALES_TITLE_KEY
    assert chart.label == chart.title == P0_MONTHLY_SALES_TITLE_KEY
    assert tuple(column.label for column in table.columns) == tuple(
        column.label_key for column in source_view.columns
    )


def test_p0_view_rejects_free_fact_titles_and_all_missing_column_labels() -> None:
    output = _analysis_output()
    view = output.verified_data_views[0]
    with pytest.raises(ValidationError, match="canonical title key"):
        VerifiedDataViewV2.create(
            **{
                **view.model_dump(exclude={"schema_version", "content_hash"}),
                "title_key": "sales amounts have already been collected",
            }
        )

    analysis_input = _partial_period_input()
    analysis_coordinator, _ = _coordinator()
    partial = analysis_coordinator.analyze(
        analysis_input,
        produced_at=analysis_input.handoff_at,
    )
    partial_view = partial.verified_data_views[0]
    missing_column_id = next(
        cell.column_id for cell in partial_view.rows[0].cells if cell.status == "missing"
    )
    forged_columns = tuple(
        column.model_copy(update={"label_key": "amounts were paid in full"})
        if column.column_id == missing_column_id
        else column
        for column in partial_view.columns
    )
    with pytest.raises(ValidationError, match="canonical semantic key"):
        VerifiedDataViewV2.create(
            **{
                **partial_view.model_dump(exclude={"schema_version", "content_hash", "columns"}),
                "columns": forged_columns,
            }
        )


def test_answer_contract_rejects_free_p0_block_and_column_labels() -> None:
    output = _analysis_output()
    catalog = _catalog(output)
    result, answer, _ = _deliver(output, catalog=catalog)
    assert result.plan is not None and answer is not None
    assert output.verified_snapshot is not None
    table_index = next(
        index for index, block in enumerate(answer.blocks) if isinstance(block, DataTableBlockV2)
    )
    table = answer.blocks[table_index]
    assert isinstance(table, DataTableBlockV2)

    forged_blocks = list(answer.blocks)
    forged_blocks[table_index] = table.model_copy(update={"label": "revenue is settled"})
    with pytest.raises(ValueError, match="canonical presentation title"):
        AnswerViewModelV2.create_from_plan(
            view_model_id="forged-answer-label",
            delivery_plan=result.plan,
            content_inventory=result.plan.content_inventory,
            analysis_output=output,
            verified_snapshot=output.verified_snapshot,
            citation_catalog=catalog,
            status=answer.status,
            blocks=tuple(forged_blocks),
            reason_codes=answer.reason_codes,
            created_at=answer.created_at,
        )

    forged_column = table.columns[0].model_copy(update={"label": "orders were paid"})
    forged_blocks[table_index] = table.model_copy(
        update={"columns": (forged_column, *table.columns[1:])}
    )
    with pytest.raises(ValueError, match="exactly project"):
        AnswerViewModelV2.create_from_plan(
            view_model_id="forged-answer-column",
            delivery_plan=result.plan,
            content_inventory=result.plan.content_inventory,
            analysis_output=output,
            verified_snapshot=output.verified_snapshot,
            citation_catalog=catalog,
            status=answer.status,
            blocks=tuple(forged_blocks),
            reason_codes=answer.reason_codes,
            created_at=answer.created_at,
        )


def test_missing_numeric_value_degrades_without_fabricating_or_truncating_a_table() -> None:
    analysis_input = _partial_period_input()
    analysis_coordinator, _ = _coordinator()
    output = analysis_coordinator.analyze(
        analysis_input,
        produced_at=analysis_input.handoff_at,
    )

    result, answer, report = _deliver(output)

    assert result.outcome == "planned_degraded"
    assert "DELIVERY_FULL_TABLE_NOT_REPRESENTABLE" in result.reason_codes
    assert answer is not None
    assert report is not None
    assert not any(isinstance(item, DataTableBlockV2) for item in answer.blocks)
    assert not any(isinstance(item, ChartBlockV2) for item in answer.blocks)
    assert any(isinstance(item, LimitationsBlockV1) for item in answer.blocks)
    assert any(isinstance(item, CitationsBlockV1) for item in answer.blocks)


def test_full_table_row_budget_degrades_instead_of_freezing_a_partial_table() -> None:
    output = _analysis_output(months=2)

    result, answer, report = _deliver(output, max_inline_rows=1)

    assert result.outcome == "planned_degraded"
    assert "DELIVERY_FULL_TABLE_EXCEEDS_INLINE_ROW_BUDGET" in result.reason_codes
    assert answer is not None
    assert report is not None
    assert not any(isinstance(item, DataTableBlockV2) for item in answer.blocks)


def test_mismatched_evidence_catalog_fails_closed_before_plan_projection() -> None:
    output = _analysis_output()
    other_catalog = _catalog(_analysis_output(months=2))

    result, answer, report = _deliver(output, catalog=other_catalog)

    assert result.outcome == "refused"
    assert result.plan is None
    assert result.reason_codes == ("DELIVERY_INPUT_CLOSURE_REFUSED",)
    assert answer is None
    assert report is None


def test_analysis_terminal_outcomes_short_circuit_without_answer_or_report() -> None:
    base = _analysis_output()
    request = _request(base)
    catalog = _catalog(base)
    assert base.verified_snapshot is not None
    coordinator = GovernedSalesDeliveryCoordinator()

    for analysis_outcome, delivery_outcome, reason_code in (
        ("not_ready", "not_deliverable", "DELIVERY_ANALYSIS_OUTPUT_NOT_READY"),
        ("refused", "refused", "DELIVERY_ANALYSIS_OUTPUT_REFUSED"),
    ):
        terminal = AnalysisOutputEnvelopeV2.create(
            analysis_output_id=f"analysis-output-{analysis_outcome}",
            request_ref=base.request_ref,
            plan_ref=base.plan_ref,
            scope_grant_ref=base.scope_grant_ref,
            runtime_ref=base.runtime_ref,
            outcome=analysis_outcome,
            reason_codes=(f"ANALYSIS_{analysis_outcome.upper()}",),
            produced_at=base.produced_at,
        )

        result, answer, report = coordinator.deliver(
            terminal,
            delivery_request=request,
            citation_catalog=catalog,
            analysis_directive=base.verified_snapshot.analysis_input.directive,
            frozen_at=base.produced_at,
        )

        assert result.outcome == delivery_outcome
        assert result.plan is None
        assert result.reason_codes == (reason_code,)
        assert answer is None
        assert report is None


def test_terminal_outcome_closes_request_lineage_before_short_circuit() -> None:
    base = _analysis_output()
    catalog = _catalog(base)
    assert base.verified_snapshot is not None
    terminal = AnalysisOutputEnvelopeV2.create(
        analysis_output_id="analysis-output-not-ready-cross-request",
        request_ref=base.request_ref,
        plan_ref=base.plan_ref,
        scope_grant_ref=base.scope_grant_ref,
        runtime_ref=base.runtime_ref,
        outcome="not_ready",
        reason_codes=("ANALYSIS_NOT_READY",),
        produced_at=base.produced_at,
    )
    foreign_ref = base.request_ref.model_copy(
        update={"request_id": "request-foreign", "trace_id": "request-foreign"}
    )
    foreign_request = _request(base).model_copy(update={"request_ref": foreign_ref})

    result, answer, report = GovernedSalesDeliveryCoordinator().deliver(
        terminal,
        delivery_request=foreign_request,
        citation_catalog=catalog,
        analysis_directive=base.verified_snapshot.analysis_input.directive,
        frozen_at=base.produced_at,
    )

    assert result.outcome == "refused"
    assert result.reason_codes == ("DELIVERY_REQUEST_LINEAGE_MISMATCH",)
    assert answer is None and report is None


def test_report_freeze_must_remain_inside_request_output_and_scope_window() -> None:
    output = _analysis_output()
    catalog = _catalog(output)
    assert output.verified_snapshot is not None
    coordinator = GovernedSalesDeliveryCoordinator()
    request = _request(output)
    kwargs = {
        "delivery_request": request,
        "citation_catalog": catalog,
        "analysis_directive": output.verified_snapshot.analysis_input.directive,
    }

    with pytest.raises(ValueError, match="before its request or Analysis output"):
        coordinator.deliver(
            output,
            **kwargs,
            frozen_at=output.produced_at - timedelta(microseconds=1),
        )
    with pytest.raises(ValueError, match="active ScopeGrant"):
        coordinator.deliver(
            output,
            **kwargs,
            frozen_at=output.scope_grant_ref.expires_at,
        )


def test_delivery_and_report_freeze_are_deterministic_for_identical_inputs() -> None:
    output = _analysis_output()
    catalog = _catalog(output)

    first = _deliver(output, catalog=catalog)
    second = _deliver(output, catalog=catalog)

    assert first == second
    assert first[0].to_ref() == second[0].to_ref()
    assert first[1] is not None and second[1] is not None
    assert first[2] is not None and second[2] is not None
    assert first[1].to_ref() == second[1].to_ref()
    assert first[2].to_ref() == second[2].to_ref()
