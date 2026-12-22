from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.execution.governed_analytics_execution_v2 import (
    compile_governed_lf_analytics_execution_v2,
)
from app.application.analysis.governed_sales_analysis import (
    GovernedSalesAnalysisCoordinator,
    calculate_two_period_change,
    with_two_month_comparison,
)
from app.application.delivery.governed_sales_delivery import project_governed_answer_blocks_v2
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.domain.agent_run.claims_v3 import (
    PERIOD_ABSOLUTE_CHANGE_FORMULA_ID,
    PERIOD_PERCENT_CHANGE_FORMULA_ID,
    PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE,
    VerifiedAnalysisSnapshotV3,
)
from app.domain.agent_run.answer_view_model_v2 import MetricGridBlockV2, _format_scalar
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.evidence_v2 import (
    EvidenceCitationCatalogV2,
    EvidenceSafeCitationV2,
)
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.tests.test_governed_analytics_execution_v2 import _fixture, _ref
from app.tests.test_governed_evidence_pipeline_input_v2 import _batch, _run


def _snapshot(
    monkeypatch: pytest.MonkeyPatch,
    *,
    months: int = 2,
) -> VerifiedAnalysisSnapshotV3:
    analysis_input = _analysis_input(monkeypatch, months=months)
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    result = VerifiedSnapshotBuilderV2().build_v3(
        analysis_input,
        candidates,
        verification,
    )
    assert result.snapshot is not None
    return result.snapshot


def _analysis_input(
    monkeypatch: pytest.MonkeyPatch,
    *,
    months: int = 2,
    comparison_query: bool = False,
):
    query_id = "sales_order_count_by_month"
    catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = _fixture(
        monkeypatch,
        query_id,
    )
    if comparison_query:
        directive = directive.model_copy(
            update={"resolved_query": "比较这两个完整自然月的销售订单数变化"}
        )
    month_after = months + 1
    execution_input, plan = compile_governed_lf_analytics_execution_v2(
        execution_input_id=f"input:two-month-comparison:{months}",
        catalog=catalog,
        query_id=query_id,
        closure=closure,
        grant=grant,
        query_envelope_ref=_ref(grant.request_id, QUERY_ENVELOPE_SCHEMA_VERSION, "c"),
        route_plan_ref=_ref("route:two-month-comparison", ROUTE_PLAN_SCHEMA_VERSION, "d"),
        directive=directive,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
        resolved_policies=policies,
        period_start=date(2024, 1, 1),
        period_end_exclusive=date(2024, month_after, 1),
    )
    return _run(
        execution_input,
        plan,
        _batch(execution_input, plan, month_count=months),
    ).analysis_input


def test_decimal_comparison_uses_four_place_half_up_and_never_float() -> None:
    absolute, percent = calculate_two_period_change(Decimal("3"), Decimal("4"))

    assert absolute == Decimal("1")
    assert percent == Decimal("33.3333")
    assert type(absolute) is Decimal
    assert type(percent) is Decimal
    assert calculate_two_period_change(Decimal("0"), Decimal("4")) == (
        Decimal("4"),
        None,
    )
    with pytest.raises(TypeError, match="must be Decimal"):
        calculate_two_period_change(3.0, Decimal("4"))  # type: ignore[arg-type]


def test_answer_view_formats_percent_change_with_two_place_half_up() -> None:
    assert _format_scalar(Decimal("33.3350"), "percent", "zh-CN") == "33.34%"


def test_two_complete_months_are_frozen_in_existing_v3_registered_formulas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compared = with_two_month_comparison(
        _snapshot(monkeypatch),
        metric_id="sales_order_count",
    )

    assert compared.schema_version == "verified-analysis-snapshot.v3"
    assert tuple(item.formula_id for item in compared.calculations) == (
        PERIOD_ABSOLUTE_CHANGE_FORMULA_ID,
        PERIOD_PERCENT_CHANGE_FORMULA_ID,
    )
    absolute, percent = compared.calculations
    assert absolute.result_decimal == Decimal("1")
    assert absolute.unit == "count"
    assert percent.result_decimal == Decimal("100.0000")
    assert percent.unit == "percent"
    assert absolute.input_evidence_ids == percent.input_evidence_ids
    assert len(absolute.input_evidence_ids) == 2
    assert PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE not in compared.limitations

    restored = VerifiedAnalysisSnapshotV3.model_validate(compared.model_dump(mode="json"))
    assert restored.content_hash == compared.content_hash
    assert all(type(item.result_decimal) is Decimal for item in restored.calculations)


def test_comparison_rejects_not_exactly_two_months_and_tampered_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="exactly two"):
        with_two_month_comparison(
            _snapshot(monkeypatch, months=1),
            metric_id="sales_order_count",
        )

    compared = with_two_month_comparison(
        _snapshot(monkeypatch),
        metric_id="sales_order_count",
    )
    forged = compared.calculations[0].model_copy(update={"result_decimal": Decimal("2")})
    values = compared.model_dump(
        mode="python",
        round_trip=True,
        exclude={"schema_version", "content_hash", "calculations"},
    )
    with pytest.raises(ValidationError, match="absolute change"):
        VerifiedAnalysisSnapshotV3.create(
            **values,
            calculations=(forged, compared.calculations[1]),
        )


@pytest.mark.parametrize("compose_chat", [False, True])
def test_coordinator_selects_comparison_only_for_an_explicit_two_month_request(
    monkeypatch: pytest.MonkeyPatch,
    compose_chat: bool,
) -> None:
    analysis_input = _analysis_input(
        monkeypatch,
        months=2,
        comparison_query=True,
    )
    output = GovernedSalesAnalysisCoordinator(
        strategy=StructuralAnalysisStrategy(),
        verifier=ClaimVerifierV2(),
        snapshot_builder=VerifiedSnapshotBuilderV2(),
    ).analyze(
        analysis_input,
        produced_at=analysis_input.handoff_at,
    )

    assert output.verified_snapshot is not None
    assert tuple(item.formula_id for item in output.verified_snapshot.calculations) == (
        PERIOD_ABSOLUTE_CHANGE_FORMULA_ID,
        PERIOD_PERCENT_CHANGE_FORMULA_ID,
    )

    bundle = analysis_input.evidence
    catalog = EvidenceCitationCatalogV2.create(
        catalog_id="citation-catalog:two-month-comparison",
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
        delivery_request_id="delivery-request:two-month-comparison",
        request_ref=output.request_ref,
        surface="chat",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        requested_at=output.produced_at,
    )
    _sections, blocks, _degraded = project_governed_answer_blocks_v2(
        output,
        delivery_request=request,
        citation_catalog=catalog,
        compose_chat=compose_chat,
    )
    grid = next(item for item in blocks if isinstance(item, MetricGridBlockV2))
    assert grid.visibility == "primary"
    assert tuple(item.metric_id for item in grid.items) == (
        PERIOD_ABSOLUTE_CHANGE_FORMULA_ID,
        PERIOD_PERCENT_CHANGE_FORMULA_ID,
    )
    assert grid.items[0].formatted_value == "1 count"
    assert grid.items[1].formatted_value == "100.00%"
