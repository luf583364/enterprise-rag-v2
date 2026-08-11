"""Process-wide P2 wiring (in-memory).

Holds the dev/test singletons — KB registry, vector store, table-fact repo,
parser router, ingestion service, and the job table. All in-memory: persistence
(SQLite/Chroma/Qdrant) is swapped in behind the same interfaces in P2/P3 without
touching routes or domain code. Mirrors V1's single-orchestrator pattern but
with explicit, injectable dependencies instead of class-attribute caches."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from app.application.answer_service import AnswerService
from app.application.business_service import BusinessService, resolve_source_reference_date
from app.application.context_quality_cutover import ContextQualityCutover
from app.application.db_service import DbService
from app.application.delivery_planner import DeliveryPlanner
from app.application.evidence_assembler import EvidenceAssembler
from app.application.ingestion_service import IngestionService
from app.application.goal_routing_service import GoalRoutingService
from app.application.mapping_resolution_service import MappingResolutionService
from app.application.operating_analysis_service import OperatingAnalysisService
from app.application.operation_snapshot_service import OperationSnapshotService
from app.application.outbox_worker import drain
from app.application.plan_executor import PlanExecutor
from app.application.report_service import ReportService, SmokeAnalyticsPlanExecutor
from app.application.verified_snapshot_builder import VerifiedSnapshotBuilder
from app.application.report_render_service import ReportRenderService
from app.application.retrieval_service import RetrievalService
from app.application.workspace_routing_service import WorkspaceRoutingService
from app.core.app_config import get_app_config
from app.core.config import FeatureFlags, get_settings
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
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.agent_run.execution_plan import ExecutionPlanCompiler
from app.domain.agent_run.claim_verifier import ClaimBuilder, ClaimVerifier
from app.domain.agent_run.delta_replanner import DeltaReplanner
from app.domain.agent_run.planning import AgentAnalysisPlanner
from app.domain.agent_run.router import MainHierarchicalRouter
from app.domain.agent_run.sufficiency import EvidenceSufficiencyJudge
from app.domain.context.rewriter import LlmSemanticUnderstander
from app.domain.retrieval.planner import RetrievalIndexBinding, RetrievalPlanner
from app.domain.evidence.normalizers import default_normalizer_registry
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


def validate_query_routing_runtime_dependencies(
    flags: FeatureFlags,
    *,
    persistence_backend: str,
) -> None:
    """Fail before provider construction when a QR rollout combination is unsafe."""

    if flags.analysis_shadow_review_v1 and persistence_backend != "sqlite":
        raise RuntimeError("Analysis Shadow review requires SQLite persistence")

    if flags.document_rag_primary_v1:
        primary_requirements = {
            "analysis_directive_v1": flags.analysis_directive_v1,
            "authorized_resource_routing": flags.authorized_resource_routing,
            "delivery_view_model_v1": flags.delivery_view_model_v1,
        }
        missing = sorted(name for name, enabled in primary_requirements.items() if not enabled)
        if missing:
            raise RuntimeError("Document RAG Primary missing dependencies: " + ",".join(missing))

    if flags.authorized_resource_routing:
        routing_requirements = {
            "authorized_scope_grant": flags.authorized_scope_grant,
            "dynamic_kb_scope_catalog": flags.dynamic_kb_scope_catalog,
            "goal_routing_v1": flags.goal_routing_v1,
            "query_envelope_v1": flags.query_envelope_v1,
            "route_plan_v1": flags.route_plan_v1,
        }
        missing = sorted(name for name, enabled in routing_requirements.items() if not enabled)
        if missing:
            raise RuntimeError(
                "authorized resource routing missing dependencies: " + ",".join(missing)
            )

    if flags.pending_route_state:
        if persistence_backend != "sqlite":
            raise RuntimeError("pending route state requires SQLite persistence")
        pending_requirements = {
            "authorized_scope_grant": flags.authorized_scope_grant,
            "goal_routing_v1": flags.goal_routing_v1,
            "query_envelope_v1": flags.query_envelope_v1,
        }
        missing = sorted(name for name, enabled in pending_requirements.items() if not enabled)
        if missing:
            raise RuntimeError(f"pending route state missing dependencies: {','.join(missing)}")

    if flags.route_plan_shadow or flags.route_plan_v1:
        route_requirements = {
            "authorized_scope_grant": flags.authorized_scope_grant,
            "conversation_memory_actions": flags.conversation_memory_actions,
            "goal_routing_v1": flags.goal_routing_v1,
            "query_envelope_v1": flags.query_envelope_v1,
            "shared_context_tool": flags.shared_context_tool,
        }
        missing = sorted(name for name, enabled in route_requirements.items() if not enabled)
        if missing:
            raise RuntimeError(f"RoutePlan runtime missing dependencies: {','.join(missing)}")
    if flags.route_plan_v1 and not flags.pending_route_state:
        raise RuntimeError("RoutePlan main path requires bounded pending route state")
    if flags.route_plan_shadow and not flags.observability:
        raise RuntimeError("RoutePlan shadow requires observability")
    if flags.analysis_directive_v1:
        directive_requirements = {
            "goal_routing_v1": flags.goal_routing_v1,
            "query_envelope_v1": flags.query_envelope_v1,
            "route_plan_v1": flags.route_plan_v1,
        }
        missing = sorted(name for name, enabled in directive_requirements.items() if not enabled)
        if missing:
            raise RuntimeError("Analysis Directive missing dependencies: " + ",".join(missing))

    if flags.dynamic_kb_scope_catalog:
        catalog_requirements = {
            "authorized_scope_grant": flags.authorized_scope_grant,
            "query_envelope_v1": flags.query_envelope_v1,
        }
        missing = sorted(name for name, enabled in catalog_requirements.items() if not enabled)
        if missing:
            raise RuntimeError(
                "dynamic KB scope catalog missing dependencies: " + ",".join(missing)
            )

    if flags.execution_evidence_comparison:
        if persistence_backend != "sqlite":
            raise RuntimeError("Execution/Evidence comparison requires SQLite persistence")
        comparison_requirements = {
            "observability": flags.observability,
            "trace_lineage": flags.trace_lineage,
        }
        missing = sorted(name for name, enabled in comparison_requirements.items() if not enabled)
        if missing:
            raise RuntimeError(
                "Execution/Evidence comparison missing dependencies: " + ",".join(missing)
            )

    if flags.execution_evidence_shadow:
        shadow_requirements = {
            "authorized_scope_grant": flags.authorized_scope_grant,
            "execution_evidence_comparison": flags.execution_evidence_comparison,
            "observability": flags.observability,
            "query_envelope_v1": flags.query_envelope_v1,
            "route_plan_v1": flags.route_plan_v1,
            "trace_lineage": flags.trace_lineage,
        }
        missing = sorted(name for name, enabled in shadow_requirements.items() if not enabled)
        if missing:
            raise RuntimeError(
                "Execution/Evidence Shadow missing dependencies: " + ",".join(missing)
            )
        if persistence_backend != "sqlite":
            raise RuntimeError("Execution/Evidence Shadow requires SQLite persistence")
    if flags.analysis_shadow_v1:
        analysis_shadow_requirements = {
            "execution_evidence_shadow": flags.execution_evidence_shadow,
            "execution_evidence_comparison": flags.execution_evidence_comparison,
            "observability": flags.observability,
            "route_plan_v1": flags.route_plan_v1,
            "trace_lineage": flags.trace_lineage,
        }
        missing = sorted(
            name for name, enabled in analysis_shadow_requirements.items() if not enabled
        )
        if missing:
            raise RuntimeError("Analysis Shadow missing dependencies: " + ",".join(missing))
        if persistence_backend != "sqlite":
            raise RuntimeError("Analysis Shadow requires SQLite persistence")
    if flags.analysis_shadow_review_v1:
        analysis_review_requirements = {
            "analysis_shadow_v1": flags.analysis_shadow_v1,
            "observability": flags.observability,
        }
        missing = sorted(
            name for name, enabled in analysis_review_requirements.items() if not enabled
        )
        if missing:
            raise RuntimeError("Analysis Shadow review missing dependencies: " + ",".join(missing))
    if flags.delivery_view_model_v1:
        delivery_requirements = {
            "analysis_directive_v1": flags.analysis_directive_v1,
            "analysis_runtime": (
                flags.analysis_shadow_v1 or flags.document_rag_primary_v1
            ),
        }
        if flags.analysis_shadow_v1:
            delivery_requirements["observability"] = flags.observability
        missing = sorted(name for name, enabled in delivery_requirements.items() if not enabled)
        if missing:
            raise RuntimeError("Delivery View Model missing dependencies: " + ",".join(missing))
    if flags.delivery_view_sse_v1 and not flags.delivery_view_model_v1:
        raise RuntimeError("Delivery View SSE missing dependencies: delivery_view_model_v1")


class Container:
    def __init__(self) -> None:
        settings = get_settings()
        validate_query_routing_runtime_dependencies(
            settings.flags,
            persistence_backend=settings.persistence_backend,
        )
        app_config = get_app_config()
        business_analytics_db = _business_analytics_db_path(app_config.analytics)
        business_reference_date = resolve_source_reference_date(business_analytics_db)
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
            from app.infrastructure.persistence.sqlite_session_message_store import (
                SqliteSessionMessageStore,
            )

            self.session_message_store = SqliteSessionMessageStore(session_factory)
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
            self.session_message_store = None
            self.outbox = None
            self.evidence_store = None
            self.index_registry = None
            self.kb_registry = InMemoryKnowledgeRegistry()
            self.vector_store = InMemoryVectorStore(embedder=self.embedding_provider)
            self.badcase_store = BadCaseStore()
            self.jobs = InMemoryIngestionJobStore()
            self.file_quality_stats = {}
            self.experiment_store = InMemoryExperimentStore()

        self._replay_store = None
        self.replay_capture_service = None
        self.replay_access_service = None
        if settings.flags.restricted_replay:
            if session_factory is None:
                raise RuntimeError("restricted replay requires SQLite persistence")
            if (
                not settings.flags.server_session_memory
                or settings.server_session_memory_mode == "disabled"
            ):
                raise RuntimeError("restricted replay requires trusted top-level identity binding")
            from app.application.replay_service import (
                ReplayAccessService,
                ReplayCaptureService,
            )
            from app.infrastructure.persistence.sqlite_replay_store import SqliteReplayStore

            self._replay_store = SqliteReplayStore(
                session_factory,
                _ReplaySettingsSecret(settings.replay_encryption_key),
            )
            self.replay_capture_service = ReplayCaptureService(
                self._replay_store,
                retention_days=settings.replay_retention_days,
            )
            self.replay_access_service = ReplayAccessService(self._replay_store)

        (
            self.execution_evidence_comparison_store,
            self.execution_evidence_comparison_service,
        ) = build_execution_evidence_comparison_runtime(
            enabled=settings.flags.execution_evidence_comparison,
            session_factory=session_factory,
            replay_access=self.replay_access_service,
            retention_days=settings.execution_evidence_comparison_retention_days,
        )
        (
            self.analysis_shadow_comparison_store,
            self.analysis_shadow_comparison_service,
        ) = build_analysis_shadow_comparison_runtime(
            enabled=settings.flags.analysis_shadow_v1,
            session_factory=session_factory,
        )
        (
            self.analysis_shadow_review_store,
            self.analysis_shadow_evaluation_service,
        ) = build_analysis_shadow_evaluation_runtime(
            enabled=settings.flags.analysis_shadow_review_v1,
            comparison_store=self.analysis_shadow_comparison_store,
            session_factory=session_factory,
        )

        self.operation_snapshot_service = OperationSnapshotService(
            query_reader=self.observability_sink,
            audit_reader=(
                self.observability_sink if hasattr(self.observability_sink, "read_audit") else None
            ),
            span_reader=(
                self.observability_sink if hasattr(self.observability_sink, "read_spans") else None
            ),
            evidence_reader=self.evidence_store,
            comparison_reader=self.execution_evidence_comparison_store,
            shadow_reader=self.analysis_shadow_comparison_store,
        )

        self.pending_route_store = None
        self.route_clarification_service = None
        if settings.flags.pending_route_state:
            if session_factory is None:
                raise RuntimeError(
                    "pending route state requires an available SQLite session factory"
                )
            from app.application.route_clarification_service import RouteClarificationService
            from app.infrastructure.persistence.sqlite_pending_route_store import (
                SqlitePendingRouteStore,
            )

            self.pending_route_store = SqlitePendingRouteStore(session_factory)
            self.route_clarification_service = RouteClarificationService(
                self.pending_route_store,
                max_attempts=settings.pending_route_max_attempts,
                ttl_seconds=settings.pending_route_ttl_seconds,
            )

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
            index_binding_resolver=self.retrieval_index_binding_for_kb,
            is_file_enabled=lambda kb_id, file_id: self.file_store.is_enabled(kb_id, file_id),
            identifier_hybrid_enabled=settings.flags.identifier_hybrid_retrieval,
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
            identifier_hybrid_enabled=settings.flags.identifier_hybrid_retrieval,
        )
        self.generator = build_llm_generator(settings, app_config)
        self.context_quality_cutover = (
            ContextQualityCutover(settings) if settings.flags.context_quality_cutover else None
        )
        agent_run_registry_path = Path(
            app_config.agent_run.get("registry_path")
            or Path(__file__).resolve().parents[2] / "config" / "agent_run_registry.example.yaml"
        )
        if not agent_run_registry_path.is_absolute():
            agent_run_registry_path = Path(__file__).resolve().parents[2] / agent_run_registry_path
        self.agent_run_registry = AgentRunRegistry.from_yaml(agent_run_registry_path)
        from app.application.knowledge_scope_registry_provider import (
            ActiveKnowledgeScopeRegistryProvider,
            StaticScopeRegistryProvider,
        )

        self.scope_registry_provider = (
            ActiveKnowledgeScopeRegistryProvider(
                base_registry=self.agent_run_registry,
                knowledge_registry=self.kb_registry,
            )
            if settings.flags.dynamic_kb_scope_catalog
            else StaticScopeRegistryProvider(self.agent_run_registry)
        )
        goal_registry_path = Path(app_config.goal_registry.registry_path)
        if not goal_registry_path.is_absolute():
            goal_registry_path = Path(__file__).resolve().parents[2] / goal_registry_path
        self.goal_registry = GoalRegistry.from_yaml(goal_registry_path)
        self.route_plan_validator = RoutePlanValidator(self.goal_registry)
        from app.application.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
        from app.application.query_envelope_service import QueryEnvelopeService
        from app.application.runtime_snapshot_provider import RuntimeSnapshotProvider

        self.query_envelope_service = QueryEnvelopeService()
        self.legacy_chat_ingress_adapter = LegacyChatIngressAdapter()
        self.runtime_snapshot_provider = RuntimeSnapshotProvider(
            release_id=self.release_id,
            app_config=app_config,
            registry=self.agent_run_registry,
            registry_provider=self.scope_registry_provider,
        )
        # Batch 02 creates only the deterministic compiler seam. It is not
        # connected to the live chat path until its feature-flagged executor
        # and evidence gates are implemented in later batches.
        self.agent_analysis_planner = AgentAnalysisPlanner()
        self.execution_plan_compiler = ExecutionPlanCompiler()
        self.semantic_understander = (
            LlmSemanticUnderstander(self.generator) if self.generator is not None else None
        )
        # QR-08 is an isolated Query Routing boundary. Merely constructing it
        # cannot affect legacy chat; its own flag guard exits before model or
        # authorization work, and no Execution capability is injected here.
        self.goal_routing_service = GoalRoutingService(
            goal_registry=self.goal_registry,
            agent_registry=self.agent_run_registry,
            semantic_understanding=SemanticUnderstanding(self.semantic_understander),
            reference_date=business_reference_date,
            goal_routing_enabled=settings.flags.goal_routing_v1,
            authorized_scope_enabled=settings.flags.authorized_scope_grant,
            compact_date_range_enabled=settings.flags.compact_date_range_v1,
            relative_time_enabled=settings.flags.relative_time_v1,
            clock=lambda: datetime.now(UTC),
            grant_id_factory=lambda: f"grant:{uuid4().hex}",
            scope_registry_provider=self.scope_registry_provider,
        )
        self.route_plan_service = None
        self.route_plan_shadow_compare = None
        if settings.flags.route_plan_shadow or settings.flags.route_plan_v1:
            from app.application.route_plan_service import RoutePlanService

            route_plan_clarification, route_plan_pending_enabled = (
                build_route_plan_clarification_runtime(
                    authoritative=self.route_clarification_service,
                    shadow_enabled=settings.flags.route_plan_shadow,
                    main_enabled=settings.flags.route_plan_v1,
                    max_attempts=settings.pending_route_max_attempts,
                    ttl_seconds=settings.pending_route_ttl_seconds,
                )
            )
            self.route_plan_service = RoutePlanService(
                goal_routing=self.goal_routing_service,
                validator=self.route_plan_validator,
                clarification=route_plan_clarification,
                pending_enabled=route_plan_pending_enabled,
                clock=lambda: datetime.now(UTC),
                analysis_directive_enabled=settings.flags.analysis_directive_v1,
            )
        if settings.flags.route_plan_shadow:
            from app.application.route_plan_shadow_compare import RoutePlanShadowCompare
            from app.infrastructure.observability.route_comparison_store import (
                JsonlRouteComparisonStore,
            )

            self.route_plan_shadow_compare = RoutePlanShadowCompare(
                JsonlRouteComparisonStore(settings.observability_log_dir),
                clock=lambda: datetime.now(UTC),
            )
        self.authorized_resource_routing_service = None
        if settings.flags.authorized_resource_routing:
            from app.application.authorized_resource_routing_service import (
                AuthorizedResourceRoutingService,
            )

            self.authorized_resource_routing_service = AuthorizedResourceRoutingService(
                registry_provider=self.scope_registry_provider,
                knowledge_bases=self.kb_registry.list,
                release_id=self.release_id or "unreleased",
                index_version_for_kb=lambda kb_id: (
                    self.retrieval_index_binding_for_kb(kb_id).index_version
                    or "unavailable"
                ),
                # Legacy active collections are intentionally queryable with an
                # unset EvidencePack.index_version. Document Primary must not
                # reinterpret that supported compatibility contract as an
                # unavailable resource; authorization and retrieval remain
                # bound to the selected KB IDs and release provenance.
                require_active_index_versions=False,
                clock=lambda: datetime.now(UTC),
            )
        self.legacy_execution_intent_adapter = None
        if settings.flags.route_plan_v1:
            from app.application.legacy_execution_intent_adapter import (
                LegacyExecutionIntentAdapter,
            )

            self.legacy_execution_intent_adapter = LegacyExecutionIntentAdapter(
                self.route_plan_validator,
                clock=lambda: datetime.now(UTC),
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
            relative_time_enabled=settings.flags.relative_time_v1,
        )
        self.answer_service = AnswerService(
            self.retrieval_service,
            generator=self.generator,
            generation_config=app_config.generation,
            context_config=app_config.context,
            query_policy=app_config.query_policy,
            context_assembly_enabled=settings.flags.context_budget_assembly,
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
            driver_waybill_lookup_enabled=settings.flags.driver_waybill_lookup_v1,
        )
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
            compact_date_range_enabled=settings.flags.compact_date_range_v1,
            relative_time_enabled=settings.flags.relative_time_v1,
            source_reference_date=business_reference_date,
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
        # EE-06: contract-only Evidence ingress. It receives the already sealed
        # ExecutionResultBatch and never imports or calls tools/data providers.
        self.evidence_ingress = EvidenceAssembler(default_normalizer_registry())
        self.evidence_assembler = self.evidence_ingress
        execution_evidence_runtime = build_execution_evidence_shadow_runtime(
            enabled=settings.flags.execution_evidence_shadow,
            comparison_service=self.execution_evidence_comparison_service,
            evidence_assembler=self.evidence_ingress,
            registry=self.agent_run_registry,
            capability_csv=settings.execution_evidence_shadow_capabilities,
            safe_db_slot_csv=settings.execution_evidence_shadow_safe_db_slots,
            runtime_data_profile_id=str(app_config.analytics.get("source_profile") or "smoke"),
            observability_sink=self.observability_sink,
        )
        self.execution_evidence_shadow = execution_evidence_runtime
        self.document_rag_primary_runtime = None
        if settings.flags.analysis_shadow_v1:
            if (
                execution_evidence_runtime is None
                or self.analysis_shadow_comparison_service is None
            ):
                raise RuntimeError("Analysis Shadow requires Execution/Evidence Shadow and Store")
            from app.application.analysis_passive_shadow import AnalysisPassiveShadow
            from app.application.analysis_shadow_runner import AnalysisShadowRunner

            delivery_shadow = build_delivery_shadow_runtime(
                enabled=settings.flags.delivery_view_model_v1,
                observability_sink=self.observability_sink,
            )
            analysis_runtime = AnalysisPassiveShadow(
                execution_evidence_shadow=execution_evidence_runtime,
                runner=AnalysisShadowRunner(
                    retention_days=settings.analysis_shadow_retention_days,
                    max_claims=settings.analysis_shadow_max_claims,
                    max_comparison_cells=(settings.analysis_shadow_max_comparison_cells),
                    max_duration_ms=settings.analysis_shadow_max_duration_ms,
                    delivery_shadow=delivery_shadow,
                ),
                comparison_service=self.analysis_shadow_comparison_service,
            )
            self.execution_evidence_shadow = analysis_runtime
        if settings.flags.document_rag_primary_v1:
            from app.application.analysis_passive_shadow import AnalysisPassiveShadow
            from app.application.analysis_shadow_runner import AnalysisShadowRunner
            from app.application.delivery_shadow_v1 import DeliveryShadowV1
            from app.application.document_rag_primary_runtime import (
                DocumentRagPrimaryRuntime,
            )

            primary_execution_evidence = (
                build_document_rag_execution_evidence_runtime(
                    evidence_assembler=self.evidence_ingress,
                    registry=self.agent_run_registry,
                    runtime_data_profile_id=str(
                        app_config.analytics.get("source_profile") or "smoke"
                    ),
                    observability_sink=self.observability_sink,
                )
            )
            primary_analysis = AnalysisPassiveShadow(
                execution_evidence_shadow=primary_execution_evidence,
                runner=AnalysisShadowRunner(
                    retention_days=settings.analysis_shadow_retention_days,
                    max_claims=settings.analysis_shadow_max_claims,
                    max_comparison_cells=settings.analysis_shadow_max_comparison_cells,
                    max_duration_ms=settings.analysis_shadow_max_duration_ms,
                    delivery_shadow=DeliveryShadowV1(
                        observability_sink=self.observability_sink
                    ),
                ),
                comparison_service=None,
            )
            self.document_rag_primary_runtime = DocumentRagPrimaryRuntime(
                primary_analysis
            )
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
            markdown_structural_ingestion=settings.flags.markdown_structural_ingestion,
            markdown_chunk_target_chars=settings.markdown_chunk_target_chars,
            markdown_chunk_overlap_chars=settings.markdown_chunk_overlap_chars,
        )

    def retrieval_index_binding_for_kb(
        self,
        kb_id: str | None,
    ) -> RetrievalIndexBinding:
        if self.embedding_required and self.embedding_provider is None:
            raise EmbeddingError(
                "智谱 embedding-3 未配置；请检查 EMBEDDING_API_KEY，"
                "系统已禁止使用本地 embedding 静默回退。"
            )
        if self.index_registry is None or not kb_id:
            return RetrievalIndexBinding(collection=_COLLECTION, index_version=None)
        active = self.index_registry.resolve_active_version(
            kb_id,
            current_fingerprint=self.embedding_fingerprint,
        )
        if active is None:
            return RetrievalIndexBinding(collection=_COLLECTION, index_version=None)
        return RetrievalIndexBinding(
            collection=str(active["collection"]),
            index_version=str(active["index_id"]),
        )

    def collection_for_kb(self, kb_id: str | None) -> str:
        return self.retrieval_index_binding_for_kb(kb_id).collection

    def ingestion_collection_for_kb(self, kb_id: str | None) -> str:
        if self.index_registry is None or not kb_id:
            return _COLLECTION
        return self.index_registry.ingestion_collection(kb_id)


def build_route_plan_clarification_runtime(
    *,
    authoritative: object | None,
    shadow_enabled: bool,
    main_enabled: bool,
    max_attempts: int,
    ttl_seconds: int,
) -> tuple[object | None, bool]:
    """Select authoritative or non-persisting clarification at the flag seam."""

    if main_enabled:
        if authoritative is None:
            raise RuntimeError("RoutePlan main path requires bounded pending route state")
        return authoritative, True
    if not shadow_enabled:
        return None, False

    from app.application.route_clarification_service import RouteClarificationService
    from app.infrastructure.persistence.non_persisting_pending_route_store import (
        NonPersistingPendingRouteStore,
    )

    return (
        RouteClarificationService(
            NonPersistingPendingRouteStore(),
            max_attempts=max_attempts,
            ttl_seconds=ttl_seconds,
        ),
        True,
    )


def build_execution_evidence_comparison_runtime(
    *,
    enabled: bool,
    session_factory,
    replay_access: object | None,
    retention_days: int,
) -> tuple[object | None, object | None]:
    """Construct the real EE-11 Store/service only at the enabled boundary."""

    if not enabled:
        return None, None
    if session_factory is None:
        raise RuntimeError(
            "Execution/Evidence comparison requires an available SQLite session factory"
        )
    from app.application.execution_evidence_comparison_service import (
        ExecutionEvidenceComparisonService,
    )
    from app.infrastructure.persistence.sqlite_execution_evidence_comparison_store import (
        SqliteExecutionEvidenceComparisonStore,
    )

    store = SqliteExecutionEvidenceComparisonStore(session_factory)
    return store, ExecutionEvidenceComparisonService(
        store,
        replay_access=replay_access,
        retention_days=retention_days,
    )


def build_analysis_shadow_comparison_runtime(
    *,
    enabled: bool,
    session_factory,
) -> tuple[object | None, object | None]:
    if not enabled:
        return None, None
    if session_factory is None:
        raise RuntimeError(
            "Analysis Shadow comparison requires an available SQLite session factory"
        )
    from app.application.analysis_shadow_comparison_service import (
        AnalysisShadowComparisonService,
    )
    from app.infrastructure.persistence.sqlite_analysis_shadow_store import (
        SqliteAnalysisShadowComparisonStore,
    )

    store = SqliteAnalysisShadowComparisonStore(session_factory)
    return store, AnalysisShadowComparisonService(store)


def build_analysis_shadow_evaluation_runtime(
    *,
    enabled: bool,
    comparison_store,
    session_factory,
) -> tuple[object | None, object | None]:
    if not enabled:
        return None, None
    if comparison_store is None or session_factory is None:
        raise RuntimeError("Analysis Shadow evaluation requires Comparison Store and SQLite")
    from app.application.analysis_shadow_evaluation_service import (
        AnalysisShadowEvaluationService,
    )
    from app.infrastructure.persistence.sqlite_analysis_shadow_review_store import (
        SqliteAnalysisShadowReviewStore,
    )

    review_store = SqliteAnalysisShadowReviewStore(session_factory)
    return review_store, AnalysisShadowEvaluationService(
        comparison_store,
        review_store,
    )


def build_delivery_shadow_runtime(
    *,
    enabled: bool,
    observability_sink,
):
    """Construct D3 only at the passive, payload-free observability seam."""

    if not enabled:
        return None
    if observability_sink is None:
        raise RuntimeError("Delivery View Model requires Observability")
    from app.application.delivery_shadow_v1 import DeliveryShadowV1

    return DeliveryShadowV1(observability_sink=observability_sink)


def build_execution_evidence_shadow_runtime(
    *,
    enabled: bool,
    comparison_service,
    evidence_assembler: EvidenceAssembler,
    registry: AgentRunRegistry,
    capability_csv: str,
    safe_db_slot_csv: str,
    runtime_data_profile_id: str,
    observability_sink,
):
    """Build EE-13 only for an explicit non-production, allowlisted profile."""

    if not enabled:
        return None
    if comparison_service is None:
        raise RuntimeError("Execution/Evidence Shadow requires Comparison runtime")
    profile_id = runtime_data_profile_id.strip()
    if profile_id not in {"smoke", "validation_snapshot"}:
        raise RuntimeError("Execution/Evidence Shadow is limited to smoke/validation_snapshot")
    capabilities = tuple(
        dict.fromkeys(item.strip() for item in capability_csv.split(",") if item.strip())
    )
    if not capabilities:
        raise RuntimeError("Execution/Evidence Shadow capability allowlist is empty")
    supported = {
        "business_lookup",
        "knowledge_search",
        "descriptive_analytics",
    }
    unknown = sorted(set(capabilities) - supported)
    if unknown:
        raise RuntimeError(
            "Execution/Evidence Shadow has unsupported capabilities: " + ",".join(unknown)
        )

    knowledge_source = registry.knowledge_source_id()
    analytics_sources = registry.enabled_sources("analytics")
    analytics_source = analytics_sources[0].source_id if analytics_sources else None
    sources: dict[str, str] = {}
    for capability_id in capabilities:
        source_id = knowledge_source if capability_id == "knowledge_search" else analytics_source
        if source_id is None:
            raise RuntimeError(
                f"Execution/Evidence Shadow has no enabled source for {capability_id}"
            )
        sources[capability_id] = source_id

    from app.application.execution_evidence_shadow import ExecutionEvidenceShadow

    return ExecutionEvidenceShadow(
        comparison_service=comparison_service,
        evidence_assembler=evidence_assembler,
        allowed_capability_ids=capabilities,
        source_ids_by_capability=sources,
        runtime_data_profile_id=profile_id,
        safe_db_slots=tuple(
            dict.fromkeys(item.strip() for item in safe_db_slot_csv.split(",") if item.strip())
        ),
        observability_sink=observability_sink,
    )


def build_document_rag_execution_evidence_runtime(
    *,
    evidence_assembler: EvidenceAssembler,
    registry: AgentRunRegistry,
    runtime_data_profile_id: str,
    observability_sink,
):
    """Build the authoritative document Evidence path without Shadow storage.

    The runtime consumes the same single authorized ``knowledge_search``
    result as the chat path. Comparison persistence is deliberately absent;
    enabling or disabling any Shadow observer cannot change Primary output.
    """

    profile_id = runtime_data_profile_id.strip()
    if not profile_id:
        raise RuntimeError("Document RAG Primary requires a runtime data profile")
    source_id = registry.knowledge_source_id()
    if source_id is None:
        raise RuntimeError("Document RAG Primary has no enabled knowledge source")

    from app.application.execution_evidence_shadow import ExecutionEvidenceShadow

    return ExecutionEvidenceShadow(
        comparison_service=None,
        evidence_assembler=evidence_assembler,
        allowed_capability_ids=("knowledge_search",),
        source_ids_by_capability={"knowledge_search": source_id},
        runtime_data_profile_id=profile_id,
        safe_db_slots=(),
        observability_sink=observability_sink,
    )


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


class _ReplaySettingsSecret:
    """Expose only the replay secret through the existing SecretProvider port."""

    def __init__(self, secret) -> None:
        self._secret = secret

    def get(self, name: str) -> str | None:
        if name != "REPLAY_ENCRYPTION_KEY":
            return None
        value = self._secret.get_secret_value().strip()
        return value or None
