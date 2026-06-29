"""Process-wide P2 wiring (in-memory).

Holds the dev/test singletons — KB registry, vector store, table-fact repo,
parser router, ingestion service, and the job table. All in-memory: persistence
(SQLite/Chroma/Qdrant) is swapped in behind the same interfaces in P2/P3 without
touching routes or domain code. Mirrors V1's single-orchestrator pattern but
with explicit, injectable dependencies instead of class-attribute caches."""

from __future__ import annotations

from functools import lru_cache

from app.application.ingestion_service import IngestionService
from app.application.mapping_resolution_service import MappingResolutionService
from app.core.config import get_settings
from app.domain.ingestion.models import IngestionJob
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.infrastructure.embedding.factory import build_embedding_provider
from app.infrastructure.storage.file_store import FileStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore

_COLLECTION = "kb_default"


class Container:
    def __init__(self) -> None:
        settings = get_settings()
        self.embedding_provider = build_embedding_provider(settings)
        self.kb_registry = InMemoryKnowledgeRegistry()
        self.vector_store = InMemoryVectorStore(embedder=self.embedding_provider)
        self.table_fact_repo = InMemoryTableFactRepository()
        self.parser_router = ParserRouter()
        self.file_store = FileStore()
        self.mapping_registry = InMemoryMappingRegistry()
        self.review_store = InMemoryReviewStore()
        self.mapping_resolution = MappingResolutionService(self.mapping_registry, self.review_store)
        self.jobs: dict[str, IngestionJob] = {}
        # TM-1: tables are auto-inferred; high-confidence → facts, low → review
        # queue / kept as text. No column is ever guessed (D5 discipline).
        self.ingestion_service = IngestionService(
            self.parser_router,
            self.vector_store,
            self.table_fact_repo,
            collection=_COLLECTION,
            mapping_resolution=self.mapping_resolution,
        )


@lru_cache
def get_container() -> Container:
    return Container()
