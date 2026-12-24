from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from pydantic import ValidationError

from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimary,
    GovernedAnalyticsChatPrimaryError,
    governed_report_ingress_decision,
)
from app.core.config import FeatureFlags
from app.domain.query_routing.lf_metric_intent import classify_lf_report_intent
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)
from app.tests._configuration_surface_fixtures import configuration_surface_path

_ENV = "FF_V2_GOVERNED_STANDARD_REPORTS_V1"
_FIELD = "governed_standard_reports_v1"
_SCHEDULE_ENV = "FF_V2_GOVERNED_REPORT_SCHEDULES_V1"
_SCHEDULE_FIELD = "governed_report_schedules_v1"
_LOGISTICS_ENV = "FF_V2_GOVERNED_LOGISTICS_REPORTS_V1"
_LOGISTICS_FIELD = "governed_logistics_reports_v1"


def test_governed_standard_reports_defaults_off_and_env_enables(monkeypatch) -> None:
    monkeypatch.delenv(_ENV, raising=False)
    assert FeatureFlags(_env_file=None).governed_standard_reports_v1 is False

    monkeypatch.setenv(_ENV, "true")
    flags = _flags_with_dependencies()
    assert flags.governed_standard_reports_v1 is True


def test_governed_standard_reports_fail_startup_without_required_boundaries() -> None:
    with pytest.raises(
        ValidationError,
        match="FF_V2_GOVERNED_STANDARD_REPORTS_V1=true requires",
    ):
        FeatureFlags(_env_file=None, governed_standard_reports_v1=True)


def test_governed_report_schedules_default_off_and_require_phase_one(monkeypatch) -> None:
    monkeypatch.delenv(_SCHEDULE_ENV, raising=False)
    assert FeatureFlags(_env_file=None).governed_report_schedules_v1 is False

    with pytest.raises(
        ValidationError,
        match="FF_V2_GOVERNED_REPORT_SCHEDULES_V1=true requires",
    ):
        FeatureFlags(_env_file=None, governed_report_schedules_v1=True)

    flags = _flags_with_dependencies(
        governed_standard_reports_v1=True,
        governed_report_schedules_v1=True,
    )
    assert flags.governed_report_schedules_v1 is True


def test_governed_logistics_reports_are_independently_default_off(monkeypatch) -> None:
    monkeypatch.delenv(_LOGISTICS_ENV, raising=False)
    assert FeatureFlags(_env_file=None).governed_logistics_reports_v1 is False
    with pytest.raises(ValidationError, match=_LOGISTICS_ENV):
        FeatureFlags(_env_file=None, governed_logistics_reports_v1=True)


def test_logistics_report_query_routing_requires_its_exact_family_flag() -> None:
    disabled = classify_lf_report_intent("logistics daily report")
    enabled = classify_lf_report_intent(
        "logistics daily report",
        logistics_reports_enabled=True,
    )
    joined = classify_lf_report_intent(
        "logistics customer daily report",
        logistics_reports_enabled=True,
    )

    assert disabled.reason_code == "REPORT_FAMILY_NOT_SUPPORTED"
    assert enabled.family == "logistics_standard_v1"
    assert enabled.granularity == "day"
    assert joined.reason_code == "REPORT_FAMILY_NOT_SUPPORTED"


@pytest.mark.parametrize(
    ("query", "granularity"),
    (("物流日报", "day"), ("物流周报", "week"), ("物流月报", "month")),
)
def test_chinese_logistics_reports_require_the_logistics_flag(
    query: str,
    granularity: str,
) -> None:
    disabled = classify_lf_report_intent(query)
    enabled = classify_lf_report_intent(query, logistics_reports_enabled=True)

    assert disabled.reason_code == "REPORT_FAMILY_NOT_SUPPORTED"
    assert enabled.family == "logistics_standard_v1"
    assert enabled.granularity == granularity


def test_governed_standard_reporting_configuration_surfaces_are_synchronized() -> None:
    root = Path(__file__).resolve().parents[4]
    example_env = _env_flags((root / ".env.example").read_text(encoding="utf-8"))
    local_env_text = local_environment_text(root)
    local_env = _env_flags(local_env_text) if local_env_text is not None else None
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )["feature_flags"]
    local_config = local_application_config(root)
    local_yaml = local_config["feature_flags"] if local_config is not None else None
    expected_env = {f"FF_V2_{name.upper()}" for name in FeatureFlags.model_fields}
    expected_yaml = set(FeatureFlags.model_fields)

    assert set(example_env) == expected_env
    assert set(example_yaml) == expected_yaml
    assert example_env[_ENV] == "false"
    assert example_yaml[_FIELD] is False
    assert example_env[_SCHEDULE_ENV] == "false"
    assert example_yaml[_SCHEDULE_FIELD] is False
    assert example_env[_LOGISTICS_ENV] == "false"
    assert example_yaml[_LOGISTICS_FIELD] is False
    assert set(local_env) == expected_env
    assert local_env[_ENV] == "true"
    assert local_env[_SCHEDULE_ENV] == "true"
    assert local_env[_LOGISTICS_ENV] == "false"
    assert set(local_yaml) == expected_yaml
    assert local_yaml[_FIELD] is True
    assert local_yaml[_SCHEDULE_FIELD] is True
    assert local_yaml[_LOGISTICS_FIELD] is False


def test_governed_standard_reporting_switches_have_complete_chinese_comments() -> None:
    root = Path(__file__).resolve().parents[4]
    paths = (
        configuration_surface_path(root, ".env"),
        root / ".env.example",
        configuration_surface_path(root, "apps/api/config/application.local.yaml"),
        root / "apps/api/config/application.example.yaml",
    )

    for path in paths:
        lines = path.read_text(encoding="utf-8").splitlines()
        switch = _FIELD if path.suffix == ".yaml" else _ENV
        index = next(
            index
            for index, line in enumerate(lines)
            if line.strip().startswith(f"{switch}:") or line.strip().startswith(f"{switch}=")
        )
        comment = lines[index - 1]
        assert comment.lstrip().startswith("#")
        assert all(token in comment for token in ("依赖", "已授权", "关闭", "V3"))


def test_governed_schedule_switches_have_complete_chinese_comments() -> None:
    root = Path(__file__).resolve().parents[4]
    paths = (
        configuration_surface_path(root, ".env"),
        root / ".env.example",
        configuration_surface_path(root, "apps/api/config/application.local.yaml"),
        root / "apps/api/config/application.example.yaml",
    )

    for path in paths:
        lines = path.read_text(encoding="utf-8").splitlines()
        switch = _SCHEDULE_FIELD if path.suffix == ".yaml" else _SCHEDULE_ENV
        index = next(
            index
            for index, line in enumerate(lines)
            if line.strip().startswith(f"{switch}:") or line.strip().startswith(f"{switch}=")
        )
        comment = lines[index - 1]
        assert comment.lstrip().startswith("#")
        assert all(token in comment for token in ("依赖", "已授权", "关闭", "业务表"))


def test_disabled_boundary_preserves_the_fixed_monthly_v3_write_path(monkeypatch) -> None:
    primary = _primary(enabled=False)
    expected = object()
    calls: list[object] = []

    async def compatibility_v3(**kwargs):
        calls.append(kwargs["selection"])
        return expected

    monkeypatch.setattr(primary, "_run_fixed_sales_monthly_report", compatibility_v3)
    monkeypatch.setattr(
        "app.application.orchestration.governed_analytics_chat_primary.select_lf_fixed_sales_monthly_report",
        lambda _query: "fixed-v3-selection",
    )

    result = asyncio.run(
        primary.run(
            query_envelope=object(),
            context_packet=object(),
            route_plan=_route_plan(),
            grant=object(),
        )
    )

    assert result is expected
    assert calls == ["fixed-v3-selection"]


def test_current_month_checks_all_three_rules_before_standard_execution():
    from app.domain.db.catalog import P0_SALES_DEFAULT_METRIC_IDS

    primary = _primary(enabled=True)
    plan = _route_plan()
    plan.query_resolution.effective_query = "销售月报，截至目前"
    seen = []

    def denied(_envelope, rules):
        seen.append(rules)
        raise PermissionError("denied")

    primary.attach_query_access_guard(denied)
    with pytest.raises(PermissionError, match="denied"):
        asyncio.run(
            primary.run(
                query_envelope=object(), context_packet=object(), route_plan=plan, grant=object()
            )
        )
    assert seen == [P0_SALES_DEFAULT_METRIC_IDS]


def test_enabled_boundary_admits_only_eligible_v4_and_never_writes_v3(
    monkeypatch,
) -> None:
    primary = _primary(enabled=True)

    async def forbidden_v3(**_kwargs):
        raise AssertionError("enabled V4 ingress must not write a V3 snapshot")

    monkeypatch.setattr(primary, "_run_fixed_sales_monthly_report", forbidden_v3)

    with pytest.raises(
        GovernedAnalyticsChatPrimaryError,
        match="GOVERNED_STANDARD_REPORT_V4_COORDINATOR_NOT_CONFIGURED",
    ):
        asyncio.run(
            primary.run(
                query_envelope=object(),
                context_packet=object(),
                route_plan=_route_plan(),
                grant=object(),
            )
        )

    ineligible = governed_report_ingress_decision(
        enabled=True,
        route_plan=_route_plan(report_scope=False),
    )
    assert ineligible.target == "reject"
    assert ineligible.reason_code == "GOVERNED_STANDARD_REPORT_V4_REQUEST_INELIGIBLE"
    with pytest.raises(
        GovernedAnalyticsChatPrimaryError,
        match="GOVERNED_STANDARD_REPORT_V4_REQUEST_INELIGIBLE",
    ):
        asyncio.run(
            primary.run(
                query_envelope=object(),
                context_packet=object(),
                route_plan=_route_plan(report_scope=False),
                grant=object(),
            )
        )


def test_enabled_boundary_calls_the_shared_report_coordinator(monkeypatch) -> None:
    primary = _primary(enabled=True)
    expected = object()
    calls = []

    class _Coordinator:
        async def generate(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                answer_view=object(),
                primary_analysis_output=object(),
                primary_delivery_plan=object(),
                report_snapshot=object(),
                evidence=SimpleNamespace(
                    metric_results=(SimpleNamespace(citation_catalog=object()),)
                ),
                request_association=object(),
                report_request_plan=SimpleNamespace(request=SimpleNamespace()),
            )

    primary.attach_standard_report_coordinator(_Coordinator())
    monkeypatch.setattr(
        "app.application.orchestration.governed_analytics_chat_primary._answer_with_report_artifact",
        lambda **_kwargs: expected,
    )
    query_envelope = object()
    context_packet = object()
    grant = object()

    result = asyncio.run(
        primary.run(
            query_envelope=query_envelope,
            context_packet=context_packet,
            route_plan=_route_plan(),
            grant=grant,
        )
    )

    assert result is expected
    assert calls[0]["grant"] is grant
    assert calls[0]["runtime_input"].query_envelope is query_envelope
    assert calls[0]["runtime_input"].context_packet is context_packet


def _flags_with_dependencies(**updates: object) -> FeatureFlags:
    values: dict[str, object] = {
        "query_envelope_v1": True,
        "goal_routing_v1": True,
        "authorized_scope_grant": True,
        "route_plan_v1": True,
        "sales_logistics_analytics_v1": True,
        "delivery_view_model_v1": True,
        "shared_context_tool": True,
        "conversation_memory_actions": True,
        "pending_route_state": True,
    }
    values.update(updates)
    return FeatureFlags(
        _env_file=None,
        **values,
    )


def _primary(*, enabled: bool) -> GovernedAnalyticsChatPrimary:
    return GovernedAnalyticsChatPrimary(
        runtime=None,  # type: ignore[arg-type]
        artifacts=None,  # type: ignore[arg-type]
        closure_provider=None,  # type: ignore[arg-type]
        governed_standard_reports_v1_enabled=enabled,
        clock=lambda: datetime(2026, 9, 8, tzinfo=UTC),
    )


def _route_plan(*, report_scope: bool = True):
    resolved_slot_refs = ("slot:report_scope:opaque",) if report_scope else ()
    return SimpleNamespace(
        disposition="proceed",
        goals=(
            SimpleNamespace(
                goal_type="delivery.report_request",
                resolved_slot_refs=resolved_slot_refs,
            ),
        ),
        delivery_intent=SimpleNamespace(mode="report"),
        query_resolution=SimpleNamespace(effective_query="生成2025年6月销售月报"),
    )


def _env_flags(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("FF_V2_") and "=" in line:
            key, value = line.split("=", 1)
            result[key] = value.strip().lower()
    return result
