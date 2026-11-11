from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.application.evidence.evidence_citation_catalog_v1 import (
    EvidenceCitationCatalogBuilderV1,
)
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_server_citation_catalog_store import (
    ServerCitationCatalogStoreConflict,
    SqliteServerCitationCatalogStore,
)
from app.tests.test_knowledge_base_evidence_lineage import (
    _governed_document_bundle,
    _lineage,
)


def test_private_catalog_put_is_exactly_idempotent_and_survives_restart(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "catalog.db"
    _upgrade(db_path)
    engine = make_engine(f"sqlite:///{db_path}")
    catalog = EvidenceCitationCatalogBuilderV1().build_server_catalog(
        _governed_document_bundle((_lineage(),))
    )
    store = SqliteServerCitationCatalogStore(make_session_factory(engine))

    store.put(catalog)
    store.put(catalog)

    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM private_server_citation_catalogs")
            ).scalar_one()
            == 1
        )

    restarted_engine = make_engine(f"sqlite:///{db_path}")
    restarted = SqliteServerCitationCatalogStore(make_session_factory(restarted_engine))
    assert restarted.get(catalog.catalog_id) == catalog
    assert restarted.get_for_evidence_bundle(catalog.public_catalog.evidence_bundle_ref) == catalog
    restored = restarted.get(catalog.catalog_id)
    assert restored is not None
    assert restored.entries[0].knowledge_base_lineage == _lineage()
    assert "knowledge_base_lineage" not in restored.public_catalog.model_dump(mode="json")


def test_private_catalog_rejects_same_identity_with_different_content(tmp_path: Path) -> None:
    db_path = tmp_path / "conflict.db"
    _upgrade(db_path)
    catalog = EvidenceCitationCatalogBuilderV1().build_server_catalog(
        _governed_document_bundle((_lineage(),))
    )
    store = SqliteServerCitationCatalogStore(
        make_session_factory(make_engine(f"sqlite:///{db_path}"))
    )
    store.put(catalog)

    conflicting = replace(
        catalog,
        retain_until=catalog.retain_until.replace(year=catalog.retain_until.year + 1),
    )
    assert conflicting.catalog_id == catalog.catalog_id
    assert conflicting.catalog_hash != catalog.catalog_hash
    with pytest.raises(ServerCitationCatalogStoreConflict, match="conflict"):
        store.put(conflicting)


def test_database_triggers_reject_private_catalog_update_and_delete(tmp_path: Path) -> None:
    db_path = tmp_path / "immutable.db"
    _upgrade(db_path)
    engine = make_engine(f"sqlite:///{db_path}")
    catalog = EvidenceCitationCatalogBuilderV1().build_server_catalog(
        _governed_document_bundle((_lineage(),))
    )
    SqliteServerCitationCatalogStore(make_session_factory(engine)).put(catalog)

    with pytest.raises(IntegrityError, match="immutable"):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE private_server_citation_catalogs "
                    "SET retain_until='2099-01-01T00:00:00+00:00' WHERE catalog_id=:id"
                ),
                {"id": catalog.catalog_id},
            )
    with pytest.raises(IntegrityError, match="immutable"):
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM private_server_citation_catalogs WHERE catalog_id=:id"),
                {"id": catalog.catalog_id},
            )


def _upgrade(db_path: Path) -> None:
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(config, "20260816_0026")
