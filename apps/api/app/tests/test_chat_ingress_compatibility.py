from __future__ import annotations

import asyncio
import base64
import importlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.api.chat import chat as chat_endpoint
from app.application.conversation.chat_service import run_chat_stream
from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.application.observability.replay_service import ReplayCaptureContext, ReplayCaptureService
from app.core import config
from app.core.config import Settings
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.domain.observability.lineage import LINEAGE_STAGE_ORDER
from app.domain.observability.replay import (
    ReplayCaptureInput,
    ReplayProjectionPolicy,
    ReplayProjector,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope, RuntimeSnapshot
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_replay_store import SqliteReplayStore
from app.infrastructure.persistence.tables import RestrictedReplaySnapshotRow
from app.schemas.chat import ChatRequest


def test_query_envelope_adapter_preserves_chat_results_and_adds_recoverable_lineage(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    monkeypatch.setenv("FF_V2_TRACE_LINEAGE", "true")
    monkeypatch.setenv("FF_V2_SHARED_CONTEXT_TOOL", "false")
    monkeypatch.setenv("FF_V2_CONVERSATION_MEMORY_ACTIONS", "false")
    config.get_settings.cache_clear()

    original = ChatRequest(
        message="你好",
        session_id="conversation-1",
        workspace_mode="knowledge",
        stream=False,
    )
    adapter = LegacyChatIngressAdapter()
    envelope = _envelope(adapter, original)
    adapted = adapter.to_legacy(envelope, compatibility_request=original)
    store, sessions = _replay_store(tmp_path)
    legacy_sink = _Sink()
    envelope_sink = _Sink()

    async def collect_legacy():
        return [
            event
            async for event in run_chat_stream(
                original,
                observability_sink=legacy_sink,
                role="analyst",
                release_id="release-1",
                request_id_override="legacy-request-1",
            )
        ]

    async def collect_envelope():
        return [
            event
            async for event in run_chat_stream(
                adapted,
                observability_sink=envelope_sink,
                role="analyst",
                release_id="release-1",
                replay_capture_service=ReplayCaptureService(store, retention_days=7),
                replay_capture_context=ReplayCaptureContext(
                    actor_id="owner-1",
                    workspace_id="knowledge",
                    policy=ReplayProjectionPolicy(
                        visible_fields={"query", "history", "query_envelope"}
                    ),
                ),
                query_envelope=envelope,
                request_id_override=envelope.request_context.request_id,
                root_span_id=envelope.request_context.root_span_id,
            )
        ]

    try:
        legacy_events = asyncio.run(collect_legacy())
        envelope_events = asyncio.run(collect_envelope())
    finally:
        config.get_settings.cache_clear()

    assert _normalized_events(envelope_events) == _normalized_events(legacy_events)
    assert _normalized_query(envelope_sink.queries[0]) == _normalized_query(legacy_sink.queries[0])

    lineage = [span for span in envelope_sink.spans if span.name in LINEAGE_STAGE_ORDER]
    assert lineage[0].name == "request.received"
    assert lineage[0].span_id == envelope.request_context.root_span_id
    assert {span.trace_id for span in lineage} == {envelope.request_context.trace_id}
    assert [span.name for span in lineage[:5]] == [
        "request.received",
        "identity.resolved",
        "session.validated",
        "runtime.snapshot.bound",
        "query.envelope.created",
    ]

    envelope_hash = "sha256:" + canonical_sha256(envelope)
    envelope_span = next(span for span in lineage if span.name == "query.envelope.created")
    replay_span = next(span for span in lineage if span.name == "replay.snapshot.created")
    assert envelope_span.attributes["hash"] == envelope_hash

    with sessions() as session:
        row = session.scalar(select(RestrictedReplaySnapshotRow))
    assert row is not None
    assert replay_span.attributes["ref"] == row.snapshot_ref
    assert replay_span.attributes["hash"] == row.content_hash
    snapshot = store.read(row.snapshot_ref)
    assert snapshot.payload.query_envelope == envelope
    assert "sha256:" + canonical_sha256(snapshot.payload.query_envelope) == envelope_hash

    ordinary_trace = str([span.model_dump(mode="json") for span in lineage])
    assert original.message not in ordinary_trace


def test_replay_projection_never_exposes_query_envelope_without_envelope_permission() -> None:
    original = ChatRequest(message="你好", session_id="conversation-1")
    envelope = _envelope(LegacyChatIngressAdapter(), original)
    source = ReplayCaptureInput(
        effective_query=original.message,
        route_ref="chat",
        release_id="release-1",
        query_envelope=envelope,
    )

    projected = ReplayProjector.project(
        source,
        policy=ReplayProjectionPolicy(visible_fields={"query", "history"}),
    )

    assert projected.effective_query == original.message
    assert projected.query_envelope is None


def test_query_envelope_runtime_flag_enabled_builds_before_legacy_chat(
    monkeypatch,
) -> None:
    monkeypatch.setenv("FF_V2_QUERY_ENVELOPE_V1", "true")
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "false")
    monkeypatch.setenv("FF_V2_RESTRICTED_REPLAY", "false")
    provider = _RuntimeProvider()
    sessions = _EnvelopeSessionStore()
    container = _chat_container(
        runtime_snapshot_provider=provider,
        session_message_store=sessions,
    )

    response = asyncio.run(
        chat_endpoint(
            ChatRequest(
                message="你好",
                session_id="conversation-1",
                stream=False,
            ),
            container=container,
            role="analyst",
            settings=Settings(
                _env_file=None,
                server_session_memory_mode="disabled",
            ),
            principal=_principal(),
        )
    )

    assert response.route == "chat"
    assert provider.calls == 1
    assert sessions.revision_reads == [("conversation-1", "owner-1")]


def test_validated_attachment_ref_reaches_query_routing_boundary(monkeypatch) -> None:
    monkeypatch.setenv("FF_V2_QUERY_ENVELOPE_V1", "true")
    monkeypatch.setenv("FF_V2_CHAT_ATTACHMENTS_V1", "true")
    # The full-text capability is a real rollback boundary: when it is off,
    # the existing bounded attachment-context path remains the only path.
    monkeypatch.setenv("FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1", "false")
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "false")
    monkeypatch.setenv("FF_V2_RESTRICTED_REPLAY", "false")
    attachment_ref = "att_" + "a" * 32
    captured: dict[str, object] = {}

    class _AttachmentService:
        def build_model_context(self, **kwargs) -> str:
            assert kwargs == {
                "actor_id": "owner-1",
                "session_id": "conversation-1",
                "attachment_refs": [attachment_ref],
            }
            return "validated bounded attachment text"

    chat_module = importlib.import_module("app.api.chat")

    def _capture_stream(request, **kwargs):
        captured["request"] = request
        captured["query_envelope"] = kwargs["query_envelope"]

        async def _empty_events():
            if False:
                yield None

        return _empty_events()

    async def _finish_without_events(events):
        # History/subject preparation intentionally defers producer creation
        # until iteration inside the governed request scope.
        async for _ in events:
            pass
        return SimpleNamespace(route="chat")

    monkeypatch.setattr(chat_module, "run_chat_stream", _capture_stream)
    monkeypatch.setattr(chat_module, "chat_response_from_stream", _finish_without_events)
    container = _chat_container(
        runtime_snapshot_provider=_RuntimeProvider(),
        session_message_store=_EnvelopeSessionStore(),
        chat_attachment_service=_AttachmentService(),
    )

    response = asyncio.run(
        chat_endpoint(
            ChatRequest(
                message="请总结附件",
                session_id="conversation-1",
                attachment_refs=[attachment_ref],
                stream=False,
            ),
            container=container,
            role="analyst",
            settings=Settings(
                _env_file=None,
                server_session_memory_mode="disabled",
            ),
            principal=_principal(),
        )
    )

    assert response.route == "chat"
    envelope = captured["query_envelope"]
    assert isinstance(envelope, QueryEnvelope)
    assert envelope.requested_resources.attachment_refs == (attachment_ref,)
    assert envelope.requested_resources.selection_mode == "scoped"
    effective_request = captured["request"]
    assert isinstance(effective_request, ChatRequest)
    assert effective_request.attachment_refs == [attachment_ref]
    assert "validated bounded attachment text" in effective_request.message


def test_full_text_attachment_route_skips_preview_and_legacy_ingress(monkeypatch) -> None:
    from app.tests.test_attachment_analysis_reuse import Attachments

    monkeypatch.setenv("FF_V2_QUERY_ENVELOPE_V1", "true")
    monkeypatch.setenv("FF_V2_CHAT_ATTACHMENTS_V1", "true")
    monkeypatch.setenv("FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1", "true")
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "false")
    monkeypatch.setenv("FF_V2_RESTRICTED_REPLAY", "false")
    attachment_ref = "att_" + "b" * 32
    captured: dict[str, object] = {}

    class _AttachmentService:
        def build_model_context(self, **_kwargs) -> str:
            raise AssertionError("full-text route must not read capped attachment preview")

    class _NoLegacyAdapter(LegacyChatIngressAdapter):
        def to_legacy(self, *_args, **_kwargs):
            raise AssertionError("full-text route must not enter legacy ingress")

    chat_module = importlib.import_module("app.api.chat")
    manifest_reads = []

    class _OwnedAttachments(Attachments):
        def read_owned_analysis_manifest(self, ref, *, actor_id, session_id):
            assert (ref, actor_id, session_id) == (attachment_ref, "owner-1", "conversation-1")
            manifest_reads.append(ref)
            return super().read_owned_analysis_manifest(
                ref, actor_id=actor_id, session_id=session_id
            )

    monkeypatch.setattr(
        chat_module,
        "get_identity_service",
        lambda _: SimpleNamespace(
            authorization=SimpleNamespace(
                resolve=lambda _: SimpleNamespace(
                    actor_id="owner-1",
                    user_status=UserStatus.ACTIVE,
                    authorization_revision=0,
                    role_keys=(),
                )
            ),
            list_own_sessions=lambda **_: [
                SimpleNamespace(
                    session_id="auth-owner-1",
                    user_id="owner-1",
                )
            ],
        ),
    )

    def _capture_stream(request, **kwargs):
        captured["request"] = request
        captured["query_envelope"] = kwargs["query_envelope"]
        captured["attachment_primary"] = kwargs["attachment_full_text_primary"]
        captured["attachment_dispatcher"] = kwargs["attachment_primary_dispatcher"]

        async def _empty_events():
            if False:
                yield None

        return _empty_events()

    async def _finish_without_events(events):
        async for _ in events:
            pass
        return SimpleNamespace(route="chat")

    monkeypatch.setattr(chat_module, "run_chat_stream", _capture_stream)
    monkeypatch.setattr(chat_module, "chat_response_from_stream", _finish_without_events)
    primary = object()
    dispatcher = object()
    container = _chat_container(
        runtime_snapshot_provider=_RuntimeProvider(),
        session_message_store=_EnvelopeSessionStore(),
        chat_attachment_service=_AttachmentService(),
        chat_attachment_store=_OwnedAttachments(),
        observability_sink=_Sink(),
        legacy_chat_ingress_adapter=_NoLegacyAdapter(),
        attachment_full_text_primary=primary,
        attachment_primary_dispatcher=dispatcher,
    )

    response = asyncio.run(
        chat_endpoint(
            ChatRequest(
                message="分析已上传附件",
                session_id="conversation-1",
                attachment_refs=[attachment_ref],
                stream=False,
            ),
            container=container,
            role="analyst",
            settings=Settings(_env_file=None, server_session_memory_mode="disabled"),
            principal=_principal(),
        )
    )

    assert response.route == "chat"
    envelope = captured["query_envelope"]
    assert isinstance(envelope, QueryEnvelope)
    assert envelope.requested_resources.attachment_refs == (attachment_ref,)
    effective_request = captured["request"]
    assert isinstance(effective_request, ChatRequest)
    assert effective_request.message == "分析已上传附件"
    assert captured["attachment_primary"] is primary
    assert captured["attachment_dispatcher"] is dispatcher
    assert manifest_reads == [attachment_ref]


def test_query_envelope_runtime_flag_disabled_is_exact_legacy_rollback(
    monkeypatch,
) -> None:
    monkeypatch.setenv("FF_V2_QUERY_ENVELOPE_V1", "false")
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "false")
    monkeypatch.setenv("FF_V2_RESTRICTED_REPLAY", "false")
    container = _chat_container(runtime_snapshot_provider=_ExplodingRuntimeProvider())

    response = asyncio.run(
        chat_endpoint(
            ChatRequest(message="你好", stream=False),
            container=container,
            role="analyst",
            settings=Settings(
                _env_file=None,
                server_session_memory_mode="disabled",
            ),
            principal=None,
        )
    )

    assert response.route == "chat"
    assert response.answer


def test_auto_workspace_requires_unified_ingress_feature_flag() -> None:
    container = _chat_container(runtime_snapshot_provider=_ExplodingRuntimeProvider())

    with pytest.raises(Exception) as exc_info:
        asyncio.run(
            chat_endpoint(
                ChatRequest(message="解释牛顿第一定律", workspace_mode="auto", stream=False),
                container=container,
                role="analyst",
                settings=Settings(_env_file=None, server_session_memory_mode="disabled"),
                principal=None,
            )
        )

    assert getattr(exc_info.value, "status_code", None) == 503


def _envelope(
    adapter: LegacyChatIngressAdapter,
    request: ChatRequest,
) -> QueryEnvelope:
    return QueryEnvelopeService().build(
        adapter.to_ingress(request),
        principal=_principal(),
        session_revisions=_RevisionSource(4),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="config-1",
            capability_registry_version="capability-1",
            standard_business_model_version="business-model-1",
            data_profile_version="data-profile-1",
            source_binding_version="source-binding-1",
        ),
        request_id="envelope-request-1",
        root_span_id="envelope-root-span-1",
        restricted_snapshot_enabled=True,
    )


def _principal() -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id="owner-1",
        username="owner-1",
        display_name="Owner One",
        email=None,
        department="operations",
        role=UserRole.ANALYST,
        must_change_password=False,
        session_id="auth-owner-1",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def _replay_store(tmp_path: Path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'compatibility.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    key = base64.b64encode(b"q" * 32).decode("ascii")
    return SqliteReplayStore(sessions, _Secrets(key)), sessions


def _normalized_events(events) -> list[dict]:
    normalized = []
    for event in events:
        payload = event.model_dump(mode="json")
        payload.pop("request_id", None)
        payload.pop("timestamp", None)
        payload.pop("latency_ms", None)
        normalized.append(payload)
    return normalized


def _normalized_query(record) -> dict:
    return record.model_dump(
        mode="json",
        exclude={"request_id", "ts", "latency_ms"},
    )


class _RevisionSource:
    def __init__(self, revision: int) -> None:
        self._revision = revision

    def current_revision(self, session_id: str) -> int:
        assert session_id == "conversation-1"
        return self._revision


class _Secrets:
    def __init__(self, value: str) -> None:
        self._value = value

    def get(self, name: str) -> str | None:
        assert name == "REPLAY_ENCRYPTION_KEY"
        return self._value


class _Sink:
    def __init__(self) -> None:
        self.queries = []
        self.audits = []
        self.spans = []

    def record_query(self, record) -> None:
        self.queries.append(record)

    def record_audit(self, record) -> None:
        self.audits.append(record)

    def record_span(self, record) -> None:
        self.spans.append(record)


class _RuntimeProvider:
    def __init__(self) -> None:
        self.calls = 0

    def freeze(self, context=None) -> RuntimeSnapshot:
        assert context is not None
        assert context.actor_id == "owner-1"
        assert context.role == "analyst"
        assert context.workspace_preference == "knowledge"
        self.calls += 1
        return RuntimeSnapshot(
            release_id="release-1",
            configuration_version="config-1",
            capability_registry_version="capability-1",
            standard_business_model_version="business-model-1",
            data_profile_version="data-profile-1",
            source_binding_version="source-binding-1",
        )


class _ExplodingRuntimeProvider:
    def freeze(self, context=None) -> RuntimeSnapshot:
        del context
        raise AssertionError("disabled QueryEnvelope path must not freeze runtime")


class _EnvelopeSessionStore:
    def __init__(self) -> None:
        self.revision_reads: list[tuple[str, str]] = []

    def current_revision(self, *, session_id: str, actor_id: str) -> int:
        self.revision_reads.append((session_id, actor_id))
        return 4


def _chat_container(**overrides):
    values = {
        "answer_service": None,
        "db_service": None,
        "observability_sink": None,
        "generator": None,
        "release_id": "release-1",
        "replay_capture_service": None,
        "query_envelope_service": QueryEnvelopeService(),
        "legacy_chat_ingress_adapter": LegacyChatIngressAdapter(),
        "runtime_snapshot_provider": _ExplodingRuntimeProvider(),
        "session_message_store": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)
