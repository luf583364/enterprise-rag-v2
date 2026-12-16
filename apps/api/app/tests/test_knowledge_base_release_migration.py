from __future__ import annotations

import warnings
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError, SAWarning

from app.infrastructure.persistence.db import (
    init_db,
    make_engine,
    make_session_factory,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry


_RELEASE_TABLES = {
    "knowledge_base_documents",
    "document_revisions",
    "knowledge_base_content_versions",
    "knowledge_base_content_manifest_items",
    "knowledge_base_table_fact_index_versions",
    "knowledge_base_profile_drafts",
    "knowledge_base_profile_versions",
    "knowledge_base_profile_index_versions",
    "knowledge_base_profile_index_members",
    "knowledge_base_releases",
    "knowledge_base_change_jobs",
    "knowledge_base_activation_events",
}


def test_empty_database_upgrade_creates_release_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "empty.db"
    cfg = _alembic_config(db_path)

    command.upgrade(cfg, "head")

    inspector = inspect(make_engine(f"sqlite:///{db_path}"))
    assert _release_tables(inspector) == _RELEASE_TABLES
    assert "release_business_date_reviews" in inspector.get_table_names()
    assert {
        "trg_release_business_date_reviews_no_update",
        "trg_release_business_date_reviews_no_delete",
    } <= _trigger_names(make_engine(f"sqlite:///{db_path}"))
    assert {
        "active_release_id",
        "row_version",
        "emergency_disabled",
        "migration_state",
        "updated_at",
    } <= _columns(inspector, "knowledge_bases")
    assert {
        "schema_version",
        "content_version_id",
        "content_manifest_hash",
        "artifact_hash",
        "ready_at",
        "retain_until",
        "failure_code",
    } <= _columns(inspector, "index_versions")
    index_id = next(
        column for column in inspector.get_columns("index_versions") if column["name"] == "index_id"
    )
    assert index_id["type"].length == 256
    assert _alembic_version(db_path) == ScriptDirectory.from_config(cfg).get_current_head()


def test_purge_migration_preserves_archived_ids_and_refuses_unsafe_downgrade(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "archive.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "20261209_0062")
    engine = make_engine(f"sqlite:///{db_path}")
    registry = SqliteKnowledgeRegistry(make_session_factory(engine))
    registry.create("reserved", "Reserved")
    assert registry.delete("reserved")
    command.upgrade(cfg, "head")
    assert "knowledge_base_purges" in inspect(engine).get_table_names()
    with pytest.raises(RuntimeError, match="reserved knowledge base IDs"):
        command.downgrade(cfg, "20261209_0062")
    assert registry.archived()[0][0].kb_id == "reserved"
    assert "knowledge_base_purges" in inspect(engine).get_table_names()
    engine.dispose()


def test_existing_0021_upgrade_preserves_legacy_rows_without_baseline(tmp_path: Path) -> None:
    db_path = tmp_path / "from-0021.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "20260725_0021")
    engine = make_engine(f"sqlite:///{db_path}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO knowledge_bases "
                "(kb_id, name, collection_name, status, created_at, owner_actor_id, "
                "owner_display_name) VALUES "
                "('legacy-kb', 'Legacy', 'kb_legacy', 'active', '2026-08-15T00:00:00Z', "
                "NULL, NULL)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO index_versions "
                "(index_id, kb_id, version, collection, status, embedding_fingerprint, "
                "chunk_count, validation_json, created_at, activated_at) VALUES "
                "('legacy-index', 'legacy-kb', 1, 'kb_legacy_v1', 'active', '', 7, NULL, "
                "'2026-08-15T00:00:00Z', '2026-08-15T00:01:00Z')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO table_facts "
                "(fact_id, kb_id, file_id, company, product_model, fact_json) VALUES "
                "('orphan-fact', 'missing-kb', 'missing-file', NULL, NULL, '{}')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO vector_records "
                "(collection, record_id, file_id, text, metadata_json, embedding_json) VALUES "
                "('legacy', 'orphan-vector', 'missing-file', 'legacy text', '{}', NULL)"
            )
        )

    command.upgrade(cfg, "head")

    with engine.connect() as connection:
        kb = connection.execute(
            text(
                "SELECT migration_state, active_release_id, row_version, updated_at "
                "FROM knowledge_bases WHERE kb_id='legacy-kb'"
            )
        ).one()
        old_index = connection.execute(
            text(
                "SELECT schema_version, collection, status "
                "FROM index_versions WHERE index_id='legacy-index'"
            )
        ).one()
        release_count = connection.execute(text("SELECT count(*) FROM knowledge_base_releases"))
        assert kb == ("legacy", None, 0, "2026-08-15T00:00:00Z")
        assert old_index == ("legacy-index-version.v0", "kb_legacy_v1", "active")
        assert release_count.scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM table_facts")).scalar_one() == 1
        assert connection.execute(text("SELECT count(*) FROM vector_records")).scalar_one() == 1
    inspector = inspect(engine)
    assert inspector.get_foreign_keys("table_facts") == []
    assert inspector.get_foreign_keys("vector_records") == []


def test_create_all_stamp_0021_upgrade_adds_missing_integrity_triggers(tmp_path: Path) -> None:
    db_path = tmp_path / "create-all.db"
    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    cfg = _alembic_config(db_path)
    command.stamp(cfg, "20260725_0021")

    command.upgrade(cfg, "20260815_0024")

    trigger_names = _trigger_names(engine)
    assert {
        "trg_entity_registry_releases_immutable_update",
        "trg_entity_registry_releases_immutable_delete",
    } <= trigger_names
    assert _alembic_version(db_path) == "20260815_0024"


def test_head_downgrade_to_0024_and_upgrade_round_trip(tmp_path: Path) -> None:
    db_path = tmp_path / "round-trip.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "head")

    command.downgrade(cfg, "20260815_0024")

    inspector = inspect(make_engine(f"sqlite:///{db_path}"))
    assert not (_release_tables(inspector) & _RELEASE_TABLES)
    assert "active_release_id" not in _columns(inspector, "knowledge_bases")
    assert "schema_version" not in _columns(inspector, "index_versions")
    assert _alembic_version(db_path) == "20260815_0024"

    command.upgrade(cfg, "head")
    assert _release_tables(inspect(make_engine(f"sqlite:///{db_path}"))) == _RELEASE_TABLES
    assert _alembic_version(db_path) == ScriptDirectory.from_config(cfg).get_current_head()


def test_sparse_history_downgrade_restores_missing_index_table(tmp_path: Path) -> None:
    db_path = tmp_path / "sparse-round-trip.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "20260815_0024")
    engine = make_engine(f"sqlite:///{db_path}")
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE index_versions"))

    command.upgrade(cfg, "head")
    assert "index_versions" in inspect(engine).get_table_names()

    command.downgrade(cfg, "20260815_0024")
    assert "index_versions" not in inspect(engine).get_table_names()
    assert _alembic_version(db_path) == "20260815_0024"


def test_downgrade_refuses_to_delete_release_domain_data(tmp_path: Path) -> None:
    db_path = tmp_path / "downgrade-with-data.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "head")
    engine = make_engine(f"sqlite:///{db_path}")
    SqliteKnowledgeRegistry(make_session_factory(engine)).create("kb-retained", "Retained")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO knowledge_base_documents "
                "(kb_id, document_id, schema_version, created_at, tombstoned_at, "
                "emergency_disabled) VALUES "
                "('kb-retained', 'doc-retained', 'knowledge-base-document.v1', "
                "'2026-08-15T00:00:00+00:00', NULL, 0)"
            )
        )

    with pytest.raises(RuntimeError, match="refusing downgrade|retained"):
        command.downgrade(cfg, "20260815_0024")

    # The additive Department revision can safely roll back before the older
    # Release-domain downgrade guard refuses to remove retained lineage.
    assert _alembic_version(db_path) == "20260816_0026"
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT document_id FROM knowledge_base_documents WHERE kb_id='kb-retained'")
            ).scalar_one()
            == "doc-retained"
        )


def test_init_db_refuses_outdated_stamped_schema_without_partial_create_all(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "outdated-runtime.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "20260725_0021")
    engine = make_engine(f"sqlite:///{db_path}")
    before = set(inspect(engine).get_table_names())

    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        init_db(engine)

    after = set(inspect(engine).get_table_names())
    assert after == before
    assert "knowledge_base_releases" not in after
    assert "active_release_id" not in _columns(inspect(engine), "knowledge_bases")


def test_sqlite_foreign_keys_and_ready_content_immutability(tmp_path: Path) -> None:
    db_path = tmp_path / "integrity.db"
    command.upgrade(_alembic_config(db_path), "head")
    engine = make_engine(f"sqlite:///{db_path}")

    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1

    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO knowledge_bases "
                "(kb_id, name, collection_name, status, created_at, updated_at, "
                "owner_actor_id, owner_display_name, active_release_id, row_version, "
                "emergency_disabled, migration_state) VALUES "
                "('kb-1', 'One', 'kb_1', 'active', '2026-08-15T00:00:00Z', "
                "'2026-08-15T00:00:00Z', NULL, NULL, NULL, 0, 0, 'legacy')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO knowledge_base_content_versions "
                "(kb_id, content_version_id, schema_version, version, status, manifest_hash, "
                "created_at, retain_until, failure_code) VALUES "
                "('kb-1', 'content-1', 'knowledge-base-content-version.v1', 1, 'ready', "
                f"'{('a' * 64)}', '2026-08-15T00:00:00+00:00', "
                "'2027-08-10T00:00:00+00:00', NULL)"
            )
        )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO knowledge_base_documents "
                    "(kb_id, document_id, schema_version, created_at, tombstoned_at, "
                    "emergency_disabled) VALUES "
                    "('missing-kb', 'doc-1', 'knowledge-base-document.v1', "
                    "'2026-08-15T00:00:00+00:00', NULL, 0)"
                )
            )
    with pytest.raises(IntegrityError, match="immutable"):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE knowledge_base_content_versions SET manifest_hash=:hash "
                    "WHERE kb_id='kb-1' AND content_version_id='content-1'"
                ),
                {"hash": "b" * 64},
            )
    with pytest.raises(IntegrityError, match="immutable"):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE FROM knowledge_base_content_versions "
                    "WHERE kb_id='kb-1' AND content_version_id='content-1'"
                )
            )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO knowledge_base_table_fact_index_versions "
                    "(kb_id, table_fact_index_version_id, schema_version, "
                    "content_version_id, version, status, content_manifest_hash, "
                    "artifact_hash, fact_count, created_at, ready_at, retain_until, "
                    "failure_code) VALUES "
                    "('kb-1', 'invalid-ready-table-index', "
                    "'knowledge-base-table-fact-index-version.v1', 'content-1', 1, "
                    "'ready', :manifest_hash, NULL, 0, '2026-08-15T00:00:00+00:00', "
                    "NULL, '2027-08-10T00:00:00+00:00', NULL)"
                ),
                {"manifest_hash": "a" * 64},
            )


def test_alembic_metadata_matches_head_without_restoring_retired_runtime(tmp_path: Path) -> None:
    db_path = tmp_path / "check.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "head")

    with warnings.catch_warnings(record=True) as recorded:
        warnings.simplefilter("always")
        command.check(cfg)
    assert not [warning for warning in recorded if issubclass(warning.category, SAWarning)]


def _alembic_config(db_path: Path) -> Config:
    cfg = Config()
    script_location = Path(__file__).resolve().parents[2] / "alembic"
    cfg.set_main_option("script_location", str(script_location))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return cfg


def _release_tables(inspector: object) -> set[str]:
    table_names = set(inspector.get_table_names())
    return table_names & _RELEASE_TABLES


def _columns(inspector: object, table_name: str) -> set[str]:
    return {column["name"] for column in inspector.get_columns(table_name)}


def _alembic_version(db_path: Path) -> str:
    engine = make_engine(f"sqlite:///{db_path}")
    with engine.connect() as connection:
        return str(connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one())


def _trigger_names(engine: object) -> set[str]:
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT name FROM sqlite_master WHERE type='trigger'")
        ).scalars()
        return set(rows)
