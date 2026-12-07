from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.application.knowledge_base.knowledge_base_retention_service import (
    KnowledgeBaseRetentionError,
    KnowledgeBaseRetentionService,
)
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_authorized_knowledge_base_snapshot_source import (
    SqliteAuthorizedKnowledgeBaseSnapshotSource,
)
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_knowledge_base_retention_store import (
    SqliteKnowledgeBaseRetentionStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.sqlite_server_citation_catalog_store import (
    SqliteServerCitationCatalogStore,
)
from app.tests.test_knowledge_base_evidence_lineage import (
    _governed_document_bundle,
    _lineage as _citation_lineage,
)
from app.tests.test_sqlite_knowledge_base_version_store import _add_lineage, _lineage


@pytest.mark.parametrize("revision", ["20260909_0042", "head"])
def test_temp_sqlite_backup_restores_integrity_schema_active_release_and_citation(
    tmp_path: Path,
    revision: str,
) -> None:
    source_path = tmp_path / "source-control-plane.db"
    restored_path = tmp_path / "restored-control-plane.db"
    expected_revision = _upgrade(source_path, revision)
    source_engine = make_engine(f"sqlite:///{source_path.as_posix()}")
    source_sessions = make_session_factory(source_engine)
    SqliteKnowledgeRegistry(source_sessions).create("kb-1", "One")
    _add_lineage(SqliteKnowledgeBaseVersionStore(source_sessions), _lineage("kb-1"))
    with source_sessions.begin() as session:
        session.execute(
            text(
                "UPDATE knowledge_bases SET active_release_id='release-1', "
                "migration_state='release_v1', row_version=1 "
                "WHERE kb_id='kb-1'"
            )
        )

    catalog = EvidenceCitationCatalogBuilderV1().build_server_catalog(
        _governed_document_bundle(
            (
                _citation_lineage(
                    kb_release_id="release-1",
                    content_version_id="content-1",
                    document_index_version_id="document-index-1",
                    document_revision_id="revision-1",
                    content_hash="1" * 64,
                ),
            )
        )
    )
    SqliteServerCitationCatalogStore(source_sessions).put(catalog)
    source_engine.dispose()

    with sqlite3.connect(source_path) as source_connection:
        with sqlite3.connect(restored_path) as restored_connection:
            source_connection.backup(restored_connection)

    restored_engine = make_engine(f"sqlite:///{restored_path.as_posix()}")
    with restored_engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == expected_revision
        )
    restored_sessions = make_session_factory(restored_engine)
    active = SqliteAuthorizedKnowledgeBaseSnapshotSource(
        restored_sessions
    ).read_authorized_release_records(("kb-1",))
    replayed = SqliteServerCitationCatalogStore(restored_sessions).get(catalog.catalog_id)

    assert len(active) == 1
    assert active[0].knowledge_base.active_release_id == "release-1"
    assert active[0].release.release_id == "release-1"
    assert active[0].release.manifest_hash == _lineage("kb-1")["release"].manifest_hash
    assert replayed == catalog
    assert replayed is not None
    assert replayed.entries[0].knowledge_base_lineage is not None
    assert replayed.entries[0].knowledge_base_lineage.kb_release_id == "release-1"
    assert "knowledge_base_lineage" not in replayed.public_catalog.model_dump(mode="json")

    # Simulate a damaged backup medium bypassing the normal immutable writer.
    # The restored database still has satisfiable foreign keys, but GC must
    # recompute the canonical Release manifest and fail before planning.
    with restored_sessions.begin() as session:
        session.execute(text("DROP TRIGGER trg_kb_releases_terminal_update"))
        session.execute(
            text(
                "UPDATE knowledge_base_releases SET manifest_hash=:hash "
                "WHERE kb_id='kb-1' AND release_id='release-1'"
            ),
            {"hash": "f" * 64},
        )
    retention = KnowledgeBaseRetentionService(
        SqliteKnowledgeBaseRetentionStore(restored_sessions),
        clock=lambda: datetime(2028, 1, 1, tzinfo=UTC),
    )
    with pytest.raises(KnowledgeBaseRetentionError) as captured:
        retention.inspect(kb_id="kb-1", release_id="release-1")
    assert captured.value.code == "KNOWLEDGE_BASE_GC_RELEASE_BINDING_INVALID"


def test_backup_runbook_freezes_rpo_rto_and_defers_hard_delete_to_fenced_gate() -> None:
    repository_root = Path(__file__).resolve().parents[4]
    runbook = (repository_root / "docs/runbooks/knowledge_base_backup_recovery_v1.md").read_text(
        encoding="utf-8"
    )
    operating_guide = (repository_root / "docs/architecture/system_operating_guide.md").read_text(
        encoding="utf-8"
    )
    decision = (
        repository_root / "docs/decisions/2026-08-15-knowledge-base-release-snapshot-v1.md"
    ).read_text(encoding="utf-8")
    api_contract = (repository_root / "docs/api/knowledge_base_release_snapshot_v1.md").read_text(
        encoding="utf-8"
    )

    assert "RPO：最多丢失 24 小时" in runbook
    assert "RTO：从灾难声明到恢复受控查询流量不超过 4 小时" in runbook
    assert "默认 dry-run" in runbook
    assert "reservation/fence Gate" in runbook
    assert "未提供生产 collector" in runbook
    assert "../runbooks/knowledge_base_backup_recovery_v1.md" in operating_guide
    assert "Batch 7B 保留评估与 GC 冻结边界" in decision
    assert "`physical_deletion_performed` 冻结为 `false`" in decision
    assert "`KnowledgeBaseGcPlanV1` 与 GC 执行合同（Batch 7B）" in api_contract
    assert "`Literal[False]`" in api_contract


def _upgrade(db_path: Path, revision: str) -> str:
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    expected_revision = (
        ScriptDirectory.from_config(config).get_current_head() if revision == "head" else revision
    )
    assert expected_revision is not None
    command.upgrade(config, revision)
    return expected_revision
