"""Template for rebuilding V2 derived indexes from raw documents.

This shows the intended P2 pipeline:
ParserRouter -> ParsedDocument -> chunk_document -> filter_low_quality ->
VectorStore.upsert, plus ParsedTable -> index_table -> TableFactRepository.

The concrete parser implementations intentionally still raise
NotImplementedError until P2 dispatch items 1/3 confirm real parser deps and
table mappings.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

API_ROOT = Path(__file__).resolve().parents[2] / "apps" / "api"

if TYPE_CHECKING:
    from app.domain.ingestion.parsers.base import ParsedTable
    from app.domain.table_facts.models import TableSchemaMapping

RAW_DOCUMENT_SUFFIXES = {".docx", ".pdf"}


def rebuild_indexes(source: Path, index_dir: Path, dry_run: bool) -> None:
    _ensure_api_import_path()
    from app.domain.ingestion.parsers.router import ParserRouter
    from app.domain.retrieval.chunker import chunk_document
    from app.domain.retrieval.quality import filter_low_quality
    from app.domain.table_facts.indexer import index_table
    from app.domain.table_facts.repository import InMemoryTableFactRepository
    from app.infrastructure.vector.memory_store import InMemoryVectorStore

    parser_router = ParserRouter()
    vector_store = InMemoryVectorStore()
    table_fact_repo = InMemoryTableFactRepository()
    collection = index_dir.name or "generated_indexes"

    for path in _raw_documents_or_placeholder(source):
        parser = parser_router.select(_content_type(path), path.name)
        # This is the explicit parser boundary. Do not inject fake parsers into
        # the production rebuild script; real implementations land in P2 item 1/3.
        doc = parser.parse(
            str(path),
            file_id=path.stem,
            file_name=path.name,
            content_type=_content_type(path),
        )

        records = chunk_document(doc, kb_id="default")
        kept_records, quality_stats = filter_low_quality(records)
        if not dry_run:
            vector_store.delete_by_file(collection, doc.file_id)
            vector_store.upsert(collection, kept_records)

        for table in doc.tables:
            mapping = _mapping_for_table(table)
            facts = index_table(table, mapping, kb_id="default", file_id=doc.file_id)
            if not dry_run:
                table_fact_repo.delete_by_file(doc.file_id)
                table_fact_repo.add_many(facts)

        print(
            f"{path}: kept={quality_stats.kept} dropped_tiny={quality_stats.dropped_tiny} "
            f"dropped_dup={quality_stats.dropped_dup}"
        )


def _raw_documents_or_placeholder(source: Path) -> list[Path]:
    if source.is_file():
        return [source]
    if source.exists():
        docs = [
            path
            for path in source.rglob("*")
            if path.is_file() and path.suffix.lower() in RAW_DOCUMENT_SUFFIXES
        ]
        if docs:
            return docs
    return [source / "_parser_boundary.docx"]


def _content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "application/pdf"
    if suffix == ".docx":
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return "application/octet-stream"


def _ensure_api_import_path() -> None:
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))


def _mapping_for_table(table: "ParsedTable") -> "TableSchemaMapping":
    raise NotImplementedError(
        f"TableSchemaMapping selection for table {table.table_id!r} lands after "
        "human-confirmed P2 table schemas; see docs/migration/execution_plan.md P2 item 1/3."
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/raw"))
    parser.add_argument("--index-dir", type=Path, default=Path("data/generated_indexes"))
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        rebuild_indexes(source=args.source, index_dir=args.index_dir, dry_run=args.dry_run)
    except NotImplementedError as exc:
        raise SystemExit(f"NotImplementedError: {exc}") from None


if __name__ == "__main__":
    main()
