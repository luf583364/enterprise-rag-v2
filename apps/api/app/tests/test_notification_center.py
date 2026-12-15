from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.auth import get_authorization_context, get_identity_service, require_authenticated
from app.api.notifications import center, router
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
)
from app.application.observability.notification_center import NotificationCenter
from app.core.config import FeatureFlags, Settings, get_settings
from app.domain.identity.models import UserStatus
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.notification_store import (
    NotificationReceiptRow,
    NotificationStore,
)
from app.infrastructure.persistence.tables import MessageRow, SessionRow, UserActivityRow
from app.schemas.notifications import AnnouncementWrite


def actor(identifier="alice", admin=False):
    return AuthorizationContext(
        identifier,
        identifier,
        UserStatus.ACTIVE,
        (),
        frozenset({"system.platform.manage"}) if admin else frozenset(),
        1,
    )


@pytest.fixture
def service():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    sessions = make_session_factory(engine)
    yield NotificationCenter(NotificationStore(sessions))
    engine.dispose()


def seed_message(service, owner, identifier, *, status="complete", outcome="ready", age=0):
    date = (datetime.now(UTC) - timedelta(days=age)).isoformat()
    with service.store.sessions.begin() as db:
        db.add(
            SessionRow(
                session_id=identifier,
                owner_actor_id=owner,
                session_type="dialogue",
                title="private title",
                created_at=date,
                updated_at=date,
            )
        )
        db.add(
            MessageRow(
                message_id=identifier,
                session_id=identifier,
                actor_id=owner,
                role="assistant",
                delivery_status=status,
                created_at=date,
                content="SECRET ANSWER",
                error_code="INTERNAL DETAIL",
                structured_result_json={"_conversation_outcome": {"status": outcome}},
            )
        )


def test_owned_projection_partial_failure_no_answer_leak_and_receipt_isolation(service):
    seed_message(service, "alice", "partial", outcome="partial")
    seed_message(service, "alice", "failure", status="failed", outcome="failed")
    seed_message(service, "bob", "other")
    seed_message(service, "alice", "old", age=31)
    listing = service.list(actor())
    assert {n.status for n in listing.items} == {"partial", "failed"}
    assert listing.unread_count == 2
    assert "SECRET" not in listing.model_dump_json() and "INTERNAL" not in listing.model_dump_json()
    with pytest.raises(KeyError):
        service.mark_read(actor(), [listing.items[0].id, "conversation:other"])
    assert service.list(actor()).unread_count == 2
    service.mark_read(actor(), [n.id for n in listing.items])
    service.mark_read(actor(), [n.id for n in listing.items])
    restored = NotificationCenter(NotificationStore(service.store.sessions))
    assert restored.list(actor()).unread_count == 0
    assert restored.list(actor("bob")).unread_count == 1
    assert len(restored.list(actor()).items) == 2  # Read never means resolved/deleted.
    seed_message(service, "alice", "arrived-later")
    assert service.list(actor()).unread_count == 1


def test_announcements_explicit_publication_idempotency_audit_withdrawal(service):
    assert service.list(actor()).items == []
    payload = AnnouncementWrite(
        publication_key="release-test-00001",
        kind="update",
        title="Update",
        body="Published details",
    )
    published = service.store.publish(payload, actor(admin=True))
    assert service.store.publish(payload, actor(admin=True)).id == published.id
    with pytest.raises(ValueError):
        service.store.publish(payload.model_copy(update={"body": "changed"}), actor(admin=True))
    assert service.list(actor("bob")).items[0].kind == "system"
    service.mark_read(actor(), [f"system:{published.id}"])
    assert service.list(actor("bob")).unread_count == 1
    service.store.withdraw(published.id, actor(admin=True))
    assert service.list(actor()).items == []
    with pytest.raises(KeyError):
        service.store.announcement(published.id)
    with service.store.sessions() as db:
        assert db.scalar(select(func.count()).select_from(UserActivityRow)) == 2
        assert db.scalar(select(func.count()).select_from(NotificationReceiptRow)) == 1


def test_report_reads_do_not_open_report_and_revocation_hides_notice(service):
    current = actor()
    current = AuthorizationContext(
        current.actor_id,
        current.actor_username,
        current.user_status,
        (),
        frozenset({"report.read"}),
        1,
    )
    body = SimpleNamespace(status="limited", report_name="Monthly")
    visible = [SimpleNamespace(delivery_record_id="report-a", delivery_revision=1, body=body)]
    service.reports = SimpleNamespace(list_notifications=lambda **_: SimpleNamespace(items=visible))
    service.report_control = SimpleNamespace(
        list_latest_deliveries_for_recipient=lambda _: [
            SimpleNamespace(
                delivery_record_id="report-a",
                delivered_at=datetime.now(UTC),
                queued_at=datetime.now(UTC),
            )
        ]
    )
    item = service.list(current).items[0]
    assert item.status == "partial"
    service.mark_read(current, [item.id])  # Fake has no open method: marking read cannot invoke it.
    assert service.list(current).unread_count == 0
    visible.clear()
    assert service.list(current).items == []
    with pytest.raises(KeyError):
        service.mark_read(current, [item.id])
    service.reports = None
    assert service.list(current).unavailable_sources == ["report"]

    def unavailable(**_):
        raise OSError("report source unavailable")

    service.reports = SimpleNamespace(list_notifications=unavailable)
    service.store.publish(
        AnnouncementWrite(
            publication_key="source-failure-001",
            kind="incident",
            title="Service notice",
            body="Details",
        ),
        actor(admin=True),
    )
    degraded = service.list(current)
    assert degraded.unavailable_sources == ["report"] and degraded.items[0].kind == "system"


def test_api_flags_permissions_origin_and_snapshot_reads(service, monkeypatch):
    app = FastAPI()
    app.include_router(router)
    current = actor()
    monkeypatch.setenv("FF_V2_NOTIFICATION_CENTER_V1", "true")
    settings = Settings(_env_file=None)

    class Authorization:
        def resolve(self, _):
            return current

        def require(self, context, key):
            if not context.has_capability(key):
                raise CapabilityDenied((key,))
            return context

    app.dependency_overrides[center] = lambda: service
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_authorization_context] = lambda: current
    app.dependency_overrides[require_authenticated] = lambda: SimpleNamespace(
        user_id=current.actor_id
    )
    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authorization=Authorization()
    )
    payload = dict(
        publication_key="test-publish-000001",
        kind="maintenance",
        title="Maintenance",
        body="Confirmed window",
    )
    with TestClient(app) as client:
        assert client.post("/api/notifications/announcements", json=payload).status_code == 403
        current = actor(admin=True)
        assert (
            client.post(
                "/api/notifications/announcements",
                json=payload,
                headers={"Origin": "https://evil.invalid"},
            ).status_code
            == 403
        )
        response = client.post("/api/notifications/announcements", json=payload)
        assert response.status_code == 200
        identifier = response.json()["id"]
        current = actor("bob")
        listing = client.get("/api/notifications")
        assert listing.headers["cache-control"] == "no-store"
        assert listing.json()["unread_count"] == 1
        assert (
            client.post(
                "/api/notifications/read", json={"ids": [f"system:{identifier}"]}
            ).status_code
            == 204
        )
        assert (
            client.get(f"/api/notifications/announcements/{identifier}").json()["body"]
            == payload["body"]
        )
        assert (
            client.post(
                f"/api/notifications/announcements/{identifier}/withdraw", json={}
            ).status_code
            == 403
        )
        assert (
            client.post("/api/notifications/read", json={"ids": ["system:unknown"]}).status_code
            == 404
        )
        monkeypatch.setenv("FF_V2_NOTIFICATION_CENTER_V1", "false")
        settings = Settings(_env_file=None)
        assert client.get("/api/notifications/capability").json() == {"enabled": False}
        assert client.get("/api/notifications").status_code == 404
        assert (
            client.post(
                "/api/notifications/read", json={"ids": [f"system:{identifier}"]}
            ).status_code
            == 404
        )


def test_flag_default_and_mirrors():
    from pathlib import Path
    import yaml

    root = Path(__file__).resolve().parents[4]
    assert FeatureFlags(_env_file=None).notification_center_v1 is False
    assert "FF_V2_NOTIFICATION_CENTER_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    for name in ("application.example.yaml",):
        config = yaml.safe_load((root / "apps/api/config" / name).read_text(encoding="utf-8"))
        assert config["feature_flags"]["notification_center_v1"] is False


def test_real_report_projection_keeps_opened_state_and_current_authorization(tmp_path):
    from app.tests.test_report_in_app_delivery import NOW, _actor, _fixture

    fixture = _fixture(tmp_path, recipients=("recipient-1",))
    fixture.authorization.allowed.add("recipient-1")
    fixture.scope.allowed.add("recipient-1")
    fixture.service.deliver_generated(run_id=fixture.run.run_id, delivered_at=NOW)
    service = NotificationCenter(
        NotificationStore(fixture.sessions), reports=fixture.service, report_control=fixture.control
    )
    current = _actor("recipient-1")
    result = service.list(current, now=NOW)
    assert len(result.items) == 1
    assert result.items[0].occurred_at == NOW
    service.store.mark_read(current.actor_id, [result.items[0].id])
    assert service.list(current, now=NOW).unread_count == 0
    assert fixture.service.list_notifications(actor=current).items[0].opened_at is None
    fixture.scope.allowed.clear()
    assert service.list(current, now=NOW).items == []


def test_unauthenticated_api_is_rejected(service, monkeypatch):
    from app.api.auth import optional_principal

    monkeypatch.setenv("FF_V2_NOTIFICATION_CENTER_V1", "true")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[center] = lambda: service
    app.dependency_overrides[optional_principal] = lambda: None
    with TestClient(app) as client:
        assert client.get("/api/notifications").status_code == 401
        assert client.get("/api/notifications/capability").status_code == 401


def test_attachment_failure_is_owner_bound_and_excludes_deleted_sessions(service):
    from app.infrastructure.persistence.tables import ChatAttachmentJobRow

    seed_message(service, "alice", "session-a")
    seed_message(service, "bob", "session-b")
    date = datetime.now(UTC).isoformat()
    with service.store.sessions.begin() as db:
        for owner, session_id in (("alice", "session-a"), ("bob", "session-b")):
            db.add(
                ChatAttachmentJobRow(
                    job_id=owner,
                    actor_id=owner,
                    session_id=session_id,
                    client_correlation_id=owner,
                    file_name="secret.docx",
                    content_type="text/plain",
                    size_bytes=1,
                    content_sha256="a" * 64,
                    status="failed",
                    stage="failed",
                    progress=60,
                    error_code="INTERNAL_ERROR",
                    created_at=date,
                    updated_at=date,
                    deadline_at=date,
                    expires_at=date,
                    revision=1,
                )
            )
    failures = [n for n in service.list(actor()).items if n.kind == "attachment"]
    assert len(failures) == 1 and failures[0].target_id == "alice"
    assert "secret" not in failures[0].model_dump_json()
    with service.store.sessions.begin() as db:
        db.delete(db.get(SessionRow, "session-a"))
    assert service.list(actor()).items == []


def test_migration_preserves_existing_rows_and_refuses_loss(tmp_path, monkeypatch):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{tmp_path / 'notifications.db'}")
    command.upgrade(config, "20261022_0059")
    engine = make_engine(config.get_main_option("sqlalchemy.url"))
    try:
        init_db(engine)  # Flag-off code still starts against the previous schema.
        monkeypatch.setenv("FF_V2_NOTIFICATION_CENTER_V1", "true")
        get_settings.cache_clear()
        with pytest.raises(RuntimeError, match="schema revision"):
            init_db(engine)
        monkeypatch.setenv("FF_V2_NOTIFICATION_CENTER_V1", "false")
        get_settings.cache_clear()
        before = set(inspect(engine).get_table_names())
        command.upgrade(config, "20261107_0060")
        assert set(inspect(engine).get_table_names()) - before == {
            "system_announcements",
            "notification_receipts",
        }
        init_db(engine)
        command.downgrade(config, "20261022_0059")
        assert set(inspect(engine).get_table_names()) == before
        command.upgrade(config, "20261107_0060")
        store = NotificationStore(make_session_factory(engine))
        store.publish(
            AnnouncementWrite(
                publication_key="migration-test-001", kind="update", title="Update", body="Details"
            ),
            actor(admin=True),
        )
        with pytest.raises(RuntimeError, match="Archive notification"):
            command.downgrade(config, "20261022_0059")
        assert len(store.announcements("2000", 10)) == 1
    finally:
        engine.dispose()
