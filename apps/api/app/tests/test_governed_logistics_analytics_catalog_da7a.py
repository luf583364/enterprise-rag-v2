from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.data_quality import (
    SalesLogisticsDataQualityGateV1,
    SalesLogisticsDataQualityPolicyV1,
    build_logistics_shipment_profile_quality_gate,
)
from app.domain.analytics.metric_registry import governed_metric_by_id
from app.domain.analytics.source_binding import (
    P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.domain.db import catalog as db_catalog
from app.domain.db.catalog import (
    DA7A_LOGISTICS_DIMENSION_IDS,
    DA7A_LOGISTICS_METRIC_IDS,
    DA7A_LOGISTICS_MONTHLY_QUERY_ID,
    DA7A_LOGISTICS_PARAMETER_NAMES,
    DA7A_LOGISTICS_RESULT_FIELDS,
    ORACLE_LOGISTICS_PROFILE_QUERY_ID,
    ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS,
    build_da7a_logistics_analytics_catalog,
    build_oracle_logistics_profile_query_catalog,
)
from app.domain.db.executor import RoutingSqlExecutor, SqlCancellationToken
from app.domain.db.sql_builder import (
    SqlQuery,
    compile_analytics_query,
    compile_registered_readonly_query,
    require_catalog_compiled_query,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.infrastructure.db.oracle_executor import OracleCancellationToken

NOW = datetime(2026, 8, 21, 12, tzinfo=UTC)
PROFILE_DATA_AS_OF = datetime(2026, 8, 1, tzinfo=UTC)
CARRIER_FREIGHT_LIMITATION = "CARRIER_FREIGHT_RAW_SEMANTICS_UNCONFIRMED"


def _profile(**updates: object) -> SingleSourceDataProfileV1:
    values: dict[str, object] = {
        "profile_id": "profile:ep-logistics-observed-20260821",
        "revision": 1,
        "profile_version": "ep-logistics-observed.2026-08-21.1",
        "profile_family": "or-ep-operational.v1",
        "source_system": "ep-logistics-operational",
        "source_role": "logistics",
        "source_binding_version": (P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version),
        "schema_fingerprint": "c" * 64,
        "content_fingerprint": "d" * 64,
        "source_observed_at": NOW,
        "data_as_of": PROFILE_DATA_AS_OF,
        "row_count": 10,
        "date_ranges": (
            {
                "time_role_id": "shipment_leave_out_period",
                "range_start": datetime(2020, 1, 1, tzinfo=UTC),
                "range_end": PROFILE_DATA_AS_OF,
                "non_null_row_count": 8,
            },
        ),
        "key_uniqueness": (
            {
                "semantic_key_id": "source_shipment_id",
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
                "quality_metric_id": "source_shipment_id_valid_ratio",
                "value": Decimal("1"),
                "unit": "ratio",
                "status": "pass",
            },
            {
                "quality_metric_id": "source_shipment_id_unique_ratio",
                "value": Decimal("1"),
                "unit": "ratio",
                "status": "pass",
            },
            {
                "quality_metric_id": "actual_outbound_transport_tonne_valid_ratio",
                "value": Decimal("1"),
                "unit": "ratio",
                "status": "pass",
            },
            {
                "quality_metric_id": "actual_outbound_transport_tonne_negative_presence",
                "value": Decimal("0"),
                "unit": "count",
                "status": "pass",
            },
            {
                "quality_metric_id": "carrier_freight_semantics_confirmed_ratio",
                "value": Decimal("0"),
                "unit": "ratio",
                "status": "unconfirmed",
                "limitation_code": CARRIER_FREIGHT_LIMITATION,
            },
        ),
        "limitations": (CARRIER_FREIGHT_LIMITATION,),
    }
    values.update(updates)
    return SingleSourceDataProfileV1.create(**values)


def _gate(profile: SingleSourceDataProfileV1) -> SalesLogisticsDataQualityGateV1:
    policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id="data-quality-policy:ep-logistics-profile-observation",
        revision=1,
        policy_version="ep-logistics-profile-observation.v1",
        sentinel_date_rules=(),
    )
    return build_logistics_shipment_profile_quality_gate(
        gate_id="data-quality-gate:ep-logistics-da7a-test",
        revision=1,
        profile=profile,
        policy=policy,
    )


def _grant(profile: SingleSourceDataProfileV1, **updates: object) -> AuthorizedScopeGrant:
    values: dict[str, object] = {
        "grant_id": "grant:da7a-logistics-monthly",
        "request_id": "request:da7a-logistics-monthly",
        "trace_id": "request:da7a-logistics-monthly",
        "actor_id": "owner-1",
        "role": "analyst",
        "workspace": "business",
        "capability_registry_version": "capability-registry.v1",
        "data_profile_version": profile.profile_version,
        "source_binding_version": profile.source_binding_version,
        "requested_goal_types": ("business.descriptive_analysis",),
        "authorized_goal_types": ("business.descriptive_analysis",),
        "authorized_capability_ids": ("descriptive_analytics",),
        "authorized_source_ids": ("ep-logistics-operational",),
        "authorized_entity_ids": (),
        "row_policy_refs": ("row-policy:da7a-logistics.v1",),
        "field_policy_refs": ("field-policy:da7a-logistics.v1",),
        "scope_outcome": "full",
        "issued_at": NOW,
        "expires_at": NOW + timedelta(minutes=5),
    }
    values.update(updates)
    return AuthorizedScopeGrant.model_validate(values)


def _catalog():
    profile = _profile()
    return build_da7a_logistics_analytics_catalog(
        profile=profile,
        data_quality_gate=_gate(profile),
        grant=_grant(profile),
    )


def test_da7a_catalog_closes_profile_binding_scope_status_and_budget() -> None:
    profile = _profile()
    grant = _grant(profile)
    catalog = build_da7a_logistics_analytics_catalog(
        profile=profile,
        data_quality_gate=_gate(profile),
        grant=grant,
    )
    item = catalog.resolve_analytics(DA7A_LOGISTICS_MONTHLY_QUERY_ID)

    assert item.metric_ids == DA7A_LOGISTICS_METRIC_IDS == ("delivery_quantity_total",)
    assert item.dimension_ids == DA7A_LOGISTICS_DIMENSION_IDS
    assert item.time_role_id == "shipment_leave_out_period"
    assert item.result_fields == DA7A_LOGISTICS_RESULT_FIELDS
    assert tuple(parameter.name for parameter in item.parameters) == (
        DA7A_LOGISTICS_PARAMETER_NAMES
    )
    assert tuple(parameter.value_type for parameter in item.parameters) == ("date", "date")
    assert item.included_statuses == (6, 7, 8)
    assert item.separately_reported_statuses == ()
    assert item.status_policy_refs == ("actual_outbound_delivery_validity.v1",)
    assert item.fact_grain == "logistics_shipment"
    assert item.dedupe_key_refs == ("source_shipment_id",)
    assert item.data_profile_ref == profile.to_ref()
    assert item.source_binding_ref.artifact_schema_version == ("sales-logistics-source-binding.v2")
    assert item.scope_grant_ref == grant.to_execution_ref()
    assert item.row_policy_refs == grant.row_policy_refs
    assert item.field_policy_refs == grant.field_policy_refs
    assert item.budget.timeout_ms == 15_000
    assert item.budget.row_limit == 120
    assert item.budget.byte_budget == 1_048_576
    assert catalog.execution_db_slot(item.id) == "express_db"


def test_da7a_oracle_template_dedupes_before_monthly_outbound_sum() -> None:
    catalog = _catalog()
    sql = catalog.execution_sql_template(DA7A_LOGISTICS_MONTHLY_QUERY_ID).upper()

    assert "FROM EXPUSER.EP_EXPRESSORDER E" in sql
    assert "PARTITION BY E.EXPRESSORDERID" in sql
    assert "WHERE DEDUPE_RANK = 1" in sql
    assert "E.STATE IN (6, 7, 8)" in sql
    assert "E.LEAVEOUTDATE IS NOT NULL" in sql
    assert "TRUNC(LEAVE_OUT_DATE, 'MM')" in sql
    assert "SUM(TRANSPORT_TONNE) AS L7_M01" in sql
    assert sql.endswith("WHERE ROWNUM <= 120")
    assert "FETCH FIRST" not in sql
    assert " LIMIT " not in f" {sql} "
    assert sql.count("ROWNUM") == 1
    for forbidden in (
        " JOIN ",
        "ORDERNUMS",
        "DELIVERYTIME",
        "EXPFREIGHT",
        "SENDERCOMPANY",
        "PHONE",
        "ADDRESS",
        "DRIVER",
        "VEHICLE",
    ):
        assert forbidden not in sql


def test_da7a_public_descriptor_and_result_shape_hide_physical_fields() -> None:
    catalog = _catalog()
    item = catalog.resolve_analytics(DA7A_LOGISTICS_MONTHLY_QUERY_ID)
    aliases = catalog.execution_result_aliases(item.id)

    assert aliases == ("l7_month", "l7_m01")
    assert not set(aliases) & set(item.result_fields)
    assert all(len(alias.encode("ascii")) <= 30 for alias in aliases)
    public_text = repr(item).upper()
    for forbidden in (
        "EXPUSER",
        "EP_EXPRESSORDER",
        "EXPRESSORDERID",
        "TRANSPORTTONNE",
        "LEAVEOUTDATE",
        "EXPRESS_DB",
        "L7_M01",
        "ORDERNUMS",
        "DELIVERYTIME",
        "EXPFREIGHT",
    ):
        assert forbidden not in public_text


def test_da7a_compiler_closes_dates_db_slot_budget_and_fake_executor() -> None:
    catalog = _catalog()
    query = compile_analytics_query(
        catalog,
        DA7A_LOGISTICS_MONTHLY_QUERY_ID,
        {
            "period_end_exclusive": date(2022, 7, 1),
            "period_start": date(2022, 6, 1),
        },
    )

    assert query.params == ("2022-06-01", "2022-07-01")
    assert query.db_slot == "express_db"
    assert query.result_limit == 120
    assert query.timeout_ms == 15_000
    assert query.byte_budget == 1_048_576
    assert query.sql.count("TO_DATE(%s, 'YYYY-MM-DD')") == 2
    assert tuple(query.columns) == ("l7_month", "l7_m01")
    assert query.allowed_fields == query.columns

    class _CaptureExecutor:
        def __init__(self) -> None:
            self.calls: list[tuple[SqlQuery, SqlCancellationToken | None]] = []

        def execute(
            self,
            compiled: SqlQuery,
            *,
            cancellation_token: SqlCancellationToken | None = None,
        ) -> list[list[object]]:
            self.calls.append((compiled, cancellation_token))
            return [["2022-06", Decimal("12.5")]]

    executor = _CaptureExecutor()
    token = OracleCancellationToken()
    rows = RoutingSqlExecutor({"express_db": executor}).execute(
        query,
        cancellation_token=token,
    )

    assert rows == [["2022-06", Decimal("12.5")]]
    assert executor.calls == [(query, token)]


def test_da7a_compile_rejects_untyped_extra_missing_and_forged_inputs() -> None:
    catalog = _catalog()
    values = {
        "period_start": date(2022, 6, 1),
        "period_end_exclusive": date(2022, 7, 1),
    }
    with pytest.raises(ValueError, match="exactly match"):
        compile_analytics_query(
            catalog,
            DA7A_LOGISTICS_MONTHLY_QUERY_ID,
            {"period_start": values["period_start"]},
        )
    with pytest.raises(ValueError, match="exactly match"):
        compile_analytics_query(
            catalog,
            DA7A_LOGISTICS_MONTHLY_QUERY_ID,
            {**values, "ORDERNUMS": "forbidden"},
        )
    with pytest.raises(ValueError, match="requires a date"):
        compile_analytics_query(
            catalog,
            DA7A_LOGISTICS_MONTHLY_QUERY_ID,
            {**values, "period_start": "2022-06-01"},
        )

    query = compile_analytics_query(
        catalog,
        DA7A_LOGISTICS_MONTHLY_QUERY_ID,
        values,
    )
    forged = query.model_copy(update={"db_slot": "sales_db"})
    with pytest.raises(ValueError, match="metadata"):
        require_catalog_compiled_query(forged, catalog)


def test_logistics_profile_catalog_is_aggregate_only_and_compiles_parameter_free() -> None:
    catalog = build_oracle_logistics_profile_query_catalog()
    item = catalog.resolve(ORACLE_LOGISTICS_PROFILE_QUERY_ID)
    query = compile_registered_readonly_query(
        catalog,
        ORACLE_LOGISTICS_PROFILE_QUERY_ID,
        {},
    )
    normalized = " ".join(query.sql.upper().split())

    assert item.result_fields == ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS
    assert item.max_rows == 1
    assert item.timeout_ms == 15_000
    assert item.byte_budget == 1_048_576
    assert item.sensitive_fields == ()
    assert query.db_slot == "express_db"
    assert query.params == ()
    assert query.columns == list(ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS)
    assert query.timeout_ms == item.timeout_ms
    assert query.byte_budget == item.byte_budget
    assert "FROM EXPUSER.EP_EXPRESSORDER E" in normalized
    assert normalized.count("E.STATE IN (6, 7, 8) AND E.LEAVEOUTDATE IS NOT NULL") == 6
    assert "FROM ALL_TAB_COLUMNS" in normalized
    assert "OWNER = 'EXPUSER'" in normalized
    assert "TABLE_NAME = 'EP_EXPRESSORDER'" in normalized
    for forbidden in (
        "ORDERNUMS",
        "DELIVERYTIME",
        "EXPFREIGHT",
        "SENDERCOMPANY",
        "PHONE",
        "ADDRESS",
        "DRIVER",
        "VEHICLE",
    ):
        assert forbidden not in normalized

    for update in (
        {"timeout_ms": item.timeout_ms - 1},
        {"byte_budget": item.byte_budget - 1},
    ):
        with pytest.raises(ValueError, match="metadata"):
            require_catalog_compiled_query(query.model_copy(update=update), catalog)


@pytest.mark.parametrize(
    "updates",
    (
        {"timeout_ms": 0},
        {"timeout_ms": True},
        {"byte_budget": 0},
        {"byte_budget": False},
    ),
)
def test_readonly_catalog_budget_must_be_a_positive_integer(
    updates: dict[str, object],
) -> None:
    item = build_oracle_logistics_profile_query_catalog().resolve(ORACLE_LOGISTICS_PROFILE_QUERY_ID)

    with pytest.raises(ValueError, match="positive integer"):
        replace(item, **updates)


@pytest.mark.parametrize(
    "profile_updates,grant_updates",
    (
        ({"source_binding_version": "unpublished.v1"}, {}),
        ({}, {"authorized_source_ids": ()}),
        ({}, {"row_policy_refs": ()}),
        ({}, {"field_policy_refs": ()}),
        ({}, {"data_profile_version": "another-profile.v1"}),
    ),
)
def test_da7a_profile_binding_and_scope_closure_fail_closed(
    profile_updates: dict[str, object],
    grant_updates: dict[str, object],
) -> None:
    profile = _profile(**profile_updates)
    grant = _grant(profile, **grant_updates)
    gate_profile = profile if not profile_updates else _profile()

    with pytest.raises(ValueError):
        build_da7a_logistics_analytics_catalog(
            profile=profile,
            data_quality_gate=_gate(gate_profile),
            grant=grant,
        )


def test_da7a_catalog_requires_an_explicit_quality_gate() -> None:
    profile = _profile()

    with pytest.raises(TypeError, match="data_quality_gate"):
        build_da7a_logistics_analytics_catalog(  # type: ignore[call-arg]
            profile=profile,
            grant=_grant(profile),
        )


def test_da7a_profile_gate_rejects_unexecuted_1900_row_policy() -> None:
    profile = _profile(
        date_ranges=(
            {
                "time_role_id": "shipment_leave_out_period",
                "range_start": datetime(1900, 1, 1, tzinfo=UTC),
                "range_end": PROFILE_DATA_AS_OF,
                "non_null_row_count": 8,
            },
        )
    )
    policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id="data-quality-policy:ep-logistics-unexecuted-1900",
        revision=1,
        policy_version="ep-logistics-unexecuted-1900.v1",
        sentinel_date_rules=(
            {
                "rule_id": "suspected-1900-date.v1",
                "suspected_value": datetime(1900, 1, 1, tzinfo=UTC),
                "affected_time_role_ids": ("shipment_leave_out_period",),
                "disposition": "reject_time_aggregation",
                "limitation_code": "SUSPECTED_1900_DATE",
            },
        ),
    )

    with pytest.raises(ValueError, match="unexecuted row-level policy rules"):
        build_logistics_shipment_profile_quality_gate(
            gate_id="data-quality-gate:ep-logistics-unexecuted-1900",
            revision=1,
            profile=profile,
            policy=policy,
        )


@pytest.mark.parametrize(
    "query_id",
    (
        "order_shipment_fulfillment",
        "order_fulfillment_rate",
    ),
)
def test_da7a_catalog_does_not_publish_disabled_fulfillment_queries(query_id: str) -> None:
    with pytest.raises(ValueError, match="analytics query is not registered"):
        _catalog().resolve_analytics(query_id)


@pytest.mark.parametrize(
    ("metric_id", "expected_availability"),
    (
        ("fulfillment_ratio", "disabled"),
        ("order_fulfillment_rate", "disabled"),
        ("order_shipment_quantity_gap", "disabled"),
        ("shipment_delivery_rate", "pending_owner_confirmation"),
    ),
)
def test_da7a_cannot_promote_disabled_or_pending_fulfillment_metrics(
    metric_id: str,
    expected_availability: str,
) -> None:
    definition = governed_metric_by_id(metric_id)

    assert definition.availability == expected_availability
    assert definition.limitation_codes
    with pytest.raises(ValueError, match="not production-ready"):
        definition.require_production_ready()


@pytest.mark.parametrize(
    "profile_updates",
    (
        {
            "row_count": 0,
            "date_ranges": (
                {
                    "time_role_id": "shipment_leave_out_period",
                    "range_start": PROFILE_DATA_AS_OF,
                    "range_end": PROFILE_DATA_AS_OF,
                    "non_null_row_count": 0,
                },
            ),
            "key_uniqueness": (
                {
                    "semantic_key_id": "source_shipment_id",
                    "observed_row_count": 0,
                    "distinct_key_count": 0,
                    "null_key_count": 0,
                    "duplicate_key_count": 0,
                    "is_unique": True,
                    "is_non_null": True,
                },
            ),
        },
        {
            "key_uniqueness": (
                {
                    "semantic_key_id": "source_shipment_id",
                    "observed_row_count": 10,
                    "distinct_key_count": 1,
                    "null_key_count": 0,
                    "duplicate_key_count": 0,
                    "is_unique": True,
                    "is_non_null": True,
                },
            ),
        },
        {
            "date_ranges": (
                {
                    "time_role_id": "shipment_leave_out_period",
                    "range_start": datetime(2020, 1, 1, tzinfo=UTC),
                    "range_end": PROFILE_DATA_AS_OF,
                    "non_null_row_count": 0,
                },
            ),
        },
        {
            "date_ranges": (
                {
                    "time_role_id": "shipment_leave_out_period",
                    "range_start": datetime(2020, 1, 1, tzinfo=UTC),
                    "range_end": PROFILE_DATA_AS_OF - timedelta(days=1),
                    "non_null_row_count": 8,
                },
            ),
        },
    ),
)
def test_da7a_catalog_rejects_zero_or_partial_profile_observations(
    profile_updates: dict[str, object],
) -> None:
    profile = _profile(**profile_updates)
    accepted_gate = _gate(_profile())

    with pytest.raises(ValueError):
        build_da7a_logistics_analytics_catalog(
            profile=profile,
            data_quality_gate=accepted_gate,
            grant=_grant(profile),
        )


def test_da7a_catalog_rejects_mismatched_tampered_or_rejected_quality_gate() -> None:
    profile = _profile()
    accepted_gate = _gate(profile)
    other_profile = _profile(
        profile_id="profile:ep-logistics-other",
        profile_version="ep-logistics-other.v1",
    )
    mismatched_gate = _gate(other_profile)
    tampered_gate = accepted_gate.model_copy(update={"content_hash": "0" * 64})
    rejected_payload = accepted_gate.model_dump(exclude={"schema_version", "content_hash"})
    rejected_payload["accepted_for_aggregation"] = False
    rejected_payload["findings"] = (
        *accepted_gate.findings,
        {
            "code": "LOGISTICS_PROFILE_REJECTED",
            "severity": "error",
            "entity_kind": "logistics_shipment",
            "record_ref": "profile-scope",
            "field_name": "transport_tonne",
            "limitation_code": "LOGISTICS_PROFILE_REJECTED",
        },
    )
    rejected_gate = SalesLogisticsDataQualityGateV1.create(**rejected_payload)

    for gate in (mismatched_gate, tampered_gate, rejected_gate):
        with pytest.raises(ValueError):
            build_da7a_logistics_analytics_catalog(
                profile=profile,
                data_quality_gate=gate,
                grant=_grant(profile),
            )


def test_da7a_sql_validators_reject_forbidden_scope_and_invalid_caps() -> None:
    catalog = _catalog()
    sql = catalog.execution_sql_template(DA7A_LOGISTICS_MONTHLY_QUERY_ID)
    aliases = catalog.execution_result_aliases(DA7A_LOGISTICS_MONTHLY_QUERY_ID)

    for unsafe in (
        sql.replace("e.TRANSPORTTONNE", "e.EXPFREIGHT"),
        sql.replace(
            "FROM EXPUSER.EP_EXPRESSORDER e",
            "FROM EXPUSER.EP_EXPRESSORDER e JOIN EXPUSER.EP_DRIVER d ON 1=1",
        ),
        sql.replace("WHERE ROWNUM <= 120", "WHERE ROWNUM <= 121"),
        sql.removesuffix("\n)\nWHERE ROWNUM <= 120") + "\n)\nFETCH FIRST 120 ROWS ONLY",
    ):
        with pytest.raises(ValueError):
            db_catalog._validate_da7a_logistics_sql(
                unsafe,
                row_limit=120,
                execution_aliases=aliases,
            )

    profile_sql = (
        build_oracle_logistics_profile_query_catalog()
        .resolve(ORACLE_LOGISTICS_PROFILE_QUERY_ID)
        .sql
    )
    with pytest.raises(ValueError):
        db_catalog._validate_oracle_logistics_profile_sql(
            profile_sql.replace("THEN e.TRANSPORTTONNE", "THEN e.EXPFREIGHT", 1)
        )
