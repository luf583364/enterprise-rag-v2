"""SQLite-backed implementations of the three table-fact ABCs (G1 persistence).

Behavior is identical to the in-memory impls — same idempotency, the same
hit_count / occurrences semantics, the same exact-company D5 query — but durable
across restarts. Pydantic sub-objects round-trip through JSON columns.
"""

from __future__ import annotations

from sqlalchemy import delete, select

from app.domain.table_facts.models import (
    ApprovedMapping,
    TableFact,
    TableInferenceResult,
    TableSchemaMappingCandidate,
)
from app.domain.table_facts.registry import MappingRegistry
from app.domain.table_facts.repository import TableFactRepository
from app.domain.table_facts.review_store import PendingReview, ReviewStore
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    ApprovedMappingRow,
    PendingReviewRow,
    TableFactRow,
)


class SqliteMappingRegistry(MappingRegistry):
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sf = session_factory

    def get(self, signature_hash: str, parser_family: str = "unknown") -> ApprovedMapping | None:
        with self._sf() as s:
            row = s.get(ApprovedMappingRow, (parser_family, signature_hash))
            if row is None or not row.is_active:
                return None
            row.hit_count += 1  # persist the hit (same as in-memory)
            s.commit()
            return _to_approved(row)

    def save(self, mapping: ApprovedMapping) -> str:
        with self._sf() as s:
            row = s.get(ApprovedMappingRow, (mapping.parser_family, mapping.signature_hash))
            if row is None:
                s.add(_from_approved(mapping))
            else:
                row.mapping_id = mapping.mapping_id
                row.candidate_json = mapping.candidate.model_dump(mode="json")
                row.reviewer = mapping.reviewer
                row.created_at = mapping.created_at
                row.is_active = mapping.is_active
                row.hit_count = mapping.hit_count
            s.commit()
        return mapping.mapping_id

    def list_active(self) -> list[ApprovedMapping]:
        with self._sf() as s:
            rows = s.scalars(
                select(ApprovedMappingRow).where(ApprovedMappingRow.is_active.is_(True))
            ).all()
            return [_to_approved(r) for r in rows]


class SqliteReviewStore(ReviewStore):
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sf = session_factory

    def enqueue(self, item: PendingReview) -> None:
        with self._sf() as s:
            row = s.get(PendingReviewRow, item.signature_hash)
            if row is not None:
                row.occurrences += 1  # same shape seen again; don't re-queue
                s.commit()
                return
            s.add(
                PendingReviewRow(
                    signature_hash=item.signature_hash,
                    parser_family=item.parser_family,
                    table_id=item.table_id,
                    decision=item.decision,
                    result_json=item.result.model_dump(mode="json"),
                    sample_headers_json=list(item.sample_headers),
                    sample_title=item.sample_title,
                    preview_html=item.preview_html,
                    occurrences=item.occurrences,
                )
            )
            s.commit()

    def list_pending(self) -> list[PendingReview]:
        with self._sf() as s:
            rows = s.scalars(select(PendingReviewRow)).all()
            return [_to_pending(r) for r in rows]

    def get(self, signature_hash: str) -> PendingReview | None:
        with self._sf() as s:
            row = s.get(PendingReviewRow, signature_hash)
            return _to_pending(row) if row is not None else None

    def resolve(self, signature_hash: str) -> PendingReview | None:
        with self._sf() as s:
            row = s.get(PendingReviewRow, signature_hash)
            if row is None:
                return None
            pending = _to_pending(row)
            s.delete(row)
            s.commit()
            return pending


class SqliteTableFactRepository(TableFactRepository):
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sf = session_factory

    def add_many(self, facts: list[TableFact]) -> None:
        with self._sf() as s:
            for fact in facts:
                row = s.get(TableFactRow, fact.fact_id)  # upsert by fact_id (idempotent)
                if row is None:
                    s.add(_from_fact(fact))
                else:
                    row.kb_id = fact.kb_id
                    row.file_id = fact.file_id
                    row.company = fact.company
                    row.product_model = fact.product_model
                    row.fact_json = fact.model_dump(mode="json")
            s.commit()

    def delete_by_file(self, file_id: str) -> int:
        with self._sf() as s:
            result = s.execute(delete(TableFactRow).where(TableFactRow.file_id == file_id))
            s.commit()
            return int(result.rowcount or 0)

    def replace_kb(self, kb_id: str, facts: list[TableFact]) -> None:
        if any(fact.kb_id != kb_id for fact in facts):
            raise ValueError("replacement facts must belong to the requested knowledge base")
        with self._sf() as s:
            s.execute(delete(TableFactRow).where(TableFactRow.kb_id == kb_id))
            s.add_all([_from_fact(fact) for fact in facts])
            s.commit()

    def query_by_company(self, kb_id: str, company: str) -> list[TableFact]:
        with self._sf() as s:
            rows = s.scalars(
                select(TableFactRow).where(
                    TableFactRow.kb_id == kb_id,
                    TableFactRow.company == company,
                    TableFactRow.product_model.is_not(None),
                    TableFactRow.product_model != "",
                )
            ).all()
            return [_to_fact(r) for r in rows]

    def all(self, kb_id: str) -> list[TableFact]:
        with self._sf() as s:
            rows = s.scalars(select(TableFactRow).where(TableFactRow.kb_id == kb_id)).all()
            return [_to_fact(r) for r in rows]


# --- row <-> domain conversions -------------------------------------------------
def _to_approved(row: ApprovedMappingRow) -> ApprovedMapping:
    return ApprovedMapping(
        mapping_id=row.mapping_id,
        parser_family=row.parser_family,
        signature_hash=row.signature_hash,
        candidate=TableSchemaMappingCandidate.model_validate(row.candidate_json),
        reviewer=row.reviewer,
        created_at=row.created_at,
        is_active=row.is_active,
        hit_count=row.hit_count,
    )


def _from_approved(mapping: ApprovedMapping) -> ApprovedMappingRow:
    return ApprovedMappingRow(
        parser_family=mapping.parser_family,
        signature_hash=mapping.signature_hash,
        mapping_id=mapping.mapping_id,
        candidate_json=mapping.candidate.model_dump(mode="json"),
        reviewer=mapping.reviewer,
        created_at=mapping.created_at,
        is_active=mapping.is_active,
        hit_count=mapping.hit_count,
    )


def _to_pending(row: PendingReviewRow) -> PendingReview:
    return PendingReview(
        signature_hash=row.signature_hash,
        parser_family=row.parser_family,
        table_id=row.table_id,
        decision=row.decision,
        result=TableInferenceResult.model_validate(row.result_json),
        sample_headers=list(row.sample_headers_json or []),
        sample_title=row.sample_title,
        preview_html=row.preview_html,
        occurrences=row.occurrences,
    )


def _from_fact(fact: TableFact) -> TableFactRow:
    return TableFactRow(
        fact_id=fact.fact_id,
        kb_id=fact.kb_id,
        file_id=fact.file_id,
        company=fact.company,
        product_model=fact.product_model,
        fact_json=fact.model_dump(mode="json"),
    )


def _to_fact(row: TableFactRow) -> TableFact:
    return TableFact.model_validate(row.fact_json)
