"""Template for rebuilding V2 derived indexes from raw documents.

This shows the intended P2/TM-1 pipeline:
ParserRouter -> ParsedDocument -> chunk_document -> filter_low_quality ->
VectorStore.upsert, plus ParsedTable -> MappingResolutionService (auto-infer +
confidence gate) -> TableFactRepository.

The concrete parser implementations intentionally still raise
NotImplementedError until TM-2 adds real parser deps (openpyxl/python-docx).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[2] / "apps" / "api"

RAW_DOCUMENT_SUFFIXES = {".docx", ".pdf", ".xlsx"}


def rebuild_indexes(source: Path, index_dir: Path, dry_run: bool) -> None:
    _ensure_api_import_path()
    from app.application.data_services.mapping_resolution_service import MappingResolutionService
    from app.domain.ingestion.parsers.router import ParserRouter
    from app.domain.retrieval.chunker import chunk_document
    from app.domain.retrieval.quality import filter_low_quality
    from app.domain.table_facts.registry import InMemoryMappingRegistry
    from app.domain.table_facts.repository import InMemoryTableFactRepository
    from app.domain.table_facts.review_store import InMemoryReviewStore
    from app.infrastructure.vector.memory_store import InMemoryVectorStore

    parser_router = ParserRouter()
    vector_store = InMemoryVectorStore()
    table_fact_repo = InMemoryTableFactRepository()
    mapping_resolution = MappingResolutionService(InMemoryMappingRegistry(), InMemoryReviewStore())
    collection = index_dir.name or "generated_indexes"

    for path in _raw_documents_or_placeholder(source):
        parser = parser_router.select(_content_type(path), path.name)
        # This is the explicit parser boundary. Do not inject fake parsers into
        # the production rebuild script; real implementations land in TM-2.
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
            table_fact_repo.delete_by_file(doc.file_id)

        for table in doc.tables:
            res = mapping_resolution.resolve(
                table, kb_id="default", file_id=doc.file_id, parser_family=path.suffix.lstrip(".")
            )
            if not dry_run:
                table_fact_repo.add_many(res.facts)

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
