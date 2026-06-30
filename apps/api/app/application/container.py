"""Process-wide P2 wiring (in-memory).

Holds the dev/test singletons — KB registry, vector store, table-fact repo,
parser router, ingestion service, and the job table. All in-memory: persistence
(SQLite/Chroma/Qdrant) is swapped in behind the same interfaces in P2/P3 without
touching routes or domain code. Mirrors V1's single-orchestrator pattern but
with explicit, injectable dependencies instead of class-attribute caches."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from app.application.answer_service import AnswerService
from app.application.db_service import DbService
from app.application.ingestion_service import IngestionService
from app.application.mapping_resolution_service import MappingResolutionService
from app.application.retrieval_service import RetrievalService
from app.core.app_config import get_app_config
from app.core.config import get_settings
from app.domain.db.catalog import build_query_catalog
from app.domain.ingestion.models import IngestionJob
from app.infrastructure.ocr.factory import build_parser_router
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry
from app.domain.observability.badcase import BadCaseStore
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.registry import InMemoryMappingRegistry, MappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository, TableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore, ReviewStore
from app.infrastructure.embedding.factory import build_embedding_provider
from app.infrastructure.db.factory import build_sql_executor
from app.infrastructure.llm.factory import build_llm_generator
from app.infrastructure.observability.factory import build_observability_sink
from app.infrastructure.storage.file_store import FileStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore

_COLLECTION = "kb_default"


def build_persistence_repos(
    backend: str, database_url: str
) -> tuple[MappingRegistry, ReviewStore, TableFactRepository]:
    """Pick in-memory or SQLite-backed repos by config. SQLite makes the
    learn-once-apply-many registry + extracted facts survive a restart; memory
    (the default) keeps tests fast."""
    if backend == "sqlite":
        from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
        from app.infrastructure.persistence.sqlite_repos import (
            SqliteMappingRegistry,
            SqliteReviewStore,
            SqliteTableFactRepository,
        )

        if database_url.startswith("sqlite:///"):
            Path(database_url[len("sqlite:///") :]).parent.mkdir(parents=True, exist_ok=True)
        engine = make_engine(database_url)
        init_db(engine)
        session_factory = make_session_factory(engine)
        return (
            SqliteMappingRegistry(session_factory),
            SqliteReviewStore(session_factory),
            SqliteTableFactRepository(session_factory),
        )
    return InMemoryMappingRegistry(), InMemoryReviewStore(), InMemoryTableFactRepository()


class Container:
    def __init__(self) -> None:
        settings = get_settings()
        app_config = get_app_config()
        self.observability_sink = build_observability_sink(settings)
        self.badcase_store = BadCaseStore()
        self.embedding_provider = build_embedding_provider(settings, app_config)
        self.kb_registry = InMemoryKnowledgeRegistry()
        self.vector_store = InMemoryVectorStore(embedder=self.embedding_provider)
        self.parser_router = build_parser_router(settings)
        self.file_store = FileStore()
        self.mapping_registry, self.review_store, self.table_fact_repo = build_persistence_repos(
            settings.persistence_backend, settings.database_url
        )
        self.mapping_resolution = MappingResolutionService(self.mapping_registry, self.review_store)
        self.retrieval_planner = RetrievalPlanner(
            self.table_fact_repo, self.vector_store, collection=_COLLECTION
        )
        self.collection = _COLLECTION
        self.retrieval_service = RetrievalService(self.retrieval_planner)
        self.generator = build_llm_generator(settings, app_config)
        self.answer_service = AnswerService(self.retrieval_service, generator=self.generator)
        self.sql_executor = build_sql_executor(settings, app_config)
        self.query_catalog = build_query_catalog(app_config)
        self.db_service = DbService(
            self.sql_executor,
            catalog=self.query_catalog,
            default_role=app_config.governed_query.default_role,
            observability_sink=self.observability_sink,
        )
        self.jobs: dict[str, IngestionJob] = {}
        self.file_quality_stats: dict[str, dict[str, int]] = {}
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
