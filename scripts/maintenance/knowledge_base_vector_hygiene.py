"""Audit and remove only unreferenced KB-local vector artifacts (dry-run by default)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.engine import Connection, make_url

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.core.config import get_settings  # noqa: E402
from app.infrastructure.persistence.db import make_engine  # noqa: E402


@dataclass(frozen=True)
class VectorOwnershipInventory:
    protected_collections: frozenset[tuple[str, str]]
    owned_documents: frozenset[tuple[str, str]]
    content_versions: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class VectorCleanupCandidate:
    collection: str
    kb_id: str
    record_id: str
    document_id: str | None
    content_version_id: str | None
    reason: str = "unreferenced_derived_artifact"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="按知识库巡检无引用向量；默认只预览，绝不跨库清理"
    )
    parser.add_argument("--kb-id", action="append", required=True, dest="kb_ids")
    parser.add_argument("--environment", required=True, help="必须与 APP_ENV 完全一致")
    parser.add_argument("--apply", action="store_true", help="显式执行；不提供时仅 dry-run")
    parser.add_argument(
        "--confirm-kb-id",
        action="append",
        default=[],
        dest="confirmed_kb_ids",
        help="执行时必须逐个重复确认 --kb-id",
    )
    parser.add_argument(
        "--allow-production",
        action="store_true",
        help="生产环境执行 --apply 的第二重确认",
    )
    return parser


def classify_vector_rows(
    rows: Sequence[Mapping[str, object]],
    inventory: VectorOwnershipInventory,
) -> list[VectorCleanupCandidate]:
    candidates: list[VectorCleanupCandidate] = []
    for row in rows:
        collection = str(row["collection"])
        kb_id = str(row["kb_id"])
        metadata = _metadata(row.get("metadata_json"))
        metadata_kb_id = _optional_string(metadata.get("kb_id"))
        if not kb_id or metadata_kb_id != kb_id:
            continue
        document_id = _optional_string(
            metadata.get("document_id", metadata.get("file_id", row.get("file_id")))
        )
        content_version_id = _optional_string(metadata.get("content_version_id"))
        if (kb_id, collection) in inventory.protected_collections:
            continue
        if document_id is not None and (kb_id, document_id) in inventory.owned_documents:
            continue
        if content_version_id is not None and (
            kb_id,
            content_version_id,
        ) in inventory.content_versions:
            continue
        candidates.append(
            VectorCleanupCandidate(
                collection=collection,
                kb_id=kb_id,
                record_id=str(row["record_id"]),
                document_id=document_id,
                content_version_id=content_version_id,
            )
        )
    return sorted(candidates, key=lambda item: (item.kb_id, item.collection, item.record_id))


def run(argv: Sequence[str] | None = None) -> dict[str, object]:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    actual_environment = settings.app_env.strip()
    if not actual_environment or args.environment != actual_environment:
        raise RuntimeError(
            f"environment mismatch: requested={args.environment!r}, actual={actual_environment!r}"
        )
    kb_ids = tuple(sorted({_validated_kb_id(value) for value in args.kb_ids}))
    confirmed = {_validated_kb_id(value) for value in args.confirmed_kb_ids}
    if args.apply and confirmed != set(kb_ids):
        raise RuntimeError("apply requires one matching --confirm-kb-id for every --kb-id")
    if (
        args.apply
        and actual_environment.casefold() in {"prod", "production"}
        and not args.allow_production
    ):
        raise RuntimeError("production apply requires --allow-production")

    engine = make_engine(settings.database_url)
    try:
        with engine.begin() as connection:
            _assert_scoped_vector_schema(connection)
            inventory = _load_inventory(connection, kb_ids)
            rows = _load_vector_rows(connection, kb_ids)
            candidates = classify_vector_rows(rows, inventory)
            deleted = _delete_candidates(connection, candidates) if args.apply else 0
    finally:
        engine.dispose()

    return {
        "schema": "knowledge-base-vector-hygiene.v1",
        "mode": "apply" if args.apply else "dry-run",
        "environment": actual_environment,
        "database": make_url(settings.database_url).render_as_string(hide_password=True),
        "kb_ids": list(kb_ids),
        "scanned": len(rows),
        "candidate_count": len(candidates),
        "deleted": deleted,
        "candidates": [asdict(candidate) for candidate in candidates],
    }


def _load_inventory(
    connection: Connection, kb_ids: tuple[str, ...]
) -> VectorOwnershipInventory:
    metadata = sa.MetaData()
    jobs = sa.Table("ingestion_jobs", metadata, autoload_with=connection)
    documents = sa.Table("knowledge_base_documents", metadata, autoload_with=connection)
    versions = sa.Table("knowledge_base_content_versions", metadata, autoload_with=connection)
    indexes = sa.Table("index_versions", metadata, autoload_with=connection)

    owned_documents = {
        (str(row.kb_id), str(row.document_id))
        for row in connection.execute(
            sa.select(documents.c.kb_id, documents.c.document_id).where(
                documents.c.kb_id.in_(kb_ids)
            )
        )
    }
    owned_documents.update(
        (str(row.kb_id), str(row.file_id))
        for row in connection.execute(
            sa.select(jobs.c.kb_id, jobs.c.file_id).where(jobs.c.kb_id.in_(kb_ids))
        )
    )
    content_versions = frozenset(
        (str(row.kb_id), str(row.content_version_id))
        for row in connection.execute(
            sa.select(versions.c.kb_id, versions.c.content_version_id).where(
                versions.c.kb_id.in_(kb_ids)
            )
        )
    )
    protected_collections: set[tuple[str, str]] = set()
    for row in connection.execute(
        sa.select(indexes.c.kb_id, indexes.c.collection, indexes.c.validation_json).where(
            indexes.c.kb_id.in_(kb_ids)
        )
    ).mappings():
        kb_id = str(row["kb_id"])
        collection = _optional_string(row.get("collection"))
        if collection:
            protected_collections.add((kb_id, collection))
        validation = _metadata(row.get("validation_json"), allow_none=True)
        backend_ref = _optional_string(validation.get("backend_ref"))
        if backend_ref:
            protected_collections.add((kb_id, backend_ref))
    return VectorOwnershipInventory(
        protected_collections=frozenset(protected_collections),
        owned_documents=frozenset(owned_documents),
        content_versions=content_versions,
    )


def _load_vector_rows(
    connection: Connection, kb_ids: tuple[str, ...]
) -> list[Mapping[str, object]]:
    vectors = sa.Table("vector_records", sa.MetaData(), autoload_with=connection)
    return list(
        connection.execute(
            sa.select(
                vectors.c.collection,
                vectors.c.kb_id,
                vectors.c.record_id,
                vectors.c.file_id,
                vectors.c.metadata_json,
            ).where(vectors.c.kb_id.in_(kb_ids))
        ).mappings()
    )


def _delete_candidates(
    connection: Connection, candidates: Sequence[VectorCleanupCandidate]
) -> int:
    vectors = sa.Table("vector_records", sa.MetaData(), autoload_with=connection)
    deleted = 0
    for candidate in candidates:
        result = connection.execute(
            sa.delete(vectors).where(
                vectors.c.collection == candidate.collection,
                vectors.c.kb_id == candidate.kb_id,
                vectors.c.record_id == candidate.record_id,
            )
        )
        deleted += int(result.rowcount or 0)
    if deleted != len(candidates):
        raise RuntimeError("vector cleanup changed concurrently; transaction rolled back")
    return deleted


def _assert_scoped_vector_schema(connection: Connection) -> None:
    inspector = sa.inspect(connection)
    if "vector_records" not in set(inspector.get_table_names()):
        raise RuntimeError("vector_records table is missing")
    primary_key = tuple(
        inspector.get_pk_constraint("vector_records").get("constrained_columns") or ()
    )
    if primary_key != ("collection", "kb_id", "record_id"):
        raise RuntimeError("database must be upgraded to vector KB isolation revision 20260828_0034")


def _metadata(value: object, *, allow_none: bool = False) -> dict[str, object]:
    if value is None and allow_none:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        parsed = json.loads(value)
        if isinstance(parsed, Mapping):
            return dict(parsed)
    raise RuntimeError("expected a JSON object")


def _optional_string(value: object) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _validated_kb_id(value: str) -> str:
    kb_id = value.strip()
    if not kb_id or len(kb_id) > 64:
        raise ValueError("kb_id must contain 1..64 characters")
    return kb_id


def main() -> None:
    print(json.dumps(run(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
