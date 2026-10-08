"""Real HTTP composition cannot mark an answer-only release fully usable."""

from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from starlette.requests import Request

from app.api import model_access, network_policy
from app.core.app_config import AppConfig
from app.core.config import FeatureFlags
from app.tests.test_model_access_api import KEY
from app.tests.test_network_mode_context import (
    configured as shared_configured,
    harness as shared_harness,
)

harness = shared_harness
configured = shared_configured


@pytest.fixture
def composed(configured, monkeypatch):
    h = configured
    config = AppConfig(analytics={"source_profile": h.scope.data_profile_id})
    h.settings = SimpleNamespace(
        persistence_backend="sqlite",
        database_url="synthetic-unused",
        canonical_organization_id=h.scope.workspace_id,
        model_access_encryption_key=SecretStr(KEY),
        model_access_encryption_key_id="synthetic",
        model_access_destinations=tuple(h.service.destinations.values()),
        auth_cookie_name="session",
        flags=FeatureFlags(
            _env_file=None,
            model_access_v1=True,
            network_modes_v1=True,
        ),
    )
    identity = SimpleNamespace(
        authenticate=lambda _: SimpleNamespace(user_id=h.actor.actor_id),
        authorization=SimpleNamespace(resolve=lambda _: h.current),
        store=SimpleNamespace(
            get_session=lambda identifier: h.auth if identifier == h.auth.session_id else None
        ),
    )
    monkeypatch.setattr(model_access, "_store", lambda *_: h.store)
    monkeypatch.setattr(model_access, "get_app_config", lambda: config)
    monkeypatch.setattr(network_policy, "get_app_config", lambda: config)
    monkeypatch.setattr(model_access, "get_identity_service", lambda _: identity)
    monkeypatch.setattr(network_policy, "get_identity_service", lambda _: identity)
    h.request = Request({"type": "http", "headers": []})
    return h


def test_administration_reports_missing_runtime_dependencies(composed):
    h = composed
    readiness = SimpleNamespace()
    service = model_access.get_model_access_service(
        h.request,
        h.settings,
        SimpleNamespace(
            embedding_snapshot_readiness=readiness,
            kb_registry=SimpleNamespace(),
        ),
    )
    assert service.embedding_snapshot_readiness is readiness
    assert service.embedding_target_authorizer is not None
    result = service.validate(h.draft["revision"], h.actor)
    assert result["status"] == "validation_failed"
    missing = {issue["field_path"] for issue in result["issues"]}
    assert "purpose_bindings.connected.embedding" not in missing
    assert "purpose_bindings.connected.query_rewrite" in missing
    assert "purpose_bindings.connected.question_decompose" in missing


def test_network_entry_rejects_old_incomplete_publication(composed):
    h = composed
    service = network_policy.network_control_service(
        h.request,
        h.settings,
        SimpleNamespace(state_sessions=h.sessions),
    )
    availability = service.availability(h.actor, h.auth.session_id, h.runtime)
    cloud = next(item for item in availability.methods if item.answer_method == "cloud")
    assert not cloud.available and cloud.reason_code == "purpose_model_unavailable"
    assert not cloud.recipients and not cloud.model_summary
    assert availability.default_answer_method is None


def test_network_entry_does_not_globally_require_specialized_models(composed, monkeypatch):
    h = composed
    monkeypatch.setattr(
        network_policy,
        "required_model_publication_purposes",
        lambda *_: ("answer",),
    )
    service = network_policy.network_control_service(
        h.request,
        h.settings,
        SimpleNamespace(state_sessions=h.sessions),
    )

    assert service.required_purposes == ("answer",)
    availability = service.availability(h.actor, h.auth.session_id, h.runtime)
    cloud = next(item for item in availability.methods if item.answer_method == "cloud")
    assert cloud.available
    assert availability.default_answer_method == "cloud"
