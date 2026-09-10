from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

import pytest

from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.data_quality import (
    GrainGateV1,
    SalesLogisticsDataQualityGateV1,
    SalesLogisticsDataQualityPolicyV1,
)
from app.domain.analytics.source_binding import (
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2,
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.domain.db import catalog as db_catalog
from app.domain.db.catalog import (
    LF_ACCEPTANCE_EXECUTION_RESULT_MAP,
    LF_ACCEPTANCE_PARAMETER_NAMES,
    LF_ACCEPTANCE_QUERY_IDS,
    LF_ACCEPTANCE_RESULT_FIELDS,
    LF_LOGISTICS_SOURCE_ID,
    LF_SALES_SOURCE_ID,
    build_lf_acceptance_analytics_catalog,
)
from app.domain.db.sql_builder import compile_analytics_query, require_catalog_compiled_query
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

NOW = datetime(2026, 8, 24, 12, tzinfo=UTC)
SALES_AS_OF = datetime(2025, 12, 31, 16, 42, 29, tzinfo=UTC)
LOGISTICS_AS_OF = datetime(2025, 12, 31, tzinfo=UTC)


def _profile(role: str, **updates: object) -> SingleSourceDataProfileV1:
    is_sales = role == "sales"
    values: dict[str, object] = {
        "profile_id": f"profile:lf-{role}-acceptance",
        "revision": 1,
        "profile_version": f"lf-{role}-acceptance.2026-08-24.1",
        "profile_family": "lf-acceptance.v1",
        "source_system": LF_SALES_SOURCE_ID if is_sales else LF_LOGISTICS_SOURCE_ID,
        "source_role": role,
        "source_binding_version": (
            LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version
            if is_sales
            else LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.binding_version
        ),
        "schema_fingerprint": ("a" if is_sales else "b") * 64,
        "content_fingerprint": ("c" if is_sales else "d") * 64,
        "source_observed_at": NOW,
        "data_as_of": SALES_AS_OF if is_sales else LOGISTICS_AS_OF,
        "row_count": 10,
        "date_ranges": (
            {
                "time_role_id": ("sales_order_period" if is_sales else "shipment_leave_out_period"),
                "range_start": datetime(2024, 1, 1, tzinfo=UTC),
                "range_end": SALES_AS_OF if is_sales else LOGISTICS_AS_OF,
                "non_null_row_count": 10,
            },
        ),
        "key_uniqueness": (
            {
                "semantic_key_id": "source_order_id" if is_sales else "source_shipment_id",
                "observed_row_count": 10,
                "distinct_key_count": 8,
                "null_key_count": 0,
                "duplicate_key_count": 2,
                "is_unique": False,
                "is_non_null": True,
            },
        ),
        "data_quality": (
            {
                "quality_metric_id": "eligible_logical_fact_count",
                "value": Decimal("8"),
                "unit": "count",
                "status": "pass",
            },
        ),
        "limitations": (),
    }
    values.update(updates)
    return SingleSourceDataProfileV1.create(**values)


def _gate(profile: SingleSourceDataProfileV1, role: str) -> SalesLogisticsDataQualityGateV1:
    policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id=f"data-quality-policy:lf-{role}",
        revision=1,
        policy_version=f"lf-{role}.v1",
        sentinel_date_rules=(),
    )
    target = "sales_order" if role == "sales" else "logistics_shipment"
    grains = tuple(
        GrainGateV1(
            entity_kind=entity,
            dedupe_key_id={
                "sales_order": "source_order_id",
                "sales_order_item": "source_order_item_id",
                "logistics_shipment": "source_shipment_id",
                "bridge": "source_order_id+source_shipment_id",
            }[entity],
            input_row_count=8 if entity == target else 0,
            unique_row_count=8 if entity == target else 0,
            duplicate_row_count=0,
            aggregation_eligible=True,
        )
        for entity in ("sales_order", "sales_order_item", "logistics_shipment", "bridge")
    )
    return SalesLogisticsDataQualityGateV1.create(
        gate_id=f"data-quality-gate:lf-{role}",
        revision=1,
        policy_ref=policy.to_ref(),
        data_profile_refs=(profile.to_ref(),),
        accepted_for_aggregation=True,
        grain_gates=grains,
        deduplicated_bridge_pairs=(),
        findings=(),
        fact_row_count=8,
        child_relation_row_count=0,
    )


def _grant(profile: SingleSourceDataProfileV1, source_id: str) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant.model_validate(
        {
            "grant_id": f"grant:{source_id}",
            "request_id": f"request:{source_id}",
            "trace_id": f"request:{source_id}",
            "actor_id": "owner-1",
            "role": "analyst",
            "workspace": "business",
            "capability_registry_version": "capability-registry.v1",
            "data_profile_version": profile.profile_version,
            "source_binding_version": profile.source_binding_version,
            "requested_goal_types": ("business.descriptive_analysis",),
            "authorized_goal_types": ("business.descriptive_analysis",),
            "authorized_capability_ids": ("descriptive_analytics",),
            "authorized_source_ids": (source_id,),
            "authorized_entity_ids": (),
            "row_policy_refs": (f"row-policy:{source_id}.v1",),
            "field_policy_refs": (f"field-policy:{source_id}.v1",),
            "scope_outcome": "full",
            "issued_at": NOW,
            "expires_at": NOW + timedelta(minutes=5),
        }
    )


def _catalog():
    sales = _profile("sales")
    logistics = _profile("logistics")
    return build_lf_acceptance_analytics_catalog(
        sales_profile=sales,
        logistics_profile=logistics,
        sales_data_quality_gate=_gate(sales, "sales"),
        logistics_data_quality_gate=_gate(logistics, "logistics"),
        sales_grant=_grant(sales, LF_SALES_SOURCE_ID),
        logistics_grant=_grant(logistics, LF_LOGISTICS_SOURCE_ID),
    )


def test_lf_catalog_publishes_exactly_five_closed_items() -> None:
    catalog = _catalog()
    items = catalog.analytics_all()

    assert {item.id for item in items} == set(LF_ACCEPTANCE_QUERY_IDS)
    assert len(items) == 5
    for item in items:
        is_sales = item.id.startswith("sales_")
        assert item.authorized_source_id == (
            LF_SALES_SOURCE_ID if is_sales else LF_LOGISTICS_SOURCE_ID
        )
        assert item.result_fields == LF_ACCEPTANCE_RESULT_FIELDS
        assert tuple(parameter.name for parameter in item.parameters) == (
            LF_ACCEPTANCE_PARAMETER_NAMES
        )
        assert tuple(parameter.value_type for parameter in item.parameters) == ("date", "date")
        assert catalog.execution_result_aliases(item.id) == tuple(
            alias for _, alias in LF_ACCEPTANCE_EXECUTION_RESULT_MAP
        )
        assert catalog.execution_db_slot(item.id) == ("sales_db" if is_sales else "express_db")
        sql = catalog.execution_sql_template(item.id)
        assert item.sql_template_hash == sha256(sql.encode("utf-8")).hexdigest()
        assert item.budget.row_limit == 120
        assert item.row_policy_refs
        assert item.field_policy_refs
        assert item.source_binding_ref.artifact_schema_version == (
            "sales-logistics-source-binding.v2"
        )


def test_lf_catalog_reuses_the_same_readonly_sql_with_aware_datetime_bounds() -> None:
    catalog = _catalog()
    start = datetime(2025, 12, 15, 0, 0, tzinfo=UTC)
    end = datetime(2025, 12, 15, 12, 30, tzinfo=UTC)

    query = compile_analytics_query(
        catalog,
        "sales_order_count_by_month",
        {"period_start": start, "period_end_exclusive": end},
    )

    assert query.sql.count("TO_TIMESTAMP(SUBSTR(%s, 1, 26)") == 2
    assert query.params == (
        start.isoformat(timespec="microseconds"),
        end.isoformat(timespec="microseconds"),
    )
    require_catalog_compiled_query(query, catalog)


def test_lf_sql_excludes_conflicts_before_monthly_aggregation_and_bans_masking() -> None:
    catalog = _catalog()
    for query_id in LF_ACCEPTANCE_QUERY_IDS:
        sql = " ".join(catalog.execution_sql_template(query_id).upper().split())
        key = "ORDER_NUM" if query_id.startswith("sales_") else "EXPRESS_NUM"
        month_field = "ORDER_DATE" if query_id.startswith("sales_") else "OUTBOUND_DATE"

        assert sql.index("SELECT DISTINCT") < sql.index(f"GROUP BY {key}")
        assert sql.index(f"GROUP BY {key}") < sql.index("VARIANT_COUNT = 1")
        assert sql.index("VARIANT_COUNT = 1") < sql.rindex(f"GROUP BY TRUNC({month_field}, 'MM')")
        assert sql.endswith("WHERE ROWNUM <= 120")
        for forbidden in (
            "ROW_NUMBER",
            "SUM(DISTINCT",
            "MAX(",
            "MIN(",
            "VALIDATE_CONVERSION",
            "DEFAULT NULL ON CONVERSION ERROR",
            "FETCH FIRST",
            " LIMIT ",
        ):
            assert forbidden not in f" {sql} "


def test_lf_sales_and_logistics_templates_close_owner_semantics() -> None:
    catalog = _catalog()
    sales_sql = catalog.execution_sql_template("sales_amount_total_by_month").upper()
    logistics_sql = catalog.execution_sql_template(
        "delivery_quantity_total_by_outbound_month"
    ).upper()

    assert "FROM DISSUSER.LF_CESHI" in sales_sql
    assert "STATE_NAME IN ('已定流向', '已完结')" in sales_sql
    assert "SUM(TOTAL_AMOUNT)" in sales_sql
    assert "SUM(DISTINCT" not in sales_sql
    assert "FROM EXPUSER.LF_CESHI" in logistics_sql
    assert "WHEN '运输中' THEN 6" in logistics_sql
    assert "WHEN '已送达' THEN 7" in logistics_sql
    assert "WHEN '已完结' THEN 8" in logistics_sql
    assert "OUTBOUND_DATE <> DATE '1900-01-01'" in logistics_sql
    assert "REPLACE(OUTBOUND_TEXT, '/', '-')" in logistics_sql
    assert "'YYYY-MM-DD HH24' || CHR(58) || 'MI' || CHR(58) || 'SS'" in logistics_sql
    assert "CAST(SUM(TRANSPORT_TONNE) AS NUMBER(38,4))" in logistics_sql


def test_lf_compiler_accepts_only_two_typed_dates_and_fixed_metadata() -> None:
    catalog = _catalog()
    parameters = {
        "period_start": date(2025, 1, 1),
        "period_end_exclusive": date(2025, 2, 1),
    }
    for query_id in LF_ACCEPTANCE_QUERY_IDS:
        query = compile_analytics_query(catalog, query_id, parameters)
        assert query.params == ("2025-01-01", "2025-02-01")
        assert query.columns == ["lf_month", "lf_value"]
        assert query.db_slot == ("sales_db" if query_id.startswith("sales_") else "express_db")
        require_catalog_compiled_query(query, catalog)

        with pytest.raises(ValueError, match="exactly match"):
            compile_analytics_query(catalog, query_id, {**parameters, "table_name": "OR_ORDER"})
        with pytest.raises(ValueError, match="requires a date"):
            compile_analytics_query(
                catalog,
                query_id,
                {**parameters, "period_start": "2025-01-01"},
            )


@pytest.mark.parametrize(
    ("role", "profile_updates"),
    (
        (
            "sales",
            {
                "profile_family": "lf-validation.v1",
                "source_system": "lf-sales-validation",
            },
        ),
        (
            "sales",
            {
                "profile_family": "or-ep-operational.v1",
                "source_system": "or-sales-operational",
                "source_binding_version": P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
            },
        ),
        (
            "logistics",
            {
                "profile_family": "or-ep-operational.v1",
                "source_system": "ep-logistics-operational",
                "source_binding_version": (
                    P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version
                ),
            },
        ),
    ),
)
def test_lf_catalog_rejects_validation_or_old_operational_profiles(
    role: str,
    profile_updates: dict[str, object],
) -> None:
    accepted_sales = _profile("sales")
    accepted_logistics = _profile("logistics")
    wrong = _profile(role, **profile_updates)
    sales = wrong if role == "sales" else accepted_sales
    logistics = wrong if role == "logistics" else accepted_logistics

    with pytest.raises(ValueError, match="exact accepted source profile"):
        build_lf_acceptance_analytics_catalog(
            sales_profile=sales,
            logistics_profile=logistics,
            sales_data_quality_gate=_gate(sales, "sales"),
            logistics_data_quality_gate=_gate(logistics, "logistics"),
            sales_grant=_grant(sales, sales.source_system),
            logistics_grant=_grant(logistics, logistics.source_system),
        )


def test_lf_catalog_rejects_gate_scope_grant_scope_and_sql_tampering() -> None:
    sales = _profile("sales")
    logistics = _profile("logistics")
    logistics_gate = _gate(logistics, "logistics")
    wrong_sales_gate = _gate(_profile("sales", profile_id="profile:other-sales"), "sales")

    with pytest.raises(ValueError, match="DataProfile refs mismatch"):
        build_lf_acceptance_analytics_catalog(
            sales_profile=sales,
            logistics_profile=logistics,
            sales_data_quality_gate=wrong_sales_gate,
            logistics_data_quality_gate=logistics_gate,
            sales_grant=_grant(sales, LF_SALES_SOURCE_ID),
            logistics_grant=_grant(logistics, LF_LOGISTICS_SOURCE_ID),
        )

    grant_payload = _grant(sales, LF_SALES_SOURCE_ID).model_dump()
    grant_payload["authorized_source_ids"] = (
        LF_LOGISTICS_SOURCE_ID,
        LF_SALES_SOURCE_ID,
    )
    broad_grant = AuthorizedScopeGrant.model_validate(grant_payload)
    with pytest.raises(ValueError, match="exactly one LF source"):
        build_lf_acceptance_analytics_catalog(
            sales_profile=sales,
            logistics_profile=logistics,
            sales_data_quality_gate=_gate(sales, "sales"),
            logistics_data_quality_gate=logistics_gate,
            sales_grant=broad_grant,
            logistics_grant=_grant(logistics, LF_LOGISTICS_SOURCE_ID),
        )

    sql = _catalog().execution_sql_template("sales_order_count_by_month")
    with pytest.raises(ValueError, match="exact fixed"):
        db_catalog._validate_lf_acceptance_sql(
            "sales_order_count_by_month",
            sql.replace("v.variant_count = 1", "v.variant_count >= 1"),
            row_limit=120,
        )
