"""TableFact storage + retrieval (P2 dispatch item 4).

`query_by_company` is the D5 guard in storage form: it returns rows for *exactly
one* company. A query for "新创碳谷 models" can never surface 宝武碳业 rows,
because filtering is an exact structured match, not vector similarity (TF01).
A query for a company with no rows returns `[]` — the answer layer turns that
into an explicit "not found", never a fabrication (TF02/TF08).

The abstract base is the contract; the in-memory impl backs tests and dev. A
SQL/SQLite-backed impl lands alongside the real ingestion run in P2/P3."""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.table_facts.models import TableFact


class TableFactRepository(ABC):
    @abstractmethod
    def add_many(self, facts: list[TableFact]) -> None: ...

    @abstractmethod
    def delete_by_file(self, file_id: str) -> int: ...

    @abstractmethod
    def replace_kb(self, kb_id: str, facts: list[TableFact]) -> None: ...

    @abstractmethod
    def query_by_company(self, kb_id: str, company: str) -> list[TableFact]: ...

    @abstractmethod
    def all(self, kb_id: str) -> list[TableFact]: ...


class InMemoryTableFactRepository(TableFactRepository):
    def __init__(self) -> None:
        # keyed by fact_id so re-indexing the same row is idempotent (no dirty
        # duplicates on repeated rebuild — P2 exit-gate requirement).
        self._facts: dict[str, TableFact] = {}

    def add_many(self, facts: list[TableFact]) -> None:
        for fact in facts:
            self._facts[fact.fact_id] = fact

    def delete_by_file(self, file_id: str) -> int:
        to_drop = [fid for fid, f in self._facts.items() if f.file_id == file_id]
        for fid in to_drop:
            del self._facts[fid]
        return len(to_drop)

    def replace_kb(self, kb_id: str, facts: list[TableFact]) -> None:
        if any(fact.kb_id != kb_id for fact in facts):
            raise ValueError("replacement facts must belong to the requested knowledge base")
        replacement = {
            fact_id: fact
            for fact_id, fact in self._facts.items()
            if fact.kb_id != kb_id
        }
        replacement.update({fact.fact_id: fact for fact in facts})
        self._facts = replacement

    def query_by_company(self, kb_id: str, company: str) -> list[TableFact]:
        return [
            f
            for f in self._facts.values()
            if f.kb_id == kb_id and f.company == company and f.product_model
        ]

    def all(self, kb_id: str) -> list[TableFact]:
        return [f for f in self._facts.values() if f.kb_id == kb_id]
