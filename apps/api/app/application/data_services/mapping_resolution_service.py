"""Mapping resolution (TM-1) — the pipeline that replaces the old
`mapping_resolver=None` seam.

Per table: preprocess → signature → registry hit? (reuse approved) → else infer
+ score → decide. auto_accept builds facts now; needs_review enqueues the *type*
once for one-time human confirmation; fallback_text keeps nothing (the table
stays as auditable chunk text). `confirm()` saves a human-approved mapping to the
registry so every future same-signature table auto-applies it.

No business semantics invented here and no LLM: low confidence never writes
facts, company is never fabricated (the D5 guarantee, now at inference time).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from pydantic import BaseModel

from app.domain.ingestion.parsers.base import ParsedTable
from app.domain.table_facts.fact_builder import build_table_facts
from app.domain.table_facts.models import (
    ApprovedMapping,
    TableFact,
    TableInferenceResult,
    TableSchemaMappingCandidate,
)
from app.domain.table_facts.registry import MappingRegistry
from app.domain.table_facts.review_store import PendingReview, ReviewStore
from app.domain.table_facts.schema_inference import infer_schema
from app.domain.table_facts.scoring import score_table
from app.domain.table_facts.signatures import table_signature


class TableResolution(BaseModel):
    table: ParsedTable
    result: TableInferenceResult
    facts: list[TableFact] = []
    enqueued_for_review: bool = False


class MappingResolutionService:
    def __init__(self, registry: MappingRegistry, review_store: ReviewStore) -> None:
        self._registry = registry
        self._review_store = review_store

    def resolve(
        self,
        table: ParsedTable,
        *,
        kb_id: str,
        file_id: str,
        parser_family: str = "unknown",
    ) -> TableResolution:
        # Ingestion owns preprocessing at the DocumentNormalizer boundary.
        # Re-running it here would make mapping behavior depend on accidental
        # idempotence of future normalization rules.
        pre = table
        signature = table_signature(pre, parser_family)

        approved = self._registry.get(signature, parser_family)
        if approved is not None:
            result = TableInferenceResult(
                table_id=pre.table_id,
                decision="auto_accept",
                candidate=approved.candidate,
                approved_mapping_id=approved.mapping_id,
                signature_hash=signature,
                normalized_headers=pre.headers,
            )
            facts = build_table_facts(pre, result, kb_id=kb_id, file_id=file_id)
            result.created_facts = len(facts)
            return TableResolution(table=pre, result=result, facts=facts)

        candidate = infer_schema(pre)
        result = score_table(pre, candidate)
        result.signature_hash = signature

        if result.decision == "auto_accept":
            facts = build_table_facts(pre, result, kb_id=kb_id, file_id=file_id)
            result.created_facts = len(facts)
            return TableResolution(table=pre, result=result, facts=facts)

        if result.decision == "needs_review":
            self._review_store.enqueue(
                PendingReview(
                    signature_hash=signature,
                    parser_family=parser_family,
                    table_id=pre.table_id,
                    decision=result.decision,
                    result=result,
                    sample_headers=pre.headers,
                    sample_title=result.inferred_title,
                    preview_html=pre.preview_html,
                )
            )
            return TableResolution(table=pre, result=result, enqueued_for_review=True)

        return TableResolution(table=pre, result=result)  # fallback_text

    def confirm(
        self,
        signature_hash: str,
        candidate: TableSchemaMappingCandidate,
        *,
        reviewer: str = "",
        parser_family: str = "unknown",
    ) -> ApprovedMapping:
        mapping = ApprovedMapping(
            mapping_id=uuid.uuid4().hex,
            parser_family=parser_family,
            signature_hash=signature_hash,
            candidate=candidate,
            reviewer=reviewer,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._registry.save(mapping)
        self._review_store.resolve(signature_hash)
        return mapping
