"""The only writer for derived document-ingestion artifacts."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.table_facts.models import TableFact
from app.domain.table_facts.repository import TableFactRepository
from app.infrastructure.vector.base import VectorRecord, VectorStore


@dataclass
class PublicationBackup:
    collection: str
    kb_id: str
    file_id: str
    old_records: list[VectorRecord]
    old_facts: list[TableFact]
    facts_published: bool
    _publisher: "IngestionIndexPublisher"
    _rolled_back: bool = False

    def rollback(self) -> None:
        if self._rolled_back:
            return
        self._publisher._restore(self)
        self._rolled_back = True


class IngestionIndexPublisher:
    def __init__(self, vector_store: VectorStore, table_fact_repo: TableFactRepository) -> None:
        self._vector_store = vector_store
        self._table_fact_repo = table_fact_repo

    def publish(
        self,
        *,
        collection: str,
        kb_id: str,
        file_id: str,
        enabled: bool,
        records: list[VectorRecord],
        facts: list[TableFact],
        publish_facts: bool = True,
    ) -> PublicationBackup:
        prepared_records = [record.model_copy(deep=True) for record in records]
        for record in prepared_records:
            record.metadata["enabled"] = enabled
        backup = PublicationBackup(
            collection=collection,
            kb_id=kb_id,
            file_id=file_id,
            old_records=self._vector_store.list_by_file(collection, file_id, kb_id=kb_id),
            old_facts=[fact for fact in self._table_fact_repo.all(kb_id) if fact.file_id == file_id]
            if publish_facts
            else [],
            facts_published=publish_facts,
            _publisher=self,
        )
        self._vector_store.replace_by_file(
            collection, file_id, prepared_records, kb_id=kb_id
        )
        try:
            if publish_facts:
                self._replace_facts(file_id=file_id, facts=facts)
        except Exception as exc:
            try:
                backup.rollback()
            except Exception as rollback_exc:
                raise RuntimeError(f"{exc}; DERIVATIVE_ROLLBACK_FAILED: {rollback_exc}") from exc
            raise
        return backup

    def publish_kb_facts(
        self,
        *,
        kb_id: str,
        facts: list[TableFact],
    ) -> "FactPublicationBackup":
        old_facts = self._table_fact_repo.all(kb_id)
        backup = FactPublicationBackup(
            kb_id=kb_id,
            old_facts=old_facts,
            new_facts=[fact.model_copy(deep=True) for fact in facts],
            _publisher=self,
        )
        self._replace_kb_facts(backup)
        return backup

    def cleanup(self, *, collection: str, file_id: str, kb_id: str | None = None) -> None:
        self._vector_store.replace_by_file(collection, file_id, [], kb_id=kb_id)
        self._table_fact_repo.delete_by_file(file_id)

    def _replace_facts(self, *, file_id: str, facts: list[TableFact]) -> None:
        self._table_fact_repo.delete_by_file(file_id)
        self._table_fact_repo.add_many(facts)

    def _restore(self, backup: PublicationBackup) -> None:
        vector_error: Exception | None = None
        try:
            self._vector_store.replace_by_file(
                backup.collection,
                backup.file_id,
                backup.old_records,
                kb_id=backup.kb_id,
            )
        except Exception as exc:
            vector_error = exc
        try:
            if backup.facts_published:
                self._replace_facts(file_id=backup.file_id, facts=backup.old_facts)
        except Exception as fact_exc:
            if vector_error is not None:
                raise RuntimeError(
                    f"vector restore failed: {vector_error}; fact restore failed: {fact_exc}"
                ) from fact_exc
            raise
        if vector_error is not None:
            raise vector_error

    def _replace_kb_facts(self, backup: "FactPublicationBackup") -> None:
        try:
            self._table_fact_repo.replace_kb(backup.kb_id, backup.new_facts)
        except Exception:
            self._table_fact_repo.replace_kb(backup.kb_id, backup.old_facts)
            raise


@dataclass
class FactPublicationBackup:
    kb_id: str
    old_facts: list[TableFact]
    new_facts: list[TableFact]
    _publisher: IngestionIndexPublisher
    _rolled_back: bool = False

    def rollback(self) -> None:
        if self._rolled_back:
            return
        restore = FactPublicationBackup(
            kb_id=self.kb_id,
            old_facts=self.new_facts,
            new_facts=self.old_facts,
            _publisher=self._publisher,
        )
        self._publisher._replace_kb_facts(restore)
        self._rolled_back = True
