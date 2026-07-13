"""Rebuild a KB into a new immutable collection and optionally activate it."""

from __future__ import annotations

import argparse
import json

from app.application.container import get_container
from app.application.index_rebuild_service import IndexRebuildService
from app.core.config import get_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kb-id", required=True)
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args(argv)

    settings = get_settings()
    if settings.persistence_backend != "sqlite":
        parser.error("PERSISTENCE_BACKEND=sqlite is required for versioned rebuilds")
    container = get_container()
    if container.index_registry is None:
        parser.error("index registry is unavailable")
    if not container.embedding_fingerprint:
        parser.error("a configured embedding provider fingerprint is required")
    if container.kb_registry.get(args.kb_id) is None:
        parser.error(f"unknown knowledge base: {args.kb_id}")

    service = IndexRebuildService(
        registry=container.index_registry,
        ingestion_service=container.ingestion_service,
        vector_store=container.vector_store,
        jobs=container.jobs,
        file_store=container.file_store,
        embedding_fingerprint=container.embedding_fingerprint,
    )
    version = service.rebuild(args.kb_id)
    if args.activate:
        container.index_registry.activate(version["index_id"])
        version = next(
            row
            for row in container.index_registry.list(args.kb_id)
            if row["index_id"] == version["index_id"]
        )
    print(json.dumps(version, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
