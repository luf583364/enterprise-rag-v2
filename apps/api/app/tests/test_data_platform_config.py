from pathlib import Path

import pytest
import yaml

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)


def test_published_rule_hash_changes_with_its_execution_template(monkeypatch):
    from app.application.data_services import data_platform_runtime as runtime

    original = runtime.lf_acceptance_execution_shape
    before = {rule.rule_id: rule.definition_hash for rule in runtime.published_sales_query_rules()}

    def changed(query_id):
        sql, slot = original(query_id)
        return (
            (sql + "\n/* revised template */", slot)
            if query_id == "sales_amount_total_by_month"
            else (sql, slot)
        )

    monkeypatch.setattr(runtime, "lf_acceptance_execution_shape", changed)
    after = {rule.rule_id: rule.definition_hash for rule in runtime.published_sales_query_rules()}
    assert before["sales_amount_total"] != after["sales_amount_total"]
    assert before["sales_order_count"] == after["sales_order_count"]
    assert before["sales_actual_payable_total"] == after["sales_actual_payable_total"]


def test_data_platform_defaults_dependencies_and_local_mirrors(monkeypatch):
    for name in (
        "CONTROLLED_DATA_API_V1",
        "DATA_QUERY_RULE_ACCESS_V1",
        "SALES_BI_SUMMARY_V1",
        "ANALYTICS_EXPLANATION_V1",
        "ANALYTICS_SUMMARY_EGRESS_V1",
        "CONTROLLED_LOGISTICS_DATA_V1",
    ):
        monkeypatch.delenv(f"FF_V2_{name}", raising=False)
    flags = FeatureFlags(_env_file=None)
    assert not flags.controlled_data_api_v1 and not flags.data_query_rule_access_v1
    assert not flags.sales_bi_summary_v1
    assert not flags.analytics_explanation_v1
    assert not flags.analytics_summary_egress_v1
    with pytest.raises(ValueError, match="verified analytics explanation"):
        FeatureFlags(_env_file=None, analytics_summary_egress_v1=True)
    with pytest.raises(ValueError, match="monthly summary and network modes"):
        FeatureFlags(_env_file=None, analytics_explanation_v1=True)
    assert not flags.controlled_logistics_data_v1
    with pytest.raises(ValueError):
        FeatureFlags(_env_file=None, controlled_logistics_data_v1=True)
    with pytest.raises(ValueError):
        FeatureFlags(_env_file=None, sales_bi_summary_v1=True)
    with pytest.raises(ValueError):
        FeatureFlags(_env_file=None, controlled_data_api_v1=True)
    with pytest.raises(ValueError):
        FeatureFlags(_env_file=None, data_query_rule_access_v1=True)
    flags = FeatureFlags(
        _env_file=None,
        controlled_data_api_v1=True,
        controlled_logistics_data_v1=True,
        data_query_rule_access_v1=True,
        enterprise_resource_authorization_v1=True,
        resource_authorization_v2=True,
        sales_logistics_analytics_v1=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        authorized_scope_grant=True,
        analysis_directive_v1=True,
        delivery_view_model_v1=True,
        resource_authorization_runtime_mode="enforce",
    )
    assert flags.controlled_data_api_v1
    root = Path(__file__).resolve().parents[4]
    for field in (
        "controlled_data_api_v1",
        "data_query_rule_access_v1",
        "sales_bi_summary_v1",
        "analytics_explanation_v1",
        "analytics_summary_egress_v1",
        "controlled_logistics_data_v1",
    ):
        env = f"FF_V2_{field.upper()}"
        assert f"{env}=false" in (root / ".env.example").read_text(encoding="utf-8")
        assert f"{env}=true" in local_environment_text(root)
        for name, expected in (("local", True), ("example", False)):
            config = (
                local_application_config(root)
                if name == "local"
                else yaml.safe_load(
                    (root / f"apps/api/config/application.{name}.yaml").read_text(encoding="utf-8")
                )
            )
            assert config["feature_flags"][field] is expected
