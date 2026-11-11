"""Candidate compilation checks; no model, database or runtime dispatch."""

from copy import copy
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.application.execution import governed_analytics_execution_v2 as execution
from app.domain.agent_run.execution_loop import GovernedQueryCandidateV1
from app.domain.agent_run.execution_result_v2 import AnalyticsReportWindowV1
from app.domain.analytics.semantic_refs import DimensionRefV2, MetricRefV2
from app.domain.db.catalog import build_lf_request_analytics_catalog
from app.domain.db.sql_builder import compile_analytics_query
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.tests.test_governed_analytics_execution_v2 import _fixture, _ref


AMOUNT_QUERY = "sales_amount_total_by_month"
COUNT_QUERY = "sales_order_count_by_month"
YEAR_START = date(2025, 1, 1)
YEAR_END = date(2026, 1, 1)


def _root(
    monkeypatch,
    *,
    query_id=AMOUNT_QUERY,
    metric_version=None,
    time_scope="2025-01-01/2025-12-31",
    period_start=YEAR_START,
    period_end_exclusive=YEAR_END,
    role=None,
    revalidate_after=None,
    profile_updates=None,
    report=False,
    output_shapes=None,
):
    catalog, closure, grant, directive, lineage, row_refs, field_refs, policies = _fixture(
        monkeypatch, query_id, sales_profile_updates=profile_updates, report_authorized=report
    )
    version = metric_version or ("v2" if query_id == AMOUNT_QUERY else "v1")
    directive = AnalysisDirectiveV2.model_validate(
        directive.model_copy(
            update={
                "time_scope": time_scope,
                **({"requested_output_shapes": output_shapes} if output_shapes is not None else {}),
                "metric_refs": (
                    MetricRefV2(
                        metric_id=directive.metric_refs[0].metric_id,
                        definition_version=version,
                    ),
                ),
            }
        ).model_dump()
    )
    updates = {}
    if role is not None:
        updates["role"] = role
    if revalidate_after is not None:
        updates["authorization_revalidate_at"] = grant.issued_at + revalidate_after
    if updates:
        grant = AuthorizedScopeGrant.model_validate(grant.model_copy(update=updates).model_dump())
    catalog = build_lf_request_analytics_catalog(
        query_id=query_id,
        profile=closure.data_profile,
        data_quality_gate=closure.data_quality_gate,
        grant=grant,
    )
    report_window = None
    if report:
        zone = ZoneInfo("Asia/Shanghai")
        period_start = datetime.combine(period_start, time(), zone)
        period_end_exclusive = datetime.combine(period_end_exclusive, time(), zone)
        report_window = AnalyticsReportWindowV1(
            report_request_plan_ref=_ref("report-plan:root", "report-request-plan.v1", "e"),
            window_role="primary",
            period_type="month",
            point_index=0,
            point_count=1,
            start_at=period_start,
            end_at_exclusive=period_end_exclusive,
            timezone=zone.key,
        )
    root_input, _plan = execution.compile_governed_lf_analytics_execution_v2(
        execution_input_id="root:query-candidate",
        catalog=catalog,
        query_id=query_id,
        closure=closure,
        grant=grant,
        query_envelope_ref=_ref(grant.request_id, "query-envelope.v1", "c"),
        route_plan_ref=_ref("route:query-candidate", "route-plan.v1", "d"),
        directive=directive,
        runtime_lineage=lineage,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
        resolved_policies=policies,
        period_start=period_start,
        period_end_exclusive=period_end_exclusive,
        report_window=report_window,
    )
    return catalog, closure, root_input


def _candidate(root_input, **updates):
    values = dict(
        candidate_id="candidate:october",
        operation="timeseries",
        metric_ref=root_input.analysis_directive.metric_refs[0],
        dimension_ref=root_input.analysis_directive.dimension_refs[0],
        period_start=date(2025, 10, 1),
        period_end_exclusive=date(2025, 11, 1),
    )
    return GovernedQueryCandidateV1(**(values | updates))


def _compile(values, candidate=None, **updates):
    catalog, closure, root_input = values
    kwargs = dict(
        candidate=candidate or _candidate(root_input),
        root_input=root_input,
        catalog=catalog,
        closure=closure,
        execution_input_id="child:query-candidate",
        now=root_input.scope_grant.issued_at + timedelta(seconds=1),
    )
    return execution.compile_governed_query_candidate_v1(**(kwargs | updates))


@pytest.mark.parametrize("operation", ["aggregate", "timeseries"])
@pytest.mark.parametrize(
    ("query_id", "version"),
    [(AMOUNT_QUERY, "v1"), (AMOUNT_QUERY, "v2"), (COUNT_QUERY, "v1")],
)
def test_candidate_compiles_existing_monthly_facts_without_changing_authority(
    monkeypatch, operation, query_id, version
):
    values = _root(monkeypatch, query_id=query_id, metric_version=version)
    catalog, _closure, root_input = values
    child, plan = _compile(values, _candidate(root_input, operation=operation))

    assert child.execution_input_id != root_input.execution_input_id
    assert child.analysis_directive == root_input.analysis_directive
    assert child.query_envelope_ref == root_input.query_envelope_ref
    assert child.route_plan_ref == root_input.route_plan_ref
    assert child.scope_grant == root_input.scope_grant
    assert child.runtime_lineage == root_input.runtime_lineage
    assert child.query_spec.metric_refs == root_input.query_spec.metric_refs
    assert child.query_spec.dimension_refs == root_input.query_spec.dimension_refs
    assert child.query_spec.query_catalog_ref == root_input.query_spec.query_catalog_ref
    assert child.query_spec.period_start == date(2025, 10, 1)
    assert child.query_spec.period_end_exclusive == date(2025, 11, 1)
    assert child.query_spec.grouping == "month"
    for name in (
        "data_profile",
        "source_binding",
        "data_quality_gate",
        "row_policy_refs",
        "field_policy_refs",
        "resolved_policies",
    ):
        assert getattr(child, name) == getattr(root_input, name)
    query = compile_analytics_query(
        catalog,
        child.query_spec.query_id,
        {p.parameter_name: p.value for p in child.parameter_bindings.parameters},
    )
    assert query.result_limit == root_input.query_spec.budget.row_limit
    assert child.query_spec.query_id == query_id
    assert plan.max_calls == 1 and len(plan.nodes) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"metric_ref": MetricRefV2(metric_id="sales_order_count", definition_version="v1")},
        {"metric_ref": MetricRefV2(metric_id="sales_amount_total", definition_version="v1")},
        {"metric_ref": MetricRefV2(metric_id="sales_amount_total", definition_version="v99")},
        {"dimension_ref": DimensionRefV2(dimension_id="sales_customer", definition_version="v1")},
        {"dimension_ref": DimensionRefV2(dimension_id="sales_month", definition_version="v2")},
        {"period_start": date(2024, 12, 1)},
        {"period_end_exclusive": date(2026, 2, 1)},
    ],
)
def test_candidate_cannot_change_root_semantics_or_widen_window(monkeypatch, change):
    values = _root(monkeypatch)
    with pytest.raises((ValueError, TypeError)):
        _compile(values, _candidate(values[2], **change))


@pytest.mark.parametrize(
    "change",
    [
        {"operation": "free_sql"},
        {"period_start": date(2025, 10, 2)},
        {"period_end_exclusive": date(2025, 9, 1)},
    ],
)
def test_candidate_revalidates_model_copy_before_compilation(monkeypatch, change):
    values = _root(monkeypatch)
    forged = _candidate(values[2]).model_copy(update=change)
    with pytest.raises((ValueError, TypeError)):
        _compile(values, forged)


def test_fingerprint_reuses_identical_physical_query_across_candidate_and_child_ids(monkeypatch):
    values = _root(monkeypatch)
    first, _ = _compile(values)
    second, _ = _compile(
        values,
        _candidate(values[2], candidate_id="candidate:another", operation="aggregate"),
        execution_input_id="child:another",
    )
    assert first.to_ref() != second.to_ref()
    assert execution.governed_analytics_query_fingerprint_v1(first) == (
        execution.governed_analytics_query_fingerprint_v1(second)
    )


@pytest.mark.parametrize("time_scope", [None, "2025", "2025-01-01", "2025-01-01/2024-12-31"])
def test_candidate_requires_explicit_original_directive_bounds(monkeypatch, time_scope):
    values = _root(monkeypatch, time_scope=time_scope)
    with pytest.raises((ValueError, TypeError)):
        _compile(values)


def test_candidate_must_fit_original_directive_even_when_root_query_is_wider(monkeypatch):
    values = _root(monkeypatch, time_scope="2025-01-01/2025-09-30")
    with pytest.raises((ValueError, TypeError)):
        _compile(values)


def test_candidate_must_fit_root_query_even_when_directive_is_wider(monkeypatch):
    values = _root(monkeypatch, period_end_exclusive=date(2025, 10, 1))
    with pytest.raises((ValueError, TypeError)):
        _compile(values)


def test_inclusive_directive_end_allows_december_and_does_not_change_root(monkeypatch):
    values = _root(monkeypatch)
    root_input = values[2]
    original = root_input.model_dump_json()
    child, _ = _compile(
        values,
        _candidate(root_input, period_start=date(2025, 12, 1), period_end_exclusive=YEAR_END),
    )
    assert child.query_spec.period_end_exclusive == YEAR_END
    assert root_input.model_dump_json() == original


@pytest.mark.parametrize("offset", [timedelta(seconds=-1), timedelta(minutes=5)])
def test_candidate_rejects_not_yet_valid_and_expired_grant(monkeypatch, offset):
    values = _root(monkeypatch)
    with pytest.raises((ValueError, TypeError)):
        _compile(values, now=values[2].scope_grant.issued_at + offset)


def test_candidate_rejects_naive_clock(monkeypatch):
    values = _root(monkeypatch)
    with pytest.raises((ValueError, TypeError)):
        _compile(values, now=values[2].scope_grant.issued_at.replace(tzinfo=None))


def test_candidate_stops_at_authorization_revalidation_deadline(monkeypatch):
    values = _root(monkeypatch, revalidate_after=timedelta(seconds=2))
    child, _ = _compile(values)
    assert child.scope_grant == values[2].scope_grant
    with pytest.raises((ValueError, TypeError)):
        _compile(values, now=values[2].scope_grant.authorization_revalidate_at)


def test_candidate_requires_distinct_child_input_identity(monkeypatch):
    values = _root(monkeypatch)
    with pytest.raises((ValueError, TypeError)):
        _compile(values, execution_input_id=values[2].execution_input_id)


def test_candidate_cannot_enter_through_existing_report_window(monkeypatch):
    values = _root(
        monkeypatch,
        report=True,
        period_start=date(2025, 10, 1),
        period_end_exclusive=date(2025, 11, 1),
    )
    assert values[2].report_window is not None
    with pytest.raises((ValueError, TypeError)):
        _compile(values)


def test_candidate_does_not_open_other_already_registered_metrics(monkeypatch):
    values = _root(monkeypatch, query_id="sales_actual_payable_by_month")
    with pytest.raises((ValueError, TypeError)):
        _compile(values)


@pytest.mark.parametrize(
    "field", ["content_hash", "query_spec", "scope_grant", "row_policy_refs", "field_policy_refs"]
)
def test_candidate_revalidates_untrusted_root_model_copy(monkeypatch, field):
    values = _root(monkeypatch)
    root_input = values[2]
    replacement = {
        "content_hash": "f" * 64,
        "query_spec": root_input.query_spec.model_copy(update={"query_template_hash": "f" * 64}),
        "scope_grant": root_input.scope_grant.model_copy(update={"authorized_source_ids": ()}),
        "row_policy_refs": (_ref("row-policy:foreign", "row-policy.v1", "f"),),
        "field_policy_refs": (_ref("field-policy:foreign", "field-policy.v1", "f"),),
    }[field]
    forged = root_input.model_copy(update={field: replacement})
    with pytest.raises((ValueError, TypeError)):
        _compile(values, root_input=forged)


@pytest.mark.parametrize(
    "field",
    [
        "query_id",
        "source_id",
        "data_profile",
        "source_binding",
        "data_quality_gate",
        "row_policy_refs",
        "field_policy_refs",
    ],
)
def test_candidate_rejects_replacement_runtime_closure(monkeypatch, field):
    values = _root(monkeypatch)
    closure = values[1]
    replacement = {
        "query_id": COUNT_QUERY,
        "source_id": "source:foreign",
        "data_profile": closure.data_profile.model_copy(update={"profile_version": "foreign.v1"}),
        "source_binding": closure.source_binding.model_copy(
            update={"binding_version": "foreign.v1"}
        ),
        "data_quality_gate": closure.data_quality_gate.model_copy(
            update={"accepted_for_aggregation": False}
        ),
        "row_policy_refs": (_ref("row-policy:foreign", "row-policy.v1", "f"),),
        "field_policy_refs": (_ref("field-policy:foreign", "field-policy.v1", "f"),),
    }[field]
    # Bypass dataclass construction so this checks the compiler's own boundary.
    forged = copy(closure)
    object.__setattr__(forged, field, replacement)
    with pytest.raises((ValueError, TypeError)):
        _compile(values, closure=forged)


def test_candidate_rejects_catalog_from_different_authorization(monkeypatch):
    values = _root(monkeypatch)
    different_catalog = _root(monkeypatch, role="admin")[0]
    with pytest.raises((ValueError, TypeError)):
        _compile(values, catalog=different_catalog)


@pytest.mark.parametrize("variant", ["dates", "metric_version", "authorization", "source_version"])
def test_query_fingerprint_distinguishes_real_query_authority_and_provenance(monkeypatch, variant):
    values = _root(monkeypatch)
    first, _ = _compile(values)
    if variant == "dates":
        second, _ = _compile(values, _candidate(values[2], period_start=date(2025, 9, 1)))
    else:
        kwargs = {
            "metric_version": {"metric_version": "v1"},
            "authorization": {"role": "admin"},
            "source_version": {"profile_updates": {"content_fingerprint": "e" * 64}},
        }[variant]
        second, _ = _compile(_root(monkeypatch, **kwargs))
    assert execution.governed_analytics_query_fingerprint_v1(first) != (
        execution.governed_analytics_query_fingerprint_v1(second)
    )


def test_query_fingerprint_rejects_forged_input_without_a_dispatch(monkeypatch):
    values = _root(monkeypatch)
    forged = values[2].model_copy(update={"content_hash": "f" * 64})
    with pytest.raises((ValueError, TypeError)):
        execution.governed_analytics_query_fingerprint_v1(forged)
