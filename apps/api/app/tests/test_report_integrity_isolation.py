from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.reports import (
    REPORT_INTEGRITY_ERROR_CODE,
    REPORT_INTEGRITY_ERROR_MESSAGE,
    REPORT_INTEGRITY_FAILURE_COUNT_HEADER,
    require_report_export,
    require_report_read,
)
from app.application.bootstrap.container import get_container
from app.application.reporting.report_service import ReportService
from app.domain.identity.models import UserRole
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.integrity import ReportSnapshotIntegrityError
from app.domain.reporting.snapshot_v3 import HistoricalReportSnapshotV3AuthorizationV1
from app.infrastructure.observability.outbox import SqliteOutboxStore
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.persistence.tables import OutboxRow, ReportSnapshotRow
from app.main import create_app
from app.tests._report_export_fixtures import (
    report_authorization,
    report_principal,
    sample_snapshot,
)
from app.tests.test_report_snapshot_contract_v3 import _freeze_v3
from app.tests.test_report_snapshot_v4_projection import _v4


class _AllowCurrentReportScope:
    def is_currently_authorized(self, *, actor, snapshot, action: str) -> bool:
        return actor.actor_id == snapshot.creator_provenance.actor_ref


def test_historical_v3_uses_explicit_read_only_validator(tmp_path) -> None:
    store, sessions, _ = _store_context(tmp_path)
    current = _freeze_v3()
    store.save_snapshot(current)
    payload = current.model_dump(mode="json", round_trip=True)
    authorization = payload["creator_provenance"]["authorization_ref"]
    authorization.pop("authorization_revision")
    authorization.pop("authorization_revalidate_at")
    payload["content_hash"] = canonical_sha256(
        {
            key: value
            for key, value in payload.items()
            if key not in {"schema_version", "content_hash"}
        }
    )
    with sessions.begin() as session:
        row = session.get(ReportSnapshotRow, current.report_snapshot_id)
        row.snapshot_payload_json = payload
        row.content_hash = payload["content_hash"]

    restored = store.get_snapshot(current.report_snapshot_id)

    assert isinstance(restored, HistoricalReportSnapshotV3AuthorizationV1)
    assert restored.content_hash == payload["content_hash"]
    with pytest.raises(ValueError, match="read-only"):
        store.save_snapshot(restored)


@pytest.mark.parametrize("fault", [None, "nested_reference", "nested_content", "outer_reference"])
def test_pre_summary_nested_v3_preserves_hashes_and_still_rejects_tampering(tmp_path, fault):
    from app.tests.test_answer_view_model_contract_v2 import _pre_summary_payload

    store, sessions, outbox = _store_context(tmp_path)
    current = _freeze_v3()
    store.save_snapshot(current)
    payload = current.model_dump(mode="json", round_trip=True)
    authorization = payload["creator_provenance"]["authorization_ref"]
    authorization.pop("authorization_revision")
    authorization.pop("authorization_revalidate_at")
    for base, ref, original in zip(
        payload["base_snapshots"],
        payload["base_snapshot_refs"],
        current.base_snapshots,
        strict=True,
    ):
        base["answer_view"] = _pre_summary_payload(original.answer_view)
        base["answer_view_ref"]["artifact_hash"] = base["answer_view"]["content_hash"]
        base["content_hash"] = canonical_sha256(
            {
                key: value
                for key, value in base.items()
                if key not in {"schema_version", "content_hash"}
            }
        )
        ref["artifact_hash"] = base["content_hash"]
    if fault == "nested_reference":
        payload["base_snapshots"][0]["answer_view_ref"]["artifact_hash"] = "0" * 64
    elif fault == "nested_content":
        payload["base_snapshots"][0]["answer_view"]["blocks"][0]["label"] = "合成篡改"
    elif fault == "outer_reference":
        payload["base_snapshot_refs"][0]["artifact_hash"] = "0" * 64
    payload["content_hash"] = canonical_sha256(
        {
            key: value
            for key, value in payload.items()
            if key not in {"schema_version", "content_hash"}
        }
    )
    with sessions.begin() as session:
        row = session.get(ReportSnapshotRow, current.report_snapshot_id)
        row.snapshot_payload_json = payload
        row.content_hash = payload["content_hash"]
    if fault is not None:
        with pytest.raises(ReportSnapshotIntegrityError):
            store.get_snapshot(current.report_snapshot_id)
        return

    restored = store.get_snapshot(current.report_snapshot_id)
    assert isinstance(restored, HistoricalReportSnapshotV3AuthorizationV1)
    assert restored.model_dump(mode="json", round_trip=True) == payload
    actor = report_authorization(report_principal(current.creator_provenance.actor_ref))
    app = _authorized_app(
        SimpleNamespace(
            report_service=ReportService(store),
            state_sessions=sessions,
            outbox=outbox,
            release_id="release-test",
            report_export_dir=tmp_path / "exports",
        ),
        actor,
    )
    with TestClient(app) as client:
        listed = client.get("/api/reports")
        preview = client.get(f"/api/reports/{current.report_snapshot_id}/preview.html")
    assert listed.status_code == preview.status_code == 200
    assert REPORT_INTEGRITY_FAILURE_COUNT_HEADER not in listed.headers
    with sessions() as session:
        row = session.get(ReportSnapshotRow, current.report_snapshot_id)
        assert row.snapshot_payload_json == payload and row.content_hash == payload["content_hash"]


def test_current_v3_list_returns_200(tmp_path) -> None:
    store, sessions, outbox = _store_context(tmp_path)
    current = _freeze_v3()
    store.save_snapshot(current)
    container = SimpleNamespace(
        report_service=ReportService(store),
        state_sessions=sessions,
        outbox=outbox,
        release_id="release-test",
        report_export_dir=tmp_path / "exports",
    )
    actor = report_authorization(report_principal(current.creator_provenance.actor_ref))
    app = _authorized_app(container, actor)

    with TestClient(app) as client:
        response = client.get("/api/reports")

    assert response.status_code == 200
    assert response.json()[0]["report_snapshot_id"] == current.report_snapshot_id
    assert response.json()[0]["content_hash"] == current.content_hash


def test_v4_detail_and_list_use_the_versioned_api_union(tmp_path) -> None:
    store, sessions, outbox = _store_context(tmp_path)
    snapshot, *_ = _v4()
    report_service = ReportService(store)
    stored = report_service.save_snapshot_v4(
        snapshot,
        canonical_html=b"<html>canonical</html>",
        template_id="sales-analysis-v1",
        template_version="1",
        renderer_version="renderer-v1",
    ).snapshot
    container = SimpleNamespace(
        report_service=report_service,
        state_sessions=sessions,
        outbox=outbox,
        release_id="release-test",
        report_export_dir=tmp_path / "exports",
        report_artifact_scope_revalidator=_AllowCurrentReportScope(),
    )
    actor = report_authorization(report_principal(stored.creator_provenance.actor_ref))
    app = _authorized_app(container, actor)

    with TestClient(app) as client:
        listed = client.get("/api/reports")
        detail = client.get(f"/api/reports/{stored.report_snapshot_id}")

    assert listed.status_code == 200
    assert listed.json()[0]["schema_version"] == "report-snapshot-summary.v4"
    assert detail.status_code == 200
    assert detail.json()["schema_version"] == "report-snapshot-summary.v4"
    assert detail.json()["report_snapshot_id"] == stored.report_snapshot_id
    assert "content_hash" not in detail.json()


def test_historical_v3_remains_listable_viewable_previewable_and_exportable(tmp_path) -> None:
    store, sessions, outbox = _store_context(tmp_path)
    current = _freeze_v3()
    store.save_snapshot(current)
    payload = current.model_dump(mode="json", round_trip=True)
    authorization = payload["creator_provenance"]["authorization_ref"]
    authorization.pop("authorization_revision")
    authorization.pop("authorization_revalidate_at")
    payload["content_hash"] = canonical_sha256(
        {
            key: value
            for key, value in payload.items()
            if key not in {"schema_version", "content_hash"}
        }
    )
    with sessions.begin() as session:
        row = session.get(ReportSnapshotRow, current.report_snapshot_id)
        row.snapshot_payload_json = payload
        row.content_hash = payload["content_hash"]

    container = SimpleNamespace(
        report_service=ReportService(store),
        state_sessions=sessions,
        outbox=outbox,
        release_id="release-test",
        report_export_dir=tmp_path / "exports",
    )
    actor_id = current.creator_provenance.actor_ref
    actor = report_authorization(report_principal(actor_id))
    app = _authorized_app(container, actor)

    with TestClient(app) as client:
        listed = client.get("/api/reports")
        detail = client.get(f"/api/reports/{current.report_snapshot_id}")
        preview = client.get(f"/api/reports/{current.report_snapshot_id}/preview")
        exported = client.post(
            f"/api/reports/{current.report_snapshot_id}/export",
            json={"format": "csv"},
        )

    assert listed.status_code == 200
    assert [item["report_snapshot_id"] for item in listed.json()] == [current.report_snapshot_id]
    assert detail.status_code == 200
    assert detail.json()["content_hash"] == payload["content_hash"]
    assert preview.status_code == 200
    assert exported.status_code == 200


def test_mixed_valid_and_invalid_rows_are_isolated_by_store(tmp_path) -> None:
    store, sessions, _ = _store_context(tmp_path)
    valid = sample_snapshot().model_copy(update={"report_id": "report-valid"})
    invalid = sample_snapshot().model_copy(update={"report_id": "report-invalid"})
    store.save_snapshot(valid)
    store.save_snapshot(invalid)
    with sessions.begin() as session:
        session.get(ReportSnapshotRow, invalid.report_id).narrative = "mutated-after-freeze"

    results = store.list_snapshot_results(report_ids=(valid.report_id, invalid.report_id))

    assert [item.snapshot.report_id for item in results if item.snapshot is not None] == [
        valid.report_id
    ]
    failure = next(item.failure for item in results if item.failure is not None)
    assert failure.reason_code == "IMMUTABLE_FIELD_MUTATED"
    assert [item.report_id for item in store.list_snapshots()] == [valid.report_id]


def test_unknown_schema_is_quarantined_without_payload_disclosure(tmp_path) -> None:
    store, sessions, _ = _store_context(tmp_path)
    snapshot = sample_snapshot().model_copy(update={"report_id": "report-unknown-schema"})
    store.save_snapshot(snapshot)
    with sessions.begin() as session:
        session.get(ReportSnapshotRow, snapshot.report_id).schema_version = "report-snapshot.v99"

    result = store.list_snapshot_results(report_ids=(snapshot.report_id,))[0]

    assert result.snapshot is None
    assert result.failure is not None
    assert result.failure.reason_code == "UNKNOWN_INTEGRITY_FAILURE"
    assert "mutated" not in str(result.failure)


def test_report_list_stays_array_and_admin_gets_safe_failure_count(tmp_path) -> None:
    container, valid, invalid, _, _ = _api_context(tmp_path)
    actor = report_authorization(report_principal("administrator", UserRole.ADMIN))
    app = _authorized_app(container, actor)

    with TestClient(app) as client:
        response = client.get("/api/reports")

    assert response.status_code == 200
    assert isinstance(response.json(), list)
    assert [item["report_id"] for item in response.json()] == [valid.report_id]
    assert invalid.report_id not in response.text
    assert response.headers[REPORT_INTEGRITY_FAILURE_COUNT_HEADER] == "1"


def test_ordinary_owner_gets_valid_rows_without_integrity_header(tmp_path) -> None:
    container, valid, _, _, _ = _api_context(tmp_path)
    actor = report_authorization(report_principal("owner"))
    app = _authorized_app(container, actor)

    with TestClient(app) as client:
        response = client.get("/api/reports")

    assert response.status_code == 200
    assert [item["report_id"] for item in response.json()] == [valid.report_id]
    assert REPORT_INTEGRITY_FAILURE_COUNT_HEADER not in response.headers


def test_invalid_detail_preview_html_and_all_export_surfaces_return_safe_409(tmp_path) -> None:
    container, _, invalid, _, _ = _api_context(tmp_path)
    actor = report_authorization(report_principal("owner"))
    app = _authorized_app(container, actor)
    paths = [
        ("get", f"/api/reports/{invalid.report_id}"),
        ("get", f"/api/reports/{invalid.report_id}/preview"),
        ("get", f"/api/reports/{invalid.report_id}/preview.html"),
        ("get", f"/api/reports/{invalid.report_id}/export/artifact-1"),
        ("get", f"/api/reports/{invalid.report_id}/export/artifact-1/download"),
    ]
    for export_format in ("html", "pdf", "xlsx", "csv"):
        paths.append(("post", f"/api/reports/{invalid.report_id}/export?format={export_format}"))

    with TestClient(app) as client:
        responses = []
        for method, path in paths:
            if method == "post":
                export_format = path.rsplit("=", 1)[-1]
                path = path.split("?", 1)[0]
                responses.append(client.post(path, json={"format": export_format}))
            else:
                responses.append(client.get(path))

    for response in responses:
        assert response.status_code == 409
        assert response.json()["detail"] == {
            "code": REPORT_INTEGRITY_ERROR_CODE,
            "message": REPORT_INTEGRITY_ERROR_MESSAGE,
        }
        body = response.text.lower()
        for forbidden in (
            "content_hash",
            "recomputed",
            "traceback",
            "sqlite",
            "mutated-after-freeze",
        ):
            assert forbidden not in body


def test_ownership_is_checked_before_integrity(tmp_path) -> None:
    container, _, invalid, _, _ = _api_context(tmp_path)
    actor = report_authorization(report_principal("other-analyst"))
    app = _authorized_app(container, actor)

    with TestClient(app) as client:
        response = client.get(f"/api/reports/{invalid.report_id}")

    assert response.status_code == 403
    assert REPORT_INTEGRITY_ERROR_CODE not in response.text


def test_unknown_report_remains_404_after_authorization(tmp_path) -> None:
    container, _, _, _, _ = _api_context(tmp_path)
    actor = report_authorization(report_principal("owner"))
    app = _authorized_app(container, actor)

    with TestClient(app) as client:
        response = client.get("/api/reports/report-missing")

    assert response.status_code == 404


def test_integrity_audit_event_is_deduplicated(tmp_path) -> None:
    container, _, invalid, sessions, _ = _api_context(tmp_path)
    actor = report_authorization(report_principal("administrator", UserRole.ADMIN))
    app = _authorized_app(container, actor)

    with TestClient(app) as client:
        client.get("/api/reports")
        client.get("/api/reports")
        client.get(f"/api/reports/{invalid.report_id}")

    with sessions() as session:
        rows = session.scalars(select(OutboxRow).where(OutboxRow.kind == "audit")).all()
    integrity = [
        row.payload_json
        for row in rows
        if row.payload_json.get("query_type") == "report_snapshot_integrity_failed"
    ]
    assert len(integrity) == 1
    assert integrity[0]["query_id"] == invalid.report_id
    assert integrity[0]["reason"] == "IMMUTABLE_FIELD_MUTATED"
    assert "content_hash" not in integrity[0]


def test_report_routes_fail_closed_without_login(tmp_path) -> None:
    container, _, _, _, _ = _api_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container

    with TestClient(app) as client:
        assert client.get("/api/reports").status_code == 401
        assert client.get("/api/reports/report-valid").status_code == 401
        assert (
            client.post("/api/reports/report-valid/export", json={"format": "csv"}).status_code
            == 401
        )


def test_report_routes_preserve_capability_denial(tmp_path) -> None:
    container, _, _, _, _ = _api_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container

    def denied() -> None:
        raise HTTPException(status_code=403, detail="capability denied")

    app.dependency_overrides[require_report_read] = denied
    app.dependency_overrides[require_report_export] = denied
    with TestClient(app) as client:
        assert client.get("/api/reports").status_code == 403
        assert (
            client.post("/api/reports/report-valid/export", json={"format": "csv"}).status_code
            == 403
        )


def test_canonical_hash_is_stable_for_unicode_timezone_null_decimal_and_key_order() -> None:
    from datetime import datetime, timezone
    from decimal import Decimal

    left = {
        "unicode": "聚丙烯",
        "decimal": "123.4500",
        "timestamp": "2026-08-31T00:00:00Z",
        "nullable": None,
        "ordered": ["a", "b"],
    }
    right = {
        "ordered": ["a", "b"],
        "nullable": None,
        "timestamp": datetime(2026, 8, 31, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z"),
        "decimal": format(Decimal("123.4500"), "f"),
        "unicode": "聚丙烯",
    }

    assert canonical_sha256(left) == canonical_sha256(right)
    assert canonical_sha256({**right, "ordered": ["b", "a"]}) != canonical_sha256(left)


def _store_context(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'report-integrity.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    return SqliteReportStore(sessions), sessions, SqliteOutboxStore(sessions)


def _api_context(tmp_path):
    store, sessions, outbox = _store_context(tmp_path)
    valid = sample_snapshot().model_copy(update={"report_id": "report-valid"})
    invalid = sample_snapshot().model_copy(
        update={
            "report_id": "report-invalid",
            "created_at": sample_snapshot().created_at + timedelta(seconds=1),
        }
    )
    store.save_snapshot(valid)
    store.save_snapshot(invalid)
    with sessions.begin() as session:
        session.get(ReportSnapshotRow, invalid.report_id).narrative = "mutated-after-freeze"
    container = SimpleNamespace(
        report_service=ReportService(store),
        state_sessions=sessions,
        outbox=outbox,
        release_id="release-test",
        report_export_dir=tmp_path / "exports",
    )
    return container, valid, invalid, sessions, outbox


def _authorized_app(container, actor):
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_report_read] = lambda: actor
    app.dependency_overrides[require_report_export] = lambda: actor
    return app
