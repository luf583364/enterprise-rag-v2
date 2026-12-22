"""Actual HTTP parsing, SQLite atomic binding and current network availability."""

from dataclasses import replace
from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.api import network_policy, sessions
from app.api.auth import require_authenticated
from app.application.bootstrap.container import get_container
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import FeatureFlags, get_settings
from app.domain.authorization.capabilities import capabilities_for_roles
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.persistence.tables import (
    SessionNetworkBindingRevisionRow,
    SessionNetworkBindingRow,
    SessionRow,
)
from app.tests.test_network_mode_context import (
    configured as shared_configured,
    harness as shared_harness,
)

harness = shared_harness
configured = shared_configured


@pytest.fixture
def routed(configured, monkeypatch):
    h = configured
    h.auth = replace(h.auth, session_id="test-session")
    h.settings = SimpleNamespace(
        canonical_organization_id=h.scope.workspace_id,
        flags=FeatureFlags(
            _env_file=None,
            chat_api=True,
            server_session_memory=True,
            model_access_v1=True,
            network_modes_v1=True,
        ),
    )
    app = h.client.app
    app.include_router(sessions.router)
    app.dependency_overrides[get_settings] = lambda: h.settings
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        state_sessions=h.sessions,
        runtime_snapshot_provider=SimpleNamespace(freeze=lambda context: h.runtime),
    )
    app.dependency_overrides[sessions.resolve_session_principal] = app.dependency_overrides[
        require_authenticated
    ]
    app.dependency_overrides[sessions.get_session_message_service] = lambda: SessionMessageService(
        SqliteSessionMessageStore(h.sessions),
        owned_mode=True,
        actor_id=h.actor.actor_id,
    )
    monkeypatch.setattr(
        network_policy, "network_control_service", lambda *args, **kwargs: h.network
    )
    h.network.conversation_model_selection_enabled = lambda: True
    monkeypatch.setattr(
        sessions,
        "get_identity_service",
        lambda settings: SimpleNamespace(
            authorization=SimpleNamespace(resolve=lambda principal: h.actor),
        ),
    )
    return h


def _preference(h):
    response = h.client.get("/api/model-access/v1/availability")
    assert response.status_code == 200, response.text
    return {
        "contract_version": "network-policy.v1",
        "answer_method": "cloud",
        "expected_availability_revision": response.json()["availability_revision"],
    }


def _count(h, table):
    with h.sessions() as db:
        return db.scalar(select(func.count()).select_from(table))


def test_availability_is_user_read_without_administration_or_provider_call(routed):
    h = routed
    h.actor = h.current = replace(
        h.actor, capability_keys=frozenset({"network.external_model.use"})
    )
    before = len(h.probe.calls)
    response = h.client.get("/api/model-access/v1/availability")
    assert response.status_code == 200, response.text
    methods = {item["answer_method"]: item for item in response.json()["methods"]}
    assert methods["cloud"]["available"] is True
    assert methods["web_search"]["available"] is False
    assert len(h.probe.calls) == before
    h.logged_in = False
    assert h.client.get("/api/model-access/v1/availability").status_code == 401


def _publish_second_provider(h):
    from app.domain.network_policy.targets import DestinationPolicy
    from app.tests.test_model_access_api import PREFIX, SECRET, _ok, _publish, _write_back

    policy = DestinationPolicy(
        destination_id="second-provider",
        destination_revision=1,
        display_name="Synthetic DeepSeek",
        network_mode="connected",
        base_url="https://api.deepseek.com",
    )
    h.service.destinations[policy.destination_id] = policy
    h.models.destinations = tuple(h.service.destinations.values())
    payload = _write_back(h.draft)
    second = deepcopy(payload["connections"][0])
    second.pop("connection_id")
    second["input"].update(
        provider_key="deepseek",
        display_name="Synthetic DeepSeek",
        base_url=policy.base_url,
        destination_id=policy.destination_id,
    )
    second["credential"] = {"action": "replace", "value": SECRET}
    second["models"][0].pop("model_entry_id")
    second["models"][0].update(model_id="deepseek-flash", display_name="Synthetic Flash")
    payload["connections"].append(second)
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    alternate = next(m for m in draft["models"] if m["model_id"] == "deepseek-flash")
    before = h.client.get(PREFIX + "/availability").json()
    assert all(
        o["model_id"] != "deepseek-flash"
        for m in before["methods"]
        for o in m["answer_model_options"]
    )
    for connection in draft["connections"]:
        model = next(
            m for m in draft["models"] if m["connection_id"] == connection["connection_id"]
        )
        _ok(
            h.client.post(
                PREFIX + "/connection-tests",
                json={
                    "schema_version": "model-access.v1",
                    "connection_id": connection["connection_id"],
                    "connection_revision": connection["revision"],
                    "model_id": model["model_id"],
                    "purpose_id": "answer",
                },
            )
        )
    _ok(_publish(h, draft, activation=1))
    return alternate


def test_published_cross_provider_selection_and_disclosure(routed):
    h = routed
    alternate = _publish_second_provider(h)
    h.actor = h.current = replace(
        h.actor, capability_keys=frozenset({"network.external_model.use"})
    )
    before = len(h.probe.calls)
    available = h.client.get("/api/model-access/v1/availability").json()
    cloud = next(m for m in available["methods"] if m["answer_method"] == "cloud")
    assert {(m["model_id"], m["provider_key"]) for m in cloud["answer_model_options"]} == {
        ("synthetic-model", "openai"),
        ("deepseek-flash", "deepseek"),
    }
    assert (
        next(m for m in cloud["answer_model_options"] if m["is_default"])["model_id"]
        == "synthetic-model"
    )
    created = h.client.post(
        "/api/sessions",
        json={
            "session_type": "dialogue",
            "network_preference": {
                **_preference(h),
                "answer_model_entry_id": alternate["model_entry_id"],
            },
        },
    )
    assert created.status_code == 201, created.text
    binding = created.json()["network_binding"]
    actual = h.client.get(
        "/api/model-access/v1/availability", params={"session_id": binding["session_id"]}
    ).json()
    method = next(m for m in actual["methods"] if m["answer_method"] == "cloud")
    assert [r["destination_id"] for r in method["recipients"]] == ["second-provider"]
    assert (
        next(m for m in method["model_summary"] if m["purpose_id"] == "answer")["model_id"]
        == "deepseek-flash"
    )
    resolved = h.network.resolve_context(
        h.actor,
        h.auth.session_id,
        h.runtime,
        session_id=binding["session_id"],
        request_id="cross-provider",
        trace_id="cross-provider",
        contract_version="network-policy.v1",
        answer_method="cloud",
        expected_binding_revision=binding["revision"],
    )
    snapshot = h.models.load(resolved.model_access_release_id)
    selected = snapshot.policy_bindings("cloud", resolved.answer_model_entry_id)[0]
    assert selected.destination_id == "second-provider"
    assert selected.model_entry_id == alternate["model_entry_id"]
    assert snapshot.model_binding("answer", "cloud")[1].model_id == "synthetic-model"
    assert len(h.probe.calls) == before


@pytest.mark.parametrize(
    "failure", ["disabled", "credential", "destination", "capacity", "kind", "mode", "permission"]
)
def test_unavailable_cross_provider_cannot_be_selected(routed, monkeypatch, failure):
    from app.application.model_access.model_access_runtime import PurposeModelUnavailable
    from app.tests.test_model_access_api import PREFIX, _ok

    h = routed
    alternate = _publish_second_provider(h)
    snapshot = h.models.freeze()
    if failure == "disabled":
        _ok(
            h.client.post(
                PREFIX + f"/connections/{alternate['connection_id']}/disable",
                json={
                    "schema_version": "model-access.v1",
                    "expected_activation_revision": 2,
                    "reason": "Synthetic disabled",
                },
            )
        )
    elif failure == "credential":
        original = h.models.secret

        def secret(snap, connection):
            if connection.connection_id == alternate["connection_id"]:
                raise PurposeModelUnavailable()
            return original(snap, connection)

        monkeypatch.setattr(h.models, "secret", secret)
    elif failure == "destination":
        h.models.destinations = tuple(
            p for p in h.models.destinations if p.destination_id != "second-provider"
        )
    elif failure in {"capacity", "kind", "mode"}:
        models = tuple(
            m.model_copy(
                update={"capabilities": m.capabilities.model_copy(update={"context_tokens": None})}
            )
            if failure == "capacity" and m.model_entry_id == alternate["model_entry_id"]
            else m.model_copy(update={"model_kind": "ocr"})
            if failure == "kind" and m.model_entry_id == alternate["model_entry_id"]
            else m
            for m in snapshot.release.models
        )
        if failure == "mode":
            snapshot = replace(
                snapshot,
                release=snapshot.release.model_copy(
                    update={
                        "purpose_bindings": tuple(
                            b.model_copy(update={"network_mode": "intranet"})
                            for b in snapshot.release.purpose_bindings
                        )
                    }
                ),
            )
            h.models.destinations = tuple(
                p.model_copy(update={"network_mode": "intranet"})
                if p.destination_id == "approved-model"
                else p
                for p in h.models.destinations
            )
            options = h.network._answer_model_options(snapshot, "intranet", h.actor)
            assert [o.model_id for o in options] == ["synthetic-model"]
            return
        monkeypatch.setattr(
            h.models,
            "freeze",
            lambda: replace(
                snapshot, release=snapshot.release.model_copy(update={"models": models})
            ),
        )
    else:
        h.actor = h.current = replace(h.actor, capability_keys=frozenset())
    available = h.client.get(PREFIX + "/availability").json()
    assert all(
        o["model_entry_id"] != alternate["model_entry_id"]
        for m in available["methods"]
        for o in m["answer_model_options"]
    )
    created = h.client.post(
        "/api/sessions",
        json={
            "session_type": "dialogue",
            "network_preference": {
                "contract_version": "network-policy.v1",
                "answer_method": "cloud",
                "answer_model_entry_id": alternate["model_entry_id"],
                "expected_availability_revision": available["availability_revision"],
            },
        },
    )
    assert created.status_code in {403, 503}
    assert _count(h, SessionRow) == 0


def test_cross_provider_switch_does_not_reuse_old_turn_admission(routed):
    from app.application.access.network_policy_service import NetworkPolicyError
    from app.tests.test_network_mode_context import _admit, _call

    h = routed
    alternate = _publish_second_provider(h)
    created = h.client.post(
        "/api/sessions", json={"session_type": "dialogue", "network_preference": _preference(h)}
    )
    assert created.status_code == 201
    binding = created.json()["network_binding"]

    def resolve(current):
        return h.network.resolve_context(
            h.actor,
            h.auth.session_id,
            h.runtime,
            session_id=current["session_id"],
            request_id="cross-turn",
            trace_id="cross-turn",
            contract_version="network-policy.v1",
            answer_method="cloud",
            expected_binding_revision=current["revision"],
        )

    old_context = resolve(binding)
    old_source = _admit(h, old_context)
    assert h.network.authorize_call(_call(h, old_context, old_source)).outcome == "allow"
    availability = h.client.get(
        "/api/model-access/v1/availability", params={"session_id": binding["session_id"]}
    ).json()
    updated = h.client.put(
        f"/api/sessions/{binding['session_id']}/network-binding",
        json={
            "expected_binding_revision": binding["revision"],
            "network_preference": {
                "contract_version": "network-policy.v1",
                "answer_method": "cloud",
                "answer_model_entry_id": alternate["model_entry_id"],
                "expected_availability_revision": availability["availability_revision"],
            },
        },
    )
    assert updated.status_code == 200, updated.text
    current = updated.json()["network_binding"]
    assert current["recipient_set_hash"] != binding["recipient_set_hash"]
    assert (
        updated.json()["network_availability"]
        == h.client.get(
            "/api/model-access/v1/availability",
            params={"session_id": current["session_id"]},
        ).json()
    )
    context = resolve(current)
    call = _call(h, context, old_source).model_copy(
        update={
            "binding": h.models.freeze().policy_bindings("cloud", alternate["model_entry_id"])[0]
        }
    )
    with pytest.raises(NetworkPolicyError):
        h.network.authorize_call(call)


@pytest.mark.parametrize("role", ["viewer", "analyst"])
def test_knowledge_reader_can_start_cloud_dialogue_without_administration(routed, role):
    h = routed
    capabilities = capabilities_for_roles((role,))
    h.actor = h.current = replace(h.actor, role_keys=(role,), capability_keys=capabilities)
    availability = h.client.get("/api/model-access/v1/availability")
    assert availability.status_code == 200
    methods = {item["answer_method"]: item for item in availability.json()["methods"]}
    assert methods["cloud"]["available"] is True
    assert methods["web_search"]["available"] is False
    assert not capabilities & {
        "model_access.read",
        "model_access.manage",
        "model_access.publish",
        "network.web_search.use",
        "network.egress_grant.manage",
        "authorization.grant.manage",
    }
    created = h.client.post(
        "/api/sessions",
        json={
            "session_type": "dialogue",
            "network_preference": _preference(h),
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["network_binding"]["answer_method"] == "cloud"


def test_answer_model_selection_is_stored_on_the_same_controlled_session(routed):
    h = routed
    availability = h.client.get("/api/model-access/v1/availability").json()
    cloud = next(item for item in availability["methods"] if item["answer_method"] == "cloud")
    selected = next(item for item in cloud["answer_model_options"] if item["is_default"])
    preference = {
        "contract_version": "network-policy.v1",
        "answer_method": "cloud",
        "answer_model_entry_id": selected["model_entry_id"],
        "expected_availability_revision": availability["availability_revision"],
    }
    created = h.client.post(
        "/api/sessions",
        json={
            "session_type": "dialogue",
            "session_id": "model-session",
            "network_preference": preference,
        },
    )
    assert created.status_code == 201, created.text
    binding = created.json()["network_binding"]
    assert binding["answer_model_entry_id"] == selected["model_entry_id"]
    resolved = h.network.resolve_context(
        h.actor,
        h.auth.session_id,
        h.runtime,
        session_id="model-session",
        request_id="model-request",
        trace_id="model-trace",
        contract_version="network-policy.v1",
        answer_method="cloud",
        expected_binding_revision=binding["revision"],
    )
    assert resolved.answer_model_entry_id == selected["model_entry_id"]
    assert _count(h, SessionRow) == _count(h, SessionNetworkBindingRow) == 1


def test_chat_branding_only_exposes_authorized_published_logo(routed, monkeypatch, tmp_path):
    import io
    from PIL import Image
    from app.api import model_access
    from app.tests.test_model_access_api import _ok, _publish, _saved_test, _write_back

    h = routed
    monkeypatch.setattr(
        model_access, "_logo_directory", lambda service: tmp_path / service.scope.data_profile_id
    )
    raw = io.BytesIO()
    Image.new("RGB", (2, 2), "orange").save(raw, format="PNG")
    uploaded = h.client.post(
        "/api/model-access/v1/logo-assets",
        files={"file": ("logo.png", raw.getvalue(), "image/png")},
    )
    logo_id = _ok(uploaded)["logo_asset_id"]
    url = f"/api/model-access/v1/chat-logo-assets/{logo_id}"

    def control(request, *_args, **_kwargs):
        request.state.model_access_service = h.service
        return h.network

    monkeypatch.setattr(network_policy, "network_control_service", control)
    assert h.client.get(url).status_code == 404  # Uploading a draft asset grants no chat access.
    payload = _write_back(h.draft)
    payload["connections"][0]["input"]["logo_asset_id"] = logo_id
    draft = _ok(h.client.put("/api/model-access/v1/draft", json=payload))
    assert h.client.get(url).status_code == 404
    _ok(h.client.post("/api/model-access/v1/connection-tests", json=_saved_test(draft)))
    _ok(_publish(h, draft, activation=1))
    h.actor = h.current = replace(
        h.actor, capability_keys=frozenset({"network.external_model.use"})
    )
    available = h.client.get("/api/model-access/v1/availability").json()
    cloud = next(item for item in available["methods"] if item["answer_method"] == "cloud")
    assert cloud["answer_model_options"][0]["provider_key"] == "openai"
    assert cloud["answer_model_options"][0]["logo_asset_id"] == logo_id
    assert "credential" not in str(cloud["answer_model_options"])
    response = h.client.get(url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert h.client.get(f"/api/model-access/v1/logo-assets/{logo_id}").status_code == 403
    original_scope = h.service.scope
    h.service.scope = replace(original_scope, data_profile_id="other-profile")
    assert h.client.get(url).status_code == 404
    h.service.scope = original_scope
    h.network.conversation_model_selection_enabled = lambda: False
    assert h.client.get(url).status_code == 404
    h.network.conversation_model_selection_enabled = lambda: True
    h.models_enabled = False
    assert h.client.get(url).status_code == 404
    h.models_enabled = True
    assert h.client.get(f"/api/model-access/v1/chat-logo-assets/{'f' * 32}").status_code == 404
    h.current = replace(h.current, capability_keys=frozenset())
    assert h.client.get(url).status_code == 404
    h.logged_in = False
    assert h.client.get(url).status_code == 401


def test_model_selection_flag_off_hides_options_and_rejects_client_selection(routed):
    h = routed
    h.network.conversation_model_selection_enabled = lambda: False
    availability = h.client.get("/api/model-access/v1/availability").json()
    cloud = next(item for item in availability["methods"] if item["answer_method"] == "cloud")
    assert cloud["answer_model_options"] == []
    preference = {
        "contract_version": "network-policy.v1",
        "answer_method": "cloud",
        "answer_model_entry_id": h.draft["models"][0]["model_entry_id"],
        "expected_availability_revision": availability["availability_revision"],
    }
    response = h.client.post(
        "/api/sessions",
        json={
            "session_type": "dialogue",
            "session_id": "disabled-selection",
            "network_preference": preference,
        },
    )
    assert response.status_code == 422, response.text
    assert _count(h, SessionRow) == _count(h, SessionNetworkBindingRow) == 0


def test_controlled_create_persists_binding_and_rejects_stale_duplicate_or_disabled(routed):
    h = routed
    payload = {
        "session_type": "qa",
        "session_id": "chosen-session",
        "network_preference": _preference(h),
    }
    response = h.client.post("/api/sessions", json=payload)
    assert response.status_code == 201, response.text
    binding = response.json()["network_binding"]
    assert binding["session_id"] == "chosen-session"
    assert binding["answer_method"] == "cloud"
    assert _count(h, SessionRow) == _count(h, SessionNetworkBindingRow) == 1
    assert h.client.post("/api/sessions", json=payload).status_code == 409
    payload["session_id"] = "another-session"
    payload["network_preference"]["expected_availability_revision"] = "stale"
    assert h.client.post("/api/sessions", json=payload).status_code == 409
    h.settings.flags.network_modes_v1 = False
    assert h.client.post("/api/sessions", json=payload).status_code == 503
    restored = h.client.get("/api/sessions")
    assert restored.status_code == 200, restored.text
    assert restored.json()[0]["network_binding"] == binding
    assert _count(h, SessionRow) == _count(h, SessionNetworkBindingRow) == 1


def test_historical_session_gets_its_first_binding_in_place(routed):
    h = routed
    created = h.client.post(
        "/api/sessions",
        json={"session_type": "dialogue", "session_id": "historical-session", "title": "History"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["network_binding"] is None
    preference = h.client.get(
        "/api/model-access/v1/availability?session_id=historical-session"
    ).json()
    response = h.client.put(
        "/api/sessions/historical-session/network-binding",
        json={
            "network_preference": {
                "contract_version": "network-policy.v1",
                "answer_method": "cloud",
                "expected_availability_revision": preference["availability_revision"],
            },
            "expected_binding_revision": 0,
        },
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["session_id"] == "historical-session"
    assert updated["title"] == "History"
    assert updated["network_binding"]["revision"] == 1
    assert _count(h, SessionRow) == _count(h, SessionNetworkBindingRow) == 1
    assert _count(h, SessionNetworkBindingRevisionRow) == 0


def test_round_trip_discloses_exact_bound_availability(routed):
    from app.tests.test_network_mode_context import (
        _attachment_rule,
        _publish_local_model_with_search,
    )

    h = routed
    _publish_local_model_with_search(h)
    rule = _attachment_rule(h)
    h.network.attachment_preauthorizations = lambda: (rule,)
    before = len(h.probe.calls)
    created = h.client.post(
        "/api/sessions",
        json={
            "session_type": "dialogue",
            "session_id": "toggle",
            "network_preference": _preference(h),
        },
    )
    assert created.status_code == 201, created.text
    url = "/api/model-access/v1/availability?session_id=toggle"
    available = h.client.get(url).json()
    for revision, method in enumerate(("web_search", "cloud"), 1):
        response = h.client.put(
            "/api/sessions/toggle/network-binding",
            json={
                "network_preference": {
                    "contract_version": "network-policy.v1",
                    "answer_method": method,
                    "expected_availability_revision": available["availability_revision"],
                },
                "expected_binding_revision": revision,
            },
        )
        assert response.status_code == 200, response.text
        available = response.json()["network_availability"]
        assert available == h.client.get(url).json()
        assert available["network_binding_revision"] == revision + 1
        assert bool(available["attachment_preauthorization"]) == (method == "cloud")
    assert len(h.probe.calls) == before


def test_credential_validation_is_scoped_to_one_availability_request(routed, monkeypatch):
    h = routed
    read_secret = h.store.read_secret
    calls = []

    def count_reads(scope, connection_id, reference):
        calls.append(connection_id)
        return read_secret(scope, connection_id, reference)

    monkeypatch.setattr(h.store, "read_secret", count_reads)
    for _ in range(2):
        calls.clear()
        assert h.client.get("/api/model-access/v1/availability").status_code == 200
        assert calls and len(set(calls)) == len(calls)


def test_switching_answer_method_updates_the_same_session(routed):
    h = routed
    created = h.client.post(
        "/api/sessions",
        json={
            "session_type": "dialogue",
            "session_id": "same-session",
            "network_preference": _preference(h),
        },
    )
    assert created.status_code == 201, created.text
    before = created.json()
    preference = h.client.get("/api/model-access/v1/availability?session_id=same-session").json()
    response = h.client.put(
        "/api/sessions/same-session/network-binding",
        json={
            "network_preference": {
                "contract_version": "network-policy.v1",
                "answer_method": "cloud",
                "expected_availability_revision": preference["availability_revision"],
            },
            "expected_binding_revision": before["network_binding"]["revision"],
        },
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["session_id"] == before["session_id"] == "same-session"
    assert updated["title"] == before["title"]
    assert updated["created_at"] == before["created_at"]
    assert updated["updated_at"] == before["updated_at"]
    assert updated["network_binding"]["revision"] == 2
    assert _count(h, SessionRow) == _count(h, SessionNetworkBindingRow) == 1
    assert _count(h, SessionNetworkBindingRevisionRow) == 1

    stale = h.client.put(
        "/api/sessions/same-session/network-binding",
        json={
            "network_preference": {
                "contract_version": "network-policy.v1",
                "answer_method": "cloud",
                "expected_availability_revision": preference["availability_revision"],
            },
            "expected_binding_revision": 1,
        },
    )
    assert stale.status_code == 409
    assert _count(h, SessionRow) == _count(h, SessionNetworkBindingRow) == 1


@pytest.mark.parametrize(
    "extra",
    [
        {"network_preference": None},
        {"network_preference": {"answer_method": "cloud"}},
        {
            "network_preference": {
                "contract_version": "network-policy.v0",
                "answer_method": "cloud",
                "expected_availability_revision": "x",
            }
        },
        {
            "network_preference": {
                "contract_version": "network-policy.v1",
                "answer_method": "cloud",
                "expected_availability_revision": "x",
                "authorized": True,
            }
        },
        {
            "network_preference": {
                "contract_version": "network-policy.v1",
                "answer_method": "cloud",
                "expected_availability_revision": "x",
            },
            "actor_id": "forged",
        },
    ],
)
def test_controlled_session_rejects_incomplete_or_forged_fields(routed, extra):
    h = routed
    response = h.client.post("/api/sessions", json={"session_type": "qa", **extra})
    assert response.status_code == 422, response.text
    assert _count(h, SessionRow) == 0


def test_cutover_survives_flag_rollback_and_prevents_unbound_create(routed):
    h = routed
    h.network_store.mark_cutover(
        h.network_scope,
        expected_revision=1,
        actor_id=h.actor.actor_id,
        request_id="cutover",
        trace_id="cutover",
    )
    h.settings.flags.network_modes_v1 = False
    response = h.client.post("/api/sessions", json={"session_type": "qa"})
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "network_context_required"
    assert _count(h, SessionRow) == 0


def test_legacy_create_before_cutover_keeps_existing_behavior(routed):
    h = routed
    h.settings.flags.network_modes_v1 = False
    response = h.client.post("/api/sessions", json={"session_type": "qa", "session_id": "old"})
    assert response.status_code == 201, response.text
    assert response.json()["network_binding"] is None
    assert _count(h, SessionNetworkBindingRow) == 0
