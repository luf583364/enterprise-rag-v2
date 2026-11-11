from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.application.reporting.governed_standard_report_coordinator import _metric_sources
from app.application.execution.standard_logistics_report_plan_compiler import (
    LOGISTICS_STANDARD_REPORT_QUERY_IDS,
    compile_standard_logistics_report_plan,
)
from app.application.execution.standard_sales_report_plan_compiler import (
    ReportMetricCompilationSource,
)
from app.domain.agent_run.planning import MAX_EXECUTION_ELAPSED_MS
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.metric_registry import governed_metric_by_id
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.domain.reporting.report_period_policy import ReportPeriodPolicy
from app.domain.reporting.template_registry import ReportTemplateRegistry
from app.domain.reporting.request_plan_v1 import (
    REPORT_PROFILE_V1_SCHEMA_VERSION,
    ReportRequestPlanV1,
    ReportingPeriodRequestV1,
    StandardReportRequestV1,
)
from app.tests.test_governed_analytics_execution_v2 import _fixture


def _logistics_report_compilation(
    monkeypatch: pytest.MonkeyPatch,
    granularity: str,
    exact_date: date,
):
    first = _fixture(monkeypatch, LOGISTICS_STANDARD_REPORT_QUERY_IDS[0], report_authorized=True)
    second = _fixture(monkeypatch, LOGISTICS_STANDARD_REPORT_QUERY_IDS[1], report_authorized=True)
    catalog, _, grant, _, runtime, row_refs, field_refs, _ = first
    grant = grant.model_copy(
        update={
            "requested_goal_types": (
                "business.descriptive_analysis",
                "delivery.report_request",
            ),
            "authorized_goal_types": (
                "business.descriptive_analysis",
                "delivery.report_request",
            ),
            "authorized_capability_ids": (
                "descriptive_analytics",
                "report_generation",
            ),
        }
    )
    sources = tuple(
        ReportMetricCompilationSource(
            query_id=query_id,
            closure=value[1],
            directive=value[3],
            resolved_policies=value[7],
        )
        for query_id, value in zip(
            LOGISTICS_STANDARD_REPORT_QUERY_IDS,
            (first, second),
            strict=True,
        )
    )
    policy = ReportPeriodPolicy().resolve(
        granularity=granularity,
        period_mode="exact",
        as_of=datetime(2025, 1, 3, tzinfo=UTC),
        timezone="Asia/Shanghai",
        exact_date=exact_date,
    )
    profile_payload = {
        "family": "logistics_standard_v1",
        "granularity": granularity,
        "revision": 1,
    }
    request = StandardReportRequestV1(
        report_family_id="logistics_standard_v1",
        main_period=ReportingPeriodRequestV1(
            period_type=granularity,
            period_start=policy.primary_window.start_at.date(),
            period_end=(policy.primary_window.end_at_exclusive - timedelta(microseconds=1)).date(),
        ),
        period_mode="exact",
        timezone="Asia/Shanghai",
        locale="zh-CN",
        report_profile_ref=VersionedArtifactRefV1(
            artifact_id=f"report-profile:logistics_standard_v1:{granularity}",
            artifact_schema_version=REPORT_PROFILE_V1_SCHEMA_VERSION,
            revision=1,
            artifact_hash=canonical_sha256(profile_payload),
        ),
    )
    plan = ReportRequestPlanV1(
        report_request_plan_id=f"report-plan:logistics-{granularity}",
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        query_envelope_ref=_ref(grant.request_id, QUERY_ENVELOPE_SCHEMA_VERSION, "a"),
        route_plan_ref=_ref(f"route:logistics-{granularity}", ROUTE_PLAN_SCHEMA_VERSION, "b"),
        report_goal_id="goal:logistics-report",
        request=request,
    )

    compiled = compile_standard_logistics_report_plan(
        report_request_plan=plan,
        period_policy=policy,
        catalog=catalog,
        metric_sources=sources,
        grant=grant,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
    )

    assert compiled.plan.shape == "composite"
    assert {item.query_spec.query_id for item in compiled.inputs} == set(
        LOGISTICS_STANDARD_REPORT_QUERY_IDS
    )
    assert {item.report_window.period_type for item in compiled.inputs} == {granularity}
    assert compiled.plan.execution_id.startswith("execution:standard-report:logistics_standard_v1:")
    assert all(
        item.execution_input_id.startswith("input:standard-report:logistics_standard_v1:")
        for item in compiled.inputs
    )
    assert "sales" not in compiled.plan.execution_id
    assert all("sales" not in item.execution_input_id for item in compiled.inputs)
    return compiled, plan


@pytest.mark.parametrize(
    ("granularity", "exact_date", "expected_nodes"),
    (
        ("day", date(2025, 1, 2), 18),
        ("week", date(2025, 1, 6), 42),
        ("month", date(2025, 11, 1), 30),
    ),
)
def test_logistics_wrapper_compiles_two_metrics_on_the_shared_day_week_month_dag(
    monkeypatch: pytest.MonkeyPatch,
    granularity: str,
    exact_date: date,
    expected_nodes: int,
) -> None:
    compilation, _ = _logistics_report_compilation(monkeypatch, granularity, exact_date)

    assert len(compilation.plan.nodes) == expected_nodes
    assert compilation.plan.max_calls == expected_nodes
    assert compilation.plan.max_elapsed_ms == MAX_EXECUTION_ELAPSED_MS
    assert all(item.query_spec.budget.timeout_ms == 15_000 for item in compilation.inputs)


@pytest.mark.parametrize(
    ("metric_id", "unit"),
    (("shipment_count", "count"), ("delivery_quantity_total", "tonne")),
)
def test_report_metric_selector_preserves_logistics_definitions_in_all_windows(
    monkeypatch: pytest.MonkeyPatch, metric_id: str, unit: str
) -> None:
    _, report_plan = _logistics_report_compilation(monkeypatch, "day", date(2025, 1, 2))
    values = tuple(
        _fixture(monkeypatch, query_id, report_authorized=True)
        for query_id in LOGISTICS_STANDARD_REPORT_QUERY_IDS
    )
    _, _, grant, _, runtime, row_refs, field_refs, _ = values[0]
    sources, catalog = _metric_sources(
        request_plan=report_plan,
        closures=tuple(value[1] for value in values),
        grant=grant,
        query_ids=LOGISTICS_STANDARD_REPORT_QUERY_IDS,
    )
    compiled = compile_standard_logistics_report_plan(
        report_request_plan=report_plan,
        period_policy=ReportPeriodPolicy().resolve(
            granularity="day",
            period_mode="exact",
            as_of=grant.issued_at,
            timezone=report_plan.request.timezone,
            exact_date=report_plan.request.main_period.period_start,
        ),
        catalog=catalog,
        metric_sources=sources,
        grant=grant,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
    )

    original = governed_metric_by_id(metric_id)
    assert (original.definition_version, original.unit_code) == ("v1", unit)
    source = next(
        source for source in sources if source.directive.metric_refs[0].metric_id == metric_id
    )
    assert source.directive.metric_refs[0].definition_version == "v1"
    inputs = tuple(item for item in compiled.inputs if item.query_spec.metric_ids == (metric_id,))
    assert len(inputs) == 9
    for item in inputs:
        assert item.semantic_closure.metric_definitions == (original,)
        assert item.analysis_directive == source.directive
        assert item.query_spec.metric_refs == item.analysis_directive.metric_refs
        assert item.query_spec.analysis_directive_ref == source.directive.to_ref()


def _ref(artifact_id: str, schema: str, seed: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=seed * 64,
    )


def test_logistics_template_exposes_only_day_week_month_and_two_core_metrics() -> None:
    registry = ReportTemplateRegistry()

    for period in ("day", "week", "month"):
        template = registry.get("logistics_summary", period)
        assert template.plans[0].metric_ids == [
            "shipment_count",
            "delivery_quantity_total",
        ]
        assert all("sales" not in metric for plan in template.plans for metric in plan.metric_ids)

    with pytest.raises(ValueError, match="does not support"):
        registry.get("logistics_summary", "quarter")
