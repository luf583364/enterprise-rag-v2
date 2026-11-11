"""Authorized local artifact rollout retains safe example and code defaults."""

from pathlib import Path
from types import SimpleNamespace
import base64
import secrets
import sys

import pytest
import yaml

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path


def _enabled_flags():
    return dict(
        multi_goal_execution_v1=True,
        multi_goal_report_delivery_v1=True,
        multi_goal_route_entry_v1=True,
        goal_execution_resolution_v1=True,
        query_envelope_v1=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
        route_plan_v1=True,
        pending_route_state=True,
        knowledge_base_snapshot_pinning=True,
    )


def test_artifact_default_off_and_requires_execution_and_delivery(monkeypatch):
    monkeypatch.delenv("FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1", raising=False)
    assert FeatureFlags(_env_file=None).multi_goal_report_artifact_v1 is False
    with pytest.raises(ValueError, match="MULTI_GOAL_REPORT_ARTIFACT_V1 requires"):
        FeatureFlags(_env_file=None, multi_goal_report_artifact_v1=True)
    monkeypatch.setenv("FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1", "true")
    flags = FeatureFlags(_env_file=None, **_enabled_flags())
    assert flags.multi_goal_report_artifact_v1 is True
    with pytest.raises(ValueError, match="MULTI_GOAL_REPORT_ARTIFACT_V1 requires"):
        FeatureFlags(
            _env_file=None, **(_enabled_flags() | {"multi_goal_report_delivery_v1": False})
        )


def test_artifact_local_enabled_and_example_mirrors_remain_explicitly_off():
    root = Path(__file__).resolve().parents[4]
    for filename, enabled in ((".env", True), (".env.example", False)):
        lines = (
            (configuration_surface_path(root, filename)).read_text(encoding="utf-8").splitlines()
        )
        index = lines.index(f"FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1={str(enabled).lower()}")
        assert "依赖" in lines[index - 1] and "关闭" in lines[index - 1]
    for variant, enabled in (("local", True), ("example", False)):
        data = yaml.safe_load(
            (
                configuration_surface_path(root, f"apps/api/config/application.{variant}.yaml")
            ).read_text(encoding="utf-8")
        )
        assert data["feature_flags"]["multi_goal_report_artifact_v1"] is enabled


@pytest.mark.parametrize("enabled", [False, True])
def test_container_injects_scope_checker_only_for_enabled_artifacts(monkeypatch, tmp_path, enabled):
    from app.application.bootstrap.container import Container
    from app.tests.test_knowledge_base_snapshot_config import _snapshot_pinning_runtime_values

    class Checker:
        def __init__(self, **dependencies):
            self.dependencies = dependencies

    monkeypatch.setitem(
        sys.modules,
        "app.application.reporting.goal_report_artifact_scope_checker",
        SimpleNamespace(CurrentGoalReportArtifactScopeChecker=Checker),
    )
    monkeypatch.setenv("PERSISTENCE_BACKEND", "sqlite")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'artifact-state.db').as_posix()}")
    monkeypatch.setenv(
        "ROUTE_CONTINUATION_ENCRYPTION_KEY", base64.b64encode(secrets.token_bytes(32)).decode()
    )
    if enabled:
        for name, value in (_snapshot_pinning_runtime_values() | _enabled_flags()).items():
            monkeypatch.setenv(f"FF_V2_{name.upper()}", str(value).lower())
    monkeypatch.setenv("FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1", str(enabled).lower())
    container = Container()
    try:
        service = container.report_service._goal_report_artifacts
        assert service._enabled is enabled
        if enabled:
            checker = container.goal_report_artifact_scope_checker
            assert isinstance(checker, Checker) and service._checker is checker
            assert (
                checker.dependencies["runtime_snapshot_provider"]
                is container.runtime_snapshot_provider
            )
            assert checker.dependencies["registry_provider"] is container.scope_registry_provider
            assert (
                checker.dependencies["snapshot_source"]
                is container.authorized_knowledge_base_snapshot_source
            )
            assert checker.dependencies["document_reader"] is container.knowledge_base_change_store
            assert checker.dependencies["catalog"] is container.query_catalog
            assert (
                checker.dependencies["effective_capability_service"].store
                is checker.dependencies["identity_reader"]
            )
            assert callable(service._audit_sink)
            enqueued = []
            monkeypatch.setattr(
                container.outbox,
                "enqueue",
                lambda channel, payload: enqueued.append((channel, payload)),
            )
            grant = SimpleNamespace(
                request_id="report-request",
                trace_id="report-trace",
                actor_id="report-actor",
                release_id="release:test",
            )
            request = SimpleNamespace(
                composite=SimpleNamespace(grant=grant),
                report_goal_id="goal:report",
                content_hash="a" * 64,
            )
            result = SimpleNamespace(
                request_id=grant.request_id,
                trace_id=grant.trace_id,
                report_goal_id=request.report_goal_id,
                outcome="ready",
                reason_code="GOAL_REPORT_HTML_READY",
            )
            actor = SimpleNamespace(actor_id=grant.actor_id)
            service._audit_sink(request, result, actor)
            assert len(enqueued) == 1 and enqueued[0][0] == "audit"
            payload = enqueued[0][1]
            assert (
                payload["request_id"],
                payload["workspace_trace_id"],
                payload["release_id"],
                payload["query_id"],
            ) == (grant.request_id, grant.trace_id, grant.release_id, request.report_goal_id)
            assert (
                payload["outcome"] == "ok" and payload["reason"] == "ready:GOAL_REPORT_HTML_READY"
            )
            assert "actor" not in payload and "html" not in payload and "query" not in payload
            with pytest.raises(ValueError, match="AUDIT_IDENTITY_MISMATCH"):
                service._audit_sink(request, result, SimpleNamespace(actor_id="foreign"))
            assert len(enqueued) == 1
        else:
            assert service._checker is None and container.goal_report_artifact_scope_checker is None
            assert service._audit_sink is None
    finally:
        container.state_sessions.kw["bind"].dispose()
