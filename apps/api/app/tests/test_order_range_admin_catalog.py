"""Owner-approved admin policy stays separate from live LF configuration."""

from pathlib import Path

import pytest
import yaml

from app.core.app_config import AppConfig
from app.domain.db.catalog import build_query_catalog
from app.domain.db.order_range_catalog import with_order_range_catalog
from app.domain.db.order_range_query import ORDER_RANGE_PROFILE, ORDER_RANGE_QUERY_ID
from app.domain.db.policy import QueryPolicyError, enforce_query_policy
from app.domain.db.sql_builder import compile_lookup_parameters, require_catalog_compiled_query


def _catalog(*, profile=ORDER_RANGE_PROFILE, enabled=True):
    path = Path(__file__).resolve().parents[2] / "config/order_range_admin.catalog.yaml"
    config = AppConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    base = build_query_catalog(config)
    return with_order_range_catalog(base, source_profile=profile, enabled=enabled)


def test_admin_range_inherits_approved_policy_and_unmasked_amounts():
    catalog = _catalog()
    item = catalog.resolve(ORDER_RANGE_QUERY_ID)
    enforce_query_policy(item, role="admin")
    query = compile_lookup_parameters(
        item,
        {"product_name": "B88", "period_start": "2025-07-01", "period_end_exclusive": "2025-08-01"},
        role="admin",
    )
    require_catalog_compiled_query(query, catalog)
    assert item.roles == ("admin",)
    assert "sale_price" in query.columns and "order_total" in query.columns
    assert not query.sensitive_fields
    assert query.params == ("B88", "2025-07-01", "2025-08-01")
    assert not {"CELLPHONE", "REALTOTALPRICE"}.intersection(catalog.all()[0].result_fields)


@pytest.mark.parametrize(
    "role", ["analyst", "viewer", "sales", "management", "system", "super_admin"]
)
def test_unapproved_role_cannot_access_either_query(role):
    for item in _catalog().all():
        with pytest.raises(QueryPolicyError, match="cannot execute"):
            enforce_query_policy(item, role=role)


@pytest.mark.parametrize("role", ["analyst", "viewer"])
def test_other_existing_roles_are_denied_before_database_execution(role):
    from app.application.data_services.db_service import DbService
    from app.tests.audit_fakes import RecordingAuditSink
    from app.tests.test_db_catalog_policy import _ExplodingExecutor

    service = DbService(
        _ExplodingExecutor(),
        catalog=_catalog(),
        default_role=role,
        observability_sink=RecordingAuditSink(),
    )
    result = service.query("订单 RD0792504250068 详情")
    assert result.rows == []
    assert result.warnings == ["access_denied"]


@pytest.mark.parametrize(
    ("profile", "enabled"), [("validation_snapshot", True), (ORDER_RANGE_PROFILE, False)]
)
def test_range_stays_unregistered_in_lf_or_when_disabled(profile, enabled):
    catalog = _catalog(profile=profile, enabled=enabled)
    assert all(item.id != ORDER_RANGE_QUERY_ID for item in catalog.all())
