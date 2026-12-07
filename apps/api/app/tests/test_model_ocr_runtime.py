"""The actual parser and request resolver preserve OCR media authorization."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.application.model_access.model_request_runtime import ModelCallSources, ModelRequestRuntime
from app.application.access.network_policy_service import NetworkPolicyError
from app.core.config import Settings
from app.domain.context.chat_attachment import ChatAttachmentRejected
from app.domain.network_policy.contracts import PurposeDestinationBindingV1
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.policy import authorize_egress
from app.infrastructure.llm import model_runtime_scope as scopes
from app.infrastructure.ocr.factory import build_ocr_engine, build_parser_router
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.tests.test_model_access_ocr import engine, image_file as shared_image_file
from app.tests.test_network_policy import authorized_source, state

image_file = shared_image_file


def runtime(path):
    h = engine(path)
    original, facts, actor, auth = state(purpose="ocr")
    now = datetime.now(UTC)
    auth = replace(auth, created_at=now - timedelta(minutes=1), expires_at=now + timedelta(hours=1))
    connection, model, binding = (h.kwargs[key] for key in ("connection", "model", "binding"))
    source = h.kwargs["source"]
    policy_binding = PurposeDestinationBindingV1(
        model_access_release_id=original.context.model_access_release_id,
        purpose="ocr",
        network_mode="connected",
        connection_id=connection.connection_id,
        connection_revision=connection.revision,
        model_entry_id=model.model_entry_id,
        model_revision=model.revision,
        destination_id=connection.destination_id,
        destination_revision=connection.destination_revision,
    )
    h.facts = facts.model_copy(
        update={
            "purpose_bindings": (policy_binding,),
            "destinations": (h.kwargs["destination"],),
            "sources": (authorized_source(source),),
            "grants": (
                facts.grants[0].model_copy(
                    update={
                        "source_kind": source.kind,
                        "source_id": source.source_id,
                        "source_version": source.version,
                        "content_hash": source.content_hash,
                        "destination_id": connection.destination_id,
                        "destination_revision": connection.destination_revision,
                        "approved_at": now - timedelta(seconds=1),
                    }
                ),
            ),
        }
    )
    h.trusted = ModelCallSources(input_sources=(source,))
    snapshot = SimpleNamespace(
        model_binding=lambda *_: (connection, model, binding),
        policy_bindings=lambda *_: (policy_binding,),
    )
    models = SimpleNamespace(
        scope=SimpleNamespace(workspace_id=original.context.workspace_id),
        load=lambda _: snapshot,
        recipients=lambda *_: ((), original.context.recipient_set_hash),
        destination=lambda _: h.kwargs["destination"],
        secret=lambda *_: h.secrets.append(1) or "synthetic-secret",
    )
    h.policy_calls = []

    def authorize(call, *, source_authorizations):
        current = h.facts.model_copy(update={"sources": source_authorizations(call)})
        decision = authorize_egress(
            call, current, actor=actor, auth_session=auth, now=datetime.now(UTC)
        )
        h.policy_calls.append(call)
        if decision.outcome != "allow":
            raise NetworkPolicyError(decision.reason_code)

    h.runtime = ModelRequestRuntime(
        original.context,
        models,
        SimpleNamespace(authorize_call=authorize),
        SimpleNamespace(source_authorizations=lambda *_args, **_kwargs: h.facts.sources),
        lambda *_: h.trusted,
        h.client,
    )
    return h


def test_cached_parser_uses_actual_media_and_refreshes_permission(image_file, monkeypatch):
    monkeypatch.setenv("FF_V2_MODEL_ACCESS_V1", "true")
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "true")
    parser = build_parser_router(Settings(_env_file=None)).select("image/png", "source.png")
    h = runtime(image_file)
    with scopes.published_model_scope(h.runtime.resolve):
        document = parser.parse(
            str(image_file), file_id="file", file_name="source.png", content_type="image/png"
        )
    assert document.blocks[0].text == "OCR text"
    assert len(h.policy_calls) == 2 and len(h.client.calls) == 1
    call = h.policy_calls[0]
    assert call.input_tokens == 0 and call.input_text.get_secret_value() == ""
    assert call.media.source == h.trusted.input_sources[0]
    assert call.media.image_byte_size == call.media.source_byte_size == image_file.stat().st_size
    assert (call.media.width, call.media.height) == (32, 24)
    h.facts = h.facts.model_copy(update={"grants": ()})
    with scopes.published_model_scope(h.runtime.resolve), pytest.raises(NetworkPolicyError):
        parser.parse(
            str(image_file), file_id="file", file_name="source.png", content_type="image/png"
        )
    assert len(h.secrets) == 1 and len(h.client.calls) == 1


def test_ocr_does_not_guess_a_file_from_multiple_roots(image_file):
    h = runtime(image_file)
    h.trusted = ModelCallSources(
        input_sources=(
            h.trusted.input_sources[0],
            h.trusted.input_sources[0].model_copy(update={"source_id": "other-file"}),
        )
    )
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        h.runtime.resolve("ocr", None)
    assert not h.secrets and not h.client.calls


def test_published_ocr_factory_does_not_initialize_legacy_provider(monkeypatch):
    monkeypatch.setenv("FF_V2_MODEL_ACCESS_V1", "true")
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "true")
    monkeypatch.setattr(scopes, "get_settings", lambda: Settings(_env_file=None))
    proxy = build_ocr_engine(Settings(_env_file=None, ocr_provider="rapidocr"))
    assert isinstance(proxy, scopes.PurposeOcrProxy) and proxy.legacy is None
    with pytest.raises(EgressPolicyDenied):
        proxy.recognize("unused.png", content_type="image/png")


def test_upload_reports_model_permission_denial_without_persisting(
    image_file, tmp_path, monkeypatch
):
    monkeypatch.setenv("FF_V2_MODEL_ACCESS_V1", "true")
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "true")
    store = FileChatAttachmentStore(tmp_path / "attachments")
    service = ChatAttachmentService(
        store=store, parser_router=build_parser_router(Settings(_env_file=None))
    )
    h = runtime(image_file)
    h.facts = h.facts.model_copy(update={"grants": ()})
    with (
        scopes.published_model_scope(h.runtime.resolve),
        pytest.raises(ChatAttachmentRejected) as rejected,
    ):
        service.upload(
            actor_id="actor",
            session_id="session",
            file_name="source.png",
            content_type="image/png",
            data=image_file.read_bytes(),
        )
    assert rejected.value.code == "ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED"
    assert rejected.value.status_code == 403
    assert store.list_owned(actor_id="actor", session_id="session") == []
    assert not h.secrets and not h.client.calls
