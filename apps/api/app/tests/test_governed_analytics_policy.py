from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.governed_analytics_policy import (
    FIELD_POLICY_ARTIFACT_SCHEMA_VERSION,
    P0_SALES_ALLOWED_LOGICAL_FIELDS,
    P0_SALES_DIMENSION_IDS,
    P0_SALES_FIELD_POLICY_ID,
    P0_SALES_METRIC_IDS,
    P0_SALES_POLICY_VERSION,
    P0_SALES_ROW_POLICY_ID,
    P0_SALES_SOURCE_IDS,
    ROW_POLICY_ARTIFACT_SCHEMA_VERSION,
    FieldPolicyArtifactV1,
    GovernedAnalyticsPolicyResolutionError,
    GovernedAnalyticsPolicyScopeV1,
    RowPolicyArtifactV1,
    SalesStatusBucketPredicateV1,
    resolve_governed_analytics_policies,
)
from app.domain.db.catalog import P0_SALES_METRIC_IDS as CATALOG_P0_SALES_METRIC_IDS
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

NOW = datetime(2026, 8, 21, 12, tzinfo=UTC)


def _scope(**updates: object) -> GovernedAnalyticsPolicyScopeV1:
    values: dict[str, object] = {
        "authorized_source_ids": P0_SALES_SOURCE_IDS,
        "authorized_entity_ids": (),
        "allowed_metric_ids": P0_SALES_METRIC_IDS,
        "allowed_dimension_ids": P0_SALES_DIMENSION_IDS,
    }
    values.update(updates)
    return GovernedAnalyticsPolicyScopeV1.model_validate(values)


def _row(**updates: object) -> RowPolicyArtifactV1:
    values: dict[str, object] = {
        "policy_id": P0_SALES_ROW_POLICY_ID,
        "revision": 1,
        "policy_version": P0_SALES_POLICY_VERSION,
        "scope": _scope(),
        "logical_predicates": (SalesStatusBucketPredicateV1(),),
    }
    values.update(updates)
    return RowPolicyArtifactV1.create(**values)


def _field(**updates: object) -> FieldPolicyArtifactV1:
    values: dict[str, object] = {
        "policy_id": P0_SALES_FIELD_POLICY_ID,
        "revision": 1,
        "policy_version": P0_SALES_POLICY_VERSION,
        "scope": _scope(),
        "allowlisted_logical_fields": P0_SALES_ALLOWED_LOGICAL_FIELDS,
    }
    values.update(updates)
    return FieldPolicyArtifactV1.create(**values)


def _grant(**updates: object) -> AuthorizedScopeGrant:
    values: dict[str, object] = {
        "grant_id": "grant:p0-sales-policy",
        "request_id": "request:p0-sales-policy",
        "trace_id": "request:p0-sales-policy",
        "actor_id": "owner-1",
        "role": "analyst",
        "workspace": "business",
        "capability_registry_version": "capability-registry.v1",
        "data_profile_version": "or-sales-observed.2026-08-21.1",
        "source_binding_version": "or-order-head.v2",
        "requested_goal_types": ("business.descriptive_analysis",),
        "authorized_goal_types": ("business.descriptive_analysis",),
        "authorized_capability_ids": ("descriptive_analytics",),
        "authorized_source_ids": P0_SALES_SOURCE_IDS,
        "authorized_entity_ids": (),
        "row_policy_refs": (P0_SALES_ROW_POLICY_ID,),
        "field_policy_refs": (P0_SALES_FIELD_POLICY_ID,),
        "scope_outcome": "full",
        "issued_at": NOW,
        "expires_at": NOW + timedelta(minutes=5),
    }
    values.update(updates)
    return AuthorizedScopeGrant.model_validate(values)


def _resolve(**updates: object):
    values: dict[str, object] = {
        "grant": _grant(),
        "row_policies": (_row(),),
        "field_policies": (_field(),),
        "request_id": "request:p0-sales-policy",
        "trace_id": "request:p0-sales-policy",
        "source_ids": P0_SALES_SOURCE_IDS,
        "entity_ids": (),
        "metric_ids": P0_SALES_METRIC_IDS,
        "dimension_ids": P0_SALES_DIMENSION_IDS,
    }
    values.update(updates)
    return resolve_governed_analytics_policies(**values)


def test_artifacts_are_deterministic_self_verifying_and_versioned() -> None:
    row = _row()
    field = _field()

    assert row == _row()
    assert field == _field()
    assert row.to_ref().artifact_schema_version == ROW_POLICY_ARTIFACT_SCHEMA_VERSION
    assert field.to_ref().artifact_schema_version == FIELD_POLICY_ARTIFACT_SCHEMA_VERSION
    assert row.to_ref().artifact_id == P0_SALES_ROW_POLICY_ID
    assert field.to_ref().artifact_id == P0_SALES_FIELD_POLICY_ID
    assert _row(revision=2).content_hash != row.content_hash
    assert _field(revision=2).content_hash != field.content_hash

    tampered = row.model_dump()
    tampered["content_hash"] = "f" * 64
    with pytest.raises(ValidationError, match="row policy content hash mismatch"):
        RowPolicyArtifactV1.model_validate(tampered)


def test_p0_field_projection_uses_the_same_six_metric_ids_as_the_query_catalog() -> None:
    assert P0_SALES_METRIC_IDS == CATALOG_P0_SALES_METRIC_IDS
    assert set(P0_SALES_ALLOWED_LOGICAL_FIELDS) == {
        "actual_payable_amount",
        "order_date",
        "sales_order_status",
        "source_order_id",
        "total_amount",
        "sales_month",
        *P0_SALES_METRIC_IDS,
    }


def test_exact_scope_grant_policy_refs_resolve_to_typed_refs() -> None:
    resolved = _resolve()

    assert resolved.request_id == "request:p0-sales-policy"
    assert resolved.row_policy_refs == (_row().to_ref(),)
    assert resolved.field_policy_refs == (_field().to_ref(),)
    assert resolved.metric_ids == P0_SALES_METRIC_IDS
    assert resolved.dimension_ids == ("sales_month",)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"request_id": "request:other"}, "request scope"),
        ({"trace_id": "request:other"}, "request scope"),
        ({"source_ids": ("other-source",)}, "sources exceed"),
        ({"entity_ids": ("customer",)}, "entities exceed"),
        (
            {"metric_ids": tuple(sorted((*P0_SALES_METRIC_IDS, "fulfillment_ratio")))},
            "metrics exceed",
        ),
        ({"dimension_ids": ("logistics_customer",)}, "dimensions exceed"),
    ],
)
def test_resolution_rejects_request_or_semantic_scope_widening(
    updates: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(GovernedAnalyticsPolicyResolutionError, match=message):
        _resolve(**updates)


def test_resolution_requires_every_grant_string_ref_to_match_exactly() -> None:
    mismatched = _grant(row_policy_refs=("row-policy:replacement",))
    with pytest.raises(GovernedAnalyticsPolicyResolutionError, match="exactly match"):
        _resolve(grant=mismatched)

    with pytest.raises(GovernedAnalyticsPolicyResolutionError, match="exactly match"):
        _resolve(row_policies=())


@pytest.mark.parametrize(
    "fields",
    [
        (*P0_SALES_ALLOWED_LOGICAL_FIELDS, "customer_phone"),
        (*P0_SALES_ALLOWED_LOGICAL_FIELDS, "ORDERID"),
        ("SELECT TOTALAMOUNT FROM OR_ORDER",),
    ],
)
def test_field_policy_rejects_pii_physical_fields_and_sql(fields: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError, match="P0 logical allowlist"):
        _field(allowlisted_logical_fields=fields)


def test_row_policy_cannot_change_owner_approved_status_buckets_or_accept_sql() -> None:
    with pytest.raises(ValidationError):
        SalesStatusBucketPredicateV1.model_validate(
            {
                "logical_field_id": "ORDERSTATE",
                "operator": "in",
                "default_included_statuses": (4, 5, 7),
                "separately_reported_statuses": (),
                "sql": "ORDERSTATE IN (4, 5, 7)",
            }
        )

    payload = _row().model_dump(exclude={"schema_version", "content_hash"})
    payload["logical_predicates"] = ({"default_included_statuses": (4, 7)},)
    with pytest.raises(ValidationError):
        RowPolicyArtifactV1.create(**payload)


def test_artifact_extra_runtime_or_physical_fields_fail_closed() -> None:
    payload = _field().model_dump(exclude={"schema_version", "content_hash"})
    payload["sql"] = "SELECT * FROM OR_ORDER"
    payload["provider"] = "oracle"
    with pytest.raises(ValidationError):
        FieldPolicyArtifactV1.create(**payload)
