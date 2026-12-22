"""Focused reuse identity, durability, refresh and isolation checks."""

import asyncio
from hashlib import sha256
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.application.analysis.attachment_analysis_reuse import (
    attachment_reuse_key,
    reusable_attachment_view,
)
from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.core.config import FeatureFlags, Settings
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.identity.models import UserStatus
from app.domain.observability.sink import NullSink
from app.domain.query_routing.query_envelope import RequestedResources
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, AnswerViewEvent, DoneEvent, StartEvent
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_attachment_document_template import document_result
from app.tests.test_query_envelope_contract import _envelope
from app.tests.test_server_memory_primary import _service, _principal
from app.tests.test_temporary_attachment_scope_resolver import _entry
from app.tests._configuration_surface_fixtures import configuration_surface_path


class Attachments:
    manifest = "source-version-1"
    missing = False

    def read_owned_analysis_manifest(self, ref, *, actor_id, session_id):
        if self.missing:
            raise ChatAttachmentNotFound(ref)
        return _entry(
            ref,
            actor_id=actor_id,
            session_id=session_id,
            content_hash=sha256(self.manifest.encode()).hexdigest(),
        )


def envelope():
    original = _envelope(
        requested_resources=RequestedResources(
            attachment_refs=("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",)
        )
    )
    return original.model_copy(
        update={
            "actor_context": original.actor_context.model_copy(
                update={
                    "actor_id": "actor-a",
                    "auth_session_id": "auth-actor-a",
                    "identity_version": "identity.v1",
                }
            ),
            "conversation_context": original.conversation_context.model_copy(
                update={"conversation_session_id": "session-1", "message_store_revision": 0}
            ),
        }
    )


@pytest.mark.parametrize(
    "field,change",
    [
        ("actor_context", {"actor_id": "actor-b"}),
        ("actor_context", {"authorization_revision": 2}),
        ("conversation_context", {"conversation_session_id": "session-2"}),
        ("query_input", {"raw_query": "another question"}),
        ("runtime_snapshot", {"configuration_version": "new-model"}),
        ("runtime_snapshot", {"data_profile_version": "other-profile"}),
    ],
)
def test_scope_and_input_changes_never_share_results(field, change):
    original = envelope()
    changed = original.model_copy(
        update={field: getattr(original, field).model_copy(update=change)}
    )
    assert attachment_reuse_key(original, Attachments()) != attachment_reuse_key(
        changed, Attachments()
    )


def test_manifest_template_version_change_and_deleted_attachment_invalidate(monkeypatch):
    import app.application.analysis.attachment_analysis_reuse as reuse

    store = Attachments()
    key = attachment_reuse_key(envelope(), store)
    store.manifest = "updated-parser-or-content"
    assert attachment_reuse_key(envelope(), store) != key
    store.manifest = "source-version-1"
    monkeypatch.setattr(reuse, "ATTACHMENT_TEMPLATE_VERSION", "attachment-document.v3")
    assert attachment_reuse_key(envelope(), store) != key
    store.missing = True
    with pytest.raises(ChatAttachmentNotFound):
        attachment_reuse_key(envelope(), store)


def test_same_name_sales_replacement_preserves_scoped_original_and_separate_analysis(tmp_path):
    from app.application.conversation.chat_attachment_service import ChatAttachmentService
    from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
    from app.domain.ingestion.parsers.router import ParserRouter
    from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
    from app.tests.test_attachment_sales_report import FIXTURE

    owner = dict(actor_id="actor-a", session_id="session-1")
    root = tmp_path / "attachments"
    service = ChatAttachmentService(
        store=FileChatAttachmentStore(root),
        parser_router=ParserRouter(allow_csv=True),
        allow_csv=True,
    )
    paths = (FIXTURE, FIXTURE.parent / "revised" / FIXTURE.name)
    refs = [
        service.upload(
            **owner, file_name=path.name, data=path.read_bytes(), content_type="text/csv"
        ).attachment_ref
        for path in paths
    ]
    assert refs[0] != refs[1]
    store = FileChatAttachmentStore(root)
    keys = []
    for ref, path, sales in zip(refs, paths, (2100000, 2200000), strict=True):
        assert store.read_owned_original(ref, **owner)[1] == path.read_bytes()
        manifest = AttachmentAnalysisManifestV1.model_validate_json(
            store.read_owned_analysis_manifest(ref, **owner)[1]
        )
        assert manifest.attachment_ref == ref
        july = [s.text.split("|") for s in manifest.segments if "2026-07-" in s.text]
        assert len(july) == 3
        assert sum(int(row[-2]) for row in july) == sales
        assert sum(int(row[-1]) for row in july) == 2050000
        scope = envelope().model_copy(
            update={"requested_resources": RequestedResources(attachment_refs=(ref,))}
        )
        keys.append(attachment_reuse_key(scope, store))
        for change in ({"actor_id": "actor-b"}, {"session_id": "session-2"}):
            with pytest.raises(ChatAttachmentNotFound):
                store.read_owned_original(ref, **(owner | change))
            with pytest.raises(ChatAttachmentNotFound):
                store.read_owned_analysis_manifest(ref, **(owner | change))
    assert keys[0] != keys[1]


def test_request_id_clock_and_transcript_revision_do_not_change_analysis_identity():
    first = envelope()
    second = first.model_copy(
        update={
            "request_context": first.request_context.model_copy(update={"request_id": "repeat"}),
            "conversation_context": first.conversation_context.model_copy(
                update={"message_store_revision": 10}
            ),
        }
    )
    assert attachment_reuse_key(first, Attachments()) == attachment_reuse_key(second, Attachments())


def test_coverage_contract_change_invalidates_existing_answer_reuse(monkeypatch):
    import app.application.analysis.attachment_analysis_reuse as reuse

    scope, store = envelope(), Attachments()
    current_key = attachment_reuse_key(scope, store)
    original_hash = reuse.canonical_sha256
    old_payload = {}

    def pre_coverage_key(value):
        if isinstance(value, dict) and "request_coverage" in value:
            value = {key: item for key, item in value.items() if key != "request_coverage"}
            old_payload.update(value)
        return original_hash(value)

    monkeypatch.setattr(reuse, "canonical_sha256", pre_coverage_key)
    assert attachment_reuse_key(scope, store) != current_key
    assert old_payload["query"] == scope.query_input.model_dump(mode="json")


def test_sales_specialist_toggle_separates_generic_and_verified_attachment_results():
    scope, store = envelope(), Attachments()
    generic = attachment_reuse_key(scope, store)
    assert attachment_reuse_key(scope, store, sales_specialist_enabled=True) != generic
    assert attachment_reuse_key(scope, store, sales_specialist_enabled=False) == generic


def test_presentation_policy_change_invalidates_reuse_without_changing_scope(monkeypatch):
    import app.application.analysis.attachment_analysis_reuse as reuse

    scope, store = envelope(), Attachments()
    current = attachment_reuse_key(scope, store)
    monkeypatch.setattr(reuse, "ATTACHMENT_OUTPUT_POLICY_VERSION", "previous-presentation")
    assert attachment_reuse_key(scope, store) != current


def test_quantity_policy_revision_cannot_reuse_earlier_coverage_receipt(monkeypatch):
    import app.application.analysis.attachment_analysis_reuse as reuse

    scope, store = envelope(), Attachments()
    current = attachment_reuse_key(scope, store)
    monkeypatch.setattr(reuse, "ATTACHMENT_OUTPUT_POLICY_REVISION", 1)
    assert attachment_reuse_key(scope, store) != current


def test_v3_dimensions_cannot_reuse_v2_completion_receipts(monkeypatch):
    import app.application.analysis.attachment_analysis_reuse as reuse

    scope, store = envelope(), Attachments()
    assert reuse.ATTACHMENT_REQUEST_COVERAGE_VERSION == "attachment-request-coverage.v3"
    current = attachment_reuse_key(scope, store)
    monkeypatch.setattr(
        reuse, "ATTACHMENT_REQUEST_COVERAGE_VERSION", "attachment-request-coverage.v2"
    )
    assert attachment_reuse_key(scope, store) != current


def test_alignment_protocol_change_invalidates_verified_result_reuse(monkeypatch):
    import app.application.analysis.attachment_analysis_reuse as reuse

    scope, store = envelope(), Attachments()
    current = attachment_reuse_key(scope, store)
    monkeypatch.setattr(reuse, "ALIGNMENT_PROTOCOL_VERSION", "attachment-alignment.v4")
    assert attachment_reuse_key(scope, store) != current


@pytest.mark.parametrize("audit_failure", [None, "noop", "write_failure"])
def test_api_reuses_after_restart_refreshes_on_demand_and_rechecks_ownership(
    tmp_path,
    monkeypatch,
    audit_failure,
):
    import app.api.chat as api

    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="test", session_id="session-1")
    _, view, _ = document_result()
    scope = envelope()
    flags = FeatureFlags(
        _env_file=None,
        query_envelope_v1=True,
        server_session_memory=True,
        shared_context_tool=True,
        conversation_memory_actions=True,
        chat_attachment_full_text_analysis_v1=True,
        attachment_document_template_v1=True,
        attachment_analysis_reuse_v1=True,
        unified_chat_ingress_v1=True,
    )
    settings = Settings(_env_file=None, flags=flags, server_session_memory_mode="primary")
    monkeypatch.setattr(Settings, "flags", property(lambda _: flags))
    store = Attachments()
    container = SimpleNamespace(
        session_message_store=service._store,
        legacy_chat_ingress_adapter=LegacyChatIngressAdapter(),
        runtime_snapshot_provider=SimpleNamespace(freeze=lambda _: scope.runtime_snapshot),
        query_envelope_service=SimpleNamespace(build=lambda *a, **kw: scope),
        chat_attachment_store=store,
        observability_sink=RecordingAuditSink(),
        release_id="test",
        answer_service=None,
        db_service=None,
        generator=None,
    )
    monkeypatch.setattr(
        api,
        "get_identity_service",
        lambda _: SimpleNamespace(
            authorization=SimpleNamespace(
                resolve=lambda _: SimpleNamespace(
                    actor_id="actor-a",
                    user_status=UserStatus.ACTIVE,
                    authorization_revision=0,
                )
            ),
            list_own_sessions=lambda **_: [
                SimpleNamespace(session_id="auth-actor-a", user_id="actor-a")
            ],
        ),
    )
    calls = []

    async def generated(request, **kwargs):
        calls.append(request)
        yield StartEvent(
            request_id=view.request_id, session_id="session-1", timestamp="2026-09-10T00:00:00Z"
        )
        yield AnswerDeltaEvent(content="verified answer")
        yield AnswerViewEvent(view_model=view)
        yield DoneEvent(request_id=view.request_id, latency_ms=1)

    monkeypatch.setattr(api, "run_chat_stream", generated)

    async def submit(*, refresh=False, correlation=None, revision=None):
        request = ChatRequest(
            message="analyze attachment",
            session_id="session-1",
            attachment_refs=["att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"],
            stream=False,
            client_correlation_id=correlation or f"turn-{len(calls)}",
            expected_session_revision=service.current_revision("session-1")
            if revision is None
            else revision,
            attachment_analysis_refresh=refresh,
        )
        return await api.chat(
            request,
            role="analyst",
            container=container,
            settings=settings,
            principal=_principal("actor-a"),
        )

    asyncio.run(submit())
    assert len(calls) == 1
    key = attachment_reuse_key(scope, store)
    assert service.find_attachment_analysis("session-1", key) is not None
    from app.api.sessions import _to_message_dto

    saved = service.find_attachment_analysis("session-1", key)
    public = _to_message_dto(saved).model_dump(mode="json")
    assert "attachment_analysis_reuse_key" not in public["structured_result"]
    assert public["structured_result"]["attachment_analysis_request"]["attachment_refs"] == [
        "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    ]
    from app.application.conversation.session_message_service import SessionMessageService
    from app.domain.context.session_store import SessionNotFound

    foreign = SessionMessageService(service._store, owned_mode=True, actor_id="actor-b")
    with pytest.raises(SessionNotFound):
        foreign.find_attachment_analysis("session-1", key)
    if audit_failure is not None:
        retained_sink = container.observability_sink

        class BrokenAudit(RecordingAuditSink):
            def record_audit(self, record):
                raise OSError("private audit failure")

        container.observability_sink = NullSink() if audit_failure == "noop" else BrokenAudit()
        with pytest.raises(HTTPException) as rejected:
            asyncio.run(submit())
        assert rejected.value.status_code == 403
        assert rejected.value.detail == {"code": "audit_persistence_unavailable"}
        assert len(calls) == 1 and service.current_revision("session-1") == 2
        container.observability_sink = retained_sink
    container.session_message_store = _service(tmp_path)._store  # reopen actual SQLite
    result = asyncio.run(submit())
    assert result.answer == "verified answer" and len(calls) == 1
    assert service.current_revision("session-1") == 2  # no duplicate message pair
    reuse_audit = container.observability_sink.records[-1]
    assert reuse_audit.query_id == saved.request_id
    assert reuse_audit.source_version == key
    assert reuse_audit.request_id != saved.request_id
    assert reuse_audit.outcome == "ok"
    assert reuse_audit.reason == "AUTHORIZED_COMPLETED_ATTACHMENT_RESULT_REUSED"
    asyncio.run(submit(refresh=True))
    assert len(calls) == 2 and service.current_revision("session-1") == 4
    asyncio.run(submit(refresh=True, correlation="turn-1", revision=2))
    assert len(calls) == 2 and service.current_revision("session-1") == 4
    store.missing = True
    with pytest.raises(HTTPException) as error:
        asyncio.run(submit())
    assert error.value.status_code == 404 and len(calls) == 2
    assert error.value.detail == {"code": "attachment_delivery_source_unavailable"}
    assert container.observability_sink.records[-1].outcome == "denied"
    store.missing = False
    flags.attachment_analysis_reuse_v1 = False
    asyncio.run(submit())
    assert len(calls) == 3


def test_cache_rejects_transient_failure_and_tampered_view():
    from app.domain.agent_run.answer_view_model import AnswerViewModelV1

    _, view, _ = document_result()
    assert reusable_attachment_view(view.model_dump()) is not None
    assert reusable_attachment_view(view.model_dump(), ["other-attachment"]) is None
    tampered = view.model_dump()
    tampered["blocks"][0]["body"] = "tampered"
    assert reusable_attachment_view(tampered) is None
    failed = AnswerViewModelV1.create(
        **{**view.model_dump(exclude={"schema_version", "content_hash"}), "status": "failed"}
    )
    assert reusable_attachment_view(failed.model_dump()) is None
    _, partial, _ = document_result(reject_step="建议建立材料核验台账。")
    values = partial.model_dump(exclude={"schema_version", "content_hash"})
    for block in values["blocks"]:
        if block["kind"] == "limitations":
            block["items"][0]["code"] = "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE"
    transient = AnswerViewModelV1.create(**values)
    assert reusable_attachment_view(transient.model_dump()) is None


def test_reuse_flag_default_and_mirrors(monkeypatch):
    from pathlib import Path
    import yaml

    flag = "FF_V2_ATTACHMENT_ANALYSIS_REUSE_V1"
    monkeypatch.delenv(flag, raising=False)
    assert not FeatureFlags(_env_file=None).attachment_analysis_reuse_v1
    root = Path(__file__).resolve().parents[4]
    for path, value in [(".env", "true"), (".env.example", "false")]:
        assert f"{flag}={value}" in (configuration_surface_path(root, path)).read_text(
            encoding="utf8"
        )
    for profile, value in [("local", True), ("example", False)]:
        assert (
            yaml.safe_load(
                (
                    configuration_surface_path(root, f"apps/api/config/application.{profile}.yaml")
                ).read_text(encoding="utf8")
            )["feature_flags"]["attachment_analysis_reuse_v1"]
            is value
        )
