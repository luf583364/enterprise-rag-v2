"""Read-only chunk/reading comparison; no embeddings, indexes or answer labels.

Run with the API virtualenv. Windows are review candidates, not governed Evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))

from app.domain.ingestion.parsers.docx_parser import DocxParserReal  # noqa: E402
from app.domain.retrieval.chunker import chunk_document, split_records_for_embedding  # noqa: E402


def length_stats(texts: list[str]) -> dict[str, int]:
    lengths = sorted(map(len, texts))
    return {"count": len(lengths), "min": min(lengths, default=0),
        "p50": lengths[(len(lengths) - 1) // 2] if lengths else 0,
        "p95": lengths[int((len(lengths) - 1) * .95)] if lengths else 0,
        "max": max(lengths, default=0), "over600": sum(n > 600 for n in lengths)}


def sentence_windows(text: str, term: str) -> list[tuple[int, int]]:
    """Keep adjacent sentences; full parent must still be reviewed for conditions."""
    sentences = list(re.finditer(r"[^。！？]+[。！？]?", text))
    return sorted({(sentences[max(0, i - 1)].start(),
        sentences[min(len(sentences) - 1, i + 1)].end())
        for i, sentence in enumerate(sentences) if term in sentence.group()})


def audit(kb: str, document: str, raw_document: Path, term: str) -> dict:
    with sqlite3.connect((ROOT / "data/app.db").as_uri() + "?mode=ro", uri=True) as db:
        db.execute("BEGIN")  # One consistent, read-only snapshot.
        release = db.execute("""SELECT r.release_id,r.document_index_version_id,r.content_version_id
            FROM knowledge_bases k JOIN knowledge_base_releases r
            ON r.kb_id=k.kb_id AND r.release_id=k.active_release_id
            WHERE k.kb_id=? AND r.status='ready'""", (kb,)).fetchone()
        if release is None:
            raise ValueError("ready active Release required")
        release_id, index_id, content_id = release
        path = ROOT / "data/knowledge_base_candidate_indexes/document" / hashlib.sha256(
            index_id.encode()).hexdigest() / "artifact.json"
        descriptor = json.loads(path.read_text(encoding="utf-8"))
        if (descriptor["kb_id"] != kb or descriptor["document_index_version_id"] != index_id
                or descriptor["inspection"]["content_version_id"] != content_id):
            raise ValueError("active descriptor binding mismatch")
        manifest = db.execute("""SELECT revision_id,content_hash,display_name FROM
            knowledge_base_content_manifest_items WHERE kb_id=? AND content_version_id=?
            AND document_id=? AND enabled=1""", (kb, content_id, document)).fetchone()
        if manifest is None or hashlib.sha256(raw_document.read_bytes()).hexdigest() != manifest[1]:
            raise ValueError("raw document must match the enabled active revision hash")
        rows = db.execute("SELECT record_id,text,metadata_json FROM vector_records WHERE collection=? AND kb_id=?",
            (descriptor["backend_ref"], kb)).fetchall()
        project_rows = [row for row in rows if json.loads(row[2]).get("file_id") == document]
        if len(rows) != descriptor["inspection"]["chunk_count"] or not project_rows:
            raise ValueError("active collection count or document chunks unavailable")
        for _, _, metadata in project_rows:
            meta = json.loads(metadata)
            if (meta.get("content_version_id") != content_id or meta.get("revision_id") != manifest[0]
                    or meta.get("revision_content_hash") != manifest[1]):
                raise ValueError("indexed document revision mismatch")

    doc = DocxParserReal().parse(str(raw_document), file_id=document, file_name=manifest[2],
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    prose = doc.model_copy(update={"tables": []})
    variants = []
    for target in (600, 200, 300, 400):
        for structural in (False, True):
            records = split_records_for_embedding(chunk_document(prose, kb,
                max_chars=target, structure_aware=structural))
            variants.append({"target_chars": target, "structural": structural,
                **length_stats([r.text for r in records]),
                "over_target": sum(len(r.text) > target for r in records)})
    windows = []
    for record_id, text, metadata in project_rows:
        for start, end in sentence_windows(text, term):
            excerpt = text[start:end]
            if not (0 <= start < end <= len(text)):
                raise ValueError("window must resolve to the exact parent text")
            windows.append({"record_id": record_id, "parent_chars": len(text),
                "parent_text_hash": hashlib.sha256(text.encode()).hexdigest(),
                "source_span": json.loads(metadata).get("source_span"),
                "chunk_char_start": start, "chunk_char_end": end, "text": excerpt,
                "text_hash": hashlib.sha256(excerpt.encode()).hexdigest()})
    return {"status": "offline_review_only", "kb_id": kb, "document_id": document,
        "release_id": release_id, "document_index_version_id": index_id,
        "content_version_id": content_id, "revision_id": manifest[0], "raw_content_hash": manifest[1],
        "active_collection": descriptor["backend_ref"], "active_index": length_stats([r[1] for r in rows]),
        "document_chunks": length_stats([r[1] for r in project_rows]),
        "raw_blocks": length_stats([b.text for b in doc.blocks]), "table_count": len(doc.tables),
        "prose_candidates": variants, "sentence_windows": windows,
        "limitations": ["No quality labels, model calls or latency claims.",
            "Candidate windows require full-parent subject/date/negation/change review.",
            "Offsets refer to immutable indexed text, not DOCX byte offsets.",
            "Structural splitter is an existing candidate, not a sentence/topic quality guarantee."]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kb", required=True)
    parser.add_argument("--document", required=True)
    parser.add_argument("--raw-document", type=Path, required=True)
    parser.add_argument("--term", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.term:
        parser.error("--term must not be empty")
    result = audit(args.kb, args.document, args.raw_document.resolve(), args.term)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("status", "active_index", "document_chunks", "raw_blocks")},
        ensure_ascii=True))


if __name__ == "__main__":
    sample = "甲公司法定代表人为张某。2026年改为李某。"
    assert sentence_windows(sample, "法定代表人") == [(0, len(sample))]
    assert sentence_windows(sample, "不存在") == []
    main()
