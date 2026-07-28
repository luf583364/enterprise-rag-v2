from pathlib import Path

import yaml
import pytest

from app.application.chat_service import _table_event_from_db
from app.core.app_config import load_app_config
from app.core.config import FeatureFlags
from app.domain.db.catalog import build_query_catalog
from app.domain.db.models import DbPresentationSpec, DbResultDTO
from app.domain.db.table_presentation import present_db_result
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)


def _result() -> DbResultDTO:
    return DbResultDTO(
        columns=["ORDERNUM", "ORDERSTATE", "ORDERDATE", "TOTALAMOUNT", "ORDERSTATE_label"],
        rows=[["RD3601803140042", "5", "2018-03-14T15:03:26", "***", "已完成"]],
        query_meta={
            "query_type": "sales_order",
            "query_id": "sales_order_detail",
            "db_slot": "sales_db",
        },
        presentation=DbPresentationSpec(
            title="销售订单明细",
            field_labels={
                "ORDERNUM": "订单号",
                "ORDERSTATE": "订单状态",
                "ORDERDATE": "下单时间",
                "TOTALAMOUNT": "订单总额",
            },
            field_formats={"ORDERDATE": "datetime", "TOTALAMOUNT": "decimal_2"},
        ),
    )


def test_presenter_prefers_enum_label_formats_values_and_preserves_mask() -> None:
    presented = present_db_result(_result())

    assert presented.title == "销售订单明细"
    assert presented.columns == ["订单号", "订单状态", "下单时间", "订单总额"]
    assert presented.rows == [["RD3601803140042", "已完成", "2018-03-14 15:03:26", "***"]]


def test_enabled_event_adds_presentation_metadata_without_raw_enum_duplicate() -> None:
    event = _table_event_from_db(_result(), presentation_enabled=True)

    assert event.table_name == "销售订单明细"
    assert event.columns == ["订单号", "订单状态", "下单时间", "订单总额"]
    assert event.presentation is not None
    assert event.presentation.version == "table-presentation.v1"
    assert event.presentation.progressive_reveal is True
    assert event.source is not None
    assert event.source.version == "table-source.v1"
    assert event.source.source_kind == "database"
    assert event.source.source_profile == "production"
    assert event.source.source_id == "sales_db"
    assert event.source.source_name == "sales_db"


def test_disabled_event_is_exact_legacy_rollback() -> None:
    event = _table_event_from_db(_result(), presentation_enabled=False)

    assert event.table_name == "sales_order"
    assert event.columns == _result().columns
    assert event.rows == _result().rows
    assert event.presentation is None
    assert event.source is not None
    assert event.source.source_id == "sales_db"


def test_table_presentation_config_default_off_local_on_and_mirrored() -> None:
    assert FeatureFlags(_env_file=None).table_presentation_v1 is False
    root = Path(__file__).resolve().parents[4]
    env_text = local_environment_text(root)
    example_env = (root / ".env.example").read_text(encoding="utf-8")
    config_dir = root / "apps" / "api" / "config"
    local = local_application_config(root)
    example = yaml.safe_load((config_dir / "application.example.yaml").read_text(encoding="utf-8"))

    assert "FF_V2_TABLE_PRESENTATION_V1=false" in example_env
    assert example["feature_flags"]["table_presentation_v1"] is False
    if env_text is not None:
        assert "FF_V2_TABLE_PRESENTATION_V1=true" in env_text
    if local is not None:
        assert local["feature_flags"]["table_presentation_v1"] is True


def test_example_catalog_carries_owner_reviewed_presentation_semantics(tmp_path: Path) -> None:
    config = load_app_config(tmp_path / "missing-local.yaml")
    sales = next(item for item in config.governed_query.catalog if item.id == "sales_order_detail")

    assert sales.presentation_title == "销售订单明细"
    assert sales.field_labels["ORDERNUM"] == "订单号"
    assert sales.field_formats["ORDERDATE"] == "datetime"


def test_catalog_rejects_presentation_metadata_for_unknown_fields(tmp_path: Path) -> None:
    config = load_app_config(tmp_path / "missing-local.yaml")
    sales = next(item for item in config.governed_query.catalog if item.id == "sales_order_detail")
    sales.field_labels["NOT_A_RESULT_FIELD"] = "不存在"

    with pytest.raises(ValueError, match="presentation references unknown fields"):
        build_query_catalog(config)
