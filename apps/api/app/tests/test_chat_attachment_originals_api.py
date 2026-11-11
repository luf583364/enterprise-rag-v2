"""Real HTTP/catalog/jobs; only the adjacent parser/model scope is synthetic."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.api import attachment_model_runtime, chat_attachment_originals as api
from app.api.auth import require_authenticated, require_authenticated_or_api_key
from app.api.chat_attachments import router as attachments_router
from app.application.conversation.chat_attachment_job_service import ChatAttachmentJobService
from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.application.bootstrap.container import get_container
from app.application.access.network_policy_service import NetworkPolicyError
from app.core.config import FeatureFlags, get_settings
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.domain.ingestion.parsers.text_parser import TextParser
from app.infrastructure.persistence.sqlite_chat_attachment_catalog import (
    SqliteChatAttachmentCatalog,
)
from app.infrastructure.persistence.sqlite_chat_attachment_job_store import (
    SqliteChatAttachmentJobStore,
)
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.persistence.tables import (
    ChatAttachmentCatalogRow,
    ChatAttachmentJobRow,
    SessionRow,
)
from app.infrastructure.storage.catalog_chat_attachment_store import CatalogChatAttachmentStore
from app.schemas.chat_attachment_originals import ChatAttachmentOriginalV1
from app.tests.test_network_mode_context import (
    _create,
    configured as shared_configured,
    harness as shared_harness,
)

configured, harness = shared_configured, shared_harness
PATH = "/api/chat/attachments/originals"
DATA = b"Synthetic original content"


@pytest.fixture
def http(configured, tmp_path, monkeypatch):
    h = configured
    h.context = _create(h)
    h.principal = IdentityPrincipal(
        user_id=h.actor.actor_id,
        username=h.actor.actor_username,
        display_name="Synthetic actor",
        email=None,
        department=None,
        role=UserRole.ADMIN,
        must_change_password=False,
        credential_kind="auth_session",
        session_id=h.auth.session_id,
        expires_at=h.auth.expires_at,
    )
    h.flags = FeatureFlags(
        _env_file=None,
        chat_api=True,
        chat_attachments_v1=True,
        chat_attachment_catalog=True,
        chat_attachment_async_jobs=True,
        network_modes_v1=True,
        model_access_v1=True,
    )
    h.settings = SimpleNamespace(flags=h.flags, canonical_organization_id=h.scope.workspace_id)
    h.parser_calls, h.scopes = [], []
    h.scope_denied = False

    class Parser:
        def select(self, content_type, file_name):
            h.parser_calls.append((content_type, file_name))
            return TextParser()

    h.catalog = SqliteChatAttachmentCatalog(h.sessions)
    h.attachment_store = CatalogChatAttachmentStore(h.catalog, tmp_path / "original-files")
    h.attachments = ChatAttachmentService(store=h.attachment_store, parser_router=Parser())
    h.job_store = SqliteChatAttachmentJobStore(h.sessions, catalog_required=True)
    h.jobs = ChatAttachmentJobService(store=h.job_store, attachments=h.attachments)
    h.container = SimpleNamespace(
        state_sessions=h.sessions,
        session_message_store=SqliteSessionMessageStore(h.sessions),
        chat_attachment_store=h.attachment_store,
        chat_attachment_service=h.attachments,
        chat_attachment_job_service=h.jobs,
        runtime_snapshot_provider=SimpleNamespace(freeze=lambda _: h.runtime),
    )

    def principal(request: Request):
        if not h.logged_in:
            raise HTTPException(401, "authentication required")
        request.state.authorization_context = h.current
        return h.principal

    @contextmanager
    def model_scope(job, **kwargs):
        assert kwargs["principal"] == h.principal
        h.scopes.append(job)
        if h.scope_denied:
            raise NetworkPolicyError("egress_source_denied")
        yield

    app = h.client.app
    app.include_router(api.router)
    app.include_router(attachments_router)
    app.dependency_overrides[require_authenticated] = principal
    app.dependency_overrides[require_authenticated_or_api_key] = principal
    app.dependency_overrides[get_container] = lambda: h.container
    app.dependency_overrides[get_settings] = lambda: h.settings
    monkeypatch.setattr(attachment_model_runtime, "network_control_service", lambda *_: h.network)
    monkeypatch.setattr(api, "attachment_model_scope", model_scope)
    return h


def _upload(h, **changes):
    return h.client.post(
        PATH,
        data={"session_id": h.conversation.session_id, **changes},
        files={"file": ("original.txt", DATA, "text/plain")},
    )


def _process(h, ref, **changes):
    return h.client.post(
        f"{PATH}/{ref}/jobs",
        json={
            "schema_version": "chat-attachment-process.v1",
            "session_id": h.conversation.session_id,
            "client_correlation_id": "original-request-1",
            "expected_network_binding_revision": h.binding.revision,
            **changes,
        },
    )


def test_upload_only_persists_owned_original_without_parser_job_or_message(http):
    h = http
    response = _upload(h)
    assert response.status_code == 201, response.text
    original = ChatAttachmentOriginalV1.model_validate(response.json())
    assert original.status == "uploaded" and not original.content_truncated
    assert original.source_version.source_id == f"original:{original.attachment_ref}"
    assert original.source_version.version == f"sha256:{sha256(DATA).hexdigest()}"
    assert original.source_version.content_hash == sha256(DATA).hexdigest()
    assert "actor_id" not in response.json() and DATA.decode() not in response.text
    assert h.catalog.get(original.attachment_ref, h.actor.actor_id).state == "uploaded"
    assert (
        h.attachment_store.read_owned_uploaded_original(
            original.attachment_ref, actor_id=h.actor.actor_id, session_id=h.conversation.session_id
        )[1]
        == DATA
    )
    assert (
        h.container.session_message_store.context_history(
            session_id=h.conversation.session_id, actor_id=h.actor.actor_id, limit=10
        )
        == []
    )
    with h.sessions() as db:
        assert db.scalar(select(ChatAttachmentJobRow)) is None
    assert h.parser_calls == h.scopes == []


def test_process_persists_current_context_and_reuses_same_ref_idempotently(http):
    h = http
    ref = _upload(h).json()["attachment_ref"]
    response = _process(h, ref)
    assert response.status_code == 202, response.text
    queued = response.json()
    assert queued["status"] == "queued" and queued["attachment_ref"] is None
    job = h.jobs.get_job(
        queued["job_id"], actor_id=h.actor.actor_id, session_id=h.conversation.session_id
    )
    assert job.status == "ready" and job.attachment_ref == ref
    assert job.source_attachment_ref == ref and job.content_sha256 == sha256(DATA).hexdigest()
    assert h.scopes[0].network_context == job.network_context
    assert job.network_context.network_binding_revision == h.binding.revision
    assert job.network_context.auth_session_id == h.auth.session_id
    assert job.network_context.request_id != h.context.request_id
    again = _process(h, ref)
    assert again.status_code == 202 and again.json()["job_id"] == job.job_id
    assert again.json()["status"] == "ready"
    assert len(h.scopes) == len(h.parser_calls) == 1


@pytest.mark.parametrize(
    "invalid",
    [
        "unknown_session",
        "foreign_session",
        "unbound_session",
        "api_key",
        "logged_out",
        "revoked_auth",
    ],
)
def test_upload_requires_owned_bound_session_and_interactive_auth_before_storage(http, invalid):
    h = http
    changes = {}
    if invalid == "unknown_session":
        changes["session_id"] = "foreign-or-missing"
    elif invalid in {"unbound_session", "foreign_session"}:
        with h.sessions() as db:
            db.add(
                SessionRow(
                    session_id="legacy-owned",
                    session_type="qa",
                    owner_actor_id="other-actor"
                    if invalid == "foreign_session"
                    else h.actor.actor_id,
                )
            )
            db.commit()
        changes["session_id"] = "legacy-owned"
    elif invalid == "api_key":
        h.principal = replace(h.principal, credential_kind="legacy_api_key")
    elif invalid == "revoked_auth":
        h.auth = replace(h.auth, revoked_at=datetime.now(UTC))
    else:
        h.logged_in = False
    response = _upload(h, **changes)
    assert (
        response.status_code
        == {
            "unknown_session": 404,
            "foreign_session": 404,
            "unbound_session": 409,
            "api_key": 403,
            "logged_out": 401,
            "revoked_auth": 403,
        }[invalid]
    ), response.text
    with h.sessions() as db:
        assert db.scalar(select(ChatAttachmentCatalogRow)) is None
    assert h.parser_calls == h.scopes == []


@pytest.mark.parametrize("flag", ["model_access_v1", "network_modes_v1", "chat_attachment_catalog"])
def test_required_switches_disable_both_original_endpoints(http, flag):
    h = http
    setattr(h.flags, flag, False)
    assert _upload(h).status_code == 503
    assert _process(h, "att_" + "a" * 32).status_code == 503
    assert h.parser_calls == h.scopes == []


def test_job_flag_rollback_preserves_raw_upload_but_refuses_processing(http):
    h = http
    h.flags.chat_attachment_async_jobs = False
    ref = _upload(h).json()["attachment_ref"]
    assert _process(h, ref).status_code == 503
    assert h.catalog.get(ref, h.actor.actor_id).state == "uploaded"
    assert h.parser_calls == h.scopes == []


def test_owned_bound_capability_selects_original_flow_and_never_falls_back(http):
    h = http
    path = "/api/chat/attachments/capability"
    params = {"session_id": h.conversation.session_id}
    response = h.client.get(path, params=params)
    assert response.status_code == 200 and response.json() == {
        "mode": "original_job_v1",
        "allow_csv": False,
    }
    h.flags.office_table_processing_v1 = True
    assert h.client.get(path, params=params).json() == {
        "mode": "original_job_v1",
        "allow_csv": True,
    }
    h.flags.office_table_processing_v1 = False
    for flag in (
        "model_access_v1",
        "network_modes_v1",
        "chat_attachment_catalog",
        "chat_attachment_async_jobs",
    ):
        setattr(h.flags, flag, False)
        response = h.client.get(path, params=params)
        assert response.status_code == 503, (flag, response.text)
        setattr(h.flags, flag, True)


def test_stale_binding_and_unowned_original_never_enqueue(http):
    h = http
    ref = _upload(h).json()["attachment_ref"]
    stale = _process(h, ref, expected_network_binding_revision=h.binding.revision + 1)
    assert stale.status_code == 409, stale.text
    missing = _process(h, "att_" + "f" * 32)
    assert missing.status_code == 404, missing.text
    with h.sessions() as db:
        db.add(
            SessionRow(session_id="other-private", session_type="qa", owner_actor_id="other-actor")
        )
        db.commit()
    foreign = h.attachments.save_original(
        actor_id="other-actor",
        session_id="other-private",
        file_name="private.txt",
        content_type="text/plain",
        data=b"Foreign private file",
    )
    denied = _process(h, foreign.attachment_ref)
    assert denied.status_code == 404 and "Foreign private file" not in denied.text
    with h.sessions() as db:
        assert db.scalar(select(ChatAttachmentJobRow)) is None
    assert h.parser_calls == h.scopes == []


@pytest.mark.parametrize(
    "name,data,status",
    [
        ("original.txt", b"", 400),
        ("unsafe.exe", DATA, 415),
        ("x" * 252 + ".txt", DATA, 400),
    ],
)
def test_upload_validation_rejects_before_saving(http, name, data, status):
    h = http
    response = h.client.post(
        PATH,
        data={"session_id": h.conversation.session_id},
        files={"file": (name, data, "text/plain")},
    )
    assert response.status_code == status, response.text
    with h.sessions() as db:
        assert db.scalar(select(ChatAttachmentCatalogRow)) is None
    assert h.parser_calls == h.scopes == []


def test_worker_denial_is_safe_and_preserves_original_for_later_permission(http):
    h = http
    ref = _upload(h).json()["attachment_ref"]
    h.scope_denied = True
    response = _process(h, ref)
    assert response.status_code == 202
    job = h.jobs.get_job(
        response.json()["job_id"], actor_id=h.actor.actor_id, session_id=h.conversation.session_id
    )
    assert job.status == "failed" and job.error_code == "ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED"
    assert h.catalog.get(ref, h.actor.actor_id).state == "uploaded"
    assert h.parser_calls == []


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": "unknown"},
        {"client_correlation_id": "x" * 97},
        {"expected_network_binding_revision": True},
        {"source_version": "SYNTHETIC-PRIVATE-INPUT"},
    ],
)
def test_process_contract_is_bounded_strict_and_hides_invalid_input(http, change):
    h = http
    response = _process(h, "att_" + "a" * 32, **change)
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": {"code": "ATTACHMENT_REQUEST_INVALID"}}
    assert "SYNTHETIC-PRIVATE-INPUT" not in response.text
    assert h.parser_calls == h.scopes == []


def test_storage_errors_do_not_expose_sql_or_original_content(http, monkeypatch):
    h = http

    def fail(*_args, **_kwargs):
        raise OperationalError("SYNTHETIC-PRIVATE-SQL", {"body": DATA.decode()}, None)

    monkeypatch.setattr(h.attachments, "save_original", fail)
    response = _upload(h)
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": {"code": "ATTACHMENT_SERVICE_UNAVAILABLE"}}
    assert "SYNTHETIC-PRIVATE-SQL" not in response.text and DATA.decode() not in response.text


def test_app_registers_both_original_routes():
    from app.main import app

    paths = set(app.openapi()["paths"])
    assert PATH in paths and f"{PATH}/{{attachment_ref}}/jobs" in paths
