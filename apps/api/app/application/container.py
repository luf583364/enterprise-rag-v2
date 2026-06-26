"""Process-wide P2 wiring (in-memory).

Holds the dev/test singletons — KB registry, vector store, table-fact repo,
parser router, ingestion service, and the job table. All in-memory: persistence
(SQLite/Chroma/Qdrant) is swapped in behind the same interfaces in P2/P3 without
touching routes or domain code. Mirrors V1's single-orchestrator pattern but
with explicit, injectable dependencies instead of class-attribute caches."""

from __future__ import annotations

from functools import lru_cache

from app.application.ingestion_service import IngestionService
from app.domain.ingestion.models import IngestionJob
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.memory_store import InMemoryVectorStore

_COLLECTION = "kb_default"


class Container:
    def __init__(self) -> None:
        self.kb_registry = InMemoryKnowledgeRegistry()
        self.vector_store = InMemoryVectorStore()
        self.table_fact_repo = InMemoryTableFactRepository()
        self.parser_router = ParserRouter()
        self.jobs: dict[str, IngestionJob] = {}
        # mapping_resolver=None until a human confirms real table schemas
        # (dispatch item 1); ingestion still chunks, table-facts are skipped
        # with a warning rather than guessed.
        self.ingestion_service = IngestionService(
            self.parser_router,
            self.vector_store,
            self.table_fact_repo,
            collection=_COLLECTION,
            mapping_resolver=None,
        )


@lru_cache
def get_container() -> Container:
    return Container()
