"""Real original/job/policy stores exercise the OCR upload handoff."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.api import attachment_model_runtime as boundary
from app.application.model_access import model_request_runtime
from app.application.conversation.chat_attachment_job_service import ChatAttachmentJobService
from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.application.access.network_policy_service import NetworkPolicyService
from app.application.access.network_source_service import NetworkSourceService
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.core.config import Settings
from app.domain.network_policy.contracts import EgressGrantCreateV1
from app.infrastructure.ocr.factory import build_parser_router
from app.infrastructure.persistence.sqlite_chat_attachment_catalog import (
    SqliteChatAttachmentCatalog,
)
from app.infrastructure.persistence.sqlite_chat_attachment_job_store import (
    SqliteChatAttachmentJobStore,
)
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.storage.catalog_chat_attachment_store import CatalogChatAttachmentStore
from app.tests.test_model_access_generator import FakeClient
from app.tests.test_model_access_ocr import image_file as shared_image_file
from app.tests.test_network_mode_context import (
    _create,
    configured as shared_configured,
    harness as shared_harness,
)

configured, harness, image_file = shared_configured, shared_harness, shared_image_file


def setup(h, image_file, monkeypatch):
    h.current = replace(
        h.current, capability_keys=h.current.capability_keys | {"network.egress_grant.manage"}
    )
    # Supply a typed retained snapshot here; this test exercises runtime rather
    # than the model administration workflow.
    snapshot = h.models.freeze()
    connection = snapshot.release.connections[0].model_copy(
        update={"provider_key": "glm", "adapter_id": "glm"}
    )
    model = snapshot.release.models[0].model_copy(
        update={"model_entry_id": "published-ocr", "model_kind": "ocr", "model_id": "glm-ocr"}
    )
    binding = snapshot.release.purpose_bindings[0].model_copy(
        update={"purpose_id": "ocr", "model_entry_id": model.model_entry_id}
    )
    snapshot = replace(
        snapshot,
        release=snapshot.release.model_copy(
            update={
                "connections": (connection,),
                "models": snapshot.release.models + (model,),
                "purpose_bindings": snapshot.release.purpose_bindings + (binding,),
            }
        ),
    )

    def load(release_id, **_kwargs):
        assert release_id == snapshot.release.release_id
        return snapshot

    monkeypatch.setattr(h.models, "load", load)
    context = _create(h)
    monkeypatch.setenv("FF_V2_MODEL_ACCESS_V1", "true")
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "true")
    settings = Settings(_env_file=None, canonical_organization_id=h.scope.workspace_id)
    catalog = SqliteChatAttachmentCatalog(h.sessions)
    store = CatalogChatAttachmentStore(catalog, image_file.parent / "owned-originals")
    attachments = ChatAttachmentService(store=store, parser_router=build_parser_router(settings))
    original = attachments.save_original(
        actor_id=h.actor.actor_id,
        session_id=context.conversation_session_id,
        file_name="source.png",
        content_type="image/png",
        data=image_file.read_bytes(),
    )
    jobs = ChatAttachmentJobService(
        store=SqliteChatAttachmentJobStore(h.sessions, catalog_required=True),
        attachments=attachments,
    )
    job, _ = jobs.create_original_job(
        original.attachment_ref,
        actor_id=h.actor.actor_id,
        session_id=context.conversation_session_id,
        client_correlation_id="ocr-original",
        network_context=context,
    )
    container = SimpleNamespace(
        session_message_store=SqliteSessionMessageStore(h.sessions),
        chat_attachment_job_service=jobs,
    )
    principal = SimpleNamespace(
        credential_kind="auth_session", user_id=context.actor_id, session_id=context.auth_session_id
    )

    def network(*_args, **kwargs):
        return NetworkPolicyService(
            h.network_store,
            h.models,
            current_actor=lambda _: h.current,
            current_auth_session=lambda _: h.auth,
            source_authorizations=lambda _: (),
            original_purpose_authorized=kwargs["original_purpose_authorized"],
            network_modes_enabled=lambda: h.network_enabled,
            model_access_enabled=lambda: h.models_enabled,
        )

    def source_service(*_args, **kwargs):
        return NetworkSourceService(
            h.network_store,
            None,
            TemporaryAttachmentScopeResolver(store),
            current_actor=lambda _: h.current,
            readable_kb_ids=lambda _: (),
            document_readable=lambda *_: False,
            original_scope_contains=kwargs["original_scope_contains"],
            current_destination_bindings=lambda: snapshot.policy_bindings("cloud"),
            read_attachment_original=lambda ref, actor, session: store.read_owned_uploaded_original(
                ref, actor_id=actor, session_id=session
            ),
            attachment_session_id=lambda _actor, _ref: context.conversation_session_id,
        )

    sources = source_service(original_scope_contains=lambda *_: True)
    raw = sources.original_attachment_source(
        actor_id=context.actor_id,
        session_id=context.conversation_session_id,
        attachment_ref=original.attachment_ref,
    )
    grant = EgressGrantCreateV1(
        source_kind="attachment",
        source_id=raw.source_id,
        source_version=raw.version,
        content_hash=raw.content_hash,
        destination_id=connection.destination_id,
        destination_revision=connection.destination_revision,
        purpose="ocr",
        reason="Synthetic OCR test",
    )
    monkeypatch.setattr(boundary, "network_control_service", network)
    monkeypatch.setattr(boundary, "network_runtime", lambda *_: h.runtime)
    monkeypatch.setattr(boundary, "build_network_source_service", source_service)
    h.job, h.original, h.jobs, h.catalog = job, original, jobs, catalog
    h.sources, h.grant = sources, grant
    h.scope = lambda current: boundary.attachment_model_scope(
        current, request=object(), settings=settings, container=container, principal=principal
    )
    return context


@pytest.mark.parametrize("change", ["allowed", "no_grant", "cancel_at_send", "logout_at_send"])
def test_actual_original_job_ocr_rechecks_permission_before_transport(
    configured, image_file, monkeypatch, change
):
    h = configured
    context = setup(h, image_file, monkeypatch)
    if change != "no_grant":
        h.sources.create_grant(
            h.network_scope,
            h.grant,
            actor_id=context.actor_id,
            request_id="grant",
            trace_id="grant-trace",
        )

    class Client(FakeClient):
        def request_json(self, *args, **kwargs):
            if change == "cancel_at_send":
                h.jobs.cancel_job(
                    h.job.job_id,
                    actor_id=context.actor_id,
                    session_id=context.conversation_session_id,
                )
            if change == "logout_at_send":
                h.auth = replace(h.auth, revoked_at=datetime.now(UTC))
            return super().request_json(*args, **kwargs)

    client = Client({"md_results": "Synthetic OCR result"})
    monkeypatch.setattr(model_request_runtime, "GovernedHttpClient", lambda **_: client)
    h.jobs.process_job(
        h.job.job_id,
        actor_id=context.actor_id,
        session_id=context.conversation_session_id,
        model_scope=h.scope,
    )
    result = h.jobs.get_job(
        h.job.job_id, actor_id=context.actor_id, session_id=context.conversation_session_id
    )
    assert result.network_context == context
    if change == "allowed":
        assert result.status == "ready", result.error_code
        assert result.attachment_ref == h.original.attachment_ref and len(client.calls) == 1
    else:
        assert result.status == "failed" and not client.calls
        assert (
            result.error_code
            == {
                "no_grant": "ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED",
                "cancel_at_send": "ATTACHMENT_JOB_CANCELLED",
                "logout_at_send": "ATTACHMENT_ACCOUNT_PERMISSION_DENIED",
            }[change]
        )
        assert h.catalog.get(h.original.attachment_ref, context.actor_id).state == "uploaded"
