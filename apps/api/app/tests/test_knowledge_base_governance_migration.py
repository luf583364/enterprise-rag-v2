from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.infrastructure.persistence.db import make_engine


_REVISION = "20260819_0028"
_UNCHANGED_TABLES = (
    "ingestion_jobs",
    "vector_records",
    "index_versions",
    "knowledge_base_documents",
    "document_revisions",
    "knowledge_base_content_versions",
    "knowledge_base_releases",
)


def test_0028_adds_governance_and_grants_without_touching_derived_or_release_data(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "governance.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "20260819_0027")
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.begin() as connection:
        for kb_id, status in (
            ("policy-v2", "active"),
            ("smoke", "deleted"),
            ("word", "deleted"),
            ("deleted-other", "deleted"),
        ):
            connection.execute(
                text(
                    "INSERT INTO knowledge_bases "
                    "(kb_id, name, collection_name, status, created_at, updated_at, "
                    "active_release_id, row_version, emergency_disabled, migration_state) "
                    "VALUES (:kb_id, :kb_id, :collection, :status, :now, :now, NULL, 0, 0, "
                    "'legacy')"
                ),
                {
                    "kb_id": kb_id,
                    "collection": f"kb_{kb_id}",
                    "status": status,
                    "now": "2026-08-19T00:00:00Z",
                },
            )
        connection.execute(
            text(
                "INSERT INTO vector_records "
                "(collection, record_id, file_id, text, metadata_json, embedding_json) "
                "VALUES ('legacy', 'vector-1', 'file-1', 'kept', '{}', NULL)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO index_versions "
                "(index_id, kb_id, version, collection, status, embedding_fingerprint, "
                "chunk_count, validation_json, created_at, activated_at, schema_version) "
                "VALUES ('legacy-index', 'policy-v2', 1, 'kb_policy-v2_v1', 'active', '', "
                "1, NULL, :now, :now, 'legacy-index-version.v0')"
            ),
            {"now": "2026-08-19T00:00:00Z"},
        )
        before = {
            table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
            for table in _UNCHANGED_TABLES
        }

    command.upgrade(cfg, _REVISION)

    inspector = inspect(engine)
    assert {
        "owner_department_id",
        "classification_status",
        "governance_revision",
    } <= {column["name"] for column in inspector.get_columns("knowledge_bases")}
    assert "knowledge_base_access_grants" in inspector.get_table_names()
    with engine.connect() as connection:
        states = dict(
            connection.execute(
                text("SELECT kb_id, classification_status FROM knowledge_bases")
            ).all()
        )
        after = {
            table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
            for table in _UNCHANGED_TABLES
        }
        assert states == {
            "policy-v2": "PENDING",
            "smoke": "EXCLUDED",
            "word": "EXCLUDED",
            "deleted-other": "PENDING",
        }
        assert (
            connection.execute(
                text("SELECT count(*) FROM knowledge_base_access_grants")
            ).scalar_one()
            == 0
        )
        assert before == after
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _REVISION
        )


def test_0028_database_constraints_reject_confirmed_without_owner_and_invalid_enums(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "governance-constraints.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, _REVISION)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO knowledge_bases "
                "(kb_id, name, collection_name, status, created_at, updated_at, "
                "active_release_id, row_version, emergency_disabled, migration_state) "
                "VALUES ('kb-1', 'One', 'kb_1', 'active', :now, :now, NULL, 0, 0, 'legacy')"
            ),
            {"now": "2026-08-19T00:00:00Z"},
        )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE knowledge_bases SET classification_status='CONFIRMED' "
                    "WHERE kb_id='kb-1'"
                )
            )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE knowledge_bases SET classification_status='UNKNOWN' WHERE kb_id='kb-1'"
                )
            )


def _alembic_config(db_path: Path) -> Config:
    cfg = Config()
    script_location = Path(__file__).resolve().parents[2] / "alembic"
    cfg.set_main_option("script_location", str(script_location))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return cfg
