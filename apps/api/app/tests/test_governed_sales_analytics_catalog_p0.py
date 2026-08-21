from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.dimension_registry import P0_FIRST_SLICE_DIMENSION_IDS
from app.domain.analytics.metric_registry import SOURCE_CURRENCY_UNCONFIRMED_LIMITATION
from app.domain.analytics.source_binding import P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2
from app.domain.db.catalog import (
    P0_SALES_DEFAULT_METRIC_IDS,
    P0_SALES_DIMENSION_IDS,
    P0_SALES_LOCKED_COMPANION_METRIC_IDS,
    P0_SALES_METRIC_IDS,
    P0_SALES_MONTHLY_QUERY_ID,
    P0_SALES_PARAMETER_NAMES,
    P0_SALES_RESULT_FIELDS,
    build_p0_sales_analytics_catalog,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

NOW = datetime(2026, 8, 21, 12, tzinfo=UTC)


def _profile(**updates: object) -> SingleSourceDataProfileV1:
    values: dict[str, object] = {
        "profile_id": "profile:or-sales-observed-20260821",
        "revision": 1,
        "profile_version": "or-sales-observed.2026-08-21.1",
        "profile_family": "or-ep-operational.v1",
        "source_system": "or-sales-operational",
        "source_role": "sales",
        "source_binding_version": P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        "schema_fingerprint": "a" * 64,
        "content_fingerprint": "b" * 64,
        "source_observed_at": NOW,
        "data_as_of": NOW - timedelta(minutes=5),
        "row_count": 10,
        "date_ranges": (
            {
                "time_role_id": "sales_order_period",
                "range_start": datetime(2020, 1, 1, tzinfo=UTC),
                "range_end": datetime(2026, 8, 1, tzinfo=UTC),
                "non_null_row_count": 10,
            },
        ),
        "key_uniqueness": (
            {
                "semantic_key_id": "source_order_id",
                "observed_row_count": 10,
                "distinct_key_count": 10,
                "null_key_count": 0,
                "duplicate_key_count": 0,
                "is_unique": True,
                "is_non_null": True,
            },
        ),
        "data_quality": (
            {
                "quality_metric_id": "key_valid_ratio",
                "value": Decimal("1"),
                "unit": "ratio",
                "status": "pass",
            },
        ),
        "limitations": (),
    }
    values.update(updates)
    return SingleSourceDataProfileV1.create(**values)


def _grant(profile: SingleSourceDataProfileV1, **updates: object) -> AuthorizedScopeGrant:
    values: dict[str, object] = {
        "grant_id": "grant:p0-sales-monthly",
        "request_id": "request:p0-sales-monthly",
        "trace_id": "request:p0-sales-monthly",
        "actor_id": "owner-1",
        "role": "analyst",
        "workspace": "business",
        "capability_registry_version": "capability-registry.v1",
        "data_profile_version": profile.profile_version,
        "source_binding_version": profile.source_binding_version,
        "requested_goal_types": ("business.descriptive_analysis",),
        "authorized_goal_types": ("business.descriptive_analysis",),
        "authorized_capability_ids": ("descriptive_analytics",),
        "authorized_source_ids": ("or-sales-operational",),
        "authorized_entity_ids": (),
        "row_policy_refs": ("row-policy:p0-sales.v1",),
        "field_policy_refs": ("field-policy:p0-sales.v1",),
        "scope_outcome": "full",
        "issued_at": NOW,
        "expires_at": NOW + timedelta(minutes=5),
    }
    values.update(updates)
    return AuthorizedScopeGrant.model_validate(values)


def test_p0_catalog_closes_real_profile_binding_scope_policies_and_budget() -> None:
    profile = _profile()
    grant = _grant(profile)
    catalog = build_p0_sales_analytics_catalog(profile=profile, grant=grant)
    item = catalog.resolve_analytics(P0_SALES_MONTHLY_QUERY_ID)

    assert item.metric_ids == P0_SALES_METRIC_IDS
    assert P0_SALES_DEFAULT_METRIC_IDS == (
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
    )
    assert P0_SALES_LOCKED_COMPANION_METRIC_IDS == (
        "locked_sales_order_count",
        "locked_sales_amount_total",
        "locked_sales_actual_payable_total",
    )
    assert item.dimension_ids == P0_SALES_DIMENSION_IDS == P0_FIRST_SLICE_DIMENSION_IDS
    assert item.dimension_ids == ("sales_month",)
    assert item.result_fields == P0_SALES_RESULT_FIELDS
    assert tuple(parameter.name for parameter in item.parameters) == P0_SALES_PARAMETER_NAMES
    assert item.included_statuses == (4, 5)
    assert item.separately_reported_statuses == (7,)
    assert item.separate_status_result_fields == (
        "locked_sales_order_count",
        "locked_sales_amount_total",
        "locked_sales_actual_payable_total",
    )
    assert set(item.separate_status_result_fields) <= set(item.metric_ids)
    assert not set(item.separate_status_result_fields) & set(P0_SALES_DEFAULT_METRIC_IDS)
    assert item.status_policy_refs == (
        "sales_order_metric_validity.v1",
        "locked_sales_order_only.v1",
    )
    assert item.fact_grain == "sales_order_head"
    assert item.dedupe_key_refs == ("source_order_id",)
    assert item.data_profile_ref == profile.to_ref()
    assert item.source_binding_ref.artifact_schema_version == "sales-logistics-source-binding.v2"
    assert item.scope_grant_ref == grant.to_execution_ref()
    assert item.row_policy_refs == grant.row_policy_refs
    assert item.field_policy_refs == grant.field_policy_refs
    assert item.budget.timeout_ms > 0
    assert item.budget.row_limit == 120
    assert item.budget.byte_budget > 0
    assert item.limitation_codes == (SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,)


def test_p0_oracle_template_dedupes_order_head_before_monthly_aggregation() -> None:
    profile = _profile()
    catalog = build_p0_sales_analytics_catalog(profile=profile, grant=_grant(profile))
    sql = catalog.execution_sql_template(P0_SALES_MONTHLY_QUERY_ID).upper()

    assert "FROM DISSUSER.OR_ORDER" in sql
    assert "PARTITION BY O.ORDERID" in sql
    assert "WHERE DEDUPE_RANK = 1" in sql
    assert "O.ORDERSTATE IN (4, 5, 7)" in sql
    assert "TRUNC(ORDER_DATE, 'MM')" in sql
    assert "ORDER_STATE IN (4, 5) THEN 1 ELSE 0 END) AS SALES_ORDER_COUNT" in sql
    assert "ORDER_STATE = 7 THEN 1 ELSE 0 END) AS LOCKED_SALES_ORDER_COUNT" in sql
    assert "ORDER_STATE = 7 THEN TOTAL_AMOUNT ELSE 0 END) AS LOCKED_SALES_AMOUNT_TOTAL" in sql
    assert (
        "ORDER_STATE = 7 THEN ACTUAL_PAYABLE_AMOUNT ELSE 0 END) AS LOCKED_SALES_ACTUAL_PAYABLE_TOTAL"
        in sql
    )
    assert "ORDER_STATE = 7" not in sql.split("AS SALES_ORDER_COUNT", 1)[0]
    assert " JOIN " not in sql
    assert "OR_ORDERPRODUCT" not in sql
    assert "EP_EXPRESSORDER" not in sql


def test_public_analytics_descriptor_never_exposes_physical_or_pii_fields() -> None:
    profile = _profile()
    item = build_p0_sales_analytics_catalog(
        profile=profile,
        grant=_grant(profile),
    ).resolve_analytics(P0_SALES_MONTHLY_QUERY_ID)
    public_text = repr(item).upper()

    for forbidden in (
        "DISSUSER",
        "OR_ORDER",
        "ORDERID",
        "TOTALAMOUNT",
        "REALTOTALPRICE",
        "CELLPHONE",
        "SHIPTO",
        "ADDRESS",
        "SALES_DB",
    ):
        assert forbidden not in public_text


def test_unknown_query_field_and_parameter_names_fail_closed() -> None:
    profile = _profile()
    catalog = build_p0_sales_analytics_catalog(profile=profile, grant=_grant(profile))

    with pytest.raises(ValueError, match="not registered"):
        catalog.resolve_analytics("analytics.unregistered.v1")
    with pytest.raises(ValueError, match="not registered"):
        catalog.require_analytics_result_fields(
            P0_SALES_MONTHLY_QUERY_ID,
            ("period_month", "TOTALAMOUNT"),
        )
    with pytest.raises(ValueError, match="exactly match"):
        catalog.require_analytics_parameter_names(
            P0_SALES_MONTHLY_QUERY_ID,
            ("period_start", "arbitrary_filter"),
        )
    with pytest.raises(ValueError, match="exactly match"):
        catalog.require_analytics_parameter_names(
            P0_SALES_MONTHLY_QUERY_ID,
            ("period_start",),
        )


def test_catalog_accepts_explicit_default_or_six_metric_requests_only() -> None:
    profile = _profile()
    catalog = build_p0_sales_analytics_catalog(profile=profile, grant=_grant(profile))

    assert (
        catalog.require_analytics_metric_ids(
            P0_SALES_MONTHLY_QUERY_ID,
            P0_SALES_DEFAULT_METRIC_IDS,
        )
        == P0_SALES_DEFAULT_METRIC_IDS
    )
    assert (
        catalog.require_analytics_metric_ids(
            P0_SALES_MONTHLY_QUERY_ID,
            P0_SALES_METRIC_IDS,
        )
        == P0_SALES_METRIC_IDS
    )

    for invalid in ((), ("sales_order_count", "sales_order_count"), ("TOTALAMOUNT",)):
        with pytest.raises(ValueError):
            catalog.require_analytics_metric_ids(P0_SALES_MONTHLY_QUERY_ID, invalid)


def test_profile_must_be_a_real_self_verifying_or_sales_observation() -> None:
    profile = _profile()
    fake = profile.model_copy(update={"content_hash": "0" * 64})
    with pytest.raises(ValidationError, match="content hash mismatch"):
        build_p0_sales_analytics_catalog(profile=fake, grant=_grant(profile))

    wrong_binding = _profile(source_binding_version="unapproved-binding.v1")
    with pytest.raises(ValueError, match="resolved OR sales DataProfile"):
        build_p0_sales_analytics_catalog(
            profile=wrong_binding,
            grant=_grant(wrong_binding),
        )

    duplicate_key = _profile(
        key_uniqueness=(
            {
                "semantic_key_id": "source_order_id",
                "observed_row_count": 10,
                "distinct_key_count": 9,
                "null_key_count": 0,
                "duplicate_key_count": 1,
                "is_unique": False,
                "is_non_null": True,
            },
        )
    )
    with pytest.raises(ValueError, match="unique, non-null"):
        build_p0_sales_analytics_catalog(
            profile=duplicate_key,
            grant=_grant(duplicate_key),
        )


@pytest.mark.parametrize(
    "grant_updates",
    (
        {"authorized_capability_ids": ()},
        {"authorized_source_ids": ()},
        {"row_policy_refs": ()},
        {"field_policy_refs": ()},
        {"data_profile_version": "another-profile.v1"},
        {"source_binding_version": "another-binding.v1"},
    ),
)
def test_scope_profile_binding_and_policy_closure_fail_closed(
    grant_updates: dict[str, object],
) -> None:
    profile = _profile()
    grant = _grant(profile, **grant_updates)

    with pytest.raises(ValueError):
        build_p0_sales_analytics_catalog(profile=profile, grant=grant)
