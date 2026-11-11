"""Regression: native Oracle failure must not hide owned history or block uploads."""

import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_authenticated_or_api_key
from app.api.sessions import resolve_session_principal
from app.application.bootstrap import container as container_module
from app.application.conversation.session_message_service import SessionMessageService
from app.core.app_config import AppConfig, DatabaseSlotConfig
from app.core.config import get_settings
from app.domain.db.catalog import QueryCatalog
from app.domain.db.executor import SqlExecutionError
from app.infrastructure.db.factory import build_sql_executor
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.main import app
from app.tests.test_owned_session_message_store import _principal


def test_history_and_real_text_upload_survive_broken_oracle_client(tmp_path, monkeypatch):
    for flag in ("CHAT_API", "CHAT_ATTACHMENTS_V1", "QUERY_ENVELOPE_V1", "SERVER_SESSION_MEMORY"):
        monkeypatch.setenv(f"FF_V2_{flag}", "true")
    monkeypatch.setenv("PERSISTENCE_BACKEND", "sqlite")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'state.db').as_posix()}")
    get_settings.cache_clear()
    failed_initializations = []

    def broken_client(_path):
        failed_initializations.append(_path)
        raise RuntimeError("DPI-1072: private native-client details")

    monkeypatch.setattr("app.infrastructure.db.oracle_executor._init_oracle_client", broken_client)
    db_config = AppConfig(
        databases={
            "sales_db": DatabaseSlotConfig(
                enabled=True,
                driver="oracle+oracledb",
                user="readonly",
                dsn="test",
                oracle_client_lib_dir="unavailable-client",
            )
        }
    )
    monkeypatch.setattr(
        container_module,
        "build_sql_executor",
        lambda settings, *_args, **_kwargs: build_sql_executor(
            settings.model_copy(update={"app_env": "dev"}),
            db_config,
            query_catalog=QueryCatalog([]),
        ),
    )
    store = FileChatAttachmentStore(tmp_path / "attachments")
    monkeypatch.setattr(
        "app.infrastructure.storage.chat_attachment_store.FileChatAttachmentStore", lambda: store
    )
    runtime = container_module.Container()
    assert failed_initializations == []
    owner = _principal("history-owner")
    service = SessionMessageService(
        runtime.session_message_store, owned_mode=True, actor_id=owner.user_id
    )
    service.create_session(
        session_type="dialogue", title="Existing history", session_id="old-session"
    )
    service.append_message("old-session", role="user", content="Historical message")

    # Simulate an actual Oracle operation failing before the history/upload requests.
    with pytest.raises(SqlExecutionError):
        with runtime.sql_executor.readonly_metadata_connection("sales_db"):
            pytest.fail("The broken native client cannot provide an Oracle connection")
    assert len(failed_initializations) == 1

    overrides = {
        container_module.get_container: lambda: runtime,
        resolve_session_principal: lambda: owner,
        require_authenticated_or_api_key: lambda: owner,
    }
    for dependency, provider in overrides.items():
        monkeypatch.setitem(app.dependency_overrides, dependency, provider)
    client = TestClient(app)
    history = client.get("/api/sessions")
    assert history.status_code == 200
    assert [item["title"] for item in history.json()] == ["Existing history"]
    messages = client.get("/api/sessions/old-session/messages")
    assert messages.status_code == 200
    assert messages.json()[0]["content"] == "Historical message"
    uploaded = client.post(
        "/api/chat/attachments",
        data={"session_id": "old-session"},
        files={"file": ("note.txt", b"Regression attachment content", "text/plain")},
    )
    assert uploaded.status_code == 201, uploaded.text
    attachment_ref = uploaded.json()["attachment_ref"]
    download = client.get(f"/api/chat/attachments/{attachment_ref}/content?session_id=old-session")
    assert download.status_code == 200
    assert download.content == b"Regression attachment content"
    monkeypatch.setitem(
        app.dependency_overrides,
        require_authenticated_or_api_key,
        lambda: _principal("another-owner"),
    )
    denied = client.get(f"/api/chat/attachments/{attachment_ref}/content?session_id=old-session")
    assert denied.status_code == 404
    assert len(failed_initializations) == 1
