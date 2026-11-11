from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text

from app.application.knowledge_base.knowledge_base_retention_service import (
    DEFAULT_REQUEST_RETENTION_WINDOW,
    KNOWLEDGE_BASE_RETENTION_PERIOD,
    KnowledgeBaseGcCollectionReceiptV1,
    KnowledgeBaseGcExecutionV1,
    KnowledgeBaseRetentionError,
    KnowledgeBaseRetentionService,
)
from app.cli.knowledge_base_gc import main as gc_main
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.observability.models import AuditRecord
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_retention_store import (
    SqliteKnowledgeBaseRetentionStore,
)
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.tables import (
    EvidenceRow,
    KnowledgeBaseActivationEventRow,
    KnowledgeBaseReleaseRow,
    OutboxRow,
    PrivateServerCitationCatalogRow,
)
from app.tests.test_sqlite_knowledge_base_version_store import (
    _add_lineage,
    _change_job,
    _lineage,
)

_NOW = datetime(2028, 8, 20, 12, tzinfo=UTC)


def test_expired_unreferenced_release_is_a_stable_layered_candidate(tmp_path: Path) -> None:
    service, sessions, _db_path = _seed(tmp_path)

    plan = service.inspect(kb_id="kb-1", release_id="release-1")
    restarted = KnowledgeBaseRetentionService(
        SqliteKnowledgeBaseRetentionStore(sessions),
        clock=lambda: _NOW + timedelta(minutes=5),
    ).inspect(kb_id="kb-1", release_id="release-1")

    assert plan.eligible is True
    assert plan.blocker_codes == ()
    assert plan.request_retention_window_seconds == 24 * 60 * 60
    assert plan.plan_hash == restarted.plan_hash
    assert {item.resource_kind for item in plan.retention_deadlines} == {
        "release",
        "content_version",
        "document_revision",
        "document_index",
        "table_fact_index",
        "profile_version",
        "profile_index",
    }
    assert tuple(item.resource_kind for item in plan.artifact_targets) == (
        "document_index",
        "table_fact_index",
    )
    assert all(
        item.retain_until >= item.baseline_at + KNOWLEDGE_BASE_RETENTION_PERIOD
        for item in plan.retention_deadlines
    )
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(OutboxRow)) == 0


def test_gc_execution_contract_cannot_claim_physical_deletion(tmp_path: Path) -> None:
    service, _sessions, _db_path = _seed(tmp_path)
    plan = service.inspect(kb_id="kb-1", release_id="release-1")

    with pytest.raises(ValidationError):
        KnowledgeBaseGcExecutionV1(
            outcome="refused",
            plan=plan,
            audit_recorded=True,
            physical_deletion_performed=True,
        )


@pytest.mark.parametrize(
    ("blocking_state", "expected_code"),
    [
        ("active", "ACTIVE_RELEASE"),
        ("unfinished_job", "UNFINISHED_CHANGE_JOB"),
        ("shared_release", "RELEASE_ARTIFACT_SHARED"),
        ("activation", "ACTIVATION_REFERENCE"),
        ("evidence", "EVIDENCE_REFERENCE"),
        ("citation", "CITATION_REFERENCE"),
    ],
)
def test_active_inflight_or_referenced_release_is_never_a_candidate(
    tmp_path: Path,
    blocking_state: str,
    expected_code: str,
) -> None:
    service, sessions, _db_path = _seed(tmp_path)
    _add_blocker(sessions, blocking_state)

    plan = service.inspect(kb_id="kb-1", release_id="release-1")

    assert plan.eligible is False
    assert expected_code in plan.blocker_codes


def test_retention_and_request_windows_are_both_fail_closed(tmp_path: Path) -> None:
    _service, sessions, _db_path = _seed(tmp_path)
    before_expiry = KnowledgeBaseRetentionService(
        SqliteKnowledgeBaseRetentionStore(sessions),
        clock=lambda: datetime(2027, 8, 1, tzinfo=UTC),
    ).inspect(kb_id="kb-1", release_id="release-1")
    long_request_window = KnowledgeBaseRetentionService(
        SqliteKnowledgeBaseRetentionStore(sessions),
        clock=lambda: datetime(2027, 8, 20, tzinfo=UTC),
        request_retention_window=timedelta(days=400),
    ).inspect(kb_id="kb-1", release_id="release-1")

    assert "RETENTION_NOT_EXPIRED" in before_expiry.blocker_codes
    assert "REQUEST_RETENTION_WINDOW_OPEN" in long_request_window.blocker_codes
    assert DEFAULT_REQUEST_RETENTION_WINDOW == timedelta(hours=24)


def test_execute_only_acknowledges_exact_targets_and_never_claims_physical_delete(
    tmp_path: Path,
) -> None:
    collector = _Collector()
    service, sessions, _db_path = _seed(tmp_path, collector=collector)
    plan = service.inspect(kb_id="kb-1", release_id="release-1")

    result = service.execute(
        kb_id="kb-1",
        release_id="release-1",
        expected_plan_hash=plan.plan_hash,
        actor_id="operator-1",
        reason="approved retention runbook ticket OPS-42",
    )
    replay = service.execute(
        kb_id="kb-1",
        release_id="release-1",
        expected_plan_hash=plan.plan_hash,
        actor_id="operator-1",
        reason="approved retention runbook ticket OPS-42",
    )

    assert result.outcome == "collector_acknowledged"
    assert replay.outcome == "already_acknowledged"
    assert result.audit_recorded is True
    assert result.physical_deletion_performed is False
    assert collector.calls == [("kb-1", "release-1", plan.plan_hash, plan.artifact_targets)]
    with sessions() as session:
        assert session.get(KnowledgeBaseReleaseRow, ("kb-1", "release-1")) is not None
        audits = session.scalars(select(OutboxRow).where(OutboxRow.kind == "release_op")).all()
        assert len(audits) == 2
        payload = audits[-1].payload_json
        assert payload["actor_id"] == "operator-1"
        assert payload["source_version"] == plan.plan_hash
        assert payload["target_count"] == 2
        assert payload["reason"] == "KNOWLEDGE_BASE_GC_COLLECTOR_ACKNOWLEDGED_NO_DELETE"
        assert payload["physical_deletion_performed"] is False
        assert payload["reason_hash"] == canonical_sha256(
            {"reason": "approved retention runbook ticket OPS-42"}
        )
        assert "OPS-42" not in str(payload)
        assert AuditRecord.model_validate(payload).query_type == "release_op"


def test_execute_never_calls_collector_for_active_release(tmp_path: Path) -> None:
    collector = _Collector()
    service, sessions, _db_path = _seed(tmp_path, collector=collector)
    _add_blocker(sessions, "active")
    blocked_plan = service.inspect(kb_id="kb-1", release_id="release-1")

    result = service.execute(
        kb_id="kb-1",
        release_id="release-1",
        expected_plan_hash=blocked_plan.plan_hash,
        actor_id="operator-1",
        reason="must remain active",
    )

    assert result.outcome == "refused"
    assert result.physical_deletion_performed is False
    assert collector.calls == []


def test_missing_or_failed_collector_is_refused_or_failed_and_never_claims_success(
    tmp_path: Path,
) -> None:
    without_collector, sessions, _db_path = _seed(tmp_path / "missing")
    plan = without_collector.inspect(kb_id="kb-1", release_id="release-1")
    refused = without_collector.execute(
        kb_id="kb-1",
        release_id="release-1",
        expected_plan_hash=plan.plan_hash,
        actor_id="operator-1",
        reason="approved maintenance",
    )
    assert refused.outcome == "refused"
    assert refused.physical_deletion_performed is False

    failing = _Collector(error=RuntimeError("sensitive filesystem path"))
    failed_service = KnowledgeBaseRetentionService(
        SqliteKnowledgeBaseRetentionStore(sessions),
        clock=lambda: _NOW,
        collector=failing,
    )
    failed = failed_service.execute(
        kb_id="kb-1",
        release_id="release-1",
        expected_plan_hash=plan.plan_hash,
        actor_id="operator-2",
        reason="second approved maintenance",
    )
    assert failed.outcome == "failed"
    assert failed.physical_deletion_performed is False
    with sessions() as session:
        payloads = [
            row.payload_json
            for row in session.scalars(
                select(OutboxRow).where(OutboxRow.kind == "release_op")
            ).all()
        ]
    assert any(
        payload["reason"] == "KNOWLEDGE_BASE_GC_COLLECTOR_UNAVAILABLE" for payload in payloads
    )
    assert any(
        payload["reason"] == "KNOWLEDGE_BASE_GC_COLLECTOR_FAILED" and payload["outcome"] == "error"
        for payload in payloads
    )
    assert "sensitive filesystem path" not in str(payloads)


def test_malicious_private_citation_shape_fails_closed_without_collector_call(
    tmp_path: Path,
) -> None:
    collector = _Collector()
    service, sessions, _db_path = _seed(tmp_path, collector=collector)
    with sessions.begin() as session:
        session.add(
            PrivateServerCitationCatalogRow(
                catalog_id="catalog-" + "d" * 24,
                schema_version="server-citation-catalog.v1",
                evidence_bundle_id="bundle-malformed",
                evidence_bundle_revision=1,
                evidence_bundle_hash="e" * 64,
                catalog_hash="f" * 64,
                created_at="2026-08-16T00:00:00+00:00",
                retain_until="2027-08-11T00:00:00+00:00",
                payload_json={"lineages": "attacker-controlled-not-a-list"},
            )
        )

    with pytest.raises(KnowledgeBaseRetentionError) as captured:
        service.inspect(kb_id="kb-1", release_id="release-1")

    assert captured.value.code == "KNOWLEDGE_BASE_GC_CITATION_LINEAGE_INVALID"
    assert collector.calls == []
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(OutboxRow)) == 0


def test_collector_receipt_target_misbinding_is_failed_and_safely_audited(
    tmp_path: Path,
) -> None:
    collector = _Collector(misbind_receipt=True)
    service, sessions, _db_path = _seed(tmp_path, collector=collector)
    plan = service.inspect(kb_id="kb-1", release_id="release-1")

    result = service.execute(
        kb_id="kb-1",
        release_id="release-1",
        expected_plan_hash=plan.plan_hash,
        actor_id="operator-1",
        reason="approved exact target collection",
    )

    assert result.outcome == "failed"
    assert result.physical_deletion_performed is False
    with sessions() as session:
        payloads = [
            row.payload_json
            for row in session.scalars(
                select(OutboxRow).where(OutboxRow.kind == "release_op")
            ).all()
        ]
    assert payloads[-1]["reason"] == "KNOWLEDGE_BASE_GC_COLLECTOR_FAILED"
    assert payloads[-1]["physical_deletion_performed"] is False
    assert all(
        payload["reason"] != "KNOWLEDGE_BASE_GC_COLLECTOR_ACKNOWLEDGED_NO_DELETE"
        for payload in payloads
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "release_manifest_hash",
        "content_manifest_hash",
        "manifest_ordinal_gap",
        "document_content_version",
        "table_manifest_hash",
    ],
)
def test_malformed_restored_release_bindings_fail_closed_before_gc(
    tmp_path: Path,
    mutation: str,
) -> None:
    collector = _Collector()
    service, sessions, _db_path = _seed(tmp_path, collector=collector)
    with sessions.begin() as session:
        if mutation == "release_manifest_hash":
            session.execute(text("DROP TRIGGER trg_kb_releases_terminal_update"))
            session.execute(
                text(
                    "UPDATE knowledge_base_releases SET manifest_hash=:hash "
                    "WHERE kb_id='kb-1' AND release_id='release-1'"
                ),
                {"hash": "f" * 64},
            )
        elif mutation == "content_manifest_hash":
            session.execute(text("DROP TRIGGER trg_kb_content_versions_terminal_update"))
            session.execute(
                text(
                    "UPDATE knowledge_base_content_versions SET manifest_hash=:hash "
                    "WHERE kb_id='kb-1' AND content_version_id='content-1'"
                ),
                {"hash": "f" * 64},
            )
        elif mutation == "manifest_ordinal_gap":
            session.execute(text("DROP TRIGGER trg_kb_manifest_items_terminal_update"))
            session.execute(
                text(
                    "UPDATE knowledge_base_content_manifest_items SET ordinal=7 "
                    "WHERE kb_id='kb-1' AND content_version_id='content-1'"
                )
            )
        elif mutation == "document_content_version":
            session.execute(text("DROP TRIGGER trg_index_versions_release_terminal_update"))
            session.execute(
                text(
                    "UPDATE index_versions SET content_version_id='content-2' "
                    "WHERE kb_id='kb-1' AND index_id='document-index-1'"
                )
            )
        else:
            session.execute(text("DROP TRIGGER trg_kb_table_fact_indexes_terminal_update"))
            session.execute(
                text(
                    "UPDATE knowledge_base_table_fact_index_versions "
                    "SET content_manifest_hash=:hash "
                    "WHERE kb_id='kb-1' AND table_fact_index_version_id='table-index-1'"
                ),
                {"hash": "f" * 64},
            )

    with pytest.raises(KnowledgeBaseRetentionError) as captured:
        service.inspect(kb_id="kb-1", release_id="release-1")

    assert captured.value.code == "KNOWLEDGE_BASE_GC_RELEASE_BINDING_INVALID"
    assert collector.calls == []


def test_execute_revalidates_and_audits_stale_or_wrong_plan_without_marking(
    tmp_path: Path,
) -> None:
    service, sessions, _db_path = _seed(tmp_path)
    plan = service.inspect(kb_id="kb-1", release_id="release-1")
    _add_blocker(sessions, "active")

    result = service.execute(
        kb_id="kb-1",
        release_id="release-1",
        expected_plan_hash=plan.plan_hash,
        actor_id="operator-1",
        reason="scheduled maintenance",
    )

    assert result.outcome == "refused"
    assert result.audit_recorded is True
    assert result.physical_deletion_performed is False
    assert "ACTIVE_RELEASE" in result.plan.blocker_codes
    with sessions() as session:
        audit = session.scalar(select(OutboxRow).where(OutboxRow.kind == "release_op"))
        assert audit.payload_json["outcome"] == "denied"
        assert audit.payload_json["reason"] == "KNOWLEDGE_BASE_GC_PLAN_CONFLICT"


def test_cli_requires_explicit_database_and_defaults_to_zero_write_dry_run(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _service, sessions, db_path = _seed(tmp_path)

    assert (
        gc_main(
            [
                "--database-url",
                f"sqlite:///{db_path.as_posix()}",
                "--kb-id",
                "kb-1",
                "--release-id",
                "release-1",
            ]
        )
        == 0
    )

    output = capsys.readouterr().out
    assert '"mode": "dry_run"' in output
    assert '"physical_deletion_performed": false' in output
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(OutboxRow)) == 0
    with pytest.raises(SystemExit):
        gc_main(["--kb-id", "kb-1", "--release-id", "release-1"])


def test_cli_execute_without_server_collector_returns_typed_audited_refusal(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.cli.knowledge_base_gc as gc_module

    service, sessions, db_path = _seed(tmp_path)
    plan = service.inspect(kb_id="kb-1", release_id="release-1")
    monkeypatch.setattr(
        gc_module,
        "_service",
        lambda _database_url, *, request_retention_hours: service,
    )

    assert (
        gc_module.main(
            [
                "--database-url",
                f"sqlite:///{db_path.as_posix()}",
                "--kb-id",
                "kb-1",
                "--release-id",
                "release-1",
                "--execute",
                "--expected-plan-hash",
                plan.plan_hash,
                "--actor-id",
                "operator-1",
                "--reason",
                "approved maintenance",
            ]
        )
        == 2
    )
    output = capsys.readouterr().out
    assert '"mode": "execute"' in output
    assert '"outcome": "refused"' in output
    assert '"physical_deletion_performed": false' in output
    with sessions() as session:
        audit = session.scalar(select(OutboxRow).where(OutboxRow.kind == "release_op"))
        assert audit.payload_json["reason"] == "KNOWLEDGE_BASE_GC_COLLECTOR_UNAVAILABLE"
        assert audit.payload_json["outcome"] == "denied"


def _seed(
    tmp_path: Path,
    *,
    collector: object | None = None,
) -> tuple[KnowledgeBaseRetentionService, object, Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "knowledge-base-retention.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    version_store = SqliteKnowledgeBaseVersionStore(sessions)
    lineage = _lineage("kb-1")
    _add_lineage(version_store, lineage)
    content_two = lineage["content"].model_copy(
        update={"content_version_id": "content-2", "version": 2}
    )
    version_store.add_content_version("kb-1", content_two)
    return (
        KnowledgeBaseRetentionService(
            SqliteKnowledgeBaseRetentionStore(sessions),
            clock=lambda: _NOW,
            collector=collector,
        ),
        sessions,
        db_path,
    )


class _Collector:
    def __init__(
        self,
        *,
        error: Exception | None = None,
        misbind_receipt: bool = False,
    ) -> None:
        self.error = error
        self.misbind_receipt = misbind_receipt
        self.calls: list[tuple[str, str, str, tuple[object, ...]]] = []

    def collect(
        self,
        *,
        kb_id: str,
        release_id: str,
        plan_hash: str,
        artifact_targets: tuple[object, ...],
    ) -> KnowledgeBaseGcCollectionReceiptV1:
        self.calls.append((kb_id, release_id, plan_hash, artifact_targets))
        if self.error is not None:
            raise self.error
        return KnowledgeBaseGcCollectionReceiptV1(
            collector_id="fake-retention-collector",
            plan_hash=plan_hash,
            artifact_targets=(artifact_targets[:-1] if self.misbind_receipt else artifact_targets),
            physical_deletion_performed=False,
        )


def _add_blocker(sessions: object, blocking_state: str) -> None:
    if blocking_state == "active":
        with sessions.begin() as session:
            session.execute(
                text(
                    "UPDATE knowledge_bases SET active_release_id='release-1', "
                    "migration_state='release_v1' WHERE kb_id='kb-1'"
                )
            )
        return
    if blocking_state == "unfinished_job":
        from app.infrastructure.persistence.sqlite_knowledge_base_change_store import (
            SqliteKnowledgeBaseChangeStore,
        )

        SqliteKnowledgeBaseChangeStore(sessions).create(
            "kb-1", _change_job("kb-1", "change-1", "idem-1")
        )
        return
    if blocking_state == "shared_release":
        store = SqliteKnowledgeBaseVersionStore(sessions)
        release = store.get_release("kb-1", "release-1")
        assert release is not None
        store.add_release(
            "kb-1",
            release.model_copy(update={"release_id": "release-2", "release_number": 2}),
        )
        return
    with sessions.begin() as session:
        if blocking_state == "activation":
            session.add(
                KnowledgeBaseActivationEventRow(
                    kb_id="kb-1",
                    activation_event_id="activation-1",
                    schema_version="knowledge-base-activation-event.v1",
                    action="activate",
                    previous_release_id=None,
                    release_id="release-1",
                    expected_row_version=0,
                    resulting_row_version=1,
                    actor_id="operator-1",
                    reason="approved",
                    occurred_at="2026-08-16T00:00:00+00:00",
                    retain_until="2027-08-11T00:00:00+00:00",
                )
            )
        elif blocking_state == "evidence":
            session.add(
                EvidenceRow(
                    request_id="request-1",
                    release_id="release-1",
                    kb_id="kb-1",
                    items_json=[],
                    created_at="2026-08-16T00:00:00+00:00",
                )
            )
        elif blocking_state == "citation":
            session.add(
                PrivateServerCitationCatalogRow(
                    catalog_id="catalog-" + "a" * 24,
                    schema_version="server-citation-catalog.v1",
                    evidence_bundle_id="bundle-1",
                    evidence_bundle_revision=1,
                    evidence_bundle_hash="b" * 64,
                    catalog_hash="c" * 64,
                    created_at="2026-08-16T00:00:00+00:00",
                    retain_until="2027-08-11T00:00:00+00:00",
                    payload_json={
                        "lineages": [
                            {
                                "evidence_id": "evidence-1",
                                "knowledge_base_lineage": {
                                    "kb_id": "kb-1",
                                    "kb_release_id": "release-1",
                                },
                            }
                        ]
                    },
                )
            )
        else:
            raise AssertionError(blocking_state)
