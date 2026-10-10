"""HTTP chat owns the published-model scope through streaming and persisted history."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.api import chat as api, chat_model_runtime
from app.api.auth import require_authenticated, resolve_role
from app.application.container import get_container
from app.application.knowledge_scope_registry_provider import StaticScopeRegistryProvider
from app.application.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.application.model_runtime_stream import model_runtime_stream
from app.application.network_source_service import NetworkSourceService
from app.application.query_envelope_service import QueryEnvelopeService
from app.core.config import Settings, get_settings
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.query_routing.scope_registry_provider import source_binding_version
from app.domain.retrieval.evidence import EvidencePack
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.targets import DestinationDenied
from app.infrastructure.governed_http import GovernedHttpClient
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.schemas.events import AnswerDeltaEvent, DoneEvent, ErrorEvent, StartEvent
from app.tests.test_model_access_generator import FakeClient, full_reply
from app.tests.test_model_request_runtime import runtime as make_runtime
from app.tests.test_network_session_api import (
    configured as shared_configured,
    harness as shared_harness,
    routed as shared_routed,
    _preference,
)

harness = shared_harness
configured = shared_configured
routed = shared_routed


@pytest.fixture
def chat_harness(routed, monkeypatch):
    h = routed
    app = h.client.app
    app.include_router(api.router)
    h.settings = Settings(
        _env_file=None,
        canonical_organization_id=h.scope.workspace_id,
        server_session_memory_mode="primary",
    )
    for name in (
        "chat_api",
        "model_access_v1",
        "network_modes_v1",
        "query_envelope_v1",
        "unified_chat_ingress_v1",
        "server_session_memory",
        "shared_context_tool",
        "conversation_memory_actions",
    ):
        monkeypatch.setenv(f"FF_V2_{name.upper()}", "true")
    registry = AgentRunRegistry()
    h.runtime = h.runtime.model_copy(
        update={"source_binding_version": source_binding_version(registry)}
    )
    store = SqliteSessionMessageStore(h.sessions)
    h.container = SimpleNamespace(
        state_sessions=h.sessions,
        session_message_store=store,
        runtime_snapshot_provider=SimpleNamespace(freeze=lambda context: h.runtime),
        scope_registry_provider=StaticScopeRegistryProvider(registry),
        legacy_chat_ingress_adapter=LegacyChatIngressAdapter(),
        query_envelope_service=QueryEnvelopeService(),
        answer_service=None,
        db_service=None,
        observability_sink=None,
        generator=PurposeModelProxy("answer"),
        release_id=h.runtime.release_id,
    )
    app.dependency_overrides[get_container] = lambda: h.container
    app.dependency_overrides[get_settings] = lambda: h.settings
    app.dependency_overrides[api.resolve_chat_memory_principal] = app.dependency_overrides[
        require_authenticated
    ]
    app.dependency_overrides[resolve_role] = lambda: "admin"
    monkeypatch.setattr(
        api,
        "get_identity_service",
        lambda settings: SimpleNamespace(
            authorization=SimpleNamespace(resolve=lambda principal: h.actor),
        ),
    )

    def sources(container, settings, models, current_actor, **kwargs):
        return NetworkSourceService(
            h.network_store,
            None,
            None,
            current_actor=current_actor,
            readable_kb_ids=lambda actor: (),
            document_readable=lambda *_: False,
            original_scope_contains=kwargs["original_scope_contains"],
            current_destination_bindings=lambda: (),
        )

    monkeypatch.setattr(chat_model_runtime, "build_network_source_service", sources)
    h.provider = FakeClient(full_reply())
    monkeypatch.setattr(
        GovernedHttpClient,
        "request_json",
        lambda self, *args, **kwargs: h.provider.request_json(*args, **kwargs),
    )

    async def pipeline(request, **kwargs):
        request_id = kwargs["request_id_override"]
        yield StartEvent(
            request_id=request_id,
            session_id=request.session_id,
            timestamp=datetime.now(UTC).isoformat(),
        )
        prompt = "\n".join([*(turn.content for turn in request.history), request.message])
        answer = await asyncio.to_thread(
            kwargs["generator"].generate, prompt, EvidencePack(query=request.message)
        )
        yield AnswerDeltaEvent(content=answer)
        yield DoneEvent(request_id=request_id, latency_ms=1)

    monkeypatch.setattr(api, "run_chat_stream", pipeline)
    response = h.client.post(
        "/api/sessions", json={"session_type": "qa", "network_preference": _preference(h)}
    )
    assert response.status_code == 201, response.text
    h.chat_session = response.json()
    return h


def _payload(h, *, message="First public question", correlation="first", revision=0, stream=False):
    return {
        "message": message,
        "session_id": h.chat_session["session_id"],
        "stream": stream,
        "client_correlation_id": correlation,
        "expected_session_revision": revision,
        "network_contract_version": "network-policy.v1",
        "answer_method": "cloud",
        "expected_network_binding_revision": h.chat_session["network_binding"]["revision"],
    }


@pytest.mark.parametrize("stream", [False, True])
def test_actual_chat_scope_and_same_context_followup_preserve_server_provenance(
    chat_harness, stream
):
    h = chat_harness
    first = h.client.post("/api/chat", json=_payload(h, stream=stream))
    assert first.status_code == 200, first.text
    assert "Synthetic answer" in first.text
    second = h.client.post(
        "/api/chat",
        json=_payload(h, message="Follow up", correlation="second", revision=2, stream=stream),
    )
    assert second.status_code == 200, second.text
    assert len(h.provider.calls) == 2
    prompt = h.provider.calls[-1][1]["payload"]["messages"][0]["content"]
    assert (
        "First public question" in prompt and "Synthetic answer" in prompt and "Follow up" in prompt
    )
    messages = h.client.get(f"/api/sessions/{h.chat_session['session_id']}/messages")
    assert messages.status_code == 200, messages.text
    assert "_network_model_sources" not in messages.text
    assert len(messages.json()) == 4


def test_revocation_before_transport_is_zero_io_and_failed_turn_can_retry(chat_harness):
    h = chat_harness
    h.current = replace(h.current, capability_keys=frozenset())
    response = h.client.post("/api/chat", json=_payload(h))
    assert response.status_code == 403, response.text
    assert h.provider.calls == []
    messages = h.client.get(f"/api/sessions/{h.chat_session['session_id']}/messages")
    assert messages.json() == []


def test_missing_model_key_returns_safe_unavailable_without_starting_turn(
    chat_harness, monkeypatch
):
    from app.api import network_policy
    from app.infrastructure.model_access_secrets import ModelAccessSecretUnavailable

    h = chat_harness

    def unavailable(*args, **kwargs):
        raise ModelAccessSecretUnavailable()

    monkeypatch.setattr(network_policy, "network_control_service", unavailable)
    response = h.client.post("/api/chat", json=_payload(h))
    assert response.status_code == 503
    assert response.json() == {"detail": {"code": "network_policy_unavailable"}}
    assert h.provider.calls == []
    assert h.client.get(f"/api/sessions/{h.chat_session['session_id']}/messages").json() == []


def test_stream_scope_is_removed_between_yields_and_restored_for_close(configured):
    runtime = make_runtime(configured)
    observed = []
    proxy = PurposeModelProxy("answer")

    async def events():
        try:
            observed.append(proxy.provider_id)
            yield StartEvent(
                request_id="scope-test",
                session_id="scope-session",
                timestamp=datetime.now(UTC).isoformat(),
            )
        finally:
            observed.append(proxy.provider_id)

    async def run():
        stream = model_runtime_stream(events(), runtime=runtime, request_id="scope-test")
        await anext(stream)
        assert proxy.provider_id == "legacy"
        await stream.aclose()
        assert proxy.provider_id == "legacy"

    asyncio.run(run())
    assert observed == ["published-model-access", "published-model-access"]


@pytest.mark.parametrize(
    "denial,message",
    [
        (EgressPolicyDenied("egress_source_denied"), "资料权限与用途许可"),
        (DestinationDenied(), "网络及服务地址配置"),
    ],
)
def test_early_model_policy_denial_preserves_reason_and_actual_elapsed_time(
    monkeypatch, denial, message
):
    clock = iter((10.0, 11.25))
    monkeypatch.setattr(
        "app.application.model_runtime_stream.time", SimpleNamespace(monotonic=lambda: next(clock))
    )

    async def denied():
        raise denial
        yield  # pragma: no cover

    async def run():
        return [
            event
            async for event in model_runtime_stream(
                denied(), runtime=None, request_id="denied-before-route"
            )
        ]

    error, done = asyncio.run(run())
    assert isinstance(error, ErrorEvent)
    assert error.code == denial.code
    assert message in error.message
    assert isinstance(done, DoneEvent)
    assert done.request_id == "denied-before-route" and done.latency_ms == 1250
