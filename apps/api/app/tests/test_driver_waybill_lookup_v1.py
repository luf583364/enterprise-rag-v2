from pathlib import Path

import yaml

from app.application.data_services.db_service import DbService
from app.core.app_config import load_app_config
from app.core.config import FeatureFlags
from app.domain.db.catalog import build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.db.slots import extract_slots
from app.domain.db.sql_builder import build_query
from app.domain.db.table_presentation import present_db_result
from app.domain.routing.router import decide_route
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)


QUERY = "把司机张三的运单记录给我调出来"


class _AuditSink:
    def __init__(self) -> None:
        self.records = []

    def record_audit(self, record) -> None:
        self.records.append(record)

    def record_query(self, _record) -> None:
        return None

    def record_span(self, _record) -> None:
        return None


def _catalog():
    root = Path(__file__).resolve().parents[4]
    config = load_app_config(root / "missing-local.yaml")
    return build_query_catalog(config)


def test_driver_name_is_a_deterministic_exact_match_slot() -> None:
    slots = extract_slots(QUERY)

    assert slots.query_type == "express_by_driver"
    assert slots.driver_name == "张三"
    assert slots.filters == [("DRIVERNAME", "张三")]
    assert slots.has_valid_slot is True


def test_driver_query_is_parameterized_and_excludes_phone_and_id_card() -> None:
    query = build_query(extract_slots(QUERY), _catalog(), role="admin")

    assert query is not None
    assert query.query_id == "express_by_driver"
    assert query.params == ("张三",)
    assert "张三" not in query.sql
    assert "DRIVERNAME = %s" in query.sql
    assert "DRIVERTEL" not in query.sql
    assert "DRIVERIDCARD" not in query.sql
    assert query.result_limit == 50


def test_driver_slot_routes_to_db_with_auditable_reason() -> None:
    slots = extract_slots(QUERY)
    decision = decide_route(QUERY, kb_id=None, slots=slots, dialogue_act="new_question")

    assert decision.route == "db"
    assert decision.reason_codes == ["DB_DRIVER_NAME_FOUND"]


def test_disabled_driver_lookup_refuses_before_execution() -> None:
    service = DbService(
        InMemorySqlExecutor({("express_by_driver", "张三"): [["must-not-return"]]}),
        catalog=_catalog(),
        driver_waybill_lookup_enabled=False,
        observability_sink=_AuditSink(),
    )

    result = service.query(QUERY, role="admin")

    assert result.rows == []
    assert result.warnings == ["driver_waybill_lookup_disabled"]
    assert result.query_meta["query_id"] == "express_by_driver"


def test_enabled_driver_lookup_applies_policy_and_presentation() -> None:
    row = [
        "EP001",
        "RD001",
        "7",
        "2020-03-05T08:30:00",
        "2020-03-05T09:00:00",
        "2020-03-06T12:00:00",
        "2020-03-06T12:30:00",
        "张三",
        "苏A12345",
        "受控承运商",
        "江苏省",
        "南京市",
        "受控目的地",
    ]
    service = DbService(
        InMemorySqlExecutor({("express_by_driver", "张三"): [row]}),
        catalog=_catalog(),
        driver_waybill_lookup_enabled=True,
        observability_sink=_AuditSink(),
    )

    result = service.query(QUERY, role="admin")
    presented = present_db_result(result)

    assert result.warnings == []
    assert len(result.rows) == 1
    assert presented.title == "司机姓名匹配的运单记录"
    assert presented.columns[:4] == ["运单号", "关联订单号", "运单状态", "创建时间"]
    assert presented.rows[0][2] == "已送达"
    assert presented.rows[0][3] == "2020-03-05 08:30:00"
    assert "司机电话" not in presented.columns
    assert "身份证" not in "".join(presented.columns)


def test_sales_role_cannot_execute_driver_lookup() -> None:
    service = DbService(
        InMemorySqlExecutor({("express_by_driver", "张三"): [["must-not-return"]]}),
        catalog=_catalog(),
        driver_waybill_lookup_enabled=True,
        observability_sink=_AuditSink(),
    )

    result = service.query(QUERY, role="sales")

    assert result.rows == []
    assert result.warnings == ["access_denied"]


def test_driver_lookup_audit_keeps_lineage_without_raw_name() -> None:
    sink = _AuditSink()
    service = DbService(
        InMemorySqlExecutor({("express_by_driver", "张三"): []}),
        catalog=_catalog(),
        driver_waybill_lookup_enabled=True,
        observability_sink=sink,
        release_id="rel-local-test",
    )

    service.query(QUERY, role="logistics", request_id="driver-audit-request")

    assert len(sink.records) == 1
    audit = sink.records[0]
    assert audit.request_id == "driver-audit-request"
    assert audit.query_id == "express_by_driver"
    assert audit.slot_keys == ["driver_name"]
    assert audit.release_id == "rel-local-test"
    assert "张三" not in str(audit.model_dump(mode="json"))


def test_driver_feature_flag_default_off_local_on_and_mirrored() -> None:
    assert FeatureFlags(_env_file=None).driver_waybill_lookup_v1 is False
    root = Path(__file__).resolve().parents[4]
    env_text = local_environment_text(root)
    example_env = (root / ".env.example").read_text(encoding="utf-8")
    config_dir = root / "apps" / "api" / "config"
    local = local_application_config(root)
    example = yaml.safe_load((config_dir / "application.example.yaml").read_text(encoding="utf-8"))

    assert "FF_V2_DRIVER_WAYBILL_LOOKUP_V1=false" in example_env
    assert example["feature_flags"]["driver_waybill_lookup_v1"] is False
    assert "FF_V2_DRIVER_WAYBILL_LOOKUP_V1=true" in env_text
    assert local["feature_flags"]["driver_waybill_lookup_v1"] is True
