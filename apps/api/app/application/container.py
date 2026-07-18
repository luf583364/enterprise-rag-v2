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
from app.application.business_service import BusinessService
from app.application.db_service import DbService
from app.application.delivery_planner import DeliveryPlanner
from app.application.evidence_assembler import EvidenceAssembler
from app.application.ingestion_service import IngestionService
from app.application.mapping_resolution_service import MappingResolutionService
from app.application.operating_analysis_service import OperatingAnalysisService
from app.application.outbox_worker import drain
from app.application.plan_executor import PlanExecutor
from app.application.report_service import ReportService, SmokeAnalyticsPlanExecutor
from app.application.verified_snapshot_builder import VerifiedSnapshotBuilder
from app.application.report_render_service import ReportRenderService
from app.application.retrieval_service import RetrievalService
from app.application.workspace_routing_service import WorkspaceRoutingService
from app.core.app_config import get_app_config
from app.core.config import get_settings
from app.domain.db.catalog import build_query_catalog
from app.infrastructure.ocr.factory import build_parser_router
from app.infrastructure.persistence.experiment_store import InMemoryExperimentStore
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.pdf_renderer import PdfReportRenderer
from app.domain.ingestion.job_store import InMemoryIngestionJobStore
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry
from app.domain.observability.badcase import BadCaseStore
from app.domain.analytics.product_knowledge_binding import (
    ProductKnowledgeRegistry,
    resolve_registry_path,
)
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.execution_plan import ExecutionPlanCompiler
from app.domain.agent_run.claim_verifier import ClaimBuilder, ClaimVerifier
from app.domain.agent_run.delta_replanner import DeltaReplanner
from app.domain.agent_run.planning import AgentAnalysisPlanner
from app.domain.agent_run.router import MainHierarchicalRouter
from app.domain.agent_run.sufficiency import EvidenceSufficiencyJudge
from app.domain.context.rewriter import LlmSemanticUnderstander
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.registry import InMemoryMappingRegistry, MappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository, TableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore, ReviewStore
from app.infrastructure.embedding.factory import build_embedding_provider
from app.infrastructure.embedding.base import EmbeddingError, embedding_fingerprint
from app.infrastructure.db.factory import build_sql_executor
from app.infrastructure.llm.factory import (
    build_llm_generator,
    build_query_rewriter,
    build_question_decomposer,
    build_workspace_intent_fallback,
)
from app.infrastructure.observability.factory import build_observability_sink
from app.infrastructure.rerank.factory import build_reranker, reranker_config
from app.infrastructure.secrets import EnvSecretProvider
from app.infrastructure.storage.file_store import FileStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore

_COLLECTION = "kb_default"


def make_state_session_factory(database_url: str):
    """One engine/session-factory for the whole app-state store (mappings,
    facts, and — P0-1 — KB registry, jobs, vectors, bad cases, sessions)."""
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory

    if database_url.startswith("sqlite:///"):
        Path(database_url[len("sqlite:///") :]).parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(database_url)
    init_db(engine)
    return make_session_factory(engine)


def build_persistence_repos(
    backend: str, database_url: str, session_factory=None
) -> tuple[MappingRegistry, ReviewStore, TableFactRepository]:
    """Pick in-memory or SQLite-backed repos by config. SQLite makes the
    learn-once-apply-many registry + extracted facts survive a restart; memory
    (the default) keeps tests fast."""
    if backend == "sqlite":
        from app.infrastructure.persistence.sqlite_repos import (
            SqliteMappingRegistry,
            SqliteReviewStore,
            SqliteTableFactRepository,
        )

        session_factory = session_factory or make_state_session_factory(database_url)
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
        self.embedding_provider = build_embedding_provider(settings, app_config)
        self.embedding_fingerprint = embedding_fingerprint(self.embedding_provider)
        self.embedding_required = bool(app_config.embedding.get("require_provider", False)) and (
            settings.app_env != "test"
        )
        self.parser_router = build_parser_router(settings)
        self.file_store = FileStore()
        self.secret_provider = EnvSecretProvider()

        # P0-1 (plan doc): persistence_backend=sqlite swaps EVERY app-state
        # store to the durable implementations behind unchanged interfaces —
        # KB registry, vector store, jobs/quality (dict-compatible), bad
        # cases, plus the existing mapping/review/fact repos. Memory stays
        # the default so tests run without a database. The sqlite classes
        # are skeletons until Codex lands P0-1; flipping the flag before
        # that raises NotImplementedError by design (loud, not silent).
        if settings.persistence_backend == "sqlite":
            from app.infrastructure.persistence.experiment_store import SqliteExperimentStore
            from app.infrastructure.persistence.sqlite_badcase import SqliteBadCaseStore
            from app.infrastructure.persistence.sqlite_registry import (
                SqliteIngestionJobStore,
                SqliteKnowledgeRegistry,
                SqliteQualityStatsStore,
            )
            from app.infrastructure.vector.sqlite_store import SqliteVectorStore
            from app.domain.knowledge_base.index_registry import IndexVersionRegistry

            session_factory = make_state_session_factory(settings.database_url)
            self.state_sessions = session_factory
            from app.infrastructure.observability.evidence_store import SqliteEvidenceStore
            from app.infrastructure.observability.outbox import SqliteOutboxStore

            self.outbox = SqliteOutboxStore(session_factory)
            self.evidence_store = SqliteEvidenceStore(session_factory)
            self.index_registry = IndexVersionRegistry(session_factory)
            self.kb_registry = SqliteKnowledgeRegistry(session_factory)
            self.vector_store = SqliteVectorStore(session_factory, embedder=self.embedding_provider)
            self.badcase_store = SqliteBadCaseStore(session_factory)
            self.jobs = SqliteIngestionJobStore(session_factory)
            self.file_quality_stats = SqliteQualityStatsStore(session_factory)
            self.experiment_store = SqliteExperimentStore(session_factory)
        else:
            session_factory = None
            self.state_sessions = None
            self.outbox = None
            self.evidence_store = None
            self.index_registry = None
            self.kb_registry = InMemoryKnowledgeRegistry()
            self.vector_store = InMemoryVectorStore(embedder=self.embedding_provider)
            self.badcase_store = BadCaseStore()
            self.jobs = InMemoryIngestionJobStore()
            self.file_quality_stats = {}
            self.experiment_store = InMemoryExperimentStore()

        # P6 reproducibility spine: pin the release that was active at process
        # start; every QueryLogRecord/AuditRecord this process writes carries
        # it. None when no snapshot exists (fresh dev env) — nothing breaks.
        from app.application.release_service import current_release_id

        self.release_id = current_release_id(settings.release_manifest_dir)

        self.mapping_registry, self.review_store, self.table_fact_repo = build_persistence_repos(
            settings.persistence_backend, settings.database_url, session_factory
        )
        self.mapping_resolution = MappingResolutionService(self.mapping_registry, self.review_store)
        self.retrieval_planner = RetrievalPlanner(
            self.table_fact_repo,
            self.vector_store,
            collection=_COLLECTION,
            collection_resolver=self.collection_for_kb,
            is_file_enabled=lambda kb_id, file_id: self.file_store.is_enabled(kb_id, file_id),
        )
        self.collection = _COLLECTION
        # Reranker (retrieval.reranker config): built when enabled + model
        # present, None otherwise. shadow=true keeps it OFF the live chat path
        # (experiment platform only); shadow=false attaches it live (V1's
        # live/shadow semantics, honored verbatim from the migrated config).
        self.reranker = build_reranker(settings, app_config)
        live_reranker = (
            self.reranker
            if self.reranker is not None
            and not bool(reranker_config(app_config).get("shadow", True))
            else None
        )
        retrieval_top_k = int(app_config.retrieval.get("retrieval_k") or 5)
        self.retrieval_service = RetrievalService(
            self.retrieval_planner,
            reranker=live_reranker,
            default_top_k=retrieval_top_k,
            query_policy=app_config.query_policy,
            context_config=app_config.context,
            min_evidence_score=float(app_config.retrieval.get("min_evidence_score") or 0.0),
            embedding_fingerprint=self.embedding_fingerprint,
        )
        self.generator = build_llm_generator(settings, app_config)
        agent_run_registry_path = Path(
            app_config.agent_run.get("registry_path")
            or Path(__file__).resolve().parents[2] / "config" / "agent_run_registry.example.yaml"
        )
        if not agent_run_registry_path.is_absolute():
            agent_run_registry_path = Path(__file__).resolve().parents[2] / agent_run_registry_path
        self.agent_run_registry = AgentRunRegistry.from_yaml(agent_run_registry_path)
        # Batch 02 creates only the deterministic compiler seam. It is not
        # connected to the live chat path until its feature-flagged executor
        # and evidence gates are implemented in later batches.
        self.agent_analysis_planner = AgentAnalysisPlanner()
        self.execution_plan_compiler = ExecutionPlanCompiler()
        self.semantic_understander = (
            LlmSemanticUnderstander(self.generator) if self.generator is not None else None
        )
        self.question_decomposer = build_question_decomposer(settings, app_config)
        self.query_rewriter = build_query_rewriter(settings, app_config)
        workspace_routing_config = app_config.workspace_routing
        from app.domain.workspace.intent_router import WorkspaceIntentRouter

        legacy_intent_router = WorkspaceIntentRouter(
            fallback=build_workspace_intent_fallback(settings, app_config),
            fallback_confidence_threshold=float(
                workspace_routing_config.get("llm_min_confidence") or 0.80
            ),
        )
        self.workspace_routing_service = WorkspaceRoutingService(
            legacy_intent_router,
            observability_sink=self.observability_sink,
            release_id=self.release_id,
            fallback_timeout_seconds=float(
                workspace_routing_config.get("llm_timeout_seconds") or 3.0
            ),
        )
        self.main_hierarchical_router = MainHierarchicalRouter(legacy_intent_router)
        self.operating_analysis_service = OperatingAnalysisService(
            registry=self.agent_run_registry,
            legacy_router=legacy_intent_router,
            planner=self.agent_analysis_planner,
            compiler=self.execution_plan_compiler,
        )
        self.answer_service = AnswerService(
            self.retrieval_service,
            generator=self.generator,
            generation_config=app_config.generation,
            context_config=app_config.context,
            query_policy=app_config.query_policy,
        )
        self.sql_executor = build_sql_executor(
            settings, app_config, secret_provider=self.secret_provider
        )
        self.query_catalog = build_query_catalog(app_config)
        self.db_service = DbService(
            self.sql_executor,
            catalog=self.query_catalog,
            default_role=app_config.governed_query.default_role,
            observability_sink=self.observability_sink,
            release_id=self.release_id,
            outbox=self.outbox,
        )
        business_analytics_db = _business_analytics_db_path(app_config.analytics)
        product_registry_path = resolve_registry_path(
            app_config.analytics.get("product_knowledge_bindings_path"),
            repo_root=Path(__file__).resolve().parents[4],
        )
        product_registry = ProductKnowledgeRegistry.from_yaml(product_registry_path)
        self.business_service = BusinessService(
            generator=self.generator,
            database_path=business_analytics_db,
            observability_sink=self.observability_sink,
            release_id=self.release_id,
            retrieval_service=self.retrieval_service,
            enrichment_config=app_config.analytics.get("enrichment", {}),
            product_registry=product_registry,
            source_profile=str(app_config.analytics.get("source_profile") or "smoke"),
            source_name=str(app_config.analytics.get("source_name") or "Sales Smoke Dataset"),
            source_limitations=list(app_config.analytics.get("source_limitations") or []),
        )
        from app.application.agent_tools import (
            BusinessLookupTool,
            DescriptiveAnalyticsTool,
            KnowledgeSearchTool,
            ReportGenerateTool,
        )

        self.plan_executor = PlanExecutor(
            [
                DescriptiveAnalyticsTool(self.business_service),
                BusinessLookupTool(self.db_service),
                KnowledgeSearchTool(self.retrieval_service),
                ReportGenerateTool(),
            ]
        )
        self.evidence_assembler = EvidenceAssembler()
        self.evidence_sufficiency_judge = EvidenceSufficiencyJudge()
        self.delta_replanner = DeltaReplanner()
        self.claim_builder = ClaimBuilder()
        self.claim_verifier = ClaimVerifier()
        self.verified_snapshot_builder = VerifiedSnapshotBuilder()
        report_sessions = session_factory or make_state_session_factory(settings.database_url)
        from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore

        self.report_store = SqliteReportStore(report_sessions)
        self.report_service = ReportService(
            self.report_store,
            analytics=SmokeAnalyticsPlanExecutor(business_analytics_db),
            release_id=self.release_id,
            source_profile=str(app_config.analytics.get("source_profile") or "smoke"),
            source_name=str(app_config.analytics.get("source_name") or "Sales Smoke Dataset"),
            source_limitations=list(app_config.analytics.get("source_limitations") or []),
        )
        self.delivery_planner = DeliveryPlanner(report_service=self.report_service)
        self.report_render_service = ReportRenderService()
        self.report_html_renderer = HtmlReportRenderer()
        self.report_pdf_enabled = settings.flags.report_pdf
        self.report_pdf_timeout_seconds = settings.report_pdf_timeout_seconds
        self.report_pdf_max_concurrency = settings.report_pdf_max_concurrency
        self.report_pdf_max_detail_rows = settings.report_pdf_max_detail_rows
        self.report_pdf_max_file_size_bytes = settings.report_pdf_max_file_size_bytes
        self.report_pdf_renderer = PdfReportRenderer(
            timeout_seconds=settings.report_pdf_timeout_seconds,
            max_concurrency=settings.report_pdf_max_concurrency,
            max_file_size_bytes=settings.report_pdf_max_file_size_bytes,
        )
        if self.outbox is not None:
            drain(self.outbox, self.observability_sink, batch=100)
        # TM-1: tables are auto-inferred; high-confidence → facts, low → review
        # queue / kept as text. No column is ever guessed (D5 discipline).
        self.ingestion_service = IngestionService(
            self.parser_router,
            self.vector_store,
            self.table_fact_repo,
            collection=_COLLECTION,
            collection_resolver=self.ingestion_collection_for_kb,
            mapping_resolution=self.mapping_resolution,
        )

    def collection_for_kb(self, kb_id: str | None) -> str:
        if self.embedding_required and self.embedding_provider is None:
            raise EmbeddingError(
                "智谱 embedding-3 未配置；请检查 EMBEDDING_API_KEY，"
                "系统已禁止使用本地 embedding 静默回退。"
            )
        if self.index_registry is None or not kb_id:
            return _COLLECTION
        self.index_registry.assert_embedding_compatible(kb_id, self.embedding_fingerprint)
        return self.index_registry.active_collection(kb_id)

    def ingestion_collection_for_kb(self, kb_id: str | None) -> str:
        if self.index_registry is None or not kb_id:
            return _COLLECTION
        from app.domain.knowledge_base.index_registry import staging_collection_name

        return staging_collection_name(kb_id)


@lru_cache
def get_container() -> Container:
    return Container()


def _business_analytics_db_path(analytics_config: dict) -> Path:
    configured = str(analytics_config.get("database_path") or "").strip()
    if not configured:
        return Path(__file__).resolve().parents[2] / "data" / "sales_smoke.db"
    path = Path(configured)
    if path.is_absolute():
        return path
    return Path(__file__).resolve().parents[4] / path
