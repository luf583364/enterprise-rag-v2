"""Offline development diagnostics. Explicit read-only SQLite snapshot, no model or API."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))

from app.application.knowledge_base.knowledge_base_retrieval_preview import (  # noqa: E402
    preview_display_indices,
    rank_preview_candidates,
)
from app.application.knowledge_base.retrieval_service import RetrievalService  # noqa: E402
from app.domain.evidence.rank_fusion import RRF_K  # noqa: E402
from app.domain.retrieval.business_terms import search_terms  # noqa: E402
from app.domain.retrieval.identifiers import extract_identifiers, normalize_identifier  # noqa: E402
from app.domain.retrieval.lexical import lexical_scores  # noqa: E402
from app.domain.retrieval.planner import RetrievalPlanner, _evidence_from_chunk  # noqa: E402
from app.domain.retrieval.policy import RetrievalProfile  # noqa: E402
from app.domain.retrieval.request_context import RetrievalRequestContext, normalize_retrieval_query  # noqa: E402
from app.domain.retrieval.vector_store_port import ScoredRecord, VectorRecord  # noqa: E402
from app.domain.table_facts.repository import InMemoryTableFactRepository  # noqa: E402
from app.infrastructure.vector.memory_store import InMemoryVectorStore  # noqa: E402

CASES = ROOT / "docs/reports/supervisor-baseline/2026-12-15-business-quality-cases.jsonl"


def snapshot(db, kb):
    release, index, digest, version = db.execute("""
        SELECT r.release_id, i.index_id, i.content_manifest_hash, i.content_version_id
        FROM knowledge_bases b
        JOIN knowledge_base_releases r ON r.kb_id = b.kb_id AND r.release_id = b.active_release_id
        JOIN index_versions i ON i.kb_id = b.kb_id AND i.index_id = r.document_index_version_id
                             AND i.content_version_id = r.content_version_id
        WHERE b.kb_id = ? AND b.status = 'active' AND b.emergency_disabled = 0 AND r.status = 'ready'
    """, (kb,)).fetchone()
    collection = "kb_release_" + hashlib.sha256(f"{index}:{digest}".encode()).hexdigest()
    rows = db.execute("""
        SELECT v.record_id, v.text, v.metadata_json, v.file_id
        FROM vector_records v
        JOIN knowledge_base_content_manifest_items m ON m.kb_id = v.kb_id AND m.document_id = v.file_id
        JOIN knowledge_base_documents d ON d.kb_id = m.kb_id AND d.document_id = m.document_id
        WHERE v.kb_id = ? AND v.collection = ? AND m.content_version_id = ? AND m.enabled = 1
              AND d.tombstoned_at IS NULL AND d.emergency_disabled = 0 AND json_extract(v.metadata_json,'$.enabled') = 1
        ORDER BY v.record_id
    """, (kb, collection, version))
    records = []
    for key, text, raw, file in rows:
        meta = json.loads(raw)
        if meta["kb_id"] != kb or meta["file_id"] != file:
            raise ValueError("Record scope mismatch")
        records.append(VectorRecord(id=key, text=text, metadata=meta))
    return release, records


def prioritize_titles(query, ranked):
    """Trial only. Restrict preference to existing positive hits with an exact cited filename."""
    names = set(re.findall(r"《([^《》]+)》", query))
    if not names:
        return ranked
    return sorted(ranked, key=lambda hit: Path(hit.record.metadata["file_name"]).stem not in names)


def preview(items, query, lookup):
    ranked, _ = rank_preview_candidates(query, items)
    return [lookup[item.file_id, item.text, item.source_span]
            for item in (ranked[i] for i in preview_display_indices(ranked, max_hits=8))]


def position(ids, targets):
    return next((i for i, key in enumerate(ids, 1) if key in targets), None)


def measure(kb, records, cases):
    store = InMemoryVectorStore()
    store.upsert("snapshot", records)
    planner = RetrievalPlanner(InMemoryTableFactRepository(), store, collection="snapshot", identifier_hybrid_enabled=True)
    service = RetrievalService(planner, identifier_hybrid_enabled=True, default_top_k=10)
    lookup = {(r.metadata["file_id"], r.text, r.metadata.get("source_span")): r.id for r in records}
    if len(lookup) != len(records):
        raise ValueError("Cannot unambiguously trace preview source")
    for case in cases:
        anchors = [a for a in case["lexical_anchors"] if a["kb"] == kb]
        if not anchors:
            continue
        query = case["query"]
        context = RetrievalRequestContext(normalize_retrieval_query(query), diversify_identifier_sources=True)
        raw = service.retrieve_raw(query, kb, request_context=context)
        pack = raw.pack
        started = perf_counter()
        scores = lexical_scores(query, [r.text for r in records])
        ranked = sorted(
            (ScoredRecord(record=r, score=s) for r, s in zip(records, scores, strict=True) if s > 0),
            key=lambda hit: -hit.score,
        )
        lexical_ms = round((perf_counter() - started) * 1000, 1)
        trial = prioritize_titles(query, ranked)
        before = [hit.record.id for hit in ranked]
        after = [hit.record.id for hit in trial]
        actual = [lookup[item.file_id, item.text, item.source_span] for item in pack.items]
        # Preserve deterministic identifier or business-term recall when it differs from pure lexical.
        candidate = ([_evidence_from_chunk(hit) for hit in trial[:pack.candidate_k]]
                     if actual == before[:pack.candidate_k] else pack.items)
        shown = preview(pack.items, query, lookup)
        trial_shown = preview(candidate, query, lookup)
        contexts = []
        for group in (raw, replace(raw, pack=pack.model_copy(update={"items": candidate}))):
            selected = service.finalize_multi_kb(query, (group,), searched_resource_ids=(kb,))
            contexts.append([lookup[item.file_id, item.text, item.source_span] for item in selected.items])
        positions = []
        for anchor in anchors:
            target = anchor["records"]
            pair = [position(ids, target) for ids in (before, after, actual, shown, trial_shown, *contexts)]
            if pair[0] != anchor["rank"] or len(records) != anchor["candidates"]:
                raise ValueError(f"{case['case_id']} source drift. Re-establish the baseline.")
            positions.append(pair)
        result = dict(case=case["case_id"], kb=kb, lexical_ms=lexical_ms, ranks=positions,
                      term_count=len(search_terms(query, kb)))
        identifiers = extract_identifiers(query)
        if identifiers:
            old = [sum(i in normalize_identifier(r.text) for i in identifiers) for r in records]
            new = store.query_identifiers("snapshot", query, top_k=len(records), where={"kb_id": kb, "enabled": True})
            result.update(old_any=sum(bool(n) for n in old), new_any=len(new),
                          old_all=old.count(len(identifiers)), new_all=sum(h.score == 2 for h in new))
        yield result


def fusion_controls():
    """At the same shortlist budget, measure both benefits and dilution on synthetic vectors."""
    class SyntheticEmbedding:
        fingerprint = "synthetic-v1"

        def embed_query(self, text):
            return [1.0, 0.0]

        def embed_documents(self, texts):
            return [[1.0, 0.2] if "验收" in text else [1.0, 0.0] for text in texts]

    store = InMemoryVectorStore(SyntheticEmbedding())
    store.upsert("c", [
        VectorRecord(id=f"{kb}-{i}", text=text, metadata={"kb_id": kb, "file_id": f"{kb}-{i}", "enabled": True})
        for kb, texts in {"a": ["项目记录", "年度记录", "项目办理期限为十天", "考勤记录", "项目验收时限为五天"],
                          "b": [f"验收时限摘要{i}" for i in range(8)]}.items()
        for i, text in enumerate(texts)
    ])
    query = "验收时限"
    service = RetrievalService(
        RetrievalPlanner(InMemoryTableFactRepository(), store, collection="c"), default_top_k=4,
        multi_kb_profile=RetrievalProfile(per_resource_recall_top_k=4, global_rerank_top_n=4),
    )
    context = service.prepare_request_context(query)
    results = {}
    for groups in (["a"], ["a", "empty"], ["a", "b"]):
        dense, hybrid = [], []
        for kb in groups:
            raw = service.retrieve_raw(query, kb, request_context=context)
            word = service.retrieve_raw(query, kb, request_context=RetrievalRequestContext(query))
            # Compare four dense entries with two per method from the same scoped records.
            scores, hits = {}, {}
            for ranking in (word.pack.items, raw.pack.items):
                for rank, hit in enumerate(ranking[:2], 1):
                    # The synthetic controls have exactly one chunk per document.
                    scores[hit.file_id] = scores.get(hit.file_id, 0.0) + 1 / (RRF_K + rank)
                    hits[hit.file_id] = hit
            combined = sorted(hits, key=scores.get, reverse=True)
            dense.append(raw)
            trial = raw.pack.model_copy(update={"items": [hits[key] for key in combined]})
            hybrid.append(replace(raw, pack=trial))
        for method, rankings in (("dense", dense), ("hybrid", hybrid)):
            final = service.finalize_multi_kb(query, tuple(rankings), searched_resource_ids=tuple(groups))
            results["+".join(groups) + "/" + method] = [item.file_id for item in final.items]
    assert results["a/dense"] == results["a+empty/dense"]
    assert results["a/hybrid"] == results["a+empty/hybrid"]
    assert "a-4" in results["a+b/hybrid"] and "a-4" not in results["a+b/dense"]
    return results


def title_counterexample():
    # An exact title mention alone cannot establish whether that file was requested or excluded.
    query = "排除《旧版》，请给出设备维修费用上限"
    texts = ["设备维修费用上限为八百元", "设备维修费旧记录"]
    scores = lexical_scores(query, texts)
    ranked = [ScoredRecord(record=VectorRecord(id=name, text=text, metadata={"file_name": name}), score=score)
              for name, text, score in zip(["新版.docx", "旧版.docx"], texts, scores, strict=True)]
    assert scores[0] > scores[1] > 0
    return [ranked[0].record.id, prioritize_titles(query, ranked)[0].record.id]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True, help="Quiescent authorized local app.db snapshot")
    path = parser.parse_args().snapshot.resolve(strict=True)
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal")):
        parser.error("Use a quiescent snapshot without WAL or journal")
    cases = [r for r in map(json.loads, CASES.read_text(encoding="utf-8").splitlines()) if r["lexical_anchors"]]
    print(json.dumps({"synthetic_only": fusion_controls(), "excluded_title_first_hit": title_counterexample()}))
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for kb in sorted({a["kb"] for c in cases for a in c["lexical_anchors"]}):
            start = perf_counter()
            release, rows = snapshot(db, kb)
            print(json.dumps(dict(kb=kb, release=release, rows=len(rows),
                                  read_and_decode_ms=round(1000 * (perf_counter() - start), 1))))
            for entry in measure(kb, rows, cases):
                print(json.dumps(entry))


if __name__ == "__main__":
    main()
