"""Real password login, HTTP multipart parsing and owned originals; no Agent claims."""

from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.api import chat_attachments, identity
from app.api.auth import get_identity_service
from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.application.bootstrap.container import get_container
from app.application.access.identity_service import IdentityService
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import Settings, get_settings
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.identity.models import UserRole
from app.domain.identity.passwords import hash_password
from app.domain.ingestion.parsers.router import ParserRouter
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_chat_attachment_catalog import (
    SqliteChatAttachmentCatalog,
)
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.storage.catalog_chat_attachment_store import CatalogChatAttachmentStore


@pytest.mark.parametrize("suffix", ["csv", "xlsx"])
def test_employee_password_login_upload_parse_and_owned_version(tmp_path, suffix, monkeypatch):
    for name in ("CHAT_API", "CHAT_ATTACHMENTS_V1", "OFFICE_TABLE_PROCESSING_V1"):
        monkeypatch.setenv(f"FF_V2_{name}", "true")
    engine = make_engine(f"sqlite:///{(tmp_path / 'acceptance.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    service = IdentityService(IdentityStore(sessions))
    user = service.store.create_user(
        username="employee",
        display_name="合成员工",
        password_hash=hash_password("Synthetic-upload-only-2026"),
        role=UserRole.ANALYST,
        email=None,
        department=None,
        must_change_password=False,
        created_by=None,
    )
    message_store = SqliteSessionMessageStore(sessions)
    SessionMessageService(message_store, owned_mode=True, actor_id=user.user_id).create_session(
        session_type="dialogue", title="合成上传验收", session_id="upload-session"
    )
    store = CatalogChatAttachmentStore(
        SqliteChatAttachmentCatalog(sessions), tmp_path / "attachments"
    )
    container = SimpleNamespace(
        session_message_store=message_store,
        chat_attachment_service=ChatAttachmentService(
            store=store, parser_router=ParserRouter(allow_csv=True), allow_csv=True
        ),
    )
    settings = Settings(_env_file=None, app_env="test", auth_cookie_secure=False)
    app = FastAPI()
    app.include_router(identity.router)
    app.include_router(chat_attachments.router)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_identity_service] = lambda: service
    if suffix == "csv":
        data = "订单号,金额\n001,0\n002,12\n".encode("utf-8-sig")
        mime = "text/csv"
    else:
        book = Workbook()
        book.active.append(["订单号", "金额"])
        book.active.append(["001", 0])
        book.active.append(["002", 12])
        output = BytesIO()
        book.save(output)
        data = output.getvalue()
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    with TestClient(app, headers={"Origin": "http://testserver"}) as client:

        def upload(session):
            return client.post(
                "/api/chat/attachments",
                data={"session_id": session},
                files={"file": (f"合成.{suffix}", data, mime)},
            )

        assert upload("upload-session").status_code == 401
        login = client.post(
            "/api/auth/login",
            json={"username": "employee", "password": "Synthetic-upload-only-2026"},
        )
        assert login.status_code == 200
        assert "httponly" in login.headers["set-cookie"].lower()
        assert upload("other-session").status_code == 404
        response = upload("upload-session")
        assert response.status_code == 201, response.text
        ref = response.json()["attachment_ref"]
        record, original = store.read_owned_original(
            ref, actor_id=user.user_id, session_id="upload-session"
        )
        assert original == data
        assert record.size_bytes == len(data)
        assert not record.content_truncated
        _, text = store.read_owned(ref, actor_id=user.user_id, session_id="upload-session")
        assert "001" in text and "002" in text
        with pytest.raises(ChatAttachmentNotFound):
            store.read_owned_original(ref, actor_id="other", session_id="upload-session")
        client.post("/api/auth/logout")
        assert upload("upload-session").status_code == 401
    engine.dispose()
