from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.domain.analytics.sales_model import CanonicalSalesRecord
from app.domain.analytics.source_binding import (
    DRAFT_SALES_SOURCE_BINDING,
    SalesSourceBinding,
)
from app.domain.analytics.time_model import ANALYTICS_TIMEZONE, ComparisonType, TimeRange


def test_draft_source_binding_is_complete_unconfirmed_and_non_executable():
    assert DRAFT_SALES_SOURCE_BINDING.status == "draft"
    assert {
        mapping.canonical_field for mapping in DRAFT_SALES_SOURCE_BINDING.field_mappings
    } == set(CanonicalSalesRecord.model_fields)
    assert all(
        mapping.source_field is None and not mapping.confirmed_by_owner
        for mapping in DRAFT_SALES_SOURCE_BINDING.field_mappings
    )


def test_source_binding_status_requires_complete_owner_confirmation():
    payload = DRAFT_SALES_SOURCE_BINDING.model_dump()
    payload["status"] = "owner_confirmed"
    with pytest.raises(ValueError, match="mapped and confirmed"):
        SalesSourceBinding.model_validate(payload)

    for mapping in payload["field_mappings"]:
        mapping["source_field"] = f"OWNER_TO_FILL_{mapping['canonical_field'].upper()}"
        mapping["confirmed_by_owner"] = True
    confirmed = SalesSourceBinding.model_validate(payload)
    assert confirmed.status == "owner_confirmed"
    enabled = SalesSourceBinding.model_validate({**confirmed.model_dump(), "status": "enabled"})
    assert enabled.status == "enabled"


def test_source_binding_module_has_no_db_driver_or_execution_imports():
    module_path = Path(__file__).resolve().parents[1] / "domain" / "analytics" / "source_binding.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imports.update(node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom))
    assert not any(
        token in imported
        for imported in imports
        for token in ("oracledb", "pymysql", "sqlalchemy", "infrastructure.db")
    )
    assert not module_path.with_name("sales_adapter.py").exists()


def test_time_contract_uses_frozen_timezone_and_comparison_values():
    period = TimeRange(period_type="month", start="2025-12-01", end="2025-12-31")

    assert period.timezone == ANALYTICS_TIMEZONE == "Asia/Shanghai"
    assert {item.value for item in ComparisonType} == {
        "none",
        "previous_period",
        "yoy",
        "mom",
        "explicit_period",
    }
    with pytest.raises(ValueError):
        TimeRange(
            period_type="month",
            start="2025-12-01",
            end="2025-12-31",
            timezone="UTC",
        )
