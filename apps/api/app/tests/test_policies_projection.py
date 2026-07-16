from datetime import UTC, datetime, timedelta

from app.application import governance_service
from app.core.app_config import AppConfig, GovernedQueryConfig, QueryCatalogItemConfig
from app.domain.db.catalog import build_query_catalog
from app.domain.identity.models import StoredUser, UserRole
from app.domain.observability.models import AuditRecord

_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)


def _config() -> AppConfig:
    return AppConfig(
        governed_query=GovernedQueryConfig(
            default_role="viewer",
            catalog=[
                QueryCatalogItemConfig(
                    id="sales_order_detail",
                    query_type="sales_order",
                    db_slot="sales_db",
                    description="按单号查订单",
                    required_slots=["order_no"],
                    optional_slots=["company_name"],
                    roles=["admin", "analyst"],
                    max_rows=1,
                    sql="SELECT ORDERNUM, TOTALAMOUNT, CELLPHONE FROM OR_ORDER WHERE ORDERNUM = :order_no",
                    result_fields=["ORDERNUM", "TOTALAMOUNT", "CELLPHONE"],
                    sensitive_fields=["CELLPHONE"],
                    row_filters={"analyst": "SELLERCOMPANYNAME = :company_name"},
                    role_fields={"analyst": ["ORDERNUM", "TOTALAMOUNT"]},
                ),
            ],
        )
    )


def _user(username: str, role: UserRole, *, is_active: bool = True) -> StoredUser:
    return StoredUser(
        user_id=username,
        username=username,
        display_name=username,
        email=None,
        department=None,
        role=role,
        password_hash="x",
        is_active=is_active,
        must_change_password=False,
        failed_login_count=0,
        locked_until=None,
        last_login_at=None,
        created_at=_NOW,
        updated_at=_NOW,
        created_by=None,
    )


def _audit(outcome: str, *, days_ago: float) -> AuditRecord:
    return AuditRecord(
        request_id="r",
        ts=(_NOW - timedelta(days=days_ago)).isoformat(),
        db_slot="sales_db",
        query_id="sales_order_detail",
        query_type="sales_order",
        slot_keys=["order_no"],
        outcome=outcome,
        reason="",
        latency_ms=1,
    )


def _payload(**kwargs):
    config = _config()
    return governance_service.policies_payload(
        build_query_catalog(config),
        config,
        now=_NOW,
        **kwargs,
    )


def test_policies_project_real_row_filters_and_field_rules_from_the_catalog():
    payload = _payload()

    assert [(item.query_id, item.column, item.expression) for item in payload.row_filters] == [
        ("sales_order_detail", "analyst", "SELLERCOMPANYNAME = :company_name")
    ]
    masked = [item for item in payload.field_policies if item.kind == "masked"]
    restricted = [item for item in payload.field_policies if item.kind == "role_restricted"]
    assert [item.field for item in masked] == ["CELLPHONE"]
    assert {item.field for item in restricted} == {"ORDERNUM", "TOTALAMOUNT"}
    assert all(item.roles == ["analyst"] for item in restricted)


def test_policies_never_leak_sql_text_or_runtime_slot_values():
    payload = _payload(audit_records=[_audit("denied", days_ago=1)])
    body = payload.model_dump_json()

    # Filter expressions and field names are governance metadata and are shown.
    assert "SELLERCOMPANYNAME = :company_name" in body
    # The executable statement itself is not part of a governance read view.
    assert "SELECT ORDERNUM" not in body
    # Audit rows carry slot *names*, never values — nothing resembling one here.
    assert "order_no" not in body


def test_role_summary_counts_real_users_and_allowed_queries():
    payload = _payload(
        users=[
            _user("admin", UserRole.ADMIN),
            _user("a1", UserRole.ANALYST),
            _user("a2", UserRole.ANALYST, is_active=False),
            _user("v1", UserRole.VIEWER),
        ]
    )
    by_role = {item.role: item for item in payload.roles}

    assert by_role["analyst"].user_count == 2
    assert by_role["analyst"].active_user_count == 1
    assert by_role["analyst"].allowed_query_count == 1
    assert by_role["analyst"].restricted_field_count == 2
    # viewer is not in the catalog item's roles tuple.
    assert by_role["viewer"].allowed_query_count == 0
    assert payload.overview.role_count == 3


def test_denied_count_only_counts_denials_inside_the_window():
    payload = _payload(
        audit_records=[
            _audit("denied", days_ago=1),
            _audit("denied", days_ago=6.9),
            _audit("denied", days_ago=30),  # outside the 7-day window
            _audit("ok", days_ago=1),  # not a denial
        ]
    )

    assert payload.overview.denied_recent_count == 2
    assert payload.overview.denied_window_days == 7


def test_overview_counts_policies_and_protected_datasources():
    payload = _payload()

    # 1 row filter + 1 masked field + 2 role-restricted fields
    assert payload.overview.policy_count == 4
    assert payload.overview.protected_datasource_count == 1


def test_policies_tolerate_an_empty_catalog_and_no_audit_history():
    config = AppConfig(governed_query=GovernedQueryConfig(default_role="viewer", catalog=[]))
    payload = governance_service.policies_payload(build_query_catalog(config), config, now=_NOW)

    assert payload.overview.policy_count == 0
    assert payload.overview.denied_recent_count == 0
    assert payload.row_filters == []
    assert len(payload.roles) == 3
