"""HTTP chat owns the published-model scope through streaming and persisted history."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.api import chat as api, chat_model_runtime
from app.api.auth import require_authenticated, resolve_role
from app.application.bootstrap.container import get_container
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    StaticScopeRegistryProvider,
)
from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.application.model_access.model_runtime_stream import model_runtime_stream
from app.application.access.network_source_service import NetworkSourceService
from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.core.config import Settings, get_settings
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.context.rewriter import LlmQueryRewriter
from app.domain.query_routing.scope_registry_provider import source_binding_version
from app.domain.retrieval.evidence import EvidencePack
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.targets import DestinationDenied
from app.infrastructure.governed_http import GovernedHttpClient
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.observability.jsonl_sink import JsonlSink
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


def test_order_grade_progress_is_bound_to_the_owned_run_at_normal_chat_ingress(
    chat_harness, tmp_path, monkeypatch
):
    from app.api import bounded_agent
    from app.application.orchestration import bounded_agent_online
    from app.domain.agent_run.task_progress_v2 import (
        ExecutionNodeProgressV2,
        ExecutionTaskProgressV2,
    )
    from app.domain.query_routing.order_grade import ORDER_GRADE_REFERENCE, order_grade_identifiers
    from app.schemas.events import RouteEvent, TaskProgressEvent

    h = chat_harness
    h.settings = h.settings.model_copy(update={"office_artifact_root": tmp_path / "office"})
    flags = h.settings.flags.model_copy(
        update={"lf_order_grade_detail_v1": True, "bounded_chat_agent_v1": True}
    )
    monkeypatch.setattr(Settings, "flags", property(lambda _: flags))
    monkeypatch.setattr(bounded_agent_online, "guard", lambda store, run, *_: store.read(run))
    monkeypatch.setattr(
        bounded_agent,
        "build_agent",
        lambda *_: pytest.fail("exact grade must bypass model planning"),
    )

    async def pipeline(request, **kwargs):
        request_id = kwargs["request_id_override"]
        assert kwargs["query_plan_override"].rule_hit == ORDER_GRADE_REFERENCE
        assert order_grade_identifiers(request.message, request.history) == ("RD0000000123",)
        assert all(turn.role == "user" for turn in request.history)
        yield StartEvent(
            request_id=request_id,
            session_id=request.session_id,
            timestamp=datetime.now(UTC).isoformat(),
        )
        yield TaskProgressEvent(
            progress=ExecutionTaskProgressV2(
                request_id=request_id,
                agent_run_id=request_id,
                sequence=2,
                plan_revision=1,
                phase="execution",
                nodes=(ExecutionNodeProgressV2(node_id="step-0123456789abcdef", ordinal=1),),
            )
        )
        yield RouteEvent(route="db", reason="multi_goal_delivery_v1")
        yield AnswerDeltaEvent(content="SYNTHETIC-GRADE")
        yield DoneEvent(request_id=request_id, latency_ms=1)

    monkeypatch.setattr(api, "run_chat_stream", pipeline)
    for question, correlation, revision in [
        ("订单 RD0000000123 的牌号是什么？", "one", 0),
        ("它是什么牌号的", "two", 2),
    ]:
        body = _payload(
            h, message=question, correlation=correlation, revision=revision, stream=True
        )
        body["workspace_mode"] = "auto"
        response = h.client.post("/api/chat", json=body)
        assert response.status_code == 200 and "SYNTHETIC-GRADE" in response.text
        assert response.headers["x-agent-run-id"] in response.text
        assert "event: error" not in response.text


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


@pytest.mark.parametrize("stream", [False, True])
def test_current_only_selection_runs_in_scope_before_http_chat_pipeline(chat_harness, stream):
    h = chat_harness
    assert h.client.post("/api/chat", json=_payload(h)).status_code == 200
    query = "你好，你是谁啊？"
    replies = iter((full_reply(text='{"needs_history":false,"confidence":0.99}'), full_reply()))
    h.container.query_rewriter = LlmQueryRewriter(PurposeModelProxy("answer"))
    # Only the synthetic publication lacks query_rewrite. The real factory
    # uses the separately published query_rewrite purpose, never answer.
    previous_request = h.provider.request_json

    def next_reply(*args, **kwargs):
        h.provider.responses = next(replies)
        return previous_request(*args, **kwargs)

    h.provider.request_json = next_reply
    response = h.client.post(
        "/api/chat",
        json=_payload(h, message=query, correlation="independent", revision=2, stream=stream),
    )
    assert response.status_code == 200 and "Synthetic answer" in response.text
    prompts = [call[1]["payload"]["messages"][0]["content"] for call in h.provider.calls[-2:]]
    assert all(
        "First public question" not in prompt and "Synthetic answer" not in prompt
        for prompt in prompts
    )
    assert prompts[-1] == query
    assert len(h.provider.calls) == 3


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("reply", ['{"kind":"subject"}', '"subject"', "subject"])
def test_subject_reply_override_reaches_http_pipeline_without_old_history(
    chat_harness, monkeypatch, stream, reply
):
    from app.domain.context.query_plan import QueryPlan

    h = chat_harness
    assert h.client.post("/api/chat", json=_payload(h)).status_code == 200
    h.container.query_rewriter = LlmQueryRewriter(PurposeModelProxy("answer"))
    h.provider.responses = full_reply(text=reply)

    def prepare(*, envelope, continuation, query_rewriter):
        assert continuation.pending_route_state_id == "pending:test"
        assert query_rewriter.subject_reply_kind(envelope.query_input.raw_query) == "subject"
        return QueryPlan(
            raw_query=envelope.query_input.raw_query,
            action="rewrite",
            effective_query=envelope.query_input.raw_query,
            history_scope="none",
            relation_type="recent_context_followup",
        )

    h.container.route_plan_service = SimpleNamespace(prepare_subject_reply=prepare)

    async def pipeline(request, **kwargs):
        assert request.history == []
        assert kwargs["query_plan_override"].conversation_action == "continue_topic"
        yield AnswerDeltaEvent(content="resumed original intent")
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=1)

    monkeypatch.setattr(api, "run_chat_stream", pipeline)
    body = _payload(h, message="样本科技有限公司", correlation="reply", revision=2, stream=stream)
    body["clarification_resume"] = {
        "pending_route_state_id": "pending:test",
        "resume_token": "x" * 32,
    }
    response = h.client.post("/api/chat", json=body)
    assert response.status_code == 200 and "resumed original intent" in response.text
    prompt = h.provider.calls[-1][1]["payload"]["messages"][0]["content"]
    assert "First public question" not in prompt and "Synthetic answer" not in prompt


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "code,error_status",
    [
        ("egress_source_denied", 403),
        ("egress_destination_denied", 403),
        ("network_context_changed", 409),
        ("purpose_model_unavailable", 503),
    ],
)
def test_selection_denial_is_error_done_and_failed_memory_turn(
    chat_harness,
    stream,
    code,
    error_status,
):
    h = chat_harness
    assert h.client.post("/api/chat", json=_payload(h)).status_code == 200
    calls = []

    def denied(query):
        calls.append(query)
        raise EgressPolicyDenied(code)

    h.container.query_rewriter = SimpleNamespace(requires_history=denied)
    response = h.client.post(
        "/api/chat",
        json=_payload(
            h, message="Another question", correlation="selection-denied", revision=2, stream=stream
        ),
    )
    assert response.status_code == (200 if stream else error_status)
    assert code in response.text
    if stream:
        assert response.text.count("event: error") == 1
        assert response.text.count("event: done") == 1
    assert calls == ["Another question"] and len(h.provider.calls) == 1
    rows = h.client.get(f"/api/sessions/{h.chat_session['session_id']}/messages").json()
    assert rows[-1]["delivery_status"] == "failed"
    assert len([row for row in rows if row["role"] == "assistant"]) == 1


@pytest.mark.parametrize("stream", [False, True])
def test_invalid_selection_never_invokes_old_history_and_logs_routing_failure(
    chat_harness, tmp_path, stream
):
    h = chat_harness
    h.container.observability_sink = JsonlSink(tmp_path / "diagnostics")
    assert h.client.post("/api/chat", json=_payload(h)).status_code == 200
    h.provider.responses = full_reply(text="invalid selection response")
    h.container.query_rewriter = LlmQueryRewriter(PurposeModelProxy("answer"))
    response = h.client.post(
        "/api/chat",
        json=_payload(
            h, message="New question", correlation="invalid-selection", revision=2, stream=stream
        ),
    )
    assert response.status_code == (200 if stream else 503)
    assert "QUERY_HISTORY_SELECTION_UNAVAILABLE" in response.text
    assert "egress_source_denied" not in response.text
    assert len(h.provider.calls) == 2  # initial answer + current-only selection
    prompt = h.provider.calls[-1][1]["payload"]["messages"][0]["content"]
    assert "First public question" not in prompt and "Synthetic answer" not in prompt
    diagnostic = h.container.observability_sink.read_queries()[-1]
    assert diagnostic.terminal_stage == "routing"
    assert diagnostic.execution_invoked is False and diagnostic.retrieval_invoked is False
    assert diagnostic.reason_codes == ["QUERY_HISTORY_SELECTION_UNAVAILABLE"]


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
        (EgressPolicyDenied("egress_source_denied"), "文档版本、本次处理目的和模型接收方"),
        (DestinationDenied(), "网络及服务地址配置"),
    ],
)
def test_early_model_policy_denial_preserves_reason_and_actual_elapsed_time(
    monkeypatch, denial, message
):
    clock = iter((10.0, 11.25))
    monkeypatch.setattr(
        "app.application.model_access.model_runtime_stream.time",
        SimpleNamespace(monotonic=lambda: next(clock)),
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


def test_success_latency_includes_history_selection_before_main_pipeline(monkeypatch):
    clock = iter((10.0, 12.5))
    monkeypatch.setattr(
        "app.application.model_access.model_runtime_stream.time",
        SimpleNamespace(monotonic=lambda: next(clock)),
    )

    async def events():
        yield DoneEvent(request_id="whole-request", latency_ms=500)

    async def run():
        return [
            event
            async for event in model_runtime_stream(
                events(), runtime=None, request_id="whole-request"
            )
        ]

    assert asyncio.run(run())[0].latency_ms == 2500
