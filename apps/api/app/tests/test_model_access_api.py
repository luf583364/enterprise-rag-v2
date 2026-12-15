"""Real model administration routes and SQLite state, with synthetic provider I/O."""

import base64
import io
import json
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from app.api import model_access as api
from app.api.auth import get_identity_service, require_authenticated
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    EffectiveCapabilityService,
)
from app.application.model_access.model_access_service import (
    FrozenEmbeddingSnapshotResolver,
    ModelAccessService,
)
from app.core.config import FeatureFlags, get_settings
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.domain.model_access.contracts import CatalogEntryV1
from app.domain.model_access.embedding_snapshots import (
    EmbeddingSnapshotActivationTargetV1,
    EmbeddingSnapshotReadinessError,
    ModelAccessEmbeddingSnapshotBindingV1,
)
from app.domain.network_policy.targets import DestinationPolicy
from app.infrastructure.governed_http import ProviderRequestFailed
from app.infrastructure.model_access_secrets import ModelAccessCipher
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_model_access_store import (
    ModelAccessScope,
    SQLiteModelAccessStore,
)
from app.infrastructure.persistence.tables import ModelAccessAuditRow

PREFIX = "/api/model-access/v1"
KEY = base64.b64encode(b"a" * 32).decode()
SECRET = "synthetic-api-provider-secret"
SCHEMA = {"schema_version": "model-access.v1"}
CAPABILITIES = frozenset(
    {
        "model_access.read",
        "model_access.manage",
        "model_access.publish",
        "network.external_model.use",
        "network.web_search.use",
    }
)


class SyntheticProbe:
    def __init__(self):
        self.calls = []
        self.fail = False
        self.before_authorize = None

    def _call(self, operation, secret, authorize):
        if self.before_authorize:
            self.before_authorize()
        authorize()
        self.calls.append((operation, secret))
        if self.fail:
            raise ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")

    def test(self, connection, policy, secret, model_id, purpose_id, authorize):
        self._call("test", secret, authorize)

    def discover(self, connection, policy, secret, authorize):
        self._call("discover", secret, authorize)
        return [
            CatalogEntryV1(
                provider_key=connection["provider_key"],
                model_id=name,
                display_name=name,
                source="discovered",
                account_listed=True,
                needs_review=False,
            )
            for name in ["synthetic-model", "synthetic-model-2"]
        ]


@pytest.fixture
def harness(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SQLiteModelAccessStore(sessions, ModelAccessCipher(KEY, "synthetic-key"))
    scope = ModelAccessScope("synthetic-workspace", "synthetic-profile")
    actor = AuthorizationContext(
        actor_id="test-admin",
        actor_username="test-admin",
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=CAPABILITIES,
        authorization_revision=1,
    )
    h = SimpleNamespace(
        actor=actor,
        current=actor,
        logged_in=True,
        flag=True,
        store=store,
        sessions=sessions,
        engine=engine,
        scope=scope,
        probe=SyntheticProbe(),
    )
    destinations = (
        DestinationPolicy(
            destination_id="approved-model",
            destination_revision=1,
            display_name="Synthetic provider",
            network_mode="connected",
            base_url="https://api.openai.com/v1",
        ),
    )
    h.service = ModelAccessService(
        store,
        scope,
        destinations,
        signature_key=KEY,
        probe=h.probe,
        current_actor=lambda _: h.current,
    )
    app = FastAPI()
    app.include_router(api.router)

    def principal(request: Request):
        if not h.logged_in:
            raise HTTPException(401, "authentication required")
        request.state.authorization_context = h.actor
        return IdentityPrincipal(
            user_id=h.actor.actor_id,
            username=h.actor.actor_username,
            display_name="Test admin",
            email=None,
            department=None,
            role=UserRole.ADMIN,
            must_change_password=False,
            session_id="test-session",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            credential_kind=h.actor.credential_kind,
        )

    app.dependency_overrides[require_authenticated] = principal
    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authorization=EffectiveCapabilityService(None),
    )

    def service(request: Request):
        request.state.model_access_service = h.service
        return h.service

    app.dependency_overrides[api.get_model_access_service] = service
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
        flags=FeatureFlags(_env_file=None, model_access_v1=h.flag),
    )
    with TestClient(app) as client:
        h.client = client
        yield h
    engine.dispose()


def _input():
    return {
        "display_name": "Synthetic connection",
        "provider_key": "openai",
        "adapter_id": "openai_compatible",
        "service_kind": "model",
        "base_url": "https://api.openai.com/v1",
        "destination_id": "approved-model",
        "destination_revision": 1,
    }


def _new_draft():
    return {
        **SCHEMA,
        "expected_revision": 0,
        "purpose_bindings": [],
        "connections": [
            {
                "input": _input(),
                "credential": {"action": "replace", "value": SECRET},
                "models": [
                    {
                        "model_id": "synthetic-model",
                        "display_name": "Synthetic model",
                        "model_kind": "chat",
                        "capabilities": {
                            "context_tokens": 8192,
                            "max_output_tokens": 1024,
                            "streaming": True,
                        },
                        "metadata_provenance": {"source": "admin_confirmed"},
                    }
                ],
            }
        ],
    }


def _write_back(draft, *, bind=True):
    connection = draft["connections"][0]
    model = draft["models"][0]
    return {
        **SCHEMA,
        "expected_revision": draft["revision"],
        "connections": [
            {
                "connection_id": connection["connection_id"],
                "input": _input(),
                "credential": {"action": "retain"},
                "models": [
                    {
                        key: model[key]
                        for key in (
                            "model_entry_id",
                            "model_id",
                            "display_name",
                            "model_kind",
                            "capabilities",
                        )
                    }
                    | {"metadata_provenance": {"source": "admin_confirmed"}}
                ],
            }
        ],
        "purpose_bindings": [
            {
                "purpose_id": "answer",
                "network_mode": "connected",
                "model_entry_id": model["model_entry_id"],
                "timeout_seconds": 30,
                "max_output_tokens": 512,
            }
        ]
        if bind
        else [],
    }


def _ok(response):
    assert response.status_code == 200, response.text
    assert SECRET not in response.text
    assert "credential_ref" not in response.text and "credential_revision" not in response.text
    return response.json()


def _save(h):
    return _ok(h.client.put(PREFIX + "/draft", json=_new_draft()))


def test_reasoning_default_is_saved_versioned_and_rejects_unsupported_level(harness):
    h = harness
    payload = _new_draft()
    connection = payload["connections"][0]
    connection["input"].update(provider_key="glm", adapter_id="glm")
    connection["models"][0].update(model_id="glm-5.3", reasoning_effort="high")
    saved = _ok(h.client.put(PREFIX + "/draft", json=payload))
    assert saved["models"][0]["reasoning_effort"] == "high"
    retained = _write_back(saved, bind=False)
    retained["connections"][0]["input"] = connection["input"]
    retained["connections"][0]["models"][0]["reasoning_effort"] = "max"
    updated = _ok(h.client.put(PREFIX + "/draft", json=retained))
    assert updated["models"][0]["revision"] == saved["models"][0]["revision"] + 1
    assert updated["models"][0]["reasoning_effort"] == "max"
    retained["expected_revision"] = updated["revision"]
    retained["connections"][0]["models"][0]["reasoning_effort"] = "none"
    rejected = h.client.put(PREFIX + "/draft", json=retained)
    assert rejected.status_code == 422
    assert "MODEL_REASONING_UNSUPPORTED" in rejected.text
    assert _ok(h.client.get(PREFIX + "/draft"))["models"][0]["reasoning_effort"] == "max"


def _saved_test(draft):
    connection = draft["connections"][0]
    return {
        **SCHEMA,
        "connection_id": connection["connection_id"],
        "connection_revision": connection["revision"],
        "model_id": "synthetic-model",
        "purpose_id": "answer",
    }


def _ready(h):
    draft = _save(h)
    draft = _ok(h.client.put(PREFIX + "/draft", json=_write_back(draft)))
    tested = _ok(h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft)))
    assert tested["status"] == "passed"
    result = _ok(
        h.client.post(
            PREFIX + "/draft/validate", json={**SCHEMA, "expected_revision": draft["revision"]}
        )
    )
    assert result["status"] == "ready" and result["issues"] == []
    return draft


def _publish(h, draft, activation=0):
    return h.client.post(
        PREFIX + "/releases",
        json={
            **SCHEMA,
            "expected_draft_revision": draft["revision"],
            "expected_activation_revision": activation,
            "change_reason": "Synthetic acceptance",
        },
    )


def test_published_flash_attachment_reasoning_preserves_basic_probe_and_draft_isolation(
    harness, record_property
):
    from app.application.model_access.model_access_runtime import ModelAccessRuntime
    from app.domain.agent_run.attachment_semantic_analysis_ports import (
        AttachmentSemanticCompletionRequest,
    )
    from app.infrastructure.llm.model_access_generator import PublishedModelGenerator
    from app.infrastructure.llm.model_access_probe import ModelAccessProbe

    h = harness
    h.service.required_purposes = ("attachment_analysis",)
    destination = DestinationPolicy(
        destination_id="approved-model",
        destination_revision=1,
        display_name="Synthetic DeepSeek",
        network_mode="connected",
        base_url="https://api.deepseek.com",
    )
    h.service.destinations["approved-model"] = destination
    payload = _new_draft()
    connection_input = payload["connections"][0]["input"]
    connection_input.update(provider_key="deepseek", base_url=destination.base_url)
    model_input = payload["connections"][0]["models"][0]
    model_input.update(model_id="deepseek-flash", display_name="DeepSeek Flash")
    model_input["capabilities"]["structured_output"] = True
    initial = _ok(h.client.put(PREFIX + "/draft", json=payload))
    assert initial["models"][0].get("reasoning_effort") is None

    def edit(draft, effort):
        body = _write_back(draft)
        body["connections"][0]["input"] = connection_input
        body["connections"][0]["models"][0]["reasoning_effort"] = effort
        body["purpose_bindings"][0]["purpose_id"] = "attachment_analysis"
        return _ok(h.client.put(PREFIX + "/draft", json=body))

    saved = edit(initial, "high")
    assert saved["revision"] == initial["revision"] + 1
    assert saved["models"][0]["revision"] == initial["models"][0]["revision"] + 1
    assert _ok(h.client.get(PREFIX + "/draft"))["models"][0]["reasoning_effort"] == "high"

    class Transport:
        def __init__(self):
            self.content = '{"ok":"true"}'
            self.calls = []

        def request_json(
            self, policy, url, *, authorize, headers, payload, timeout=None, max_bytes=None
        ):
            authorize()
            assert policy == destination and url == destination.base_url + "/chat/completions"
            assert headers == {"Authorization": f"Bearer {SECRET}"}
            self.calls.append((payload, timeout))
            return {"choices": [{"finish_reason": "stop", "message": {"content": self.content}}]}

    transport = Transport()
    h.service.probe = ModelAccessProbe(transport)
    probe_request = _saved_test(saved) | {
        "model_id": "deepseek-flash",
        "purpose_id": "attachment_analysis",
    }
    assert (
        _ok(h.client.post(PREFIX + "/connection-tests", json=probe_request))["status"] == "failed"
    )
    transport.content = '{"ok":true}'
    assert (
        _ok(h.client.post(PREFIX + "/connection-tests", json=probe_request))["status"] == "passed"
    )
    for probe_payload, _ in transport.calls:
        assert probe_payload["messages"] == [
            {"role": "user", "content": 'Return JSON {"ok":true}.'}
        ]
        assert probe_payload["response_format"] == {"type": "json_object"}
        assert probe_payload["thinking"] == {"type": "disabled"}
        assert probe_payload["max_tokens"] == 64 and "reasoning_effort" not in probe_payload
    assert len(transport.calls) == 2
    validation = _ok(
        h.client.post(
            PREFIX + "/draft/validate", json={**SCHEMA, "expected_revision": saved["revision"]}
        )
    )
    assert validation["status"] == "ready" and not validation["issues"]
    published = _ok(_publish(h, saved))
    assert published["release"]["models"][0]["reasoning_effort"] == "high"

    runtime = ModelAccessRuntime(h.store, h.scope, (destination,))
    prompt = "Verify the same source and return JSON."
    authorized = []

    def verify(operation):
        snapshot = runtime.freeze()
        assert snapshot.release.release_id == published["state"]["active_release_id"]
        connection, model, binding = snapshot.model_binding("attachment_analysis", "cloud")
        assert model.reasoning_effort == "high" and binding.model_revision == model.revision
        generator = PublishedModelGenerator(
            connection,
            model,
            binding,
            runtime.destination(connection),
            secret=lambda: runtime.secret(snapshot, connection),
            authorize=authorized.append,
            client=transport,
        )
        request = AttachmentSemanticCompletionRequest(
            operation=operation,
            prompt=prompt,
            max_output_tokens=97,
            timeout_ms=2000,
        )
        assert generator.complete(request) == '{"ok":true}'
        actual, timeout = transport.calls[-1]
        assert actual["model"] == "deepseek-flash"
        assert actual["messages"] == [{"role": "user", "content": prompt}]
        assert actual["response_format"] == {"type": "json_object"}
        assert actual["thinking"] == {"type": "enabled"} and actual["reasoning_effort"] == "high"
        assert "temperature" not in actual
        assert actual["max_tokens"] == 97 and 0 < timeout <= 2

    verify("verification_reduce")
    unpublished = edit(saved, "max")
    assert unpublished["models"][0]["reasoning_effort"] == "max"
    assert unpublished["models"][0]["revision"] == saved["models"][0]["revision"] + 1
    assert _ok(h.client.get(PREFIX + "/state")) == published["state"]
    verify("verification_repair")
    assert len(transport.calls) == 4 and authorized and set(authorized) == {prompt}
    record_property(
        "scope",
        "Real configuration API and publication in temporary SQLite; fake provider transport",
    )
    record_property(
        "request_payloads",
        json.dumps(
            [
                {"phase": phase, "payload": request_payload, "timeout_seconds": timeout}
                for phase, (request_payload, timeout) in zip(
                    (
                        "strict_probe_rejected",
                        "basic_probe_passed",
                        "verification_reduce",
                        "verification_repair",
                    ),
                    transport.calls,
                    strict=True,
                )
            ],
            ensure_ascii=False,
        ),
    )


def test_new_cloud_model_from_account_catalog_to_published_answer(harness):
    from app.application.model_access.model_access_runtime import ModelAccessRuntime
    from app.domain.retrieval.evidence import EvidencePack
    from app.infrastructure.llm.model_access_generator import PublishedModelGenerator
    from app.infrastructure.llm.model_access_probe import ModelAccessProbe

    h = harness
    model_id = "synthetic-unregistered-next"
    requests = []

    class Transport:
        def request_json(self, policy, url, *, authorize, **kwargs):
            authorize()
            requests.append(url)
            if url.startswith("https://models.dev/"):
                assert "headers" not in kwargs and "payload" not in kwargs
                return {
                    "id": "openai",
                    "models": {
                        model_id: {
                            "id": model_id,
                            "type": "chat",
                            "limit": {"context": 50000, "output": 8192},
                            "modalities": {"input": ["text", "image/png"], "output": ["text"]},
                            "capabilities": {
                                "tools": {"supported": True},
                                "structured_output": True,
                            },
                        }
                    },
                }
            assert kwargs["headers"] == {"Authorization": f"Bearer {SECRET}"}
            if url.endswith("/models"):
                return {"data": [{"id": model_id, "context_window": 64000}]}
            assert url.endswith("/chat/completions") and kwargs["payload"]["model"] == model_id
            return {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}

    transport = Transport()
    h.service.probe = ModelAccessProbe(transport, cloud_catalog_metadata=True)
    initial = _save(h)
    connection = initial["connections"][0]
    result = _ok(
        h.client.post(
            PREFIX + "/catalog/refresh",
            json={
                **SCHEMA,
                "connection_id": connection["connection_id"],
                "connection_revision": connection["revision"],
            },
        )
    )
    entry = next(e for e in result["entries"] if e["model_id"] == model_id)
    assert entry["account_listed"] and not entry["needs_review"]
    assert (
        entry["metadata"]["context_tokens"] == 64000
        and entry["metadata"]["max_output_tokens"] == 8192
    )
    assert (
        entry["metadata"]["tool_calls"]
        and entry["metadata"]["structured_output"]
        and entry["metadata"]["vision"]
    )
    assert (
        "models.dev/" in entry["metadata_source_ref"]
        and "/v1/models" in entry["metadata_source_ref"]
    )
    assert len(requests) == 2 and _ok(h.client.get(PREFIX + "/draft")) == initial
    body = _write_back(initial, bind=False)
    body["connections"][0]["models"].append(
        {
            "model_id": model_id,
            "display_name": entry["display_name"],
            "model_kind": entry["model_kind"],
            "capabilities": entry["metadata"],
            "metadata_provenance": {
                "source": "admin_confirmed",
                "source_ref": entry["metadata_source_ref"],
            },
        }
    )
    added = _ok(h.client.put(PREFIX + "/draft", json=body))
    added_model = next(m for m in added["models"] if m["model_id"] == model_id)
    body["expected_revision"] = added["revision"]
    body["connections"][0]["models"][1]["model_entry_id"] = added_model["model_entry_id"]
    body["purpose_bindings"] = [
        {
            **_write_back(initial)["purpose_bindings"][0],
            "model_entry_id": added_model["model_entry_id"],
        }
    ]
    saved = _ok(h.client.put(PREFIX + "/draft", json=body))
    assert (
        _ok(
            h.client.post(
                PREFIX + "/connection-tests", json=_saved_test(saved) | {"model_id": model_id}
            )
        )["status"]
        == "passed"
    )
    assert (
        _ok(
            h.client.post(
                PREFIX + "/draft/validate", json={**SCHEMA, "expected_revision": saved["revision"]}
            )
        )["status"]
        == "ready"
    )
    published = _ok(_publish(h, saved))
    runtime = ModelAccessRuntime(h.store, h.scope, tuple(h.service.destinations.values()))
    snapshot = runtime.freeze()
    assert snapshot.release.release_id == published["state"]["active_release_id"]
    conn, model, binding = snapshot.model_binding("answer", "cloud")
    generator = PublishedModelGenerator(
        conn,
        model,
        binding,
        runtime.destination(conn),
        secret=lambda: runtime.secret(snapshot, conn),
        authorize=lambda _: None,
        client=transport,
    )
    assert (
        generator.generate("Synthetic question", EvidencePack(query="Synthetic question")) == "OK"
    )
    assert requests[-2:] == ["https://api.openai.com/v1/chat/completions"] * 2


def test_saved_draft_assigns_ids_retains_key_and_reloads_without_secret(harness):
    h = harness
    assert _ok(h.client.get(PREFIX + "/draft"))["revision"] == 0
    draft = _save(h)
    assert draft["revision"] == 1
    connection, model = draft["connections"][0], draft["models"][0]
    assert connection["credential_configured"] and connection["credential_source"] == "encrypted"
    assert model["connection_id"] == connection["connection_id"]
    assert model["metadata_provenance"]["confirmed_by"] == h.actor.actor_id
    assert _ok(h.client.get(PREFIX + "/draft")) == draft
    assert h.probe.calls == []
    draft = _ok(h.client.put(PREFIX + "/draft", json=_write_back(draft)))
    result = _ok(h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft)))
    assert result["status"] == "passed"
    assert h.probe.calls == [("test", SECRET)]
    assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"] is None


def test_unsaved_inline_retain_tests_saved_key_without_saving_edits(harness):
    h = harness
    draft = _save(h)
    request = {
        **SCHEMA,
        "connection_input": _input() | {"display_name": "Unsaved renamed"},
        "credential": {"action": "retain"},
        "credential_connection_id": draft["connections"][0]["connection_id"],
        "model_id": "synthetic-model",
        "purpose_id": "answer",
    }
    assert _ok(h.client.post(PREFIX + "/connection-tests", json=request))["status"] == "passed"
    assert h.probe.calls == [("test", SECRET)]
    assert _ok(h.client.get(PREFIX + "/draft")) == draft


@pytest.mark.parametrize(
    "malformation", ["extra", "negative_budget", "credential_url", "credential_new_retain"]
)
def test_invalid_requests_never_echo_secret_or_call_provider(harness, malformation):
    h = harness
    payload = _new_draft()
    if malformation == "extra":
        payload["unexpected"] = SECRET
    elif malformation == "negative_budget":
        payload["connections"][0]["models"][0]["capabilities"]["context_tokens"] = -1
    elif malformation == "credential_url":
        payload["connections"][0]["input"]["base_url"] = f"https://user:{SECRET}@api.openai.com/v1"
    else:
        payload["connections"][0]["credential"] = {"action": "retain"}
    response = h.client.put(PREFIX + "/draft", json=payload)
    assert response.status_code == 422
    assert SECRET not in response.text and '"input"' not in response.text
    assert response.json()["detail"]["code"] == "MODEL_CONFIG_INVALID"
    assert h.store.get_draft(h.scope) is None and h.probe.calls == []


def test_validate_publish_cas_snapshot_reload_and_scope_isolation(harness):
    h = harness
    draft = _ready(h)
    stale = _publish(h, {"revision": draft["revision"] + 1})
    assert stale.status_code == 409
    published = _ok(_publish(h, draft))
    release_id = published["release"]["release_id"]
    assert _ok(h.client.get(PREFIX + "/state")) == published["state"]
    assert _ok(h.client.get(PREFIX + f"/releases/{release_id}")) == published["release"]
    assert _publish(h, draft).status_code == 409
    draft = _ok(h.client.put(PREFIX + "/draft", json=_write_back(draft)))
    assert _ok(h.client.get(PREFIX + "/state")) == published["state"]
    assert _ok(h.client.get(PREFIX + "/releases"))["items"] == [published["release"]]
    h.service.scope = ModelAccessScope(h.scope.workspace_id, "other-profile")
    assert h.client.get(PREFIX + f"/releases/{release_id}").status_code == 404
    assert _ok(h.client.get(PREFIX + "/draft"))["connections"] == []
    assert _ok(h.client.get(PREFIX + "/releases"))["items"] == []


def test_publication_rejects_missing_required_embedding_binding(harness):
    h = harness
    draft = _ready(h)
    h.service.required_purposes = ("answer", "embedding")

    validation = _ok(
        h.client.post(
            PREFIX + "/draft/validate",
            json={**SCHEMA, "expected_revision": draft["revision"]},
        )
    )
    assert {
        "code": "MODEL_NOT_CONFIGURED",
        "field_path": "purpose_bindings.connected.embedding",
    } in validation["issues"]
    response = _publish(h, draft)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "MODEL_TEST_REQUIRED"


def test_validated_glm_ocr_binding_can_be_published(harness):
    h = harness
    h.service.required_purposes = ("ocr",)
    payload = _new_draft()
    payload["connections"][0]["input"].update(provider_key="glm", adapter_id="glm")
    payload["connections"][0]["models"][0].update(
        model_id="glm-ocr",
        display_name="GLM OCR",
        model_kind="ocr",
        capabilities={},
    )
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    write_back = _write_back(draft)
    write_back["connections"][0]["input"].update(provider_key="glm", adapter_id="glm")
    write_back["purpose_bindings"][0].update(purpose_id="ocr", max_output_tokens=None)
    draft = _ok(h.client.put(PREFIX + "/draft", json=write_back))
    test_request = _saved_test(draft) | {"model_id": "glm-ocr", "purpose_id": "ocr"}
    assert _ok(h.client.post(PREFIX + "/connection-tests", json=test_request))["status"] == "passed"
    validation = _ok(
        h.client.post(
            PREFIX + "/draft/validate",
            json={**SCHEMA, "expected_revision": draft["revision"]},
        )
    )
    assert validation == {
        "draft_revision": draft["revision"],
        "status": "ready",
        "issues": [],
    }
    assert _ok(_publish(h, draft))["release"]["purpose_bindings"][0]["purpose_id"] == "ocr"


def test_intranet_embedding_freeze_only_validates_and_persists_the_embedding_binding(harness):
    h = harness
    h.service.required_purposes = ("answer", "embedding")
    h.service.destinations["loopback-model"] = DestinationPolicy(
        destination_id="loopback-model",
        destination_revision=1,
        display_name="Local embedding",
        network_mode="intranet",
        base_url="http://127.0.0.1:5112",
        allowed_ip_ranges=("127.0.0.1/32",),
    )
    payload = _new_draft()
    connection = payload["connections"][0]
    connection["input"].update(
        provider_key="ollama",
        adapter_id="ollama",
        base_url="http://127.0.0.1:5112",
        destination_id="loopback-model",
    )
    connection["credential"] = {"action": "remove"}
    connection["models"][0].update(
        model_kind="embedding",
        capabilities={
            "context_tokens": 512,
            "embedding_dimensions": 3,
            "embedding_space_id": "synthetic-local-space",
        },
    )
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    write_back = _write_back(draft)
    write_back["connections"][0]["input"] = connection["input"]
    write_back["purpose_bindings"][0].update(
        purpose_id="embedding",
        network_mode="intranet",
        max_output_tokens=None,
    )
    draft = _ok(h.client.put(PREFIX + "/draft", json=write_back))
    freeze = {
        **SCHEMA,
        "expected_draft_revision": draft["revision"],
        "network_mode": "intranet",
        "change_reason": "isolated intranet index",
    }
    assert h.client.post(PREFIX + "/embedding-snapshots/freeze", json=freeze).status_code == 422
    test_request = {**_saved_test(draft), "purpose_id": "embedding"}
    _ok(h.client.post(PREFIX + "/connection-tests", json=test_request))
    frozen = _ok(h.client.post(PREFIX + "/embedding-snapshots/freeze", json=freeze))
    assert frozen["binding"]["network_mode"] == "intranet"
    assert [b["purpose_id"] for b in frozen["release"]["purpose_bindings"]] == ["embedding"]
    resolver = FrozenEmbeddingSnapshotResolver(
        h.store, h.scope, tuple(h.service.destinations.values())
    )
    assert resolver.allows_kb_publish(frozen["release"]["release_id"], "intranet")
    assert not resolver.allows_kb_publish(frozen["release"]["release_id"], "connected")
    assert h.store.get_state(h.scope)["active_release_id"] is None
    assert _ok(h.client.get(PREFIX + "/draft"))["revision"] == draft["revision"]
    assert any(
        issue["field_path"] == "purpose_bindings.intranet.answer"
        for issue in h.service.validation(frozen["release"])["issues"]
    )


def test_embedding_snapshot_freezes_then_checks_indexes_before_activation(harness):
    h = harness
    payload = _new_draft()
    payload["connections"][0]["models"][0].update(
        model_kind="embedding",
        capabilities={
            "context_tokens": 8192,
            "embedding_dimensions": 3,
            "embedding_space_id": "synthetic-space-v1",
        },
    )
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    write_back = _write_back(draft)
    write_back["purpose_bindings"][0] = {
        "purpose_id": "embedding",
        "network_mode": "connected",
        "model_entry_id": draft["models"][0]["model_entry_id"],
        "timeout_seconds": 30,
    }
    draft = _ok(h.client.put(PREFIX + "/draft", json=write_back))
    test_request = _saved_test(draft)
    test_request["purpose_id"] = "embedding"
    _ok(h.client.post(PREFIX + "/connection-tests", json=test_request))
    h.service.required_purposes = ("embedding",)

    frozen = _ok(
        h.client.post(
            PREFIX + "/embedding-snapshots/freeze",
            json={
                **SCHEMA,
                "expected_draft_revision": draft["revision"],
                "network_mode": "connected",
                "change_reason": "build synthetic indexes",
            },
        )
    )

    resolved = FrozenEmbeddingSnapshotResolver(
        h.store,
        h.scope,
        tuple(h.service.destinations.values()),
    ).resolve(frozen["release"]["release_id"], "connected")
    assert resolved.binding == ModelAccessEmbeddingSnapshotBindingV1.model_validate(
        frozen["binding"]
    )
    assert resolved.policy_binding.purpose == "embedding"
    assert resolved.secret() == SECRET

    assert h.store.get_state(h.scope)["active_release_id"] is None
    target = EmbeddingSnapshotActivationTargetV1(
        kb_id="kb-synthetic", document_index_version_id="index-synthetic"
    )
    activation_payload = {
        **SCHEMA,
        "snapshot_id": frozen["release"]["release_id"],
        "network_mode": "connected",
        "targets": [target.model_dump(mode="json")],
        "expected_activation_revision": 0,
        "change_reason": "synthetic indexes ready",
    }
    unavailable = h.client.post(PREFIX + "/embedding-snapshots/activate", json=activation_payload)
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"]["code"] == "MODEL_INDEX_READINESS_UNAVAILABLE"

    calls = []

    def denied(**_kwargs):
        raise RuntimeError("synthetic unauthorized KB target")

    h.service.embedding_snapshot_readiness = SimpleNamespace(
        require_ready=lambda _binding, _targets: None
    )
    h.service.embedding_target_authorizer = SimpleNamespace(assert_can_operate=denied)
    forbidden = h.client.post(PREFIX + "/embedding-snapshots/activate", json=activation_payload)
    assert forbidden.status_code == 403
    assert forbidden.json()["detail"]["code"] == "network_permission_denied"
    assert h.store.get_state(h.scope)["active_release_id"] is None

    def blocked(_binding, _targets):
        raise EmbeddingSnapshotReadinessError("MODEL_INDEX_INCOMPATIBLE")

    h.service.embedding_snapshot_readiness = SimpleNamespace(require_ready=blocked)
    authorization_calls = []
    h.service.embedding_target_authorizer = SimpleNamespace(
        assert_can_operate=lambda **kwargs: authorization_calls.append(kwargs)
    )
    blocked_response = h.client.post(
        PREFIX + "/embedding-snapshots/activate", json=activation_payload
    )
    assert blocked_response.status_code == 422
    assert blocked_response.json()["detail"]["code"] == "MODEL_INDEX_INCOMPATIBLE"
    assert h.store.get_state(h.scope)["active_release_id"] is None
    h.service.embedding_snapshot_readiness = SimpleNamespace(
        require_ready=lambda binding, targets: calls.append((binding, targets))
    )
    probe_calls_before_activation = len(h.probe.calls)
    activated = _ok(
        h.client.post(PREFIX + "/embedding-snapshots/activate", json=activation_payload)
    )

    assert calls == [
        (
            ModelAccessEmbeddingSnapshotBindingV1.model_validate(frozen["binding"]),
            (target,),
        )
    ]
    assert [call["kb_id"] for call in authorization_calls] == ["kb-synthetic", "kb-synthetic"]
    assert len(h.probe.calls) == probe_calls_before_activation + 1
    assert activated["state"]["active_release_id"] == frozen["release"]["release_id"]

    republished = _ok(_publish(h, draft, activation=activated["state"]["activation_revision"]))
    assert republished["state"]["active_release_id"] != frozen["release"]["release_id"]


@pytest.mark.parametrize(
    "provider_key",
    ["deepseek", "qwen", "doubao", "moonshot", "minimax", "siliconflow", "gemini", "openrouter"],
)
def test_compatible_directory_preserves_destination_and_adapter_validation(harness, provider_key):
    h = harness
    providers = _ok(h.client.get(PREFIX + "/providers"))
    assert provider_key in {item["provider_key"] for item in providers}
    payload = _new_draft()
    connection = payload["connections"][0]["input"]
    connection["provider_key"] = provider_key
    connection["destination_id"] = "unapproved"
    denied = h.client.put(PREFIX + "/draft", json=payload)
    assert denied.status_code == 403
    assert h.probe.calls == []
    assert h.store.get_draft(h.scope) is None
    connection["destination_id"] = "approved-model"
    connection["adapter_id"] = "ollama"
    invalid = h.client.put(PREFIX + "/draft", json=payload)
    assert invalid.status_code == 422
    assert h.probe.calls == []
    connection["adapter_id"] = "openai_compatible"
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    assert draft["connections"][0]["provider_key"] == provider_key
    _ok(h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft)))
    assert len(h.probe.calls) == 1


@pytest.mark.parametrize(
    "provider,adapter,base_url,builtin_id",
    [
        ("moonshot", "openai_compatible", "https://api.moonshot.cn/v1", "kimi-k2.6"),
        ("glm", "glm", "https://open.bigmodel.cn/api/paas/v4", "glm-5.4"),
    ],
)
def test_account_catalog_uses_approved_endpoint_without_saving_or_publishing(
    harness, provider, adapter, base_url, builtin_id
):
    from app.infrastructure.llm.model_access_probe import ModelAccessProbe

    h = harness
    destination_id = f"{provider}-official"
    h.service.destinations[destination_id] = DestinationPolicy(
        destination_id=destination_id,
        destination_revision=1,
        display_name=provider,
        network_mode="connected",
        base_url=base_url,
    )
    calls = []

    class Transport:
        def request_json(self, policy, url, *, authorize, method, headers):
            authorize()
            policy.check_url(url)
            assert url == base_url + "/models" and method == "GET"
            assert headers == {"Authorization": f"Bearer {SECRET}"}
            calls.append(url)
            return {
                "data": [{"id": "synthetic-new-model", "object": "model", "owned_by": provider}]
            }

    h.service.probe = ModelAccessProbe(Transport())
    request = {
        **SCHEMA,
        "connection_input": {
            **_input(),
            "provider_key": provider,
            "adapter_id": adapter,
            "destination_id": destination_id,
            "base_url": base_url,
        },
        "credential": {"action": "replace", "value": SECRET},
    }
    denied = deepcopy(request)
    denied["connection_input"]["base_url"] = "https://api.moonshot.cn.example.test/v1"
    assert h.client.post(PREFIX + "/catalog/refresh", json=denied).status_code == 403
    denied = deepcopy(request)
    denied["connection_input"]["destination_revision"] = 2
    assert h.client.post(PREFIX + "/catalog/refresh", json=denied).status_code == 403
    assert calls == []
    result = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    assert result["refresh_state"] == "fresh"
    assert [
        (entry["provider_key"], entry["model_id"])
        for entry in result["entries"]
        if entry["account_listed"]
    ] == [(provider, "synthetic-new-model")]
    fallback = next(entry for entry in result["entries"] if entry["model_id"] == builtin_id)
    assert (
        fallback["source"] == "builtin"
        and fallback["needs_review"]
        and not fallback["account_listed"]
    )
    assert result["entries"][0]["metadata"] is None
    assert calls == [base_url + "/models"]
    assert h.store.get_draft(h.scope) is None
    assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"] is None


def test_unknown_destination_permissions_and_revocation_make_zero_provider_calls(harness):
    h = harness
    bad = _new_draft()
    bad["connections"][0]["input"]["destination_id"] = "unapproved"
    response = h.client.put(PREFIX + "/draft", json=bad)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "egress_destination_denied"
    assert h.store.get_draft(h.scope) is None
    draft = _save(h)
    h.actor = h.current = replace(
        h.actor, capability_keys=CAPABILITIES - {"network.external_model.use"}
    )
    response = h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft))
    assert response.status_code == 403
    assert h.probe.calls == []
    h.actor = h.current = replace(h.actor, capability_keys=CAPABILITIES)
    h.probe.before_authorize = lambda: setattr(
        h, "current", replace(h.actor, authorization_revision=2)
    )
    response = h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft))
    assert response.status_code == 403 and h.probe.calls == []


def test_catalog_refresh_failure_preserves_last_success_and_does_not_publish(harness):
    h = harness
    draft = _save(h)
    request = _saved_test(draft)
    request.pop("model_id")
    request.pop("purpose_id")
    fresh = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    assert fresh["refresh_state"] == "fresh"
    assert "synthetic-model" in {item["model_id"] for item in fresh["entries"]}
    h.probe.fail = True
    stale = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    assert stale["refresh_state"] == "stale" and stale["entries"] == fresh["entries"]
    assert stale["last_success_at"] == fresh["last_success_at"]
    assert stale["error_code"] == "MODEL_PROVIDER_TIMEOUT"
    fetched = _ok(
        h.client.get(
            PREFIX + "/catalog",
            params={
                "provider_key": "openai",
                "connection_id": draft["connections"][0]["connection_id"],
            },
        )
    )
    assert fetched == stale
    assert _ok(h.client.get(PREFIX + "/draft")) == draft
    assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"] is None


def test_catalog_refresh_updates_same_id_name_through_real_probe_without_changing_draft(harness):
    from app.infrastructure.llm.model_access_probe import ModelAccessProbe

    h = harness
    h.service.destinations["approved-model"] = DestinationPolicy(
        destination_id="approved-model",
        destination_revision=1,
        display_name="Synthetic DeepSeek",
        network_mode="connected",
        base_url="https://api.deepseek.com",
    )
    payload = _new_draft()
    payload["connections"][0]["input"].update(
        provider_key="deepseek", base_url="https://api.deepseek.com"
    )
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    request = _saved_test(draft)
    request.pop("model_id")
    request.pop("purpose_id")

    class Transport:
        label = "DeepSeek-V4.1-Flash-1017"
        calls = 0

        def request_json(self, policy, url, *, authorize, method, headers):
            authorize()
            assert url == policy.base_url + "/models" and method == "GET"
            assert headers == {"Authorization": f"Bearer {SECRET}"}
            self.calls += 1
            return {"data": [{"id": "deepseek-flash", "name": self.label}]}

    transport = Transport()
    h.service.probe = ModelAccessProbe(transport)
    first = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    transport.label = "DeepSeek-V4.1-Flash-1103"
    refreshed = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    assert sum(entry["model_id"] == "deepseek-flash" for entry in refreshed["entries"]) == 1
    assert refreshed["entries"][0]["metadata"]["context_tokens"] == 1048576
    assert refreshed["entries"][0]["model_kind"] == "chat"
    assert "quick_start/pricing" in refreshed["entries"][0]["metadata_source_ref"]
    assert first["entries"][0]["display_name"] == "DeepSeek-V4.1-Flash-1017"
    assert refreshed["entries"][0]["display_name"] == "DeepSeek-V4.1-Flash-1103"
    assert refreshed["entries"][0]["previous_display_name"] == "DeepSeek-V4.1-Flash-1017"
    assert (
        refreshed["entries"][0]["model_id"] == first["entries"][0]["model_id"] == "deepseek-flash"
    )
    assert refreshed["catalog_version"] != first["catalog_version"]
    assert (
        _ok(
            h.client.get(
                PREFIX + "/catalog",
                params={
                    "provider_key": "deepseek",
                    "connection_id": draft["connections"][0]["connection_id"],
                },
            )
        )
        == refreshed
    )
    transport.label = "invalid\nname"
    stale = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    assert stale["refresh_state"] == "stale" and stale["entries"] == refreshed["entries"]
    assert stale["error_code"] == "MODEL_PROVIDER_REJECTED"
    assert transport.calls == 3
    assert _ok(h.client.get(PREFIX + "/draft")) == draft
    assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"] is None


def test_catalog_version_record_requires_current_observation_and_preserves_alias(harness):
    h = harness
    saved = _save(h)
    request = _saved_test(saved)
    request.pop("model_id")
    request.pop("purpose_id")
    current = CatalogEntryV1(
        provider_key=saved["connections"][0]["provider_key"],
        model_id="synthetic-model",
        source="discovered",
        display_name="Remote",
        model_version="v1",
        account_listed=True,
        version_source="account",
        needs_review=False,
    )
    h.service.probe.discover = lambda *args: [current]
    _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    current = current.model_copy(update={"model_version": "v2"})
    refreshed = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    assert refreshed["entries"][0]["previous_version"] == "v1"
    payload = _write_back(saved, bind=False)
    model = payload["connections"][0]["models"][0]
    model["recorded_version"] = "v1"
    assert h.client.put(PREFIX + "/draft", json=payload).status_code == 409
    model["recorded_version"] = "v2"
    updated = _ok(h.client.put(PREFIX + "/draft", json=payload))
    assert updated["models"][0]["recorded_version"] == "v2"
    assert updated["models"][0]["display_name"] == "Synthetic model"
    legacy = _ok(h.client.put(PREFIX + "/draft", json=_write_back(updated, bind=False)))
    assert legacy["models"][0]["recorded_version"] == "v2"
    assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"] is None


def test_catalog_documentation_outage_only_returns_a_dated_reference(harness):
    h = harness
    saved = _save(h)
    request = _saved_test(saved)
    request.pop("model_id")
    request.pop("purpose_id")
    current = CatalogEntryV1(
        provider_key=saved["connections"][0]["provider_key"],
        model_id="synthetic-model",
        source="discovered",
        display_name="Remote",
        model_version="release-10",
        account_listed=True,
        version_source="deepseek_official",
        needs_review=False,
    )
    h.service.probe.discover = lambda *args: [current]
    first = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    current = current.model_copy(
        update={"model_version": None, "version_source": None, "documentation_unavailable": True}
    )
    for _ in range(2):
        result = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
        entry = result["entries"][0]
        assert result["refresh_state"] == "fresh" and entry["account_listed"]
        assert entry["version_source"] == "reference" and entry["model_version"] == "release-10"
        assert entry["reference_date"] == first["last_success_at"][:10]
    payload = _write_back(saved, bind=False)
    payload["connections"][0]["models"][0]["recorded_version"] = "release-10"
    assert h.client.put(PREFIX + "/draft", json=payload).status_code == 409


def test_failed_or_changed_model_requires_new_test_and_never_activates(harness):
    h = harness
    draft = _save(h)
    draft = _ok(h.client.put(PREFIX + "/draft", json=_write_back(draft)))
    h.probe.fail = True
    result = _ok(h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft)))
    assert result["status"] == "failed" and result["error_code"] == "MODEL_PROVIDER_TIMEOUT"
    assert _publish(h, draft).status_code == 422
    h.probe.fail = False
    _ok(h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft)))
    payload = _write_back(draft)
    payload["connections"][0]["models"][0]["model_id"] = "changed-model"
    changed = _ok(h.client.put(PREFIX + "/draft", json=payload))
    validation = _ok(
        h.client.post(
            PREFIX + "/draft/validate", json={**SCHEMA, "expected_revision": changed["revision"]}
        )
    )
    assert validation["status"] == "validation_failed"
    assert "MODEL_TEST_REQUIRED" in {issue["code"] for issue in validation["issues"]}
    assert _publish(h, changed).status_code == 422
    assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"] is None


def test_disable_blocks_old_release_rollback_and_restore_rechecks(harness):
    h = harness
    draft = _ready(h)
    first = _ok(_publish(h, draft))
    probe_count = len(h.probe.calls)
    second = _ok(
        h.client.post(
            PREFIX + "/rollback",
            json={
                **SCHEMA,
                "target_release_id": first["release"]["release_id"],
                "expected_activation_revision": 1,
                "change_reason": "Synthetic rollback",
            },
        )
    )
    assert second["release"]["release_id"] != first["release"]["release_id"]
    assert len(h.probe.calls) == probe_count + 1
    connection_id = draft["connections"][0]["connection_id"]
    state = _ok(
        h.client.post(
            PREFIX + f"/connections/{connection_id}/disable",
            json={
                **SCHEMA,
                "expected_activation_revision": 2,
                "reason": "Synthetic disable",
            },
        )
    )
    assert connection_id in state["disabled_connection_ids"]
    calls_before = len(h.probe.calls)
    assert h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft)).status_code == 503
    assert len(h.probe.calls) == calls_before
    assert (
        h.client.post(
            PREFIX + "/rollback",
            json={
                **SCHEMA,
                "target_release_id": first["release"]["release_id"],
                "expected_activation_revision": 3,
                "change_reason": "Must not revive revoked key",
            },
        ).status_code
        == 503
    )
    restored = _ok(
        h.client.post(
            PREFIX + f"/connections/{connection_id}/restore",
            json={
                **SCHEMA,
                "expected_activation_revision": 3,
                "reason": "Synthetic restore",
            },
        )
    )
    assert restored["disabled_connection_ids"] == []
    assert restored["active_release_id"] == second["release"]["release_id"]


def test_stale_model_rollback_does_not_retest_or_create_release(harness, record_property):
    h = harness
    draft = _ready(h)
    first = _ok(_publish(h, draft))
    second = _ok(_publish(h, draft, activation=1))
    probe_count = len(h.probe.calls)
    reply = h.client.post(
        PREFIX + "/rollback",
        json={
            **SCHEMA,
            "target_release_id": first["release"]["release_id"],
            "expected_activation_revision": 1,
            "change_reason": "Synthetic stale rollback",
        },
    )
    state = _ok(h.client.get(PREFIX + "/state"))
    record_property(
        "rollback_receipt",
        json.dumps(
            {
                "http_status": reply.status_code,
                "response": reply.json(),
                "probe_delta": len(h.probe.calls) - probe_count,
                "active_release_id": state["active_release_id"],
                "activation_revision": state["activation_revision"],
            }
        ),
    )
    assert reply.status_code == 409 and reply.json()["detail"]["code"] == "MODEL_RELEASE_CONFLICT"
    assert state == second["state"]
    assert len(h.probe.calls) == probe_count


def test_model_rollback_rechecks_revision_after_probe(harness):
    h = harness
    draft = _ready(h)
    first = _ok(_publish(h, draft))
    concurrent_state = []

    def publish_while_probe_is_running():
        h.probe.before_authorize = None
        _, state = h.store.publish(
            h.scope,
            draft["revision"],
            1,
            actor_id=h.actor.actor_id,
            request_id="synthetic-concurrent",
            trace_id="synthetic-concurrent",
            change_reason="Synthetic concurrent publish",
        )
        concurrent_state.append(state)

    h.probe.before_authorize = publish_while_probe_is_running
    reply = h.client.post(
        PREFIX + "/rollback",
        json={
            **SCHEMA,
            "target_release_id": first["release"]["release_id"],
            "expected_activation_revision": 1,
            "change_reason": "Synthetic conflicting rollback",
        },
    )
    assert reply.status_code == 409 and reply.json()["detail"]["code"] == "MODEL_RELEASE_CONFLICT"
    assert h.store.get_state(h.scope) == concurrent_state[0]
    state = _ok(h.client.get(PREFIX + "/state"))
    assert state["active_release_id"] == concurrent_state[0]["active_release_id"]
    assert state["activation_revision"] == 2


def test_actual_session_capability_gate_and_flag_off(harness):
    h = harness
    h.logged_in = False
    assert h.client.get(PREFIX + "/providers").status_code == 401
    h.logged_in = True
    h.actor = h.current = replace(h.actor, capability_keys=frozenset())
    assert h.client.get(PREFIX + "/providers").status_code == 403
    assert h.client.put(PREFIX + "/draft", json=_new_draft()).status_code == 403
    h.actor = h.current = replace(
        h.actor, capability_keys=CAPABILITIES, credential_kind="legacy_api_key"
    )
    assert h.client.get(PREFIX + "/providers").status_code == 403
    h.actor = h.current = replace(h.actor, credential_kind="auth_session")
    h.flag = False
    assert h.client.get(PREFIX + "/providers").status_code == 503
    assert h.client.put(PREFIX + "/draft", json=_new_draft()).status_code == 503
    assert h.store.get_draft(h.scope) is None and h.probe.calls == []


def test_environment_read_is_authorized_audited_and_never_imports_or_publishes(harness):
    from app.core.app_config import AppConfig
    from app.infrastructure.llm.factory import environment_model_configuration

    h = harness
    flags = FeatureFlags(_env_file=None, model_environment_sync_v1=True)
    settings = SimpleNamespace(app_env="dev", flags=flags)
    config = AppConfig(
        llm={
            "provider_order": ["glm"],
            "glm": {"api_key": SECRET, "model": "synthetic-env-model"},
        }
    )
    h.service._environment_configuration = lambda: environment_model_configuration(settings, config)
    response = h.client.get(PREFIX + "/environment")
    snapshot = _ok(response)
    assert snapshot["models"][0]["model_id"] == "synthetic-env-model"
    assert SECRET not in response.text and "base_url" not in response.text
    assert h.client.get(PREFIX + "/environment").json() == snapshot
    assert h.store.get_draft(h.scope) is None
    assert h.store.get_state(h.scope)["active_release_id"] is None
    assert not h.probe.calls
    with h.sessions() as session:
        assert len(session.scalars(select(ModelAccessAuditRow)).all()) == 2

    h.logged_in = False
    assert h.client.get(PREFIX + "/environment").status_code == 401
    h.logged_in = True
    h.actor = h.current = replace(h.actor, capability_keys=frozenset())
    assert h.client.get(PREFIX + "/environment").status_code == 403
    h.actor = replace(h.actor, capability_keys=CAPABILITIES)
    # A revoked identity cannot read deployment metadata through a stale actor.
    assert h.client.get(PREFIX + "/environment").status_code == 403
    h.current = h.actor
    settings.flags.model_environment_sync_v1 = False
    assert not _ok(h.client.get(PREFIX + "/environment"))["enabled"]
    h.flag = False
    assert h.client.get(PREFIX + "/environment").status_code == 503


def test_logo_upload_reencodes_metadata_rejects_svg_and_isolates_scope(
    harness, monkeypatch, tmp_path
):
    h = harness
    monkeypatch.setattr(
        api, "_logo_directory", lambda service: tmp_path / service.scope.data_profile_id
    )
    raw = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("untrusted", "synthetic metadata must be stripped")
    Image.new("RGB", (2, 2), "orange").save(raw, format="PNG", pnginfo=metadata)
    response = h.client.post(
        PREFIX + "/logo-assets", files={"file": ("logo.png", raw.getvalue(), "image/png")}
    )
    identifier = _ok(response)["logo_asset_id"]
    downloaded = h.client.get(PREFIX + f"/logo-assets/{identifier}")
    assert downloaded.status_code == 200
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    with Image.open(io.BytesIO(downloaded.content)) as clean:
        assert clean.size == (2, 2) and "untrusted" not in clean.info
    bad = h.client.post(
        PREFIX + "/logo-assets", files={"file": ("logo.svg", b"<svg></svg>", "image/svg+xml")}
    )
    assert bad.status_code == 422
    large = h.client.post(
        PREFIX + "/logo-assets", files={"file": ("large.png", b"x" * 262145, "image/png")}
    )
    assert large.status_code == 413
    h.service.scope = ModelAccessScope(h.scope.workspace_id, "other-profile")
    assert h.client.get(PREFIX + f"/logo-assets/{identifier}").status_code == 404
    assert h.probe.calls == []


@pytest.mark.parametrize("change", ["destination", "destination_revision", "base_url"])
@pytest.mark.parametrize("operation", ["save", "unsaved_probe"])
def test_retained_secret_cannot_move_to_changed_destination(harness, change, operation):
    h = harness
    draft = _save(h)
    updated_input = _input()
    destination = h.service.destinations["approved-model"]
    if change == "destination":
        updated_input["destination_id"] = "another-approved-model"
        h.service.destinations["another-approved-model"] = destination.model_copy(
            update={"destination_id": "another-approved-model"}
        )
    elif change == "destination_revision":
        updated_input["destination_revision"] = 2
        h.service.destinations["approved-model"] = destination.model_copy(
            update={"destination_revision": 2}
        )
    else:
        updated_input["base_url"] = "https://api.openai.com/v1/another-account"
    if operation == "save":
        request = _write_back(draft)
        request["connections"][0]["input"] = updated_input
        response = h.client.put(PREFIX + "/draft", json=request)
    else:
        response = h.client.post(
            PREFIX + "/connection-tests",
            json={
                **SCHEMA,
                "connection_input": updated_input,
                "credential": {"action": "retain"},
                "credential_connection_id": draft["connections"][0]["connection_id"],
                "model_id": "synthetic-model",
                "purpose_id": "answer",
            },
        )
    assert response.status_code in {403, 422}, response.text
    assert SECRET not in response.text
    assert h.probe.calls == []
    assert _ok(h.client.get(PREFIX + "/draft")) == draft


def test_matching_configuration_on_new_connection_does_not_inherit_test(harness):
    h = harness
    payload = _new_draft()
    payload["connections"].append(deepcopy(payload["connections"][0]))
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    first_connection, second_connection = draft["connections"]
    assert first_connection["connection_id"] != second_connection["connection_id"]
    second_model = draft["models"][1]
    bound = _write_back(draft)
    second_write = deepcopy(bound["connections"][0])
    second_write["connection_id"] = second_connection["connection_id"]
    second_write["models"][0]["model_entry_id"] = second_model["model_entry_id"]
    bound["connections"].append(second_write)
    bound["purpose_bindings"][0]["model_entry_id"] = second_model["model_entry_id"]
    draft = _ok(h.client.put(PREFIX + "/draft", json=bound))
    tested = _ok(h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft)))
    assert tested["status"] == "passed"
    validation = _ok(
        h.client.post(
            PREFIX + "/draft/validate",
            json={
                **SCHEMA,
                "expected_revision": draft["revision"],
            },
        )
    )
    assert "MODEL_TEST_REQUIRED" in {issue["code"] for issue in validation["issues"]}
    assert _publish(h, draft).status_code == 422
    assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"] is None


def test_same_value_secret_rotation_requires_testing_new_credential_revision(harness):
    h = harness
    draft = _ready(h)
    previous = h.store.get_draft(h.scope)["connections"][0]["credential_revision"]
    rotated = _write_back(draft)
    rotated["connections"][0]["credential"] = {"action": "replace", "value": SECRET}
    draft = _ok(h.client.put(PREFIX + "/draft", json=rotated))
    assert h.store.get_draft(h.scope)["connections"][0]["credential_revision"] > previous
    validation = _ok(
        h.client.post(
            PREFIX + "/draft/validate",
            json={
                **SCHEMA,
                "expected_revision": draft["revision"],
            },
        )
    )
    assert "MODEL_TEST_REQUIRED" in {issue["code"] for issue in validation["issues"]}
    assert _publish(h, draft).status_code == 422
    assert len(h.probe.calls) == 1


def test_unsaved_account_catalog_is_ephemeral_and_does_not_leak_to_another_admin(harness):
    h = harness
    initial = _ok(h.client.get(PREFIX + "/catalog", params={"provider_key": "openai"}))
    refreshed = _ok(
        h.client.post(
            PREFIX + "/catalog/refresh",
            json={
                **SCHEMA,
                "connection_input": _input(),
                "credential": {"action": "replace", "value": SECRET},
            },
        )
    )
    assert refreshed["refresh_state"] == "fresh"
    assert any(entry["model_id"] == "synthetic-model" for entry in refreshed["entries"])
    assert h.store.get_catalog(h.scope, "openai", None) is None
    assert h.store.get_draft(h.scope) is None
    h.actor = h.current = replace(h.actor, actor_id="another-admin", actor_username="another-admin")
    assert _ok(h.client.get(PREFIX + "/catalog", params={"provider_key": "openai"})) == initial
    h.probe.fail = True
    failed = _ok(
        h.client.post(
            PREFIX + "/catalog/refresh",
            json={
                **SCHEMA,
                "connection_input": _input(),
                "credential": {"action": "replace", "value": "synthetic-other-account-secret"},
            },
        )
    )
    assert failed["refresh_state"] == "failed"
    assert failed["entries"] == initial["entries"]


def test_deepseek_registration_allows_ephemeral_discovery_without_publishing(harness):
    h = harness
    policy = DestinationPolicy(
        destination_id="deepseek-official",
        destination_revision=1,
        display_name="DeepSeek official API",
        network_mode="connected",
        base_url="https://api.deepseek.com",
    )
    request = {
        **SCHEMA,
        "connection_input": _input()
        | {
            "provider_key": "deepseek",
            "destination_id": policy.destination_id,
            "base_url": policy.base_url,
        },
        "credential": {"action": "replace", "value": SECRET},
    }
    denied = h.client.post(PREFIX + "/catalog/refresh", json=request)
    assert denied.status_code == 403
    assert not h.probe.calls
    h.service.destinations[policy.destination_id] = policy
    listed = _ok(h.client.get(PREFIX + "/destinations"))
    assert any(item["destination_id"] == policy.destination_id for item in listed)
    assert all("allowed_ip_ranges" not in item for item in listed)
    result = _ok(h.client.post(PREFIX + "/catalog/refresh", json=request))
    assert result["refresh_state"] == "fresh"
    assert any(item["model_id"] == "synthetic-model" for item in result["entries"])
    assert len(h.probe.calls) == 1
    assert h.store.get_draft(h.scope) is None
    assert h.store.get_state(h.scope)["active_release_id"] is None
    for change in ({"destination_revision": 2}, {"base_url": "https://api.deepseek.com.evil.test"}):
        changed = deepcopy(request)
        changed["connection_input"].update(change)
        assert h.client.post(PREFIX + "/catalog/refresh", json=changed).status_code == 403
        assert len(h.probe.calls) == 1


def test_disabled_bound_search_prevents_release_even_with_valid_cloud_model(harness):
    h = harness
    h.service.destinations["approved-search"] = DestinationPolicy(
        destination_id="approved-search",
        destination_revision=1,
        display_name="Synthetic search",
        network_mode="connected",
        base_url="https://api.search.brave.com",
    )
    payload = _new_draft()
    search_input = {
        "display_name": "Synthetic search",
        "provider_key": "brave",
        "adapter_id": "brave_search",
        "service_kind": "search",
        "base_url": "https://api.search.brave.com",
        "destination_id": "approved-search",
        "destination_revision": 1,
    }
    payload["connections"].append(
        {
            "input": search_input,
            "credential": {"action": "replace", "value": "synthetic-search-key"},
            "models": [],
        }
    )
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    search_id = draft["connections"][1]["connection_id"]
    payload = _write_back(draft)
    payload["connections"].append(
        {
            "connection_id": search_id,
            "input": search_input,
            "credential": {"action": "retain"},
            "models": [],
        }
    )
    payload["search_service"] = {"connection_id": search_id, "adapter_id": "brave_search"}
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    _ok(h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft)))
    _ok(
        h.client.post(
            PREFIX + "/connection-tests",
            json={
                **SCHEMA,
                "connection_id": search_id,
                "connection_revision": draft["connections"][1]["revision"],
            },
        )
    )
    ready = _ok(
        h.client.post(
            PREFIX + "/draft/validate", json={**SCHEMA, "expected_revision": draft["revision"]}
        )
    )
    assert ready["status"] == "ready"
    _ok(
        h.client.post(
            PREFIX + f"/connections/{search_id}/disable",
            json={
                **SCHEMA,
                "expected_activation_revision": 0,
                "reason": "Synthetic search revoked",
            },
        )
    )
    validation = _ok(
        h.client.post(
            PREFIX + "/draft/validate",
            json={
                **SCHEMA,
                "expected_revision": draft["revision"],
            },
        )
    )
    assert "MODEL_CONNECTION_DISABLED" in {issue["code"] for issue in validation["issues"]}
    calls = len(h.probe.calls)
    assert _publish(h, draft, activation=1).status_code == 422
    assert len(h.probe.calls) == calls
    assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"] is None


def test_bing_browser_search_connection_needs_no_api_key(harness):
    h = harness
    h.service.destinations["bing-public-web"] = DestinationPolicy(
        destination_id="bing-public-web",
        destination_revision=1,
        display_name="Bing public web",
        network_mode="connected",
        base_url="https://www.bing.com",
    )
    payload = _new_draft()
    payload["connections"].append(
        {
            "input": {
                "display_name": "Bing public web",
                "provider_key": "bing",
                "adapter_id": "bing_browser",
                "service_kind": "search",
                "base_url": "https://www.bing.com",
                "destination_id": "bing-public-web",
                "destination_revision": 1,
            },
            "credential": {"action": "remove"},
            "models": [],
        }
    )

    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    search = draft["connections"][1]
    assert search["credential_configured"] is False
    assert search["adapter_id"] == "bing_browser"
    assert (
        _ok(
            h.client.post(
                PREFIX + "/connection-tests",
                json={
                    **SCHEMA,
                    "connection_id": search["connection_id"],
                    "connection_revision": search["revision"],
                },
            )
        )["status"]
        == "passed"
    )


def test_terminal_network_denial_is_audited_without_provider_input(harness):
    h = harness
    draft = _save(h)
    h.actor = h.current = replace(
        h.actor, capability_keys=CAPABILITIES - {"network.external_model.use"}
    )
    response = h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft))
    assert response.status_code == 403 and h.probe.calls == []
    detail = response.json()["detail"]
    with h.sessions() as session:
        rows = list(
            session.scalars(
                select(ModelAccessAuditRow).where(
                    ModelAccessAuditRow.request_id == detail["request_id"],
                )
            )
        )
        assert len(rows) == 1
        row = rows[0]
        assert row.outcome == "network_permission_denied"
        assert row.operation == "test_connection"
        assert row.actor_id == h.actor.actor_id and row.workspace_id == h.scope.workspace_id
        assert (
            row.data_profile_id == h.scope.data_profile_id and row.trace_id == detail["request_id"]
        )
        assert SECRET not in str(vars(row))


def test_audit_storage_failure_stops_provider_call(harness):
    h = harness
    draft = _save(h)

    def reject_audit(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO model_access_audit"):
            raise OperationalError(
                "synthetic audit insert", None, RuntimeError("synthetic unavailable")
            )

    event.listen(h.engine, "before_cursor_execute", reject_audit)
    try:
        response = h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft))
    finally:
        event.remove(h.engine, "before_cursor_execute", reject_audit)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "required_audit_unavailable"
    assert h.probe.calls == [] and SECRET not in response.text
    assert _ok(h.client.get(PREFIX + "/draft")) == draft
