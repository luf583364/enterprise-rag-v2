"""Audit selected active documents on a quiescent local snapshot. No OCR, embeddings or writes to indexes."""

from __future__ import annotations

import argparse
from contextlib import closing, redirect_stdout
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))

from app.application.data_services.mapping_resolution_service import MappingResolutionService  # noqa: E402
from app.application.ingestion.index_rebuild_service import (  # noqa: E402
    FileSystemKnowledgeBaseCandidateIndexArtifactStore,
    _candidate_collection_name,
)
from app.application.ingestion.ingestion_evidence_builder import IngestionEvidenceBuilder  # noqa: E402
from app.domain.ingestion.models import IngestionJob  # noqa: E402
from app.domain.ingestion.normalization import DeterministicDocumentNormalizer  # noqa: E402
from app.domain.ingestion.parsers.advanced import _to_parsed_tables  # noqa: E402
from app.domain.ingestion.parsers.docx_parser import DocxParserReal  # noqa: E402
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser  # noqa: E402
from app.domain.ingestion.parsers.xlsx_parser import XlsxParser  # noqa: E402
from app.domain.retrieval.quality import _SOURCE_FIELDS, _normalize_for_dedupe  # noqa: E402
from app.domain.retrieval.vector_store_port import VectorRecord  # noqa: E402
from app.domain.table_facts.normalize import split_header_name_and_unit  # noqa: E402
from app.domain.table_facts.registry import InMemoryMappingRegistry  # noqa: E402
from app.domain.table_facts.review_store import InMemoryReviewStore  # noqa: E402
from app.infrastructure.ocr.pymupdf_extractor import PymupdfTableExtractor  # noqa: E402
from app.infrastructure.storage.file_store import FileStore  # noqa: E402


def active_input(db, kb, document):
    row = db.execute(
        """
        SELECT m.display_name, m.revision_id, m.revision_number, m.content_hash, m.content_version_id, d.storage_ref,
               d.media_type, r.release_number, i.content_manifest_hash, i.index_id,
               t.table_fact_index_version_id, t.artifact_hash
        FROM knowledge_bases k
        JOIN knowledge_base_releases r ON r.kb_id=k.kb_id AND r.release_id=k.active_release_id
        JOIN index_versions i ON i.kb_id=k.kb_id AND i.index_id=r.document_index_version_id
                            AND i.content_version_id=r.content_version_id
        JOIN knowledge_base_content_versions v ON v.kb_id=k.kb_id AND v.content_version_id=i.content_version_id
                            AND v.manifest_hash=i.content_manifest_hash AND v.status='ready'
        JOIN knowledge_base_table_fact_index_versions t
          ON t.kb_id=k.kb_id AND t.table_fact_index_version_id=r.table_fact_index_version_id
          AND t.content_version_id=v.content_version_id AND t.content_manifest_hash=v.manifest_hash
          AND t.status='ready'
        JOIN knowledge_base_content_manifest_items m ON m.kb_id=k.kb_id AND m.content_version_id=r.content_version_id
        JOIN knowledge_base_documents a ON a.kb_id=m.kb_id AND a.document_id=m.document_id
        JOIN document_revisions d ON d.kb_id=m.kb_id AND d.document_id=m.document_id
                                AND d.revision_id=m.revision_id AND d.content_hash=m.content_hash
                                AND d.revision_number=m.revision_number
        WHERE k.kb_id=? AND m.document_id=? AND k.status='active' AND k.emergency_disabled=0
          AND r.status='ready' AND i.status='ready' AND m.enabled=1
          AND a.tombstoned_at IS NULL AND a.emergency_disabled=0
    """,
        (kb, document),
    ).fetchone()
    if row is None:
        raise ValueError("Expected enabled document and ready text and table indexes")
    collection = _candidate_collection_name(row["index_id"], row["content_manifest_hash"])
    expected = dict(
        kb_id=kb,
        file_id=document,
        document_id=document,
        raw_content_hash=row["content_hash"],
        revision_content_hash=row["content_hash"],
        revision_id=row["revision_id"],
        revision_number=row["revision_number"],
        content_version_id=row["content_version_id"],
        content_manifest_hash=row["content_manifest_hash"],
    )
    records = []
    for key, text, raw in db.execute(
        """
        SELECT record_id,text,metadata_json FROM vector_records
        WHERE collection=? AND kb_id=? AND file_id=?""",
        (collection, kb, document),
    ):
        meta = json.loads(raw)
        if meta.get("enabled") is not True or any(meta.get(k) != v for k, v in expected.items()):
            raise ValueError("Record scope or source version mismatch")
        records.append(VectorRecord(id=key, text=text, metadata=meta))
    if not records:
        raise ValueError("Missing published document records")
    return row, records


def _prose(records):
    # Synthetic continuation windows are not additional source paragraphs.
    parts = [
        r for r in records if r.metadata["chunk_type"] == "prose" and ":continuation:" not in r.id
    ]
    if any(":prose:" not in r.id or not r.id.rpartition(":prose:")[2].isdecimal() for r in parts):
        return None
    return sorted(parts, key=lambda r: int(r.id.rsplit(":", 1)[1]))


def _row_quality(tables, records):
    """Check normalized rows against rendered evidence, not against the original file."""
    by_row = {
        (r.metadata["table_id"], r.metadata["row_id"]): r
        for r in records
        if r.metadata["chunk_type"] == "table_text"
    }
    missing = moved = missing_cells = named = unnamed = dashes = unit_cells = 0
    for table in tables:
        for row in table.rows:
            record = by_row.get((table.table_id, row.row_id))
            if not record:
                missing += 1
                continue
            moved += record.metadata.get("source_span") != row.source_span
            rendered = "; " + record.text.rsplit("\nrow: ", 1)[-1].removeprefix("row: ") + "; "
            for key, value in row.cells.items():
                if not value.strip():
                    continue
                named += 1
                dashes += value.strip() in {"-", "—", "–"}
                unit_cells += bool(split_header_name_and_unit(key)[1])
                missing_cells += f"; {key}={value}; " not in rendered
            unnamed += sum(bool(v.strip()) for v in row.unnamed_cells.values())
    return dict(
        missing_rows=missing,
        source_span_mismatches=moved,
        named_values=named,
        unnamed_values=unnamed,
        recognized_unit_values=unit_cells,
        dash_values=dashes,
        missing_named_values=missing_cells,
    )


def _legacy_packing_matches(blocks, published):
    # b289ed83 counted block characters but not the newline separators.
    if not published or any(b.heading_path or len(b.text) > 600 for b in blocks):
        return None
    groups = []
    size = 0
    for block in blocks:
        if not block.text.strip():
            continue
        if not size or size + len(block.text) > 600:
            groups.append((block.block_id, []))
            size = 0
        groups[-1][1].append(block.text)
        size += len(block.text)
    return [(anchor, "\n".join(texts)) for anchor, texts in groups] == [
        (r.metadata["block_id"], r.text) for r in published
    ]


def compare(published, candidate):
    old, new = ({r.id: r for r in records} for records in (published, candidate))
    if len(old) != len(published) or len(new) != len(candidate):
        raise ValueError("Duplicate record identity")
    common = old.keys() & new.keys()
    added = new.keys() - old.keys()
    old_tables = {r.metadata["table_id"] for r in published if r.metadata.get("table_id")}
    new_tables = {r.metadata["table_id"] for r in candidate if r.metadata.get("table_id")}
    first_rows = {}
    for r in candidate:
        if r.metadata["chunk_type"] == "table_text":
            first_rows.setdefault(_normalize_for_dedupe(r.text), r.id)
    old_prose, new_prose = _prose(published), _prose(candidate)
    joined_equal = None
    if old_prose and new_prose:
        joined_equal = "\n".join(r.text for r in old_prose) == "\n".join(r.text for r in new_prose)
    repeats = []
    for key in added:
        row = new[key]
        if row.metadata["chunk_type"] != "table_text":
            continue
        first = old.get(first_rows[_normalize_for_dedupe(row.text)])
        if first and first.text == row.text:
            repeats.append(first.metadata["table_id"] == row.metadata["table_id"])
    moved = {
        k
        for k in common
        if any(
            old[k].metadata.get(f) != new[k].metadata.get(f)
            for f in _SOURCE_FIELDS
            if f != "revision_id"
        )
    }
    unchanged_locations = [
        k for k in common - moved if old[k].metadata["chunk_type"] == "table_text"
    ]
    caption_only = 0
    for k in unchanged_locations:
        title, _, rest = new[k].text.partition("\n")
        page = old[k].metadata.get("page")
        if (
            page
            and rest == old[k].text
            and re.fullmatch(rf"table_title: page:{page}:table:[0-9]+", title)
        ):
            caption_only += 1
    return dict(
        published=len(old),
        candidate=len(new),
        added=len(added),
        removed=len(old.keys() - new.keys()),
        published_rows=sum(r.metadata["chunk_type"] == "table_text" for r in published),
        candidate_rows=sum(r.metadata["chunk_type"] == "table_text" for r in candidate),
        published_table_pages=sorted(
            {
                r.metadata["page"]
                for r in published
                if r.metadata.get("table_id") and r.metadata.get("page")
            }
        ),
        relocated=len(moved),
        unchanged_table_rows=sum(old[k].text == new[k].text for k in unchanged_locations),
        pdf_caption_only_rows=caption_only,
        text_changed=sum(old[k].text != new[k].text for k in common),
        prose_changed=sum(
            old[k].text != new[k].text and new[k].metadata["chunk_type"] == "prose" for k in common
        ),
        joined_prose_identical=joined_equal,
        tables_newly_represented=len(new_tables - old_tables),
        tables_missing=len(old_tables - new_tables),
        added_equal_row_in_other_table=repeats.count(False),
        added_equal_row_in_same_table=repeats.count(True),
    )


def _fact_delta(artifacts, row, kb, document, candidate):
    inspection, facts = artifacts.resolve_table_fact_index_artifact(
        kb, row["table_fact_index_version_id"]
    )
    if (
        inspection.kb_id != kb
        or inspection.artifact_hash != row["artifact_hash"]
        or inspection.content_version_id != row["content_version_id"]
        or inspection.content_manifest_hash != row["content_manifest_hash"]
    ):
        raise ValueError("Published table facts do not match the active release")
    old = {fact.fact_id: fact for fact in facts if fact.file_id == document}
    return dict(
        published_facts=len(old),
        facts_without_approvals=len(candidate),
        identical_facts=sum(old.get(f.fact_id) == f for f in candidate),
    )


def _pdf_candidate(path, **args):
    """Inspect non-OCR tables separately. Never certify the incomplete PDF for release."""
    parsed, ocr, _ = PdfTextParser().read_pages(path, **args)
    extractor = PymupdfTableExtractor()
    # PyMuPDF can print layout suggestions. Keep stdout machine readable.
    with redirect_stdout(sys.stderr):
        tables = [table for table in extractor.extract(path) if table.page not in ocr]
    parsed.tables.extend(_to_parsed_tables(tables, extractor.name))
    return parsed, ocr


def audit(db, store, artifacts, kb, document, scratch):
    row, published = active_input(db, kb, document)
    data = store.read_revision_blob(
        kb, row["storage_ref"], expected_content_hash=row["content_hash"]
    )
    args = dict(file_id=document, file_name=row["display_name"], content_type=row["media_type"])
    suffix = Path(row["display_name"]).suffix.lower()
    ocr = set()
    if suffix == ".docx":
        parsed = DocxParserReal().parse(BytesIO(data), **args)
    elif suffix in {".pdf", ".xlsx"}:
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            path = Path(folder) / ("source" + suffix)
            path.write_bytes(data)
            if suffix == ".pdf":
                parsed, ocr = _pdf_candidate(str(path), **args)
            else:
                parsed = XlsxParser(enhanced_normalization=True).parse(str(path), **args)
    else:
        raise ValueError("Expected DOCX, XLSX or PDF")
    job = IngestionJob(job_id="isolated-audit", kb_id=kb, content_hash=row["content_hash"], **args)
    normalized = DeterministicDocumentNormalizer().normalize(parsed)
    pending = InMemoryReviewStore()
    builder = IngestionEvidenceBuilder(
        mapping_resolution=MappingResolutionService(InMemoryMappingRegistry(), pending)
    )
    result = builder.build(normalized, job)
    return dict(
        release=row["release_number"],
        document=document,
        source_sha256=row["content_hash"],
        format=suffix,
        ocr_required_pages=sorted(ocr),
        normalized=normalized.metrics.model_dump(),
        pending_signatures=sorted(item.signature_hash for item in pending.list_pending()),
        filtered=result.quality_stats,
        **_fact_delta(artifacts, row, kb, document, result.facts),
        row_quality=_row_quality(normalized.document.tables, result.records),
        legacy_prose_packing_matches=_legacy_packing_matches(
            normalized.document.blocks, _prose(published)
        )
        if suffix == ".docx"
        else None,
        **compare(published, result.records),
    )


def _snapshot_state(path):
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("A quiescent snapshot without WAL or journal is required")
    state = path.stat()
    return state.st_ino, state.st_size, state.st_mtime_ns


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--kb", required=True)
    parser.add_argument("--document", nargs="+", required=True)
    args = parser.parse_args()
    path = args.snapshot.resolve(strict=True)
    initial = _snapshot_state(path)
    scratch = ROOT / ".tmp/verification/ingestion-delta"
    scratch.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        store = FileStore(path.parent / "raw_documents")
        artifacts = FileSystemKnowledgeBaseCandidateIndexArtifactStore(
            path.parent / "knowledge_base_candidate_indexes", vector_store=None
        )
        reports = [
            audit(db, store, artifacts, args.kb, document, scratch) for document in args.document
        ]
    if initial != _snapshot_state(path):
        parser.error("Snapshot changed during comparison. Discarding all results.")
    for report in reports:
        print(json.dumps(report))


if __name__ == "__main__":
    main()
