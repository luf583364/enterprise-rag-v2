"""Approved-mapping registry (TM-1).

Stores ONLY human-approved mappings, keyed by table-shape signature, so the same
shape reuses one mapping (learn-once-apply-many). It is never a hand-maintained
template store and an LLM never writes to it. In-memory here; a SQLite-backed
impl with full audit metadata lands in TM-2 behind the same interface.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.table_facts.models import ApprovedMapping


class MappingRegistry(ABC):
    @abstractmethod
    def get(
        self, signature_hash: str, parser_family: str = "unknown"
    ) -> ApprovedMapping | None: ...

    @abstractmethod
    def save(self, mapping: ApprovedMapping) -> str: ...

    @abstractmethod
    def list_active(self) -> list[ApprovedMapping]: ...


class InMemoryMappingRegistry(MappingRegistry):
    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str], ApprovedMapping] = {}

    def get(self, signature_hash: str, parser_family: str = "unknown") -> ApprovedMapping | None:
        mapping = self._by_key.get((parser_family, signature_hash))
        if mapping and mapping.is_active:
            mapping.hit_count += 1
            return mapping
        return None

    def save(self, mapping: ApprovedMapping) -> str:
        self._by_key[(mapping.parser_family, mapping.signature_hash)] = mapping
        return mapping.mapping_id

    def list_active(self) -> list[ApprovedMapping]:
        return [m for m in self._by_key.values() if m.is_active]
