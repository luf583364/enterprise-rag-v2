"""Process-wide P2 wiring (in-memory).

Holds the dev/test singletons — KB registry, vector store, table-fact repo,
parser router, ingestion service, and the job table. All in-memory: persistence
(SQLite/Chroma/Qdrant) is swapped in behind the same interfaces in P2/P3 without
touching routes or domain code. Mirrors V1's single-orchestrator pattern but
with explicit, injectable dependencies instead of class-attribute caches."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
import logging
from pathlib import Path
from uuid import uuid4

from pydantic import SecretStr

from app.application.orchestration.answer_service import AnswerService
from app.application.delivery.verified_section_delivery import verified_section_consumer
from app.application.data_services.business_service import (
    BusinessService,
    resolve_source_reference_date,
)
from app.application.conversation.conversation_title_service import ConversationTitleService
from app.application.data_services.db_service import DbService
from app.application.delivery.delivery_planner import DeliveryPlanner
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.ingestion.ingestion_service import IngestionArtifactBindingV1, IngestionService
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.data_services.mapping_resolution_service import MappingResolutionService
from app.application.observability.operation_snapshot_service import OperationSnapshotService
from app.application.observability.operation_review_service import OperationReviewService
from app.application.observability.outbox_worker import drain_startup
from app.application.execution.plan_executor import PlanExecutor
from app.application.reporting.report_service import ReportService, SmokeAnalyticsPlanExecutor
from app.application.delivery.report_delivery_snapshot_v1 import ReportDeliverySnapshotProjectorV1
from app.application.analysis.verified_snapshot_builder import VerifiedSnapshotBuilder
from app.application.reporting.report_render_service import ReportRenderService
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.application.query_routing.workspace_routing_service import WorkspaceRoutingService
from app.core.app_config import get_app_config
from app.core.config import FeatureFlags, get_settings
from app.domain.db.catalog import build_query_catalog
from app.infrastructure.ocr.factory import build_parser_router
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.pdf_renderer import PdfReportRenderer
from app.domain.ingestion.job_store import InMemoryIngestionJobStore
from app.domain.ingestion.models import IngestionJob
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    KnowledgeBaseContentVersion,
    is_live_document_revision_binding,
)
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
from app.domain.agent_run.sufficiency import EvidenceSufficiencyJudge
from app.domain.context.rewriter import LlmSemanticUnderstander
from app.domain.retrieval.planner import RetrievalIndexBinding, RetrievalPlanner
from app.domain.retrieval.policy import RetrievalProfile
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.table_facts.registry import InMemoryMappingRegistry, MappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository, TableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore, ReviewStore
from app.infrastructure.embedding.factory import build_embedding_provider
from app.infrastructure.embedding.base import EmbeddingError, embedding_fingerprint
from app.infrastructure.db.factory import build_sql_executor
from app.infrastructure.llm.factory import (
    build_attachment_semantic_completion,
    build_conversation_title_generator,
    build_knowledge_base_profile_generator,
    build_llm_generator,
    build_query_rewriter,
    build_question_decomposer,
    build_semantic_understander,
    build_workspace_intent_fallback,
)
from app.infrastructure.observability.factory import build_observability_sink
from app.infrastructure.rerank.factory import build_reranker, reranker_config
from app.infrastructure.rerank.cross_encoder import CrossEncoderReranker
from app.infrastructure.secrets import EnvSecretProvider
from app.infrastructure.storage.file_store import FileStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore

_COLLECTION = "kb_default"
_UNCONFIGURED_EMBEDDING_FINGERPRINT = "embedding-provider-unconfigured.v1"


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


def build_entity_registry_runtime(
    *,
    enabled: bool,
    base_provider,
    session_factory,
):
    """Overlay the published entity registry only at the feature boundary."""

    if not enabled:
        return None, base_provider
    if session_factory is None:
        raise RuntimeError("Entity Registry v1 requires an available SQLite session factory")

    from app.application.query_routing.versioned_scope_registry_provider import (
        VersionedEntityScopeRegistryProvider,
    )
    from app.infrastructure.persistence.sqlite_entity_registry_store import (
        SqliteEntityRegistryStore,
    )

    store = SqliteEntityRegistryStore(session_factory)
    return store, VersionedEntityScopeRegistryProvider(
        base_provider=base_provider,
        entity_store=store,
        enabled=True,
    )


def build_entity_execution_filter_runtime(*, enabled: bool, snapshots, fields):
    """Expose the generic Execution filter compiler without wiring a connector."""

    if not enabled:
        return None
    if snapshots is None:
        raise RuntimeError("Entity execution filters require a published snapshot provider")
    from app.application.execution.entity_execution_filter_compiler import (
        EntityExecutionFilterCompiler,
    )
    from app.domain.entity_registry.execution_bindings import (
        EntityExecutionBindingResolver,
    )

    return EntityExecutionFilterCompiler(
        snapshots=snapshots,
        resolver=EntityExecutionBindingResolver(fields=fields),
    )


def build_entity_registry_admin_service(
    *, enabled: bool, store, source_registry, fields, associations_enabled=False
):
    """Build the admin application service without attaching a business DB."""

    if not enabled:
        return None
    if store is None:
        raise RuntimeError("Entity Registry administration requires the registry store")

    from app.application.data_services.entity_registry_approval_catalog import (
        AgentRunApprovedEntitySources,
    )
    from app.application.data_services.entity_registry_service import EntityRegistryService

    return EntityRegistryService(
        store=store,
        sources=AgentRunApprovedEntitySources(source_registry),
        fields=fields,
        associations_enabled=associations_enabled,
    )


def validate_query_routing_runtime_dependencies(
    flags: FeatureFlags,
    *,
    persistence_backend: str,
) -> None:
    """Fail before provider construction when a QR rollout combination is unsafe."""

    if flags.pending_task_recovery_v1:
        required = (
            "query_envelope_v1",
            "server_session_memory",
            "pending_route_state",
            "goal_routing_v1",
            "multi_goal_route_entry_v1",
            "route_plan_v1",
        )
        if persistence_backend != "sqlite" or not all(getattr(flags, name) for name in required):
            raise RuntimeError(
                "pending task recovery requires SQLite and owned query/route/pending services"
            )
    if flags.supervisor_analysis_clarification_v1:
        required = (
            "semantic_task_context_v1",
            "multi_goal_execution_v1",
            "sales_logistics_analytics_v1",
            "data_query_rule_access_v1",
            "compact_date_range_v1",
        )
        missing = [name for name in required if not getattr(flags, name)]
        if missing:
            raise RuntimeError("analysis clarification missing dependencies: " + ",".join(missing))
    if flags.semantic_task_context_v1:
        required = {
            "goal_routing_v1": flags.goal_routing_v1,
            "query_understanding_brain_v1": flags.query_understanding_brain_v1,
            "multi_goal_route_entry_v1": flags.multi_goal_route_entry_v1,
            "pending_route_state": flags.pending_route_state,
            "authorized_scope_grant": flags.authorized_scope_grant,
            "route_plan_v1": flags.route_plan_v1,
        }
        missing = sorted(name for name, enabled in required.items() if not enabled)
        if persistence_backend != "sqlite":
            missing.append("sqlite_persistence")
        if missing:
            raise RuntimeError("semantic task context missing dependencies: " + ",".join(missing))

    if flags.chat_attachments_v1:
        attachment_requirements = {
            "chat_api": flags.chat_api,
            "query_envelope_v1": flags.query_envelope_v1,
            "server_session_memory": flags.server_session_memory,
        }
        missing = sorted(name for name, enabled in attachment_requirements.items() if not enabled)
        if persistence_backend != "sqlite":
            missing.append("sqlite_persistence")
        if missing:
            raise RuntimeError(
                "chat attachments missing dependencies: " + ",".join(sorted(missing))
            )

    if flags.chat_attachment_catalog and (
        not flags.chat_attachments_v1 or persistence_backend != "sqlite"
    ):
        raise RuntimeError("chat attachment catalog requires owned SQLite attachments")

    if flags.chat_attachment_async_jobs:
        async_job_requirements = {
            "chat_api": flags.chat_api,
            "chat_attachments_v1": flags.chat_attachments_v1,
        }
        missing = sorted(name for name, enabled in async_job_requirements.items() if not enabled)
        if persistence_backend != "sqlite":
            missing.append("sqlite_persistence")
        if missing:
            raise RuntimeError(
                "chat attachment async jobs missing dependencies: " + ",".join(sorted(missing))
            )

    if flags.web_search_v1:
        web_search_requirements = {
            "analysis_directive_v1": flags.analysis_directive_v1,
            "authorized_scope_grant": flags.authorized_scope_grant,
            "chat_api": flags.chat_api,
            "delivery_view_model_v1": flags.delivery_view_model_v1,
            "goal_routing_v1": flags.goal_routing_v1,
            "model_access_v1": flags.model_access_v1,
            "network_modes_v1": flags.network_modes_v1,
            "query_envelope_v1": flags.query_envelope_v1,
            "route_plan_v1": flags.route_plan_v1,
        }
        missing = sorted(name for name, enabled in web_search_requirements.items() if not enabled)
        if missing:
            raise RuntimeError("web search primary missing dependencies: " + ",".join(missing))

    if flags.chat_attachment_full_text_analysis_v1:
        full_text_attachment_requirements = {
            "chat_api": flags.chat_api,
            "chat_attachments_v1": flags.chat_attachments_v1,
            "authorized_scope_grant": flags.authorized_scope_grant,
            "goal_routing_v1": flags.goal_routing_v1,
            "query_envelope_v1": flags.query_envelope_v1,
            "route_plan_v1": flags.route_plan_v1,
            "server_session_memory": flags.server_session_memory,
        }
        missing = sorted(
            name for name, enabled in full_text_attachment_requirements.items() if not enabled
        )
        if persistence_backend != "sqlite":
            missing.append("sqlite_persistence")
        if missing:
            raise RuntimeError(
                "chat attachment full-text analysis missing dependencies: "
                + ",".join(sorted(missing))
            )

    if flags.chat_attachment_targeted_retrieval_v1:
        targeted_attachment_requirements = {
            "chat_api": flags.chat_api,
            "chat_attachments_v1": flags.chat_attachments_v1,
            "chat_attachment_full_text_analysis_v1": flags.chat_attachment_full_text_analysis_v1,
            "authorized_scope_grant": flags.authorized_scope_grant,
            "delivery_view_sse_v1": flags.delivery_view_sse_v1,
            "goal_routing_v1": flags.goal_routing_v1,
            "query_envelope_v1": flags.query_envelope_v1,
            "route_plan_v1": flags.route_plan_v1,
            "server_session_memory": flags.server_session_memory,
        }
        missing = sorted(
            name for name, enabled in targeted_attachment_requirements.items() if not enabled
        )
        if persistence_backend != "sqlite":
            missing.append("sqlite_persistence")
        if missing:
            raise RuntimeError(
                "chat attachment targeted retrieval missing dependencies: "
                + ",".join(sorted(missing))
            )

    if flags.conversation_title_generation_v1:
        title_requirements = {
            "chat_api": flags.chat_api,
            "server_session_memory": flags.server_session_memory,
        }
        missing = sorted(name for name, enabled in title_requirements.items() if not enabled)
        if persistence_backend != "sqlite":
            missing.append("sqlite_persistence")
        if missing:
            raise RuntimeError(
                "conversation title generation missing dependencies: " + ",".join(sorted(missing))
            )

    if flags.knowledge_base_semantic_routing_v1:
        semantic_requirements = {
            "authorized_resource_routing": flags.authorized_resource_routing,
            "knowledge_base_release_pipeline": flags.knowledge_base_release_pipeline,
            "knowledge_base_snapshot_pinning": flags.knowledge_base_snapshot_pinning,
        }
        missing = sorted(name for name, enabled in semantic_requirements.items() if not enabled)
        if missing:
            raise RuntimeError(
                "knowledge base semantic routing missing dependencies: " + ",".join(missing)
            )

    if flags.automatic_record_source_binding_v1:
        binding_requirements = {
            "authorized_resource_routing": flags.authorized_resource_routing,
            "knowledge_base_snapshot_pinning": flags.knowledge_base_snapshot_pinning,
            "document_rag_primary_v1": flags.document_rag_primary_v1,
        }
        missing = sorted(name for name, enabled in binding_requirements.items() if not enabled)
        if missing:
            raise RuntimeError(
                "automatic record source binding missing dependencies: " + ",".join(missing)
            )

    if flags.record_range_lookup_v1:
        dependencies = {
            "multi_goal_route_entry_v1": flags.multi_goal_route_entry_v1,
            "multi_goal_execution_v1": flags.multi_goal_execution_v1,
            "pending_route_state": flags.pending_route_state,
            "automatic_record_source_binding_v1": flags.automatic_record_source_binding_v1,
        }
        missing = sorted(name for name, enabled in dependencies.items() if not enabled)
        if missing:
            raise RuntimeError("record range lookup missing dependencies: " + ",".join(missing))

    if flags.knowledge_base_snapshot_pinning:
        if persistence_backend != "sqlite":
            raise RuntimeError("knowledge base snapshot pinning requires SQLite persistence")
        snapshot_requirements = {
            "authorized_resource_routing": flags.authorized_resource_routing,
            "authorized_scope_grant": flags.authorized_scope_grant,
            "dynamic_kb_scope_catalog": flags.dynamic_kb_scope_catalog,
            "goal_routing_v1": flags.goal_routing_v1,
            "knowledge_base_release_pipeline": flags.knowledge_base_release_pipeline,
            "document_rag_primary_v1": flags.document_rag_primary_v1,
            "query_envelope_v1": flags.query_envelope_v1,
            "route_plan_v1": flags.route_plan_v1,
        }
        missing = sorted(name for name, enabled in snapshot_requirements.items() if not enabled)
        if missing:
            raise RuntimeError(
                "knowledge base snapshot pinning missing dependencies: " + ",".join(missing)
            )

    if flags.knowledge_base_release_pipeline and persistence_backend != "sqlite":
        raise RuntimeError("knowledge base release pipeline requires SQLite persistence")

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

    if flags.query_understanding_brain_v1:
        understanding_requirements = {
            "goal_routing_v1": flags.goal_routing_v1,
            "query_envelope_v1": flags.query_envelope_v1,
        }
        missing = sorted(
            name for name, enabled in understanding_requirements.items() if not enabled
        )
        if missing:
            raise RuntimeError(
                "Query Understanding Brain missing dependencies: " + ",".join(missing)
            )

    if flags.entity_associations_v1 and not flags.entity_registry_v1:
        raise RuntimeError("Entity associations require entity_registry_v1")
    if flags.entity_registry_v1:
        if persistence_backend != "sqlite":
            raise RuntimeError("Entity Registry v1 requires SQLite persistence")
        entity_registry_requirements = {
            "authorized_scope_grant": flags.authorized_scope_grant,
            "goal_routing_v1": flags.goal_routing_v1,
            "query_envelope_v1": flags.query_envelope_v1,
        }
        missing = sorted(
            name for name, enabled in entity_registry_requirements.items() if not enabled
        )
        if missing:
            raise RuntimeError("Entity Registry v1 missing dependencies: " + ",".join(missing))
    if flags.entity_registry_sales_customer_binding_v1 and not flags.entity_registry_v1:
        raise RuntimeError("Entity Registry sales-customer binding requires entity_registry_v1")

    if flags.unified_chat_ingress_v1:
        ingress_requirements = {
            "authorized_scope_grant": flags.authorized_scope_grant,
            "goal_routing_v1": flags.goal_routing_v1,
            "pending_route_state": flags.pending_route_state,
            "query_envelope_v1": flags.query_envelope_v1,
            "query_understanding_brain_v1": flags.query_understanding_brain_v1,
            "route_plan_v1": flags.route_plan_v1,
        }
        missing = sorted(name for name, enabled in ingress_requirements.items() if not enabled)
        if missing:
            raise RuntimeError("Unified chat ingress missing dependencies: " + ",".join(missing))

    if flags.route_plan_v1:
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

    if flags.delivery_view_model_v1:
        delivery_requirements = {
            "analysis_directive_v1": flags.analysis_directive_v1,
            "analysis_runtime": flags.document_rag_primary_v1,
        }
        missing = sorted(name for name, enabled in delivery_requirements.items() if not enabled)
        if missing:
            raise RuntimeError("Delivery View Model missing dependencies: " + ",".join(missing))
    if flags.delivery_view_sse_v1 and not flags.delivery_view_model_v1:
        raise RuntimeError("Delivery View SSE missing dependencies: delivery_view_model_v1")
    if flags.governed_report_narratives_v1 and not flags.delivery_view_model_v1:
        raise RuntimeError(
            "Governed report narratives missing dependencies: delivery_view_model_v1"
        )


def _require_dynamic_planning_request(*, query_envelope, grant):
    from app.application.execution.execution_planning_model_sources import (
        require_execution_planning_request_binding,
    )
    from app.application.orchestration.governed_analytics_chat_primary import _query_envelope_ref
    from app.domain.agent_run.execution_loop import ExecutionPlanningErrorV1

    try:
        return require_execution_planning_request_binding(
            query_envelope_ref=_query_envelope_ref(query_envelope),
            scope_grant_ref=grant.to_execution_ref(),
            context=getattr(query_envelope, "network_context", None),
        )
    except ExecutionPlanningErrorV1:
        raise PermissionError("dynamic planning request is not authorized") from None


def _build_governed_dynamic_loop(
    *, anchor, root_input, artifacts, budget, runtime, cancellation, business_inputs_enabled=False
):
    from app.application.orchestration.dynamic_analysis_execution_loop import (
        DynamicAnalysisExecutionLoopV1,
    )
    from app.application.execution.execution_planning_model_sources import (
        current_execution_planning_request_binding,
    )
    from app.application.orchestration.governed_analytics_chat_primary import (
        request_catalog_for_execution_input,
    )
    from app.application.execution.governed_analytics_execution_v2 import (
        prepare_governed_analysis_step_v1,
        require_governed_analysis_step_v1,
    )
    from app.application.data_services.lf_runtime_closure import ResolvedLfRuntimeClosure
    from app.infrastructure.llm.dynamic_analysis_step_planner import DynamicAnalysisStepPlannerV1
    from app.application.execution.business_planning_inputs import BusinessPlanningModelScope

    binding = current_execution_planning_request_binding()
    if binding is None:
        raise PermissionError("dynamic planning request is not authorized")
    scope, native_runtime = binding.prepare(
        root_input=root_input,
        anchor=anchor,
        artifacts=artifacts,
        budget=budget,
        cancellation=cancellation,
        business_inputs_enabled=business_inputs_enabled,
        runtime=runtime,
    )
    # Synthetic inputs never select the ordinary runtime. Business inputs require
    # their separate flag and a current request-specific local approval.
    del runtime
    catalog = request_catalog_for_execution_input(root_input)
    closure = ResolvedLfRuntimeClosure(
        query_id=root_input.query_spec.query_id,
        source_id=root_input.query_spec.source_id,
        data_profile=root_input.data_profile,
        source_binding=root_input.source_binding,
        data_quality_gate=root_input.data_quality_gate,
        schema_fingerprint=root_input.data_profile.schema_fingerprint,
        row_policy_refs=root_input.row_policy_refs,
        field_policy_refs=root_input.field_policy_refs,
    )

    def compile_step(proposal):
        step = prepare_governed_analysis_step_v1(
            proposal,
            root_input=root_input,
            anchor=anchor,
            catalog=catalog,
            closure=closure,
            now=scope.now(),
        )
        return scope.bind_step(step) if type(scope) is BusinessPlanningModelScope else step

    def authorize():
        binding.require_current_authorization()
        if type(scope) is BusinessPlanningModelScope:
            from app.application.access.network_policy_service import NetworkPolicyError

            try:
                scope.require_current_approval()
            except NetworkPolicyError:
                raise PermissionError("business planning input approval unavailable") from None

    return DynamicAnalysisExecutionLoopV1(
        anchor=anchor,
        artifacts=artifacts,
        budget=budget,
        runtime=native_runtime,
        planner=DynamicAnalysisStepPlannerV1(
            budget=budget,
            prompt_builder=scope.build_prompt,
            source_scope=scope.model_sources,
        ),
        compile_step=compile_step,
        validate_step=lambda step, proposal: require_governed_analysis_step_v1(
            step,
            proposal,
            anchor=anchor,
        ),
        observe=(
            scope if type(scope) is BusinessPlanningModelScope else scope.producer
        ).observe_scheduled_result,
        authorize=authorize,
        catalog_entry_refs=(root_input.query_spec.query_catalog_ref,),
    )


class Container:
    def __init__(self) -> None:
        from app.application.execution.business_planning_inputs import (
            business_planning_request_scope,
        )

        # No production input/recipient policy is issued by engineering rollout.
        # An approved deployment may attach the server-owned authority explicitly.
        self.business_planning_input_authority = None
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
        if (
            settings.flags.chat_attachment_targeted_retrieval_v1
            and not settings.flags.network_modes_v1
        ) and (self.embedding_provider is None or not self.embedding_fingerprint):
            raise RuntimeError(
                "attachment targeted retrieval requires a fingerprinted embedding provider"
            )
        self.knowledge_base_workflow_embedding_fingerprint = (
            self.embedding_fingerprint or _UNCONFIGURED_EMBEDDING_FINGERPRINT
        )
        self.embedding_required = bool(app_config.embedding.get("require_provider", False)) and (
            settings.app_env != "test"
        )
        self.parser_router = build_parser_router(settings)
        self.candidate_chunk_preview_parser = build_parser_router(settings, allow_ocr=False)
        self.file_store = FileStore()
        self.secret_provider = EnvSecretProvider()
        self.chat_attachment_catalog = None
        self.chat_attachment_store = None
        self.chat_attachment_service = None
        self.chat_attachment_job_store = None
        self.chat_attachment_job_service = None
        self.temporary_attachment_scope_resolver = None
        self.temporary_attachment_execution_plan_compiler = None
        self.temporary_attachment_targeted_plan_compiler = None
        # P0-1 (plan doc): persistence_backend=sqlite swaps EVERY app-state
        # store to the durable implementations behind unchanged interfaces —
        # KB registry, vector store, jobs/quality (dict-compatible), bad
        # cases, plus the existing mapping/review/fact repos. Memory stays
        # the default so tests run without a database. The sqlite classes
        # are skeletons until Codex lands P0-1; flipping the flag before
        # that raises NotImplementedError by design (loud, not silent).
        if settings.persistence_backend == "sqlite":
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

            self.session_message_store = SqliteSessionMessageStore(
                session_factory,
                turn_lease_seconds=settings.session_memory_turn_lease_seconds,
            )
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

        if settings.flags.chat_attachments_v1:
            from app.application.conversation.chat_attachment_service import ChatAttachmentService
            from app.infrastructure.storage.catalog_chat_attachment_store import (
                CatalogChatAttachmentStore,
            )
            from app.infrastructure.persistence.sqlite_chat_attachment_catalog import (
                SqliteChatAttachmentCatalog,
            )

            self.chat_attachment_catalog = SqliteChatAttachmentCatalog(session_factory)
            self.chat_attachment_store = CatalogChatAttachmentStore(
                self.chat_attachment_catalog,
                allow_legacy=not settings.flags.chat_attachment_catalog,
            )
            self.chat_attachment_service = ChatAttachmentService(
                store=self.chat_attachment_store,
                parser_router=build_parser_router(
                    settings, allow_csv=settings.flags.office_table_processing_v1
                ),
                allow_csv=settings.flags.office_table_processing_v1,
            )
            if settings.flags.chat_attachment_full_text_analysis_v1:
                from app.application.query_routing.temporary_attachment_scope_resolver import (
                    TemporaryAttachmentScopeResolver,
                )

                self.temporary_attachment_scope_resolver = TemporaryAttachmentScopeResolver(
                    self.chat_attachment_store
                )
                from app.application.execution.temporary_attachment_execution_plan_compiler import (
                    AttachmentFullTextExecutionPlanCompiler,
                )

                self.temporary_attachment_execution_plan_compiler = (
                    AttachmentFullTextExecutionPlanCompiler(
                        scope_resolver=self.temporary_attachment_scope_resolver,
                        enabled=True,
                    )
                )
                if settings.flags.chat_attachment_targeted_retrieval_v1:
                    from app.application.execution.temporary_attachment_targeted_plan_compiler import (
                        AttachmentTargetedExecutionPlanCompiler,
                    )

                    self.temporary_attachment_targeted_plan_compiler = (
                        AttachmentTargetedExecutionPlanCompiler(
                            scope_resolver=self.temporary_attachment_scope_resolver,
                            enabled=True,
                        )
                    )

        if settings.flags.chat_attachment_async_jobs:
            from app.application.conversation.chat_attachment_job_service import (
                ChatAttachmentJobService,
            )
            from app.infrastructure.persistence.sqlite_chat_attachment_job_store import (
                SqliteChatAttachmentJobStore,
            )

            self.chat_attachment_job_store = SqliteChatAttachmentJobStore(
                session_factory, catalog_required=True
            )
            self.chat_attachment_job_service = ChatAttachmentJobService(
                store=self.chat_attachment_job_store,
                attachments=self.chat_attachment_service,
            )
            self.chat_attachment_job_service.recover_expired_jobs()

        self.knowledge_base_release_pipeline_enabled = bool(
            settings.flags.knowledge_base_release_pipeline
        )
        if (
            settings.flags.knowledge_base_profile_autodraft
            and not self.knowledge_base_release_pipeline_enabled
        ):
            raise RuntimeError("knowledge base profile auto-draft requires the release pipeline")
        self.knowledge_base_change_store = None
        self.knowledge_base_change_service = None
        self.knowledge_base_version_store = None
        self.knowledge_base_business_date_review_store = None
        self.knowledge_base_candidate_artifact_reader = None
        self.knowledge_base_candidate_index_builder = None
        self.knowledge_base_candidate_index_builder_factory = None
        self.embedding_snapshot_readiness = None
        self.knowledge_base_profile_index_artifact_store = None
        self.knowledge_base_profile_index_builder = None
        self.knowledge_base_profile_index_builder_factory = None
        self.knowledge_base_release_builder = None
        self.knowledge_base_workflow_authorizer = None
        self.knowledge_base_release_validator = None
        self.knowledge_base_release_service = None
        self.knowledge_base_legacy_import_service = None
        self.knowledge_base_operations_service = None
        self.knowledge_base_profile_suggester = None
        self.knowledge_base_profile_evidence = None
        if self.knowledge_base_release_pipeline_enabled:
            if session_factory is None:
                raise RuntimeError("knowledge base release pipeline requires SQLite persistence")
            from app.application.knowledge_base.knowledge_base_change_service import (
                KnowledgeBaseChangeService,
            )
            from app.application.ingestion.index_rebuild_service import (
                FileSystemKnowledgeBaseCandidateIndexArtifactStore,
                default_knowledge_base_candidate_artifact_root,
            )
            from app.application.knowledge_base.knowledge_base_operations_service import (
                KnowledgeBaseOperationsService,
                RegistryIdentityKnowledgeBaseReleaseAuthorizer,
                RegistryKnowledgeBaseOperationsAuthorizer,
            )
            from app.application.knowledge_base.knowledge_base_profile_index_artifact_store import (
                FileSystemProfileIndexArtifactStore,
            )
            from app.application.knowledge_base.knowledge_base_profile_index_builder import (
                KnowledgeBaseProfileIndexBuilder,
            )
            from app.application.knowledge_base.knowledge_base_release_service import (
                KnowledgeBaseReleaseService,
            )
            from app.application.knowledge_base.knowledge_base_baseline_service import (
                KnowledgeBaseBaselineService,
            )
            from app.application.knowledge_base.knowledge_base_release_builder import (
                KnowledgeBaseReleaseBuilder,
            )
            from app.application.knowledge_base.knowledge_base_release_validator import (
                KnowledgeBaseReleaseValidator,
            )
            from app.infrastructure.persistence.identity_store import IdentityStore
            from app.infrastructure.persistence.sqlite_knowledge_base_change_store import (
                SqliteKnowledgeBaseChangeStore,
            )
            from app.infrastructure.persistence.sqlite_knowledge_base_baseline_source import (
                SqliteLegacyKnowledgeBaseBaselineSource,
            )
            from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
                SqliteKnowledgeBaseVersionStore,
            )
            from app.infrastructure.persistence.sqlite_release_business_date_review_store import (
                SqliteReleaseBusinessDateReviewStore,
            )

            self.knowledge_base_change_store = SqliteKnowledgeBaseChangeStore(session_factory)
            self.knowledge_base_change_service = KnowledgeBaseChangeService(
                self.knowledge_base_change_store,
                self.file_store,
                id_factory=lambda: uuid4().hex,
                retention_days=360,
            )
            self.knowledge_base_version_store = SqliteKnowledgeBaseVersionStore(session_factory)
            self.knowledge_base_business_date_review_store = SqliteReleaseBusinessDateReviewStore(
                session_factory
            )
            self.knowledge_base_legacy_import_service = KnowledgeBaseBaselineService(
                source=SqliteLegacyKnowledgeBaseBaselineSource(session_factory, self.file_store),
                blobs=self.file_store,
                store=self.knowledge_base_version_store,
                now=lambda: datetime.now(UTC),
            )
            self.knowledge_base_candidate_artifact_reader = (
                FileSystemKnowledgeBaseCandidateIndexArtifactStore(
                    default_knowledge_base_candidate_artifact_root(),
                    vector_store=self.vector_store,
                )
            )
            self.knowledge_base_profile_index_artifact_store = FileSystemProfileIndexArtifactStore()
            self.knowledge_base_profile_index_builder = KnowledgeBaseProfileIndexBuilder(
                store=self.knowledge_base_version_store,
                publisher=self.knowledge_base_profile_index_artifact_store,
                embedding_provider=self.embedding_provider,
                now=lambda: datetime.now(UTC),
            )
            self.knowledge_base_release_validator = KnowledgeBaseReleaseValidator(
                store=self.knowledge_base_version_store,
                artifact_inspector=self.knowledge_base_candidate_artifact_reader,
                profile_artifact_inspector=self.knowledge_base_profile_index_artifact_store,
            )
            release_authorizer = RegistryIdentityKnowledgeBaseReleaseAuthorizer(
                registry=self.kb_registry,
                identities=IdentityStore(session_factory),
            )
            self.knowledge_base_workflow_authorizer = release_authorizer
            self.knowledge_base_release_service = KnowledgeBaseReleaseService(
                store=self.knowledge_base_version_store,
                validator=self.knowledge_base_release_validator,
                authorizer=release_authorizer,
            )
            self.knowledge_base_release_builder = KnowledgeBaseReleaseBuilder(
                store=self.knowledge_base_version_store,
                validator=self.knowledge_base_release_validator,
                now=lambda: datetime.now(UTC),
                id_factory=lambda prefix: f"{prefix}-{uuid4().hex}",
            )
            if settings.flags.knowledge_base_profile_autodraft:
                from app.application.knowledge_base.knowledge_base_profile_suggester import (
                    KnowledgeBaseProfileSuggester,
                    VectorStoreProfileEvidenceReader,
                )

                self.knowledge_base_profile_evidence = VectorStoreProfileEvidenceReader(
                    self.vector_store,
                    ingestion_collection_for_kb=self.ingestion_collection_for_kb,
                    query_collection_for_kb=self.collection_for_kb,
                    local_candidate_records=self._candidate_records_for_topics,
                )
                self.knowledge_base_profile_suggester = KnowledgeBaseProfileSuggester(
                    evidence_reader=self.knowledge_base_profile_evidence,
                    generator=build_knowledge_base_profile_generator(settings, app_config),
                )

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
            from app.application.observability.replay_service import (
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

        self.operation_snapshot_service = OperationSnapshotService(
            query_reader=self.observability_sink,
            audit_reader=(
                self.observability_sink if hasattr(self.observability_sink, "read_audit") else None
            ),
            span_reader=(
                self.observability_sink if hasattr(self.observability_sink, "read_spans") else None
            ),
            evidence_reader=self.evidence_store,
        )
        self.operation_review_service = OperationReviewService(
            snapshot_service=self.operation_snapshot_service,
            query_reader=self.observability_sink,
            evidence_reader=self.evidence_store,
            badcase_reader=self.badcase_store,
        )

        self.pending_route_store = None
        self.route_clarification_service = None
        if settings.flags.pending_route_state:
            if session_factory is None:
                raise RuntimeError(
                    "pending route state requires an available SQLite session factory"
                )
            from app.application.query_routing.route_clarification_service import (
                RouteClarificationService,
            )
            from app.infrastructure.persistence.sqlite_pending_route_store import (
                SqlitePendingRouteStore,
            )

            if settings.flags.multi_goal_route_entry_v1:
                from app.infrastructure.persistence.pending_original_goal_context_cipher import (
                    require_original_goal_context_key,
                )

                require_original_goal_context_key(self.secret_provider)

            self.pending_route_store = SqlitePendingRouteStore(
                session_factory,
                original_context_secrets=(
                    self.secret_provider if settings.flags.multi_goal_route_entry_v1 else None
                ),
            )
            self.route_clarification_service = RouteClarificationService(
                self.pending_route_store,
                max_attempts=settings.pending_route_max_attempts,
                ttl_seconds=settings.pending_route_ttl_seconds,
            )

        # P6 reproducibility spine: pin the release that was active at process
        # start; every QueryLogRecord/AuditRecord this process writes carries
        # it. None when no snapshot exists (fresh dev env) — nothing breaks.
        from app.application.observability.release_service import current_release_id

        self.release_id = current_release_id(settings.release_manifest_dir)

        self.mapping_registry, self.review_store, self.table_fact_repo = build_persistence_repos(
            settings.persistence_backend, settings.database_url, session_factory
        )
        self.mapping_resolution = MappingResolutionService(self.mapping_registry, self.review_store)

        # Batch 5: capture one immutable KB Release catalog after ScopeGrant and
        # resolve only the artifact versions carried by that request snapshot.
        # Flag-off leaves every legacy dependency unconstructed and preserves
        # the existing active-index resolution path.
        self.knowledge_base_snapshot_pinning_enabled = bool(
            settings.flags.knowledge_base_snapshot_pinning
        )
        self.authorized_knowledge_base_snapshot_source = None
        self.authorized_knowledge_base_snapshot_service = None
        self.knowledge_base_purge = None
        if session_factory is not None:
            from app.infrastructure.persistence.sqlite_knowledge_base_purge import (
                SqliteKnowledgeBasePurge,
            )

            self.knowledge_base_purge = SqliteKnowledgeBasePurge(
                session_factory,
                self.file_store,
                self.knowledge_base_candidate_artifact_reader,
                self.knowledge_base_profile_index_artifact_store,
            )

        self.knowledge_base_snapshot_artifact_resolver = None
        self.eligible_knowledge_base_resolver = None
        self.knowledge_base_access_guard = None
        self.knowledge_base_evidence_membership_verifier = None
        self.server_citation_catalog_store = None
        if self.knowledge_base_snapshot_pinning_enabled:
            if session_factory is None:
                raise RuntimeError("knowledge base snapshot pinning requires SQLite persistence")
            from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
                AuthorizedKnowledgeBaseSnapshotService,
            )
            from app.application.knowledge_base.knowledge_base_snapshot_artifact_resolver import (
                DescriptorKnowledgeBaseSnapshotArtifactResolver,
            )
            from app.application.query_routing.eligible_knowledge_base_resolver import (
                EligibleKnowledgeBaseResolver,
            )
            from app.infrastructure.persistence.sqlite_authorized_knowledge_base_snapshot_source import (
                SqliteAuthorizedKnowledgeBaseSnapshotSource,
            )
            from app.application.access.knowledge_base_access_guard import (
                LateBoundKnowledgeBaseAccessGuard,
            )
            from app.application.evidence.knowledge_base_evidence_membership import (
                ExactKnowledgeBaseEvidenceMembershipVerifier,
            )
            from app.infrastructure.persistence.sqlite_server_citation_catalog_store import (
                SqliteServerCitationCatalogStore,
            )

            self.authorized_knowledge_base_snapshot_source = (
                SqliteAuthorizedKnowledgeBaseSnapshotSource(session_factory)
            )
            self.authorized_knowledge_base_snapshot_service = (
                AuthorizedKnowledgeBaseSnapshotService(
                    self.authorized_knowledge_base_snapshot_source,
                    review_reader=(
                        self.knowledge_base_business_date_review_store.publication_review
                        if settings.flags.kb_document_topics_v1
                        and self.knowledge_base_business_date_review_store
                        else None
                    ),
                    clock=lambda: datetime.now(UTC),
                )
            )
            if (
                self.knowledge_base_version_store is None
                or self.knowledge_base_candidate_artifact_reader is None
            ):
                raise RuntimeError("knowledge base snapshot dependencies are unavailable")
            self.knowledge_base_snapshot_artifact_resolver = (
                DescriptorKnowledgeBaseSnapshotArtifactResolver(
                    self.knowledge_base_candidate_artifact_reader,
                    self.knowledge_base_version_store,
                )
            )
            self.eligible_knowledge_base_resolver = EligibleKnowledgeBaseResolver(
                knowledge_bases=self.kb_registry,
                snapshot_source=self.authorized_knowledge_base_snapshot_source,
                artifact_resolver=self.knowledge_base_snapshot_artifact_resolver,
            )
            self.knowledge_base_evidence_membership_verifier = (
                ExactKnowledgeBaseEvidenceMembershipVerifier(
                    version_reader=self.knowledge_base_version_store,
                    artifact_resolver=self.knowledge_base_snapshot_artifact_resolver,
                )
            )
            self.knowledge_base_access_guard = LateBoundKnowledgeBaseAccessGuard()
            self.server_citation_catalog_store = SqliteServerCitationCatalogStore(session_factory)
        self.retrieval_planner = RetrievalPlanner(
            self.table_fact_repo,
            self.vector_store,
            collection=_COLLECTION,
            index_binding_resolver=(
                None
                if self.knowledge_base_snapshot_pinning_enabled
                else self.retrieval_index_binding_for_kb
            ),
            is_file_enabled=self.document_available,
            identifier_hybrid_enabled=settings.flags.identifier_hybrid_retrieval,
            require_pinned_artifacts=self.knowledge_base_snapshot_pinning_enabled,
        )
        self.collection = _COLLECTION
        # Reranker (retrieval.reranker config): built when enabled + model
        # present, None otherwise. shadow=true keeps it OFF the live chat path
        # (experiment platform only); shadow=false attaches it live (V1's
        # live/shadow semantics, honored verbatim from the migrated config).
        self.reranker = build_reranker(settings, app_config)
        self.live_reranker = (
            self.reranker
            if self.reranker is not None
            and not bool(reranker_config(app_config).get("shadow", True))
            else None
        )
        # Preview authorizes query embedding only; document reranking must stay local.
        self.local_retrieval_preview_reranker = (
            self.live_reranker if isinstance(self.live_reranker, CrossEncoderReranker) else None
        )
        retrieval_top_k = int(app_config.retrieval.get("retrieval_k") or 5)
        self.retrieval_service = RetrievalService(
            self.retrieval_planner,
            reranker=self.live_reranker,
            default_top_k=retrieval_top_k,
            query_policy=app_config.query_policy,
            context_config=app_config.context,
            min_evidence_score=float(app_config.retrieval.get("min_evidence_score") or 0.0),
            embedding_fingerprint=lambda: embedding_fingerprint(self.embedding_provider),
            identifier_hybrid_enabled=settings.flags.identifier_hybrid_retrieval,
            knowledge_base_artifact_resolver=self.knowledge_base_snapshot_artifact_resolver,
            knowledge_base_access_guard=self.knowledge_base_access_guard,
            require_knowledge_base_access_guard=self.knowledge_base_snapshot_pinning_enabled,
            clock=lambda: datetime.now(UTC),
            multi_kb_profile=RetrievalProfile.from_config(
                app_config.retrieval.get("multi_kb_profile")
            ),
            global_kb_rerank_enabled=settings.flags.global_kb_rerank_v1,
        )
        self.generator = build_llm_generator(settings, app_config)
        self.conversation_title_service = (
            ConversationTitleService(build_conversation_title_generator(settings, app_config))
            if settings.flags.conversation_title_generation_v1
            else None
        )
        agent_run_registry_path = Path(
            app_config.agent_run.get("registry_path")
            or Path(__file__).resolve().parents[3] / "config" / "agent_run_registry.example.yaml"
        )
        if not agent_run_registry_path.is_absolute():
            agent_run_registry_path = Path(__file__).resolve().parents[3] / agent_run_registry_path
        self.agent_run_registry = AgentRunRegistry.from_yaml(agent_run_registry_path)
        self.query_catalog = build_query_catalog(app_config)
        from app.application.observability.runtime_snapshot_provider import (
            runtime_data_profile_version,
        )
        from app.domain.db.order_range_catalog import with_order_range_catalog
        from app.domain.db.order_range_query import ORDER_RANGE_QUERY_ID

        self.query_catalog = with_order_range_catalog(
            self.query_catalog,
            source_profile=str(app_config.analytics.get("source_profile") or ""),
            enabled=(
                settings.flags.governed_order_range_lookup_v1
                and settings.flags.multi_goal_order_lookup_v1
                and settings.flags.record_range_lookup_v1
                and settings.flags.enterprise_resource_authorization_v1
            ),
        )
        order_range_enabled = any(
            item.id == ORDER_RANGE_QUERY_ID for item in self.query_catalog.all()
        )
        self.database_authorization_sources = ()
        record_query_source_bindings = None
        if settings.flags.enterprise_resource_authorization_v1:
            from app.application.data_services.database_source_catalog import (
                database_query_source_bindings,
                with_database_query_sources,
            )

            self.agent_run_registry = with_database_query_sources(
                self.agent_run_registry, self.query_catalog, app_config.databases
            )
            self.database_authorization_sources = tuple(
                source
                for source in self.agent_run_registry.sources
                if source.source_type == "analytics"
            )
            record_query_source_bindings = database_query_source_bindings(self.query_catalog)
        from app.application.knowledge_base.knowledge_scope_registry_provider import (
            GrantBackedKnowledgeScopeRegistryProvider,
            StaticScopeRegistryProvider,
        )

        if settings.flags.dynamic_kb_scope_catalog and session_factory is None:
            raise RuntimeError("grant-backed knowledge scope requires SQLite persistence")
        # Enforce mode must never leave the static/V1 catalog selected merely
        # because the historical dynamic-catalog flag is off.  It still uses
        # the same ScopeGrant carrier, but its source binding is V2-only.
        if (
            settings.flags.dynamic_kb_scope_catalog
            or settings.flags.resource_authorization_runtime_mode == "enforce"
        ):
            from app.infrastructure.persistence.sqlite_knowledge_scope_authorization_reader import (
                SqliteKnowledgeScopeAuthorizationReader,
            )

            if settings.flags.resource_authorization_runtime_mode == "enforce":
                from app.infrastructure.persistence.identity_store import IdentityStore
                from app.infrastructure.persistence.sqlite_resource_authorization_store import (
                    SqliteResourceAuthorizationStore,
                )
                from app.application.knowledge_base.knowledge_scope_registry_provider import (
                    V2GrantBackedKnowledgeScopeRegistryProvider,
                )

                identities = IdentityStore(session_factory)
                base_scope_registry_provider = V2GrantBackedKnowledgeScopeRegistryProvider(
                    base_registry=self.agent_run_registry,
                    knowledge_registry=self.kb_registry,
                    authorization_store=SqliteResourceAuthorizationStore(
                        session_factory,
                        canonical_organization_id=settings.canonical_organization_id,
                        enterprise_resource_authorization_enabled=settings.flags.enterprise_resource_authorization_v1,
                        database_source_ids=tuple(
                            source.source_id
                            for source in self.database_authorization_sources
                            if source.status == "enabled"
                        ),
                    ),
                    authorization_context_reader=identities.roles,
                    enterprise_resource_authorization_enabled=settings.flags.enterprise_resource_authorization_v1,
                )
            else:
                base_scope_registry_provider = GrantBackedKnowledgeScopeRegistryProvider(
                    base_registry=self.agent_run_registry,
                    knowledge_registry=self.kb_registry,
                    authorization_reader=SqliteKnowledgeScopeAuthorizationReader(
                        session_factory,
                        canonical_organization_id=settings.canonical_organization_id,
                        clock=lambda: datetime.now(UTC),
                    ),
                )
        else:
            base_scope_registry_provider = StaticScopeRegistryProvider(self.agent_run_registry)
        self.entity_registry_store, self.scope_registry_provider = build_entity_registry_runtime(
            enabled=settings.flags.entity_registry_v1,
            base_provider=base_scope_registry_provider,
            session_factory=session_factory,
        )
        report_sessions = session_factory or make_state_session_factory(settings.database_url)
        self.governed_standard_reports_v1_enabled = bool(
            settings.flags.governed_standard_reports_v1
        )
        self.sales_report_interaction_v1_enabled = settings.flags.sales_report_interaction_v1
        self.historical_analysis_store = None
        self.historical_analysis_access_service = None
        self.historical_analysis_scope_revalidator = None
        self.historical_analysis_routing_authorizer = None
        self.historical_analysis_recorder = None
        self.historical_analysis_report_artifact_scope_revalidator = None
        if self.governed_standard_reports_v1_enabled:
            from app.application.access.current_historical_analysis_scope import (
                CurrentHistoricalAnalysisScopeRevalidator,
                HistoricalAnalysisReportArtifactScopeRevalidator,
            )
            from app.application.access.effective_capability_service import (
                EffectiveCapabilityService,
            )
            from app.application.access.historical_analysis_access import (
                HistoricalAnalysisAccessService,
                HistoricalAnalysisRecorder,
                HistoricalAnalysisRoutingAuthorizer,
            )
            from app.infrastructure.persistence.identity_store import IdentityStore
            from app.infrastructure.persistence.sqlite_historical_analysis_store import (
                SqliteHistoricalAnalysisStore,
            )

            historical_identities = IdentityStore(report_sessions)
            historical_revalidator = CurrentHistoricalAnalysisScopeRevalidator(
                identities=historical_identities,
                capabilities=EffectiveCapabilityService(historical_identities),
                registry_provider=self.scope_registry_provider,
            )
            self.historical_analysis_scope_revalidator = historical_revalidator
            self.historical_analysis_store = SqliteHistoricalAnalysisStore(report_sessions)
            self.historical_analysis_access_service = HistoricalAnalysisAccessService(
                organization_id=settings.canonical_organization_id,
                store=self.historical_analysis_store,
                revalidator=historical_revalidator,
            )
            self.historical_analysis_routing_authorizer = HistoricalAnalysisRoutingAuthorizer(
                organization_id=settings.canonical_organization_id,
                store=self.historical_analysis_store,
                revalidator=historical_revalidator,
            )
            self.historical_analysis_recorder = HistoricalAnalysisRecorder(
                organization_id=settings.canonical_organization_id,
                store=self.historical_analysis_store,
            )
            self.historical_analysis_report_artifact_scope_revalidator = (
                HistoricalAnalysisReportArtifactScopeRevalidator(
                    self.historical_analysis_access_service
                )
            )
        from app.application.access.resource_authorization_runtime_service import (
            ResourceAuthorizationRuntimeService,
        )

        self.resource_authorization_runtime_mode = (
            settings.flags.resource_authorization_runtime_mode
        )
        if self.resource_authorization_runtime_mode == "legacy":
            self.resource_authorization_runtime_service = ResourceAuthorizationRuntimeService(
                mode="legacy"
            )
        else:
            from app.infrastructure.persistence.identity_store import IdentityStore
            from app.infrastructure.persistence.sqlite_resource_authorization_store import (
                SqliteResourceAuthorizationStore,
            )

            self.resource_authorization_runtime_service = ResourceAuthorizationRuntimeService(
                mode=self.resource_authorization_runtime_mode,
                authorization_store=SqliteResourceAuthorizationStore(
                    session_factory,
                    canonical_organization_id=settings.canonical_organization_id,
                    enterprise_resource_authorization_enabled=settings.flags.enterprise_resource_authorization_v1,
                    database_source_ids=tuple(
                        source.source_id
                        for source in self.database_authorization_sources
                        if source.status == "enabled"
                    ),
                ),
                authorization_context_reader=IdentityStore(session_factory).roles,
            )
        if self.knowledge_base_snapshot_pinning_enabled:
            if (
                self.knowledge_base_access_guard is None
                or self.knowledge_base_evidence_membership_verifier is None
                or self.knowledge_base_change_store is None
                or session_factory is None
            ):
                raise RuntimeError("knowledge base real-time access guard dependencies missing")
            from app.application.access.knowledge_base_access_guard import (
                DefaultKnowledgeBaseAccessGuard,
                ScopeRegistryCurrentKnowledgeBaseAuthorizationReader,
            )
            from app.infrastructure.persistence.identity_store import IdentityStore

            self.knowledge_base_access_guard.bind(
                DefaultKnowledgeBaseAccessGuard(
                    authorization_reader=ScopeRegistryCurrentKnowledgeBaseAuthorizationReader(
                        registry_provider=self.scope_registry_provider,
                        identity_reader=IdentityStore(session_factory),
                        clock=lambda: datetime.now(UTC),
                    ),
                    document_state_reader=self.knowledge_base_change_store,
                    require_identity_session=True,
                )
            )
        from app.application.data_services.entity_registry_approval_catalog import (
            ApprovedEntityRegistryField,
            DenyAllEntityRegistryFields,
            P0SalesAnalyticsApprovedEntityFields,
        )

        self.entity_registry_fields = (
            P0SalesAnalyticsApprovedEntityFields(
                additional_fields=(
                    (
                        ApprovedEntityRegistryField(
                            "sales_lf_2024_2025", "source_product_id", "销售产品标识（牌号）"
                        ),
                    )
                    if settings.flags.entity_associations_v1 and settings.flags.product_linkage_v1
                    else ()
                )
            )
            if settings.flags.entity_registry_sales_customer_binding_v1
            else DenyAllEntityRegistryFields()
        )
        self.entity_registry_service = build_entity_registry_admin_service(
            enabled=settings.flags.entity_registry_v1,
            associations_enabled=settings.flags.entity_associations_v1,
            store=self.entity_registry_store,
            source_registry=self.agent_run_registry,
            fields=self.entity_registry_fields,
        )
        self.entity_execution_filter_compiler = build_entity_execution_filter_runtime(
            enabled=settings.flags.entity_registry_v1,
            snapshots=(self.scope_registry_provider if settings.flags.entity_registry_v1 else None),
            fields=self.entity_registry_fields,
        )
        goal_registry_path = Path(app_config.goal_registry.registry_path)
        if not goal_registry_path.is_absolute():
            goal_registry_path = Path(__file__).resolve().parents[3] / goal_registry_path
        self.goal_registry = GoalRegistry.from_yaml(goal_registry_path)
        if settings.flags.aihot_read_v1:
            from app.domain.query_routing.goal_registry import GoalDefinition
            from app.domain.skill_runtime.external_news import NEWS_GOAL

            definition = GoalDefinition(
                goal_type=NEWS_GOAL,
                domain="knowledge",
                allowed_evidence_kinds=("public_web",),
                required_evidence_kinds=("public_web",),
            )
            existing = tuple(g for g in self.goal_registry.goals if g.goal_type == NEWS_GOAL)
            if existing and existing != (definition,):
                raise RuntimeError("AIHOT goal registration conflicts with the approved definition")
            if not existing:
                self.goal_registry = GoalRegistry(
                    registry_version=self.goal_registry.registry_version + "+aihot.v1",
                    goals=(*self.goal_registry.goals, definition),
                )
        if settings.flags.lf_order_shipment_detail_v1:
            from app.domain.db.lf_order_detail import (
                DETAIL_GOAL_RULES,
                ORDER_GRADE_GOAL,
                PRODUCT_TREND_GOAL,
                enabled_detail_rules,
            )
            from app.domain.query_routing.goal_registry import GoalDefinition

            self.goal_registry = GoalRegistry(
                registry_version=self.goal_registry.registry_version
                + "+lf-detail.v1"
                + ("+lf-grade.v1" if settings.flags.lf_order_grade_detail_v1 else ""),
                goals=(
                    *self.goal_registry.goals,
                    *(
                        GoalDefinition(
                            goal_type=kind,
                            domain="business",
                            allowed_evidence_kinds=("business_record",),
                            required_evidence_kinds=("business_record",),
                            blocking_slot_types=("time_scope",)
                            if kind in {"business.customer_orders", PRODUCT_TREND_GOAL}
                            else ("business_identifier",)
                            if kind == ORDER_GRADE_GOAL
                            else (),
                        )
                        for kind, rule in DETAIL_GOAL_RULES.items()
                        if rule in enabled_detail_rules(settings.flags)
                    ),
                ),
            )
        self.route_plan_validator = RoutePlanValidator(self.goal_registry)
        from app.application.conversation.legacy_chat_ingress_adapter import (
            LegacyChatIngressAdapter,
        )
        from app.application.query_routing.query_envelope_service import QueryEnvelopeService
        from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotProvider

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
        # The dedicated provider is isolated from the answer generator.  The
        # flag below is the only boundary allowed to select it for GoalRouting.
        understanding_contract = "v2" if settings.flags.multi_goal_route_entry_v1 else "v1"
        self.semantic_understander = (
            LlmSemanticUnderstander(
                self.generator,
                contract_version=understanding_contract,
                analysis_clarification_enabled=settings.flags.supervisor_analysis_clarification_v1,
                order_calculation_enabled=settings.flags.attachment_order_calculation_v1,
                lf_detail_enabled=settings.flags.lf_order_shipment_detail_v1,
            )
            if self.generator is not None
            else None
        )
        (
            self.query_understanding_semantic_understander,
            self.active_semantic_understander,
        ) = build_query_understanding_runtime(
            enabled=settings.flags.query_understanding_brain_v1,
            legacy=self.semantic_understander,
            dedicated_factory=lambda: build_semantic_understander(
                settings,
                app_config,
                contract_version=understanding_contract,
            ),
        )
        # QR-08 is an isolated Query Routing boundary. Merely constructing it
        # cannot affect legacy chat; its own flag guard exits before model or
        # authorization work, and no Execution capability is injected here.
        self.knowledge_base_semantic_selector = None
        self.knowledge_base_reranker = None
        if settings.flags.knowledge_base_semantic_routing_v1:
            from app.application.knowledge_base.knowledge_base_profile_semantic_index import (
                FileSystemKnowledgeBaseProfileSemanticIndex,
            )
            from app.application.query_routing.knowledge_base_semantic_selector import (
                KnowledgeBaseSemanticSelector,
            )

            if (
                self.knowledge_base_profile_index_artifact_store is not None
                and self.embedding_provider is not None
            ):
                self.knowledge_base_semantic_selector = KnowledgeBaseSemanticSelector(
                    FileSystemKnowledgeBaseProfileSemanticIndex(
                        artifact_store=self.knowledge_base_profile_index_artifact_store,
                        embedding_provider=self.embedding_provider,
                    )
                )
        self.goal_routing_service = GoalRoutingService(
            order_calculation_enabled=settings.flags.attachment_order_calculation_v1,
            sales_report_specialist_enabled=settings.flags.supervisor_report_specialist_v1,
            goal_registry=self.goal_registry,
            agent_registry=self.agent_run_registry,
            semantic_understanding=SemanticUnderstanding(
                self.active_semantic_understander,
                contract_version=understanding_contract,
            ),
            reference_date=business_reference_date,
            goal_routing_enabled=settings.flags.goal_routing_v1,
            authorized_scope_enabled=settings.flags.authorized_scope_grant,
            multi_goal_route_entry_enabled=settings.flags.multi_goal_route_entry_v1,
            goal_execution_feedback_enabled=settings.flags.goal_execution_feedback_v1,
            document_catalog_goal_enabled=settings.flags.kb_document_catalog_goal_v1,
            document_full_text_goal_enabled=settings.flags.kb_document_full_text_goal_v1,
            legacy_hybrid_enabled=not settings.flags.enterprise_resource_authorization_v1,
            knowledge_record_enabled=settings.flags.governed_knowledge_record_composite_v1,
            automatic_record_source_binding_enabled=(
                settings.flags.automatic_record_source_binding_v1
            ),
            record_range_lookup_enabled=settings.flags.record_range_lookup_v1,
            semantic_task_context_enabled=settings.flags.semantic_task_context_v1,
            analysis_clarification_enabled=settings.flags.supervisor_analysis_clarification_v1,
            registered_record_query_types=frozenset(
                item.query_type for item in self.query_catalog.all()
            ),
            record_query_source_bindings=record_query_source_bindings,
            governed_order_range_lookup_enabled=order_range_enabled,
            compact_date_range_enabled=settings.flags.compact_date_range_v1,
            relative_time_enabled=settings.flags.relative_time_v1,
            clock=lambda: datetime.now(UTC),
            grant_id_factory=lambda: f"grant:{uuid4().hex}",
            scope_registry_provider=self.scope_registry_provider,
            resource_authorization_runtime=self.resource_authorization_runtime_service,
            eligible_knowledge_base_resolver=self.eligible_knowledge_base_resolver,
            knowledge_snapshot_service=self.authorized_knowledge_base_snapshot_service,
            knowledge_base_semantic_selector=self.knowledge_base_semantic_selector,
            knowledge_base_semantic_routing_enabled=settings.flags.knowledge_base_semantic_routing_v1,
            attachment_full_text_analysis_enabled=(
                settings.flags.chat_attachment_full_text_analysis_v1
            ),
            attachment_targeted_retrieval_enabled=(
                settings.flags.chat_attachment_targeted_retrieval_v1
            ),
            governed_standard_reports_v1_enabled=(settings.flags.governed_standard_reports_v1),
            sales_report_interaction_v1_enabled=settings.flags.sales_report_interaction_v1,
            governed_logistics_reports_v1_enabled=(settings.flags.governed_logistics_reports_v1),
            temporary_attachment_scope_resolver=self.temporary_attachment_scope_resolver,
            historical_analysis_authorizer=self.historical_analysis_routing_authorizer,
        )
        self.route_plan_service = None
        self.material_lookup_runtime = None
        if getattr(settings.flags, "material_lookup_v1", False):
            from app.application.access.effective_capability_service import (
                EffectiveCapabilityService,
            )
            from app.application.access.material_access import CurrentMaterialAccess
            from app.application.execution.material_lookup import MaterialLookupTool
            from app.application.orchestration.material_lookup import MaterialLookupRuntime
            from app.infrastructure.db.material_provider import connect_materials
            from app.infrastructure.persistence.identity_store import IdentityStore

            material_identities = IdentityStore(report_sessions)
            material_access = CurrentMaterialAccess(
                material_identities,
                EffectiveCapabilityService(material_identities),
                self.scope_registry_provider,
                self.runtime_snapshot_provider,
                lambda envelope: connect_materials(settings.material_provider_config, envelope),
            )
            self.material_lookup_runtime = MaterialLookupRuntime(
                MaterialLookupTool(material_access)
            )
        self.goal_continuation_store = None
        if settings.flags.multi_goal_execution_v1:
            from app.infrastructure.persistence.sqlite_goal_continuation_store import (
                SqliteGoalContinuationStore,
            )

            if self.state_sessions is None:
                raise RuntimeError("multi-goal Execution requires persistent continuation storage")
            self.goal_continuation_store = SqliteGoalContinuationStore(
                self.state_sessions,
                self.secret_provider,
                enabled=True,
            )
        if settings.flags.route_plan_v1:
            from app.application.query_routing.route_plan_service import RoutePlanService

            route_plan_clarification, route_plan_pending_enabled = (
                build_route_plan_clarification_runtime(
                    authoritative=self.route_clarification_service,
                    main_enabled=True,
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
                multi_goal_route_entry_enabled=settings.flags.multi_goal_route_entry_v1,
                knowledge_snapshot_service=self.authorized_knowledge_base_snapshot_service,
                document_available=self.document_available,
                multi_goal_execution_enabled=settings.flags.multi_goal_execution_v1,
                goal_continuation_references=self.goal_continuation_store,
                subject_clarification_v1=settings.flags.subject_clarification_v1,
            )
        self.authorized_resource_routing_service = None
        if settings.flags.authorized_resource_routing:
            from app.application.execution.authorized_resource_routing_service import (
                AuthorizedResourceRoutingService,
            )

            if self.knowledge_base_snapshot_pinning_enabled:
                self.authorized_resource_routing_service = AuthorizedResourceRoutingService(
                    registry_provider=self.scope_registry_provider,
                    release_id=self.release_id or "unreleased",
                    snapshot_service=self.authorized_knowledge_base_snapshot_service,
                    snapshot_pinning_enabled=True,
                    clock=lambda: datetime.now(UTC),
                    semantic_routing_enabled=(settings.flags.knowledge_base_semantic_routing_v1),
                    semantic_selector=self.knowledge_base_semantic_selector,
                    eligible_knowledge_base_resolver=(self.eligible_knowledge_base_resolver),
                )
            else:
                self.authorized_resource_routing_service = AuthorizedResourceRoutingService(
                    registry_provider=self.scope_registry_provider,
                    knowledge_bases=self.kb_registry.list,
                    release_id=self.release_id or "unreleased",
                    index_version_for_kb=lambda kb_id: (
                        self.retrieval_index_binding_for_kb(kb_id).index_version or "unavailable"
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
        self.goal_execution_resolver = None
        if settings.flags.route_plan_v1:
            from app.application.conversation.legacy_execution_intent_adapter import (
                LegacyExecutionIntentAdapter,
            )

            self.legacy_execution_intent_adapter = LegacyExecutionIntentAdapter(
                self.route_plan_validator,
                clock=lambda: datetime.now(UTC),
                structured_file_lookup_enabled=settings.flags.authorized_resource_routing,
            )
            if settings.flags.goal_execution_resolution_v1:
                from app.application.execution.goal_execution_resolver import GoalExecutionResolver

                self.goal_execution_resolver = GoalExecutionResolver(
                    self.route_plan_validator,
                    clock=lambda: datetime.now(UTC),
                    structured_file_lookup_enabled=settings.flags.authorized_resource_routing,
                    legacy_hybrid_enabled=not settings.flags.enterprise_resource_authorization_v1,
                    knowledge_record_enabled=settings.flags.governed_knowledge_record_composite_v1,
                    multi_goal_order_lookup_enabled=settings.flags.multi_goal_order_lookup_v1,
                    record_range_lookup_enabled=settings.flags.record_range_lookup_v1,
                    governed_order_range_lookup_enabled=order_range_enabled,
                    document_full_text_goal_enabled=settings.flags.kb_document_full_text_goal_v1,
                    document_synthesis_enabled=settings.flags.goal_document_synthesis_v1,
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
        self.answer_service = AnswerService(
            self.retrieval_service,
            generator=self.generator,
            generation_config=app_config.generation,
            context_config=app_config.context,
            query_policy=app_config.query_policy,
            context_assembly_enabled=settings.flags.context_budget_assembly,
            knowledge_base_access_revalidator=(
                self.retrieval_service.revalidate_snapshot_access
                if self.knowledge_base_snapshot_pinning_enabled
                else None
            ),
            require_knowledge_base_access_revalidation=(
                self.knowledge_base_snapshot_pinning_enabled
            ),
        )
        self.sql_executor = build_sql_executor(
            settings,
            app_config,
            secret_provider=self.secret_provider,
            query_catalog=self.query_catalog,
        )
        self.governed_analytics_chat_primary = None
        self.governed_analytics_tool = None
        self.sales_provider_client = None
        self.governed_analytics_closure = None
        if settings.flags.sales_logistics_analytics_v1:
            from app.application.data_services.analytics_data_profile_registry import (
                FileSystemAnalyticsDataProfileRegistry,
            )
            from app.application.data_services.analytics_data_quality_gate_registry import (
                FileSystemAnalyticsDataQualityGateRegistry,
            )
            from app.application.data_services.analytics_source_binding_registry import (
                FileSystemAnalyticsSourceBindingRegistry,
            )
            from app.application.orchestration.artifact_resolver import (
                RequestScopedArtifactResolver,
            )
            from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
            from app.application.orchestration.current_five_layer_runtime import (
                CurrentFiveLayerRuntime,
            )
            from app.application.orchestration.current_orchestration_runtime import (
                CurrentOrchestrationRuntime,
            )
            from app.application.orchestration.governed_analytics_chat_primary import (
                GovernedAnalyticsChatPrimary,
                request_catalog_for_execution_input,
            )
            from app.application.orchestration.governed_analytics_five_layer_nodes_v4 import (
                GovernedAnalyticsAnalysisNodeV4,
                GovernedAnalyticsDeliveryNodeV4,
                GovernedAnalyticsEvidenceNodeV4,
                GovernedAnalyticsExecutionNodeV4,
            )
            from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2
            from app.application.analysis.governed_sales_analysis import (
                GovernedSalesAnalysisCoordinator,
            )
            from app.application.orchestration.governed_sales_artifact_codecs import (
                governed_analytics_artifact_codecs,
            )
            from app.application.delivery.governed_sales_delivery import (
                GovernedSalesDeliveryCoordinator,
            )
            from app.application.data_services.lf_runtime_closure import (
                ExactLfRuntimeClosureProvider,
                LfOracleSchemaFingerprintPreflight,
            )
            from app.application.analysis.structural_analysis_strategy import (
                StructuralAnalysisStrategy,
            )
            from app.application.analysis.verified_snapshot_builder_v2 import (
                VerifiedSnapshotBuilderV2,
            )
            from app.domain.agent_run.analysis import AnalysisBudget
            from app.domain.agent_run.delivery_v1 import DeliveryRequestV1

            lf_root = (
                Path(__file__).resolve().parents[3] / "data" / "analytics-runtime" / "lf-acceptance"
            )

            def _lf_readonly_connection(source_id):
                factory = getattr(self.sql_executor, "readonly_metadata_connection", None)
                if not callable(factory):
                    raise RuntimeError("LF analytics requires configured read-only Oracle slots")
                slot_by_source = {
                    "sales_lf_2024_2025": "sales_db",
                    "logistics_lf_2024_2025": "express_db",
                }
                try:
                    slot_id = slot_by_source[source_id]
                except KeyError as exc:
                    raise RuntimeError("LF analytics source is not approved") from exc
                return factory(slot_id)

            if settings.flags.sales_provider_v1:
                from app.infrastructure.db.sales_provider import (
                    ProviderBinding,
                    SalesProviderClient,
                )

                try:
                    self.sales_provider_client = (
                        SalesProviderClient(
                            ProviderBinding.model_validate_json(
                                settings.sales_provider_config.read_bytes()
                            ),
                            publication_state=(
                                settings.sales_provider_config.with_suffix(".publication.json")
                                if settings.flags.sales_publication_refresh_v1
                                else None
                            ),
                        )
                        if settings.sales_provider_config
                        else None
                    )
                except (OSError, ValueError):
                    logging.getLogger(__name__).error(
                        "Sales business endpoint configuration is unavailable"
                    )
            preflight = LfOracleSchemaFingerprintPreflight(
                readonly_connection_for_source=_lf_readonly_connection
            )
            closure_provider = ExactLfRuntimeClosureProvider(
                profile_registry=FileSystemAnalyticsDataProfileRegistry(lf_root / "data-profiles"),
                source_binding_registry=FileSystemAnalyticsSourceBindingRegistry(
                    lf_root / "source-bindings"
                ),
                data_quality_gate_registry=FileSystemAnalyticsDataQualityGateRegistry(
                    lf_root / "quality-gates"
                ),
                schema_preflight=preflight,
                published_sales_fingerprint=(
                    self.sales_provider_client.binding.schema_fingerprint
                    if self.sales_provider_client
                    else ""
                    if settings.flags.sales_provider_v1
                    else None
                ),
                sales_data_version=self.sales_provider_client.binding.data_version
                if self.sales_provider_client
                else None,
                current_sales_version=(
                    self.sales_provider_client.current_data_version
                    if self.sales_provider_client and settings.flags.sales_publication_refresh_v1
                    else None
                ),
            )
            lf_tool = GovernedAnalyticsToolV2(
                request_catalog_factory=request_catalog_for_execution_input,
                executor=self.sql_executor,
                runtime_closure_provider=closure_provider,
                sales_provider=self.sales_provider_client,
            )
            self.governed_analytics_closure = closure_provider
            lf_orchestration = CurrentOrchestrationRuntime(PlanExecutor([], tools_v2=[lf_tool]))
            self.governed_analytics_tool = lf_tool
            from app.application.execution.synthetic_planning_producer import (
                synthetic_planning_artifact_codecs,
            )

            lf_artifacts = RequestScopedArtifactResolver(
                (
                    *governed_analytics_artifact_codecs(),
                    *(
                        synthetic_planning_artifact_codecs()
                        if settings.flags.dynamic_analysis_execution_v1
                        else ()
                    ),
                )
            )
            analysis_coordinator = GovernedSalesAnalysisCoordinator(
                strategy=StructuralAnalysisStrategy(),
                verifier=ClaimVerifierV2(),
                snapshot_builder=VerifiedSnapshotBuilderV2(),
            )
            standard_report_delivery_coordinator = GovernedSalesDeliveryCoordinator()

            def _chat_delivery_request(state):
                return DeliveryRequestV1(
                    delivery_request_id=f"delivery-request:lf-chat:{state.agent_run_id}",
                    request_ref=state.request_ref,
                    surface="chat",
                    format="view_model",
                    detail_level="standard",
                    locale="zh-CN",
                    timezone="Asia/Shanghai",
                    requested_at=state.updated_at,
                )

            from app.application.analysis.analytics_explanation import AnalyticsExplanationService
            from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy

            current_lf_runtime = CurrentFiveLayerRuntime(
                nodes=(),
                artifacts=lf_artifacts,
                nodes_v4=(
                    GovernedAnalyticsExecutionNodeV4(
                        runtime=lf_orchestration,
                        dynamic_execution_enabled=settings.flags.dynamic_analysis_execution_v1,
                        dynamic_loop_factory=lambda **kwargs: _build_governed_dynamic_loop(
                            **kwargs,
                            business_inputs_enabled=settings.flags.business_planning_inputs_v1,
                        ),
                    ),
                    GovernedAnalyticsEvidenceNodeV4(
                        analysis_budget=AnalysisBudget(
                            max_claims=24,
                            max_comparison_cells=128,
                            max_output_tokens=2_048,
                            max_duration_ms=40_000
                            if settings.flags.analytics_explanation_v1
                            else 5_000,
                        )
                    ),
                    GovernedAnalyticsAnalysisNodeV4(
                        coordinator=analysis_coordinator,
                        monthly_summary_enabled=settings.flags.sales_bi_summary_v1,
                        adaptive_delivery_enabled=settings.flags.analysis_delivery_composition_v1,
                        explanation_service=(
                            AnalyticsExplanationService(
                                PurposeModelProxy("answer"),
                                summary_egress_enabled=settings.flags.analytics_summary_egress_v1,
                            )
                            if settings.flags.analytics_explanation_v1
                            else None
                        ),
                    ),
                    GovernedAnalyticsDeliveryNodeV4(
                        coordinator=GovernedSalesDeliveryCoordinator(
                            compose_chat=settings.flags.analysis_delivery_composition_v1
                        ),
                        delivery_request_factory=_chat_delivery_request,
                    ),
                ),
                artifacts_v4=lf_artifacts,
            )
            self.governed_analytics_chat_primary = GovernedAnalyticsChatPrimary(
                runtime=current_lf_runtime,
                artifacts=lf_artifacts,
                closure_provider=closure_provider,
                orchestration=lf_orchestration,
                analysis_coordinator=analysis_coordinator,
                delivery_coordinator=standard_report_delivery_coordinator,
                governed_standard_reports_v1_enabled=(settings.flags.governed_standard_reports_v1),
                compose_chat=settings.flags.analysis_delivery_composition_v1,
                historical_analysis_recorder=self.historical_analysis_recorder,
                dynamic_execution_enabled=settings.flags.dynamic_analysis_execution_v1,
                dynamic_request_admission=_require_dynamic_planning_request,
                dynamic_request_scope_factory=lambda **kwargs: business_planning_request_scope(
                    **kwargs,
                    enabled=settings.flags.business_planning_inputs_v1,
                    authority=self.business_planning_input_authority,
                ),
            )
        self.db_service = DbService(
            self.sql_executor,
            catalog=self.query_catalog,
            default_role=app_config.governed_query.default_role,
            observability_sink=self.observability_sink,
            release_id=self.release_id,
            outbox=self.outbox,
            driver_waybill_lookup_enabled=settings.flags.driver_waybill_lookup_v1,
        )
        self.association_runtime = None
        if settings.flags.entity_associations_v1:
            from app.application.data_services.association_runtime import AssociationRuntime
            from app.domain.db.result_relations import lf_association_capabilities

            self.association_runtime = AssociationRuntime(
                self.entity_registry_service,
                lambda: (
                    lf_association_capabilities(
                        self.lf_detail_catalog, knowledge_enabled=settings.flags.product_linkage_v1
                    )
                    if getattr(self, "lf_detail_catalog", None) is not None
                    else ()
                ),
            )
            self.entity_registry_service.association_validator = self.association_runtime.validate
        product_registry_path = resolve_registry_path(
            app_config.analytics.get("product_knowledge_bindings_path"),
            repo_root=Path(__file__).resolve().parents[5],
        )
        product_registry = ProductKnowledgeRegistry.from_yaml(product_registry_path)
        if self.association_runtime is not None:
            from app.application.data_services.published_product_registry import (
                PublishedProductRegistry,
            )

            product_registry = PublishedProductRegistry(
                self.entity_registry_service,
                self.association_runtime,
                source_id="sales_lf_2024_2025",
                logical_field_ref="source_product_id",
            )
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
            enterprise_resource_authorization_enabled=(
                settings.flags.enterprise_resource_authorization_v1
            ),
        )
        from app.application.execution.agent_tools import (
            BusinessLookupTool,
            DescriptiveAnalyticsTool,
            KnowledgeSearchTool,
            ReportGenerateTool,
        )

        knowledge_execution_tool = KnowledgeSearchTool(
            self.retrieval_service,
            membership_verifier=self.knowledge_base_evidence_membership_verifier,
            observability_sink=self.observability_sink,
        )
        execution_tools = [
            DescriptiveAnalyticsTool(self.business_service),
            BusinessLookupTool(self.db_service),
            knowledge_execution_tool,
            ReportGenerateTool(),
        ]
        if settings.flags.chat_attachment_full_text_analysis_v1:
            if (
                self.chat_attachment_store is None
                or self.temporary_attachment_scope_resolver is None
            ):
                raise RuntimeError("attachment full-text Execution dependencies unavailable")
            from app.application.execution.temporary_attachment_full_text_tool import (
                TemporaryAttachmentFullTextTool,
            )

            execution_tools.append(
                TemporaryAttachmentFullTextTool(
                    store=self.chat_attachment_store,
                    scope_resolver=self.temporary_attachment_scope_resolver,
                )
            )
        if settings.flags.chat_attachment_targeted_retrieval_v1:
            if (
                self.chat_attachment_store is None
                or self.temporary_attachment_scope_resolver is None
                or self.embedding_provider is None
            ):
                raise RuntimeError(
                    "attachment targeted retrieval Execution dependencies unavailable"
                )
            from app.application.execution.temporary_attachment_targeted_tool import (
                TemporaryAttachmentTargetedTool,
            )

            execution_tools.append(
                TemporaryAttachmentTargetedTool(
                    store=self.chat_attachment_store,
                    embedding_provider=self.embedding_provider,
                    scope_resolver=self.temporary_attachment_scope_resolver,
                )
            )
        if settings.flags.governed_record_lookup_v1:
            from threading import BoundedSemaphore

            from app.application.access.database_query_access import DatabaseQueryAccessFactory
            from app.infrastructure.persistence.identity_store import IdentityStore
            from app.infrastructure.persistence.sqlite_resource_authorization_store import (
                SqliteResourceAuthorizationStore,
            )

            database_access_factory = DatabaseQueryAccessFactory(
                catalog=self.query_catalog,
                identity_reader=IdentityStore(session_factory),
                resource_reader=SqliteResourceAuthorizationStore(
                    session_factory,
                    canonical_organization_id=settings.canonical_organization_id,
                    enterprise_resource_authorization_enabled=True,
                    database_source_ids=tuple(
                        source.source_id
                        for source in self.database_authorization_sources
                        if source.status == "enabled"
                    ),
                ),
            )
            # Single and composite requests share the same background DB budget.
            database_query_slots = BoundedSemaphore(4)
        self.goal_database_query_access_factory = None
        self.knowledge_revision_full_text_reader = None
        self.goal_descriptive_analytics_tool = None
        goal_tools = ()
        if settings.flags.multi_goal_execution_v1:
            from app.application.execution.goal_knowledge_search_tool import (
                GoalKnowledgeCatalogTool,
                GoalKnowledgeSearchTool,
            )

            goal_tools = (
                GoalKnowledgeSearchTool(
                    knowledge_execution_tool,
                    snapshots=self.authorized_knowledge_base_snapshot_service,
                    registry=self.scope_registry_provider,
                    record_range_lookup_enabled=settings.flags.record_range_lookup_v1,
                    content_topic_match_enabled=settings.flags.knowledge_content_topic_match_v1,
                    adaptive_recovery_enabled=settings.flags.goal_execution_adaptive_recovery_v1,
                    result_binding_enabled=settings.flags.goal_result_binding_v1,
                    product_registry=product_registry
                    if settings.flags.product_linkage_v1
                    else None,
                    product_dependency_reader=(lambda: self.lf_order_detail_execution)
                    if settings.flags.product_linkage_v1
                    else None,
                    relation_provider=self.association_runtime.result_relations
                    if self.association_runtime
                    else None,
                ),
            )
            if settings.flags.multi_goal_order_lookup_v1:
                from app.application.execution.goal_business_lookup_tool import (
                    GoalBusinessLookupTool,
                )
                from app.application.access.goal_database_query_access import (
                    GoalDatabaseQueryAccessFactory,
                )

                self.goal_database_query_access_factory = GoalDatabaseQueryAccessFactory(
                    database_access_factory,
                    registry=self.scope_registry_provider,
                    databases=app_config.databases,
                    range_profile_version=(
                        runtime_data_profile_version(dict(app_config.analytics))
                        if order_range_enabled
                        else None
                    ),
                )
                goal_tools += (
                    GoalBusinessLookupTool(
                        self.db_service,
                        access_factory=self.goal_database_query_access_factory,
                        query_slots=database_query_slots,
                    ),
                )
                if order_range_enabled:
                    from app.application.execution.goal_business_lookup_tool import (
                        GoalOrderRangeLookupTool,
                    )

                    goal_tools += (
                        GoalOrderRangeLookupTool(
                            self.db_service,
                            access_factory=self.goal_database_query_access_factory,
                            query_slots=database_query_slots,
                        ),
                    )
            if settings.flags.kb_document_catalog_goal_v1:
                goal_tools += (
                    GoalKnowledgeCatalogTool(
                        knowledge_execution_tool,
                        snapshots=self.authorized_knowledge_base_snapshot_service,
                        registry=self.scope_registry_provider,
                        topic_review_reader=self.knowledge_base_business_date_review_store,
                    ),
                )
            if settings.flags.kb_document_full_text_goal_v1:
                from app.application.execution.goal_knowledge_full_text_tool import (
                    GoalKnowledgeFullTextTool,
                )
                from app.application.knowledge_base.knowledge_revision_full_text import (
                    KnowledgeRevisionFullTextReader,
                )

                if (
                    self.knowledge_base_version_store is None
                    or self.knowledge_base_business_date_review_store is None
                    or self.authorized_knowledge_base_snapshot_service is None
                    or self.file_store is None
                ):
                    raise RuntimeError("KB revision full-text prerequisites unavailable")
                binary_parser = None
                if settings.flags.kb_document_binary_full_text_v1:
                    from app.domain.ingestion.parsers.advanced import AdvancedPdfParser
                    from app.domain.ingestion.parsers.full_revision import (
                        FullRevisionDocumentParser,
                    )
                    from app.infrastructure.ocr.pymupdf_extractor import PymupdfTableExtractor

                    binary_parser = FullRevisionDocumentParser(
                        pdf_parser=AdvancedPdfParser(table_extractor=PymupdfTableExtractor())
                    ).parse
                self.knowledge_revision_full_text_reader = KnowledgeRevisionFullTextReader(
                    versions=self.knowledge_base_version_store,
                    blobs=self.file_store,
                    snapshots=self.authorized_knowledge_base_snapshot_service,
                    access_tool=knowledge_execution_tool,
                    binary_parser=binary_parser,
                )
                goal_tools += (
                    GoalKnowledgeFullTextTool(
                        knowledge_execution_tool,
                        snapshots=self.authorized_knowledge_base_snapshot_service,
                        registry=self.scope_registry_provider,
                        revision_reader=self.knowledge_revision_full_text_reader,
                    ),
                )
        if (
            settings.flags.multi_goal_execution_v1
            and settings.flags.sales_logistics_analytics_v1
            and self.governed_analytics_tool is not None
            and self.governed_analytics_closure is not None
        ):
            from app.application.execution.goal_descriptive_analytics_tool import (
                GoalDescriptiveAnalyticsTool,
            )

            self.goal_descriptive_analytics_tool = GoalDescriptiveAnalyticsTool(
                self.governed_analytics_tool,
                closure_provider=self.governed_analytics_closure,
                compact_date_range_enabled=settings.flags.compact_date_range_v1,
                relative_time_enabled=settings.flags.relative_time_v1,
                compose_chat=settings.flags.analysis_delivery_composition_v1,
            )
            goal_tools += (self.goal_descriptive_analytics_tool,)
        if settings.flags.lf_order_shipment_detail_v1:
            from app.application.execution.lf_order_detail_execution import LfDetailGoalTool
            from app.domain.db.lf_order_detail import enabled_detail_rules

            goal_tools += tuple(
                LfDetailGoalTool(
                    rule,
                    lambda: self.lf_order_detail_execution,
                    relation_provider=self.association_runtime.result_relations
                    if self.association_runtime
                    else None,
                )
                for rule in enabled_detail_rules(settings.flags)
            )
        self.plan_executor = PlanExecutor(
            execution_tools,
            goal_tools=goal_tools,
            goal_execution_enabled=settings.flags.multi_goal_execution_v1,
            goal_feedback_enabled=settings.flags.goal_execution_feedback_v1,
            goal_adaptive_recovery_enabled=settings.flags.goal_execution_adaptive_recovery_v1,
            goal_result_binding_enabled=settings.flags.goal_result_binding_v1,
            goal_selection_enabled=settings.flags.bounded_goal_selection_v1,
        )
        self.goal_orchestration_runtime = None
        if settings.flags.multi_goal_execution_v1:
            from app.application.orchestration.current_orchestration_runtime import (
                CurrentOrchestrationRuntime,
            )
            from app.application.query_routing.multi_goal_route_plan_validator import (
                MultiGoalRoutePlanValidator,
            )

            self.goal_orchestration_runtime = CurrentOrchestrationRuntime(
                self.plan_executor,
                goal_selection_enabled=settings.flags.bounded_goal_selection_v1,
                subject_clarification_v1=settings.flags.subject_clarification_v1,
                knowledge_undated_content_v1=settings.flags.knowledge_undated_content_v1,
                record_range_lookup_v1=settings.flags.record_range_lookup_v1,
                knowledge_content_topic_match_v1=settings.flags.knowledge_content_topic_match_v1,
                goal_resolver=self.goal_execution_resolver,
                goal_validator=MultiGoalRoutePlanValidator(
                    self.goal_registry,
                    record_range_lookup_enabled=settings.flags.record_range_lookup_v1,
                ),
                goal_continuations=self.goal_continuation_store,
                business_date_reader=(
                    self.knowledge_base_business_date_review_store
                    if settings.flags.kb_business_date_review_v1
                    else None
                ),
                topic_review_reader=(
                    self.knowledge_base_business_date_review_store
                    if settings.flags.kb_document_topics_v1
                    else None
                ),
            )
        # EE-06: contract-only Evidence ingress. It receives the already sealed
        # ExecutionResultBatch and never imports or calls tools/data providers.
        self.evidence_ingress = EvidenceAssembler(default_normalizer_registry())
        self.evidence_assembler = self.evidence_ingress
        # Explicit reviewed E0 extension ports; no package scanning, automatic
        # publication or second orchestrator. Callers supply control-plane pins.
        self.skill_package_inspector = None
        self.reviewed_skill_compiler_factory = None
        self.aihot_read_tool_factory = None
        if settings.flags.skill_package_ingress_v1:
            from app.application.skills.skill_package_inspection import inspect_skill_package

            def inspect_reviewed_package(directory, **source):
                return inspect_skill_package(
                    directory, enabled=get_settings().flags.skill_package_ingress_v1, **source
                )

            self.skill_package_inspector = inspect_reviewed_package
        if settings.flags.aihot_read_v1:
            from app.application.execution.aihot_read_tool import AIHotReadTool
            from app.application.execution.reviewed_skill_plan_compiler import (
                ReviewedSkillPlanCompiler,
            )
            from app.infrastructure.aihot_http import AIHotHttpReader

            def aihot_enabled():
                flags = get_settings().flags
                return flags.skill_package_ingress_v1 and flags.aihot_read_v1

            def build_reviewed_skill_compiler(*, provider, require_permission):
                return ReviewedSkillPlanCompiler(
                    provider,
                    self.agent_run_registry,
                    enabled=aihot_enabled,
                    require_permission=require_permission,
                )

            def build_aihot_read_tool(
                *, provider, destination, network, network_context, require_permission
            ):
                return AIHotReadTool(
                    AIHotHttpReader(destination),
                    provider,
                    self.agent_run_registry,
                    destination=destination,
                    network=network,
                    network_context=network_context,
                    enabled=aihot_enabled,
                    require_permission=require_permission,
                )

            self.reviewed_skill_compiler_factory = build_reviewed_skill_compiler
            self.aihot_read_tool_factory = build_aihot_read_tool
        self.web_search_primary_factory = None
        if settings.flags.web_search_v1:
            from app.application.orchestration.web_search_primary import WebSearchPrimary
            from app.application.analysis.web_search_answer_analysis import WebSearchAnswerAnalysis
            from app.infrastructure.web_search.answer_completion import PublishedWebAnswerCompletion
            from app.domain.agent_run.analysis import AnalysisBudget

            def build_web_search_primary(*, network, network_context):
                snapshot = network.models.load(network_context.model_access_release_id)
                search = snapshot.release.search_service
                connection = next(
                    (
                        item
                        for item in snapshot.release.connections
                        if search is not None and item.connection_id == search.connection_id
                    ),
                    None,
                )
                if connection is None:
                    raise RuntimeError("web search connection is unavailable")
                if connection.adapter_id == "so_browser":
                    from app.infrastructure.web_search.so_browser import SoBrowserSearchProvider

                    provider = SoBrowserSearchProvider()
                elif connection.adapter_id == "bing_browser":
                    from app.infrastructure.web_search.bing_browser import BingBrowserSearchProvider

                    provider = BingBrowserSearchProvider()
                else:
                    raise RuntimeError("web search adapter is unavailable")
                _, answer_model, answer_binding = snapshot.model_binding(
                    "answer",
                    "web_search",
                    network_context.answer_model_entry_id,
                )
                return WebSearchPrimary(
                    registry=self.agent_run_registry,
                    evidence_assembler=self.evidence_ingress,
                    provider=provider,
                    network=network,
                    network_context=network_context,
                    enabled=lambda: get_settings().flags.web_search_v1,
                    runtime_data_profile_id=str(
                        app_config.analytics.get("source_profile") or "smoke"
                    ),
                    analysis_factory=lambda evidence: WebSearchAnswerAnalysis(
                        PublishedWebAnswerCompletion(network, network_context, evidence)
                    ),
                    analysis_budget=AnalysisBudget(
                        max_claims=10,
                        max_comparison_cells=1,
                        max_output_tokens=min(
                            2048,
                            answer_binding.max_output_tokens or 2048,
                            answer_model.capabilities.max_output_tokens or 2048,
                        ),
                        max_duration_ms=answer_binding.timeout_seconds * 1000,
                    ),
                )

            self.web_search_primary_factory = build_web_search_primary
        knowledge_analysis = None
        knowledge_strategy = None
        knowledge_verifier = None
        self.goal_knowledge_strategy = None
        self.goal_knowledge_verifier = None
        self.goal_analysis_budget = None
        if settings.flags.knowledge_semantic_analysis_v1:
            from app.infrastructure.llm.factory import build_knowledge_semantic_completion
            from app.application.analysis.knowledge_semantic_analysis import (
                KnowledgeQuestionAnswerStrategy,
                KnowledgeSemanticEntailmentVerifier,
            )
            from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
            from app.application.orchestration.fixed_e0_primary_runtime import (
                BatchFirstDocumentAnalysis,
            )
            from app.domain.agent_run.analysis import AnalysisBudget

            knowledge_completion = build_knowledge_semantic_completion(settings, app_config)
            if knowledge_completion is None:
                raise RuntimeError("knowledge semantic Analysis provider is unavailable")
            knowledge_strategy = KnowledgeQuestionAnswerStrategy(
                knowledge_completion,
                subject_clarification_v1=settings.flags.subject_clarification_v1,
            )
            self.goal_knowledge_strategy = knowledge_strategy
            self.goal_knowledge_verifier = KnowledgeSemanticEntailmentVerifier(
                knowledge_completion,
                subject_clarification_v1=settings.flags.subject_clarification_v1,
            )
            self.goal_analysis_budget = AnalysisBudget(
                max_claims=256,
                max_comparison_cells=4096,
                max_output_tokens=8192,
                max_duration_ms=90_000,
            )
            knowledge_verifier = ClaimVerifierV2(
                semantic_verifier=self.goal_knowledge_verifier,
                max_semantic_concurrency=3,
            )
            knowledge_analysis = BatchFirstDocumentAnalysis(
                section_consumer_factory=verified_section_consumer,
                knowledge_strategy=knowledge_strategy,
                verifier=knowledge_verifier,
                budget=self.goal_analysis_budget,
            )
        self.fixed_e0_chat_primary = None
        if settings.flags.skill_fixed_e0_chat_primary_v1:
            from app.application.orchestration.current_orchestration_runtime import (
                CurrentOrchestrationRuntime,
            )
            from app.application.orchestration.fixed_e0_chat_primary import FixedE0ChatPrimary
            from app.application.orchestration.fixed_e0_primary_runtime import (
                build_fixed_e0_primary_runtime,
            )
            from app.application.execution.fixed_e0_skill_plan_compiler import (
                build_fixed_e0_skill_plan_compiler,
            )
            from app.application.skills.skill_catalog_provider import (
                get_builtin_skill_catalog_provider,
            )
            from app.domain.evidence.decisions import default_admission_policy
            from app.domain.evidence.ingestion import EvidenceAdmissionGate

            catalog_provider = get_builtin_skill_catalog_provider()
            from app.application.orchestration.current_five_layer_runtime import (
                CurrentFiveLayerRuntime,
            )

            macro_runtime_factory = CurrentFiveLayerRuntime
            if settings.flags.execution_langgraph_v1:
                from app.infrastructure.orchestration.langgraph_five_layer_runtime import (
                    LangGraphFiveLayerRuntime,
                )

                macro_runtime_factory = LangGraphFiveLayerRuntime
            compiler = build_fixed_e0_skill_plan_compiler(
                catalog_provider=catalog_provider,
                source_capability_reader=self.agent_run_registry,
                flags=settings.flags,
                multi_kb_rerank_strategy=self.retrieval_service.multi_kb_rerank_strategy,
            )
            primary = build_fixed_e0_primary_runtime(
                flags=settings.flags,
                analysis_service=knowledge_analysis,
                macro_runtime_factory=macro_runtime_factory,
                orchestration_runtime=CurrentOrchestrationRuntime(self.plan_executor),
                evidence_assembler=self.evidence_ingress,
                evidence_admission_gate=lambda runtime_ref: EvidenceAdmissionGate(
                    default_admission_policy(
                        policy_snapshot_version=runtime_ref.policy_snapshot_version
                    )
                ),
                observability_sink=self.observability_sink,
            )
            if primary is None:
                raise RuntimeError("Fixed E0 cockpit primary is unavailable")
            self.fixed_e0_chat_primary = FixedE0ChatPrimary(
                catalog_provider=catalog_provider,
                compiler=compiler,
                runtime=primary,
                selected_scope_enabled=settings.flags.skill_knowledge_selected_scope_v1,
                access_revalidator=self.retrieval_service,
            )
        self.attachment_full_text_primary = None
        self.attachment_targeted_primary = None
        self.attachment_primary_dispatcher = None
        if settings.flags.chat_attachment_full_text_analysis_v1:
            if self.temporary_attachment_execution_plan_compiler is None:
                raise RuntimeError("attachment full-text Execution compiler unavailable")
            from app.application.analysis.attachment_full_text_analysis import (
                AttachmentFullTextAnalysisCoordinator,
            )
            from app.application.orchestration.attachment_full_text_primary_runtime import (
                AttachmentFullTextPrimaryRuntime,
            )
            from app.application.delivery.attachment_full_text_delivery import (
                AttachmentFullTextDeliveryCoordinator,
            )
            from app.application.delivery.answer_view_projector_v1 import (
                DeterministicAnswerViewProjectorV1,
            )
            from app.application.analysis.attachment_semantic_analysis_strategy import (
                AttachmentSemanticAnalysisStrategy,
            )
            from app.application.analysis.attachment_semantic_entailment_verifier import (
                BatchAttachmentSemanticEntailmentVerifier,
            )
            from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
            from app.application.orchestration.current_orchestration_runtime import (
                CurrentOrchestrationRuntime,
            )
            from app.application.orchestration.execution_evidence_orchestrator import (
                ExecutionEvidenceOrchestrator,
            )
            from app.domain.agent_run.plan_validator import PlanValidator
            from app.domain.context.temporary_attachment_scope import (
                TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID,
                TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
                TEMPORARY_ATTACHMENT_SOURCE_ID,
            )
            from app.domain.evidence.decisions import default_admission_policy
            from app.domain.evidence.ingestion import EvidenceAdmissionGate

            completion = build_attachment_semantic_completion(settings, app_config)
            if completion is None:
                raise RuntimeError(
                    "attachment full-text Analysis requires a dedicated GLM completion provider"
                )
            published_verification_limits = settings.flags.network_modes_v1
            verification_limits = (
                {
                    "max_input_tokens": None,
                    "max_output_tokens": None,
                    "max_duration_ms": None,
                }
                if published_verification_limits
                else {}
            )

            def attachment_execution_evidence(runtime_ref):
                return ExecutionEvidenceOrchestrator(
                    runtime=CurrentOrchestrationRuntime(self.plan_executor),
                    plan_validator=PlanValidator(
                        approved_capabilities={TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID},
                        approved_source_bindings={TEMPORARY_ATTACHMENT_SOURCE_ID},
                    ),
                    evidence_assembler=self.evidence_ingress,
                    admission_gate=EvidenceAdmissionGate(
                        default_admission_policy(
                            policy_snapshot_version=runtime_ref.policy_snapshot_version
                        )
                    ),
                )

            self.attachment_full_text_primary = AttachmentFullTextPrimaryRuntime(
                sales_report_specialist_enabled=settings.flags.supervisor_report_specialist_v1,
                order_calculation_enabled=settings.flags.attachment_order_calculation_v1,
                runtime_data_profile_id="temporary-chat-attachment-store-v1",
                execution_compiler=self.temporary_attachment_execution_plan_compiler,
                execution_evidence_factory=attachment_execution_evidence,
                delivery=AttachmentFullTextDeliveryCoordinator(
                    projector=DeterministicAnswerViewProjectorV1(
                        attachment_document_template_enabled=settings.flags.attachment_document_template_v1,
                    ),
                ),
                analysis=AttachmentFullTextAnalysisCoordinator(
                    section_consumer_factory=verified_section_consumer,
                    published_verification_limits=published_verification_limits,
                    strategy=AttachmentSemanticAnalysisStrategy(
                        completion,
                        document_template_enabled=settings.flags.attachment_document_template_v1,
                    ),
                    verifier=ClaimVerifierV2(
                        semantic_verifier=BatchAttachmentSemanticEntailmentVerifier(
                            completion,
                            repair_protocol=True,
                            **verification_limits,
                        ),
                        max_semantic_concurrency=4,
                    ),
                ),
            )
            from app.application.orchestration.attachment_primary_dispatcher import (
                AttachmentFullTextPrimaryProfile,
                AttachmentPrimaryDispatcher,
            )

            attachment_primary_profiles = {
                TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL: AttachmentFullTextPrimaryProfile(
                    self.attachment_full_text_primary
                )
            }
            if settings.flags.chat_attachment_targeted_retrieval_v1:
                if self.temporary_attachment_targeted_plan_compiler is None:
                    raise RuntimeError("attachment targeted Execution compiler unavailable")
                from app.application.analysis.attachment_targeted_analysis import (
                    AttachmentTargetedAnalysisCoordinator,
                )
                from app.application.analysis.attachment_targeted_analysis_strategy import (
                    AttachmentTargetedAnalysisStrategy,
                )
                from app.application.orchestration.attachment_targeted_primary_runtime import (
                    AttachmentTargetedPrimaryRuntime,
                )
                from app.domain.context.temporary_attachment_scope import (
                    TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID,
                    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
                )

                def targeted_attachment_execution_evidence(runtime_ref):
                    return ExecutionEvidenceOrchestrator(
                        runtime=CurrentOrchestrationRuntime(self.plan_executor),
                        plan_validator=PlanValidator(
                            approved_capabilities={TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID},
                            approved_source_bindings={TEMPORARY_ATTACHMENT_SOURCE_ID},
                        ),
                        evidence_assembler=self.evidence_ingress,
                        admission_gate=EvidenceAdmissionGate(
                            default_admission_policy(
                                policy_snapshot_version=runtime_ref.policy_snapshot_version
                            )
                        ),
                    )

                self.attachment_targeted_primary = AttachmentTargetedPrimaryRuntime(
                    runtime_data_profile_id="temporary-chat-attachment-store-v1",
                    execution_compiler=self.temporary_attachment_targeted_plan_compiler,
                    execution_evidence_factory=targeted_attachment_execution_evidence,
                    analysis=AttachmentTargetedAnalysisCoordinator(
                        section_consumer_factory=verified_section_consumer,
                        published_verification_limits=published_verification_limits,
                        strategy=AttachmentTargetedAnalysisStrategy(completion),
                        verifier=ClaimVerifierV2(
                            semantic_verifier=BatchAttachmentSemanticEntailmentVerifier(
                                completion,
                                repair_protocol=True,
                                max_concurrency=1,
                                **verification_limits,
                            )
                        ),
                    ),
                )
                attachment_primary_profiles[TEMPORARY_ATTACHMENT_TARGETED_GOAL] = (
                    self.attachment_targeted_primary
                )
            self.attachment_primary_dispatcher = AttachmentPrimaryDispatcher(
                attachment_primary_profiles
            )
        self.document_rag_primary_runtime = None
        self.governed_record_lookup_primary = None
        self.governed_knowledge_record_primary = None
        if settings.flags.governed_record_lookup_v1:
            from app.application.orchestration.governed_record_lookup_primary import (
                GovernedRecordLookupPrimary,
            )

            self.governed_record_lookup_primary = GovernedRecordLookupPrimary(
                db_service=self.db_service,
                access_factory=database_access_factory,
                query_slots=database_query_slots,
                evidence_assembler=self.evidence_ingress,
                observability_sink=self.observability_sink,
            )
        if settings.flags.document_rag_primary_v1:
            from app.application.orchestration.analysis_passive_shadow import AnalysisPassiveShadow
            from app.application.analysis.analysis_shadow_runner import AnalysisShadowRunner
            from app.application.delivery.answer_view_projector_v1 import (
                DeterministicAnswerViewProjectorV1,
            )
            from app.application.delivery.delivery_planner_v1 import (
                DeterministicDeliveryPlannerV1,
            )
            from app.application.delivery.delivery_shadow_v1 import DeliveryShadowV1
            from app.application.orchestration.document_rag_primary_runtime import (
                DocumentRagPrimaryRuntime,
            )

            primary_execution_evidence = build_document_rag_execution_evidence_runtime(
                evidence_assembler=self.evidence_ingress,
                registry=self.agent_run_registry,
                runtime_data_profile_id=str(app_config.analytics.get("source_profile") or "smoke"),
                observability_sink=self.observability_sink,
                knowledge_base_access_guard=self.knowledge_base_access_guard,
                require_knowledge_base_access_guard=self.knowledge_base_snapshot_pinning_enabled,
                knowledge_base_evidence_membership_verifier=(
                    self.knowledge_base_evidence_membership_verifier
                ),
                require_knowledge_base_evidence_membership=(
                    self.knowledge_base_snapshot_pinning_enabled
                ),
            )
            primary_analysis = AnalysisPassiveShadow(
                execution_evidence_shadow=primary_execution_evidence,
                runner=AnalysisShadowRunner(
                    knowledge_strategy=knowledge_strategy,
                    verifier=knowledge_verifier,
                    max_duration_ms=90_000 if knowledge_strategy is not None else 15_000,
                    delivery_shadow=DeliveryShadowV1(
                        observability_sink=self.observability_sink,
                        planner=DeterministicDeliveryPlannerV1(
                            report_runtime_enabled=settings.flags.governed_report_narratives_v1
                        ),
                        projector=DeterministicAnswerViewProjectorV1(
                            report_runtime_enabled=settings.flags.governed_report_narratives_v1
                        ),
                        require_knowledge_base_lineage=self.knowledge_base_snapshot_pinning_enabled,
                    ),
                ),
                knowledge_base_access_guard=self.knowledge_base_access_guard,
                require_knowledge_base_access_guard=self.knowledge_base_snapshot_pinning_enabled,
                server_citation_catalog_store=self.server_citation_catalog_store,
            )
            self.document_rag_primary_runtime = DocumentRagPrimaryRuntime(primary_analysis)
        if settings.flags.governed_knowledge_record_composite_v1:
            from app.application.orchestration.governed_knowledge_record_composite_primary import (
                GovernedKnowledgeRecordCompositePrimary,
            )
            from app.application.analysis.knowledge_record_analysis_strategy import (
                KnowledgeRecordAnalysisStrategy,
            )
            from app.application.analysis.business_record_data_view_projector import (
                BusinessRecordDataViewProjector,
            )

            self.governed_knowledge_record_primary = GovernedKnowledgeRecordCompositePrimary(
                db_service=self.db_service,
                access_factory=database_access_factory,
                query_slots=database_query_slots,
                retrieval_service=self.retrieval_service,
                membership_verifier=self.knowledge_base_evidence_membership_verifier,
                evidence_assembler=self.evidence_ingress,
                observability_sink=self.observability_sink,
                analysis_runner=AnalysisShadowRunner(
                    strategy=KnowledgeRecordAnalysisStrategy(
                        knowledge_strategy=KnowledgeQuestionAnswerStrategy(
                            knowledge_completion,
                            allow_business_records=True,
                        ),
                    ),
                    verifier=ClaimVerifierV2(
                        semantic_verifier=KnowledgeSemanticEntailmentVerifier(
                            knowledge_completion,
                            allow_business_records=True,
                        ),
                        max_semantic_concurrency=3,
                    ),
                    max_duration_ms=90_000,
                    data_view_projector=BusinessRecordDataViewProjector(),
                    delivery_shadow=DeliveryShadowV1(
                        observability_sink=self.observability_sink,
                        require_knowledge_base_lineage=True,
                    ),
                ),
            )
        self.evidence_sufficiency_judge = EvidenceSufficiencyJudge()
        self.delta_replanner = DeltaReplanner()
        self.claim_builder = ClaimBuilder()
        self.claim_verifier = ClaimVerifier()
        self.verified_snapshot_builder = VerifiedSnapshotBuilder()
        from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
        from app.infrastructure.persistence.sqlite_report_schedule_store import (
            SqliteReportScheduleStore,
        )

        self.report_store = SqliteReportStore(report_sessions)
        self.report_schedule_store = SqliteReportScheduleStore(report_sessions)
        self.goal_report_artifact_scope_checker = None
        goal_report_audit_sink = None
        if settings.flags.multi_goal_report_artifact_v1:
            from app.application.access.effective_capability_service import (
                EffectiveCapabilityService,
            )
            from app.application.reporting.goal_report_artifact_scope_checker import (
                CurrentGoalReportArtifactScopeChecker,
            )
            from app.infrastructure.persistence.identity_store import IdentityStore
            from app.infrastructure.persistence.sqlite_resource_authorization_store import (
                SqliteResourceAuthorizationStore,
            )

            goal_report_identities = IdentityStore(report_sessions)
            goal_report_resources = SqliteResourceAuthorizationStore(
                report_sessions,
                canonical_organization_id=settings.canonical_organization_id,
                enterprise_resource_authorization_enabled=settings.flags.enterprise_resource_authorization_v1,
                database_source_ids=tuple(
                    source.source_id
                    for source in self.database_authorization_sources
                    if source.status == "enabled"
                ),
            )
            self.goal_report_artifact_scope_checker = CurrentGoalReportArtifactScopeChecker(
                effective_capability_service=EffectiveCapabilityService(goal_report_identities),
                identity_reader=goal_report_identities,
                resource_reader=goal_report_resources,
                runtime_snapshot_provider=self.runtime_snapshot_provider,
                registry_provider=self.scope_registry_provider,
                snapshot_source=self.authorized_knowledge_base_snapshot_source,
                document_reader=self.knowledge_base_change_store,
                catalog=self.query_catalog,
                databases=app_config.databases,
            )
            if self.outbox is not None:
                from app.domain.observability.models import AuditRecord

                def goal_report_audit_sink(request, result, actor):
                    grant = request.composite.grant
                    if (
                        result.request_id,
                        result.trace_id,
                        result.report_goal_id,
                        actor.actor_id,
                    ) != (
                        grant.request_id,
                        grant.trace_id,
                        request.report_goal_id,
                        grant.actor_id,
                    ):
                        raise ValueError("GOAL_REPORT_AUDIT_IDENTITY_MISMATCH")
                    record = AuditRecord(
                        request_id=grant.request_id,
                        workspace_trace_id=grant.trace_id,
                        db_slot="goal_report",
                        query_id=request.report_goal_id,
                        release_id=grant.release_id,
                        source_version=request.content_hash,
                        query_type="goal_report_artifact",
                        slot_keys=["report_goal_id"],
                        outcome=(
                            "ok"
                            if result.outcome == "ready"
                            else "denied"
                            if result.outcome == "refused"
                            else "error"
                        ),
                        reason=f"{result.outcome}:{result.reason_code}",
                        latency_ms=0,
                    )
                    self.outbox.enqueue("audit", record.model_dump(mode="json"))

        self.report_service = ReportService(
            self.report_store,
            analytics=SmokeAnalyticsPlanExecutor(business_analytics_db),
            release_id=self.release_id,
            source_profile=str(app_config.analytics.get("source_profile") or "smoke"),
            source_name=str(app_config.analytics.get("source_name") or "Sales Smoke Dataset"),
            source_limitations=list(app_config.analytics.get("source_limitations") or []),
            goal_report_artifact_enabled=settings.flags.multi_goal_report_artifact_v1,
            goal_report_scope_checker=self.goal_report_artifact_scope_checker,
            goal_report_audit_sink=goal_report_audit_sink,
            delivery_snapshot_projector=ReportDeliverySnapshotProjectorV1(
                governed_narratives_enabled=settings.flags.governed_report_narratives_v1
            ),
        )
        if self.governed_analytics_chat_primary is not None:
            self.governed_analytics_chat_primary.attach_report_service(self.report_service)
            if self.historical_analysis_store is not None:
                from app.application.reporting.governed_ad_hoc_report_coordinator import (
                    GovernedAdHocReportCoordinator,
                )

                self.governed_analytics_chat_primary.attach_ad_hoc_report_coordinator(
                    GovernedAdHocReportCoordinator(
                        organization_id=settings.canonical_organization_id,
                        historical_store=self.historical_analysis_store,
                        report_service=self.report_service,
                    )
                )
        self.delivery_planner = DeliveryPlanner(report_service=self.report_service)
        self.report_render_service = ReportRenderService()
        self.report_html_renderer = HtmlReportRenderer()
        from app.application.reporting.report_schedule_management import (
            ReportScheduleManagementService,
        )

        self.report_artifact_scope_authorizer = None
        self.report_artifact_scope_revalidator = None
        self.report_schedule_coordinator = None
        self.report_schedule_management_service = None
        self.report_definition_management_service = None
        self.report_schedule_worker = None
        self.report_in_app_delivery_service = None
        if (
            self.governed_analytics_chat_primary is not None
            and settings.flags.governed_standard_reports_v1
        ):
            from app.application.reporting.governed_standard_report_coordinator import (
                GovernedStandardReportCoordinator,
            )

            self.governed_standard_report_coordinator = GovernedStandardReportCoordinator(
                orchestration=lf_orchestration,
                closure_provider=closure_provider,
                analysis_coordinator=analysis_coordinator,
                delivery_coordinator=standard_report_delivery_coordinator,
                report_service=self.report_service,
                audit_store=self.report_schedule_store,
                organization_id=settings.canonical_organization_id,
                html_renderer=self.report_html_renderer,
                governed_logistics_reports_v1_enabled=(
                    settings.flags.governed_logistics_reports_v1
                ),
                sales_report_interaction_v1_enabled=settings.flags.sales_report_interaction_v1,
                historical_analysis_recorder=self.historical_analysis_recorder,
            )
            self.governed_analytics_chat_primary.attach_standard_report_coordinator(
                self.governed_standard_report_coordinator
            )
        else:
            self.governed_standard_report_coordinator = None
        if self.governed_standard_report_coordinator is not None:
            from app.application.access.effective_capability_service import (
                EffectiveCapabilityService,
            )
            from app.application.access.report_artifact_scope_authorizer import (
                ReportArtifactScopeAuthorizer,
            )
            from app.application.reporting.report_definition_management import (
                ReportDefinitionManagementService,
            )
            from app.application.delivery.report_in_app_delivery import (
                ReportInAppDeliveryService,
            )
            from app.application.reporting.report_schedule_coordinator import (
                DeterministicScheduledReportRoutingAdapter,
                ReportScheduleCoordinator,
                SharedGovernedReportRuntimeAdapter,
            )
            from app.application.reporting.report_schedule_worker import ReportScheduleWorker
            from app.application.reporting.scheduled_report_production import (
                CurrentReportArtifactScopeRevalidator,
                CurrentScheduledReportAuthorization,
                DeterministicScheduledReportRuntimeInputFactory,
                DurableReportScheduleStatusNotice,
                PersistedRecipientAuthorizationResolver,
                SalesLfDataReadinessPort,
            )
            from app.infrastructure.persistence.identity_store import IdentityStore

            schedule_identities = IdentityStore(report_sessions)
            schedule_capabilities = EffectiveCapabilityService(schedule_identities)
            schedule_authorization = CurrentScheduledReportAuthorization(
                organization_id=settings.canonical_organization_id,
                identities=schedule_identities,
                capabilities=schedule_capabilities,
                scope_registry=self.scope_registry_provider,
                runtime_snapshots=self.runtime_snapshot_provider,
                closure_provider=closure_provider,
            )
            self.report_artifact_scope_revalidator = CurrentReportArtifactScopeRevalidator(
                authorization=schedule_authorization,
                control_store=self.report_schedule_store,
                ad_hoc_revalidator=(self.historical_analysis_report_artifact_scope_revalidator),
            )
            self.report_artifact_scope_authorizer = ReportArtifactScopeAuthorizer(
                self.report_artifact_scope_revalidator
            )
            definitions = ReportDefinitionManagementService(
                organization_id=settings.canonical_organization_id,
                store=self.report_schedule_store,
                enabled=settings.flags.governed_report_schedules_v1,
            )
            self.report_definition_management_service = definitions
            if settings.flags.governed_report_schedules_v1:
                definitions.bootstrap_sales_definitions()
                self.report_in_app_delivery_service = ReportInAppDeliveryService(
                    control_store=self.report_schedule_store,
                    report_store=self.report_store,
                    authorization_resolver=PersistedRecipientAuthorizationResolver(
                        schedule_capabilities
                    ),
                    scope_authorizer=self.report_artifact_scope_authorizer,
                )
                self.report_schedule_coordinator = ReportScheduleCoordinator(
                    enabled=True,
                    store=self.report_schedule_store,
                    authorization=schedule_authorization,
                    routing=DeterministicScheduledReportRoutingAdapter(
                        DeterministicScheduledReportRuntimeInputFactory()
                    ),
                    readiness=SalesLfDataReadinessPort(schedule_authorization),
                    runtime=SharedGovernedReportRuntimeAdapter(
                        self.governed_standard_report_coordinator
                    ),
                    delivery=self.report_in_app_delivery_service,
                    status_notices=DurableReportScheduleStatusNotice(self.report_schedule_store),
                    worker_id=f"report-worker:{uuid4().hex}",
                )
                self.report_schedule_worker = ReportScheduleWorker(
                    coordinator=self.report_schedule_coordinator,
                    organization_id=settings.canonical_organization_id,
                )
            self.report_schedule_management_service = ReportScheduleManagementService(
                organization_id=settings.canonical_organization_id,
                control_store=self.report_schedule_store,
                report_store=self.report_store,
                scope_authorizer=self.report_artifact_scope_authorizer,
                coordinator=self.report_schedule_coordinator,
                activation_scope_builder=(
                    schedule_authorization if settings.flags.governed_report_schedules_v1 else None
                ),
                enabled=settings.flags.governed_report_schedules_v1,
            )
        else:
            from app.application.access.report_artifact_scope_authorizer import (
                ReportArtifactScopeAuthorizer,
            )
            from app.application.reporting.report_definition_management import (
                ReportDefinitionManagementService,
            )

            if self.historical_analysis_report_artifact_scope_revalidator is not None:
                self.report_artifact_scope_revalidator = (
                    self.historical_analysis_report_artifact_scope_revalidator
                )
                self.report_artifact_scope_authorizer = ReportArtifactScopeAuthorizer(
                    self.report_artifact_scope_revalidator
                )
            self.report_definition_management_service = ReportDefinitionManagementService(
                organization_id=settings.canonical_organization_id,
                store=self.report_schedule_store,
                enabled=False,
            )
            self.report_schedule_management_service = ReportScheduleManagementService(
                organization_id=settings.canonical_organization_id,
                control_store=self.report_schedule_store,
                report_store=self.report_store,
                scope_authorizer=self.report_artifact_scope_authorizer,
                coordinator=None,
                enabled=False,
            )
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
            drain_startup(self.outbox, self.observability_sink)
        # TM-1: tables are auto-inferred; high-confidence → facts, low → review
        # queue / kept as text. No column is ever guessed (D5 discipline).
        self.ingestion_service = IngestionService(
            self.parser_router,
            self.vector_store,
            self.table_fact_repo,
            collection=_COLLECTION,
            collection_resolver=self.ingestion_collection_for_kb,
            query_collection_resolver=self.collection_for_kb,
            embedding_input_budget=lambda: getattr(self.embedding_provider, "input_budget", None),
            mapping_resolution=self.mapping_resolution,
            markdown_structural_ingestion=settings.flags.markdown_structural_ingestion,
            markdown_chunk_target_chars=settings.markdown_chunk_target_chars,
            markdown_chunk_overlap_chars=settings.markdown_chunk_overlap_chars,
        )
        if self.knowledge_base_release_pipeline_enabled:
            from app.application.ingestion.index_rebuild_service import (
                FrozenSnapshotCandidateIndexBuilderFactory,
                KnowledgeBaseCandidateIndexBuilder,
            )
            from app.application.knowledge_base.embedding_snapshot_readiness import (
                KnowledgeBaseEmbeddingSnapshotReadiness,
            )
            from app.application.access.effective_capability_service import (
                EffectiveCapabilityService,
            )
            from app.application.knowledge_base.knowledge_base_model_task_scope import (
                KnowledgeBaseCandidateDocumentModelScopeFactory,
            )
            from app.application.knowledge_base.knowledge_base_profile_model_scope import (
                FrozenSnapshotProfileIndexBuilderFactory,
            )
            from app.application.model_access.model_access_service import (
                FrozenEmbeddingSnapshotResolver,
            )
            from app.application.model_access.model_access_runtime import (
                ModelAccessRuntime,
                PurposeModelUnavailable,
            )
            from app.application.observability.runtime_snapshot_provider import _version
            from app.domain.network_policy.contracts import SourceVersionRefV1
            from app.domain.network_policy.errors import EgressPolicyDenied
            from app.domain.network_policy.targets import DestinationDenied
            from app.infrastructure.llm.model_access_generator import PublishedModelGenerator
            from app.infrastructure.ocr.model_access_engine import PublishedGlmOcrEngine
            from app.infrastructure.model_access_secrets import ModelAccessCipher
            from app.infrastructure.persistence.identity_store import IdentityStore
            from app.infrastructure.persistence.sqlite_model_access_store import (
                ModelAccessScope,
                SQLiteModelAccessStore,
            )
            from app.infrastructure.persistence.sqlite_network_policy_store import (
                NetworkPolicyScope,
                SQLiteNetworkPolicyStore,
            )

            if (
                self.knowledge_base_version_store is None
                or self.knowledge_base_candidate_artifact_reader is None
                or self.knowledge_base_workflow_authorizer is None
                or self.knowledge_base_release_builder is None
            ):
                raise RuntimeError("knowledge base release workflow dependencies are unavailable")
            self.knowledge_base_candidate_index_builder = KnowledgeBaseCandidateIndexBuilder(
                version_store=self.knowledge_base_version_store,
                blob_store=self.file_store,
                ingestion_service=self.ingestion_service,
                vector_store=self.vector_store,
                artifact_store=self.knowledge_base_candidate_artifact_reader,
                id_factory=lambda prefix: f"{prefix}-{uuid4().hex}",
                embedding_fingerprint=self.knowledge_base_workflow_embedding_fingerprint,
                clock=lambda: datetime.now(UTC),
            )
            model_access_store = SQLiteModelAccessStore(
                session_factory,
                ModelAccessCipher(
                    getattr(
                        settings,
                        "model_access_encryption_key",
                        SecretStr(""),
                    ).get_secret_value(),
                    settings.model_access_encryption_key_id,
                ),
            )
            model_access_scope = ModelAccessScope(
                settings.canonical_organization_id,
                str(app_config.analytics.get("source_profile") or "smoke"),
            )
            frozen_embedding_snapshots = FrozenEmbeddingSnapshotResolver(
                model_access_store,
                model_access_scope,
                settings.model_access_destinations,
            )

            candidate_model_runtime = ModelAccessRuntime(
                model_access_store,
                model_access_scope,
                settings.model_access_destinations,
            )
            network_policy_scope = NetworkPolicyScope(
                settings.canonical_organization_id,
                _version(
                    "data-profile",
                    {
                        "source_profile": str(
                            app_config.analytics.get("source_profile") or ""
                        ).strip(),
                        "source_name": app_config.analytics.get("source_name"),
                        "source_limitations": app_config.analytics.get("source_limitations", []),
                    },
                ),
            )
            candidate_identities = IdentityStore(session_factory)
            candidate_capabilities = EffectiveCapabilityService(candidate_identities)

            def current_candidate_document_task(task):
                knowledge_base = self.kb_registry.get(task.kb_id)
                content = self.knowledge_base_version_store.get_content_version(
                    task.kb_id,
                    task.content_version_id,
                )
                if (
                    knowledge_base is None
                    or knowledge_base.active_release_id != task.expected_state.active_release_id
                    or knowledge_base.row_version != task.expected_state.row_version
                    or content is None
                    or content.manifest_hash != task.content_manifest_hash
                ):
                    return None
                member = next(
                    (
                        item
                        for item in content.manifest
                        if item.enabled
                        and item.document_id == task.document_id
                        and item.revision_id == task.revision_id
                        and item.content_hash == task.source.content_hash
                    ),
                    None,
                )
                revision = self.knowledge_base_version_store.get_revision(
                    task.kb_id,
                    task.revision_id,
                )
                document = self.knowledge_base_version_store.get_document(
                    task.kb_id, task.document_id
                )
                if (
                    member is None
                    or revision is None
                    or document is None
                    or document.emergency_disabled
                    or document.tombstoned_at is not None
                    or revision.document_id != task.document_id
                    or revision.content_hash != task.source.content_hash
                ):
                    return None
                return task

            def candidate_document_scope(binding, snapshot):
                if snapshot.binding != binding:
                    raise RuntimeError("candidate embedding snapshot binding changed")
                publication = candidate_model_runtime.load(binding.model_access_snapshot_id)
                method = "intranet" if binding.network_mode == "intranet" else "cloud"
                try:
                    ocr_connection, ocr_model, ocr_purpose = publication.model_binding(
                        "ocr", method
                    )
                    ocr_policy_binding = next(
                        item
                        for item in publication.policy_bindings(method)
                        if item.purpose == "ocr"
                    )
                    ocr_destination = candidate_model_runtime.destination(ocr_connection)
                except (PurposeModelUnavailable, DestinationDenied, StopIteration):
                    ocr_connection = ocr_model = ocr_purpose = None
                    ocr_policy_binding = ocr_destination = None

                def ocr_provider(task, authorize):
                    if (
                        ocr_connection is None
                        or ocr_model is None
                        or ocr_purpose is None
                        or ocr_destination is None
                    ):
                        raise RuntimeError("candidate OCR model is unavailable")
                    return PublishedGlmOcrEngine(
                        ocr_connection,
                        ocr_model,
                        ocr_purpose,
                        ocr_destination,
                        source=SourceVersionRefV1(
                            kind="document",
                            source_id=task.source.source_id,
                            version=task.source.version,
                            content_hash=task.source.content_hash,
                        ),
                        secret=lambda: candidate_model_runtime.secret(publication, ocr_connection),
                        authorize=authorize,
                        max_file_size_bytes=settings.ocr_max_file_size_bytes,
                        retry_candidate_page=True,
                    )

                return KnowledgeBaseCandidateDocumentModelScopeFactory(
                    store=SQLiteNetworkPolicyStore(session_factory),
                    scope=network_policy_scope,
                    embedding_binding=snapshot.policy_binding,
                    current_actor=candidate_capabilities.resolve_actor,
                    current_auth_session=candidate_identities.get_session,
                    current_document_task=current_candidate_document_task,
                    provider_factory=lambda _task, authorize: snapshot.provider(authorize),
                    ocr_binding=ocr_policy_binding,
                    ocr_provider_factory=(ocr_provider if ocr_policy_binding is not None else None),
                    clock=lambda: datetime.now(UTC),
                )

            def topic_model_context(request, candidate_is_current, *, connected=False):
                snapshot = frozen_embedding_snapshots.resolve(
                    request.model_access_snapshot_id,
                    request.network_mode,
                )
                publication = candidate_model_runtime.freeze()
                method = "cloud" if connected or request.network_mode == "connected" else "intranet"
                try:
                    connection, model, purpose = publication.model_binding(
                        "document_topics", method
                    )
                except PurposeModelUnavailable as exc:
                    from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError

                    raise KnowledgeBaseOperationsError(
                        "KNOWLEDGE_BASE_TOPIC_MODEL_REQUIRED"
                    ) from exc
                binding = next(
                    item
                    for item in publication.policy_bindings(method, include_document_topics=True)
                    if item.purpose == "document_topics"
                )
                guard = candidate_document_scope(snapshot.binding, snapshot)

                def require_current_context():
                    candidate_model_runtime.destination(connection)
                    if (
                        not frozen_embedding_snapshots.allows_kb_publish(
                            request.model_access_snapshot_id,
                            request.network_mode,
                        )
                        or candidate_model_runtime.store.get_state(candidate_model_runtime.scope)[
                            "active_release_id"
                        ]
                        != publication.release.release_id
                        or not candidate_is_current()
                    ):
                        raise EgressPolicyDenied("source_version_changed")

                require_current_context()

                def generator(authorize):
                    return PublishedModelGenerator(
                        connection,
                        model,
                        purpose,
                        candidate_model_runtime.destination(connection),
                        secret=lambda: candidate_model_runtime.secret(publication, connection),
                        authorize=authorize,
                    )

                return guard, binding, connection, model, require_current_context, generator

            def topic_generator(request, tasks, candidate_is_current):
                guard, binding, _, _, require_current_context, generator = topic_model_context(
                    request, candidate_is_current
                )
                allowed_tasks = guard.profile_tasks_with_grant(tasks, binding)

                def authorize(prompt):
                    require_current_context()
                    for task in allowed_tasks:
                        guard.authorize_profile(task, prompt, binding)

                return generator(authorize), allowed_tasks

            def confirmed_topic_generator(
                request, task, content, item, candidate_is_current, confirmation_id
            ):
                from urllib.parse import urlsplit
                from app.application.knowledge_base.knowledge_base_operations_service import (
                    CandidateTopicDisclosure,
                )
                from app.application.knowledge_base.knowledge_base_profile_suggester import (
                    document_topic_prompt,
                    suggest_document_topics,
                )
                from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError
                from app.infrastructure.persistence.sqlite_network_policy_store import (
                    NetworkPolicyStoreError,
                )
                from app.domain.ingestion.parsers.full_revision import candidate_topic_full_text
                from app.domain.network_policy.contracts import MAX_EGRESS_WIRE_BYTES
                from app.infrastructure.llm.generator import LLMGenerationError

                guard, binding, connection, model, current, generator = topic_model_context(
                    request, candidate_is_current, connected=True
                )
                payload, revision = self._candidate_topic_blob(content, item)
                try:
                    body = candidate_topic_full_text(
                        payload,
                        file_id=item.document_id,
                        file_name=item.display_name,
                        content_type=revision.media_type,
                        local_router=self.candidate_chunk_preview_parser,
                    )
                except Exception as exc:
                    raise KnowledgeBaseOperationsError(
                        "KNOWLEDGE_BASE_TOPIC_TEXT_INCOMPLETE"
                    ) from exc
                if not body.strip():
                    raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_TOPIC_TEXT_INCOMPLETE")
                documents = {item.document_id: [body]}
                prompt = document_topic_prompt(documents, full_text=True)
                if len(prompt.encode("utf-8")) > MAX_EGRESS_WIRE_BYTES:
                    raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_TOPIC_TEXT_TOO_LARGE")

                def check_send(actual_prompt):
                    current()
                    if authorize is None:
                        raise EgressPolicyDenied("egress_source_denied")
                    authorize(actual_prompt)

                authorize = None
                selected_generator = generator(check_send)
                try:
                    selected_generator.check_prompt_budget(prompt, 1200, structured=True)
                    event, authorize = guard.review_topic_send(
                        task, prompt, binding, confirmation_id
                    )
                except LLMGenerationError as exc:
                    if str(exc) == "MODEL_INPUT_TOO_LARGE":
                        raise KnowledgeBaseOperationsError(
                            "KNOWLEDGE_BASE_TOPIC_TEXT_TOO_LARGE"
                        ) from exc
                    raise
                except NetworkPolicyStoreError as exc:
                    if exc.code == "topic_confirmation_stale":
                        raise KnowledgeBaseOperationsError(
                            "KNOWLEDGE_BASE_WORKFLOW_CONFLICT"
                        ) from exc
                    raise
                if authorize is None:
                    return CandidateTopicDisclosure(
                        document_id=task.document_id,
                        revision_id=task.revision_id,
                        model=model.model_id,
                        recipient=urlsplit(connection.base_url).netloc,
                        full_text=body,
                        confirmation_id=event,
                    )

                return suggest_document_topics(selected_generator, documents, full_text=True)

            self.knowledge_base_candidate_index_builder_factory = (
                FrozenSnapshotCandidateIndexBuilderFactory(
                    version_store=self.knowledge_base_version_store,
                    blob_store=self.file_store,
                    ingestion_service=self.ingestion_service,
                    vector_store=self.vector_store,
                    artifact_store=self.knowledge_base_candidate_artifact_reader,
                    id_factory=lambda prefix: f"{prefix}-{uuid4().hex}",
                    snapshot_resolver=frozen_embedding_snapshots,
                    document_model_scope_factory_for_snapshot=candidate_document_scope,
                    clock=lambda: datetime.now(UTC),
                )
            )
            self.knowledge_base_profile_index_builder_factory = (
                FrozenSnapshotProfileIndexBuilderFactory(
                    version_store=self.knowledge_base_version_store,
                    registry=self.kb_registry,
                    publisher=self.knowledge_base_profile_index_artifact_store,
                    snapshot_resolver=frozen_embedding_snapshots,
                    network_policy_store=SQLiteNetworkPolicyStore(session_factory),
                    network_policy_scope=network_policy_scope,
                    current_actor=candidate_capabilities.resolve_actor,
                    current_auth_session=candidate_identities.get_session,
                    clock=lambda: datetime.now(UTC),
                )
            )
            self.embedding_snapshot_readiness = KnowledgeBaseEmbeddingSnapshotReadiness(
                version_store=self.knowledge_base_version_store,
                artifact_reader=self.knowledge_base_candidate_artifact_reader,
            )
            self.knowledge_base_operations_service = KnowledgeBaseOperationsService(
                change_store=self.knowledge_base_change_store,
                release_store=self.knowledge_base_version_store,
                release_service=self.knowledge_base_release_service,
                release_validator=self.knowledge_base_release_validator,
                authorizer=RegistryKnowledgeBaseOperationsAuthorizer(self.kb_registry),
                profile_index_builder=self.knowledge_base_profile_index_builder,
                profile_index_builder_factory=(self.knowledge_base_profile_index_builder_factory),
                profile_index_authorizer=self.knowledge_base_workflow_authorizer,
                profile_index_embedding_fingerprint=(
                    self.knowledge_base_workflow_embedding_fingerprint
                ),
                workflow_registry=self.kb_registry,
                workflow_authorizer=self.knowledge_base_workflow_authorizer,
                profile_workflow=self.knowledge_base_version_store,
                candidate_index_builder=self.knowledge_base_candidate_index_builder,
                candidate_index_builder_factory=(
                    self.knowledge_base_candidate_index_builder_factory
                ),
                active_model_snapshot_validator=frozen_embedding_snapshots.allows_kb_publish,
                release_builder=self.knowledge_base_release_builder,
                profile_suggester=self.knowledge_base_profile_suggester,
                topic_evidence_reader=self.knowledge_base_profile_evidence,
                topic_generator_factory=topic_generator,
                confirmed_topic_generator=(
                    confirmed_topic_generator
                    if settings.flags.kb_topic_send_confirmation_v1
                    else None
                ),
                legacy_baseline_importer=self.knowledge_base_legacy_import_service,
                document_artifact_reader=self.knowledge_base_candidate_artifact_reader,
                business_date_review_store=self.knowledge_base_business_date_review_store,
                business_date_review_enabled=settings.flags.kb_business_date_review_v1,
                document_topic_review_enabled=settings.flags.kb_document_topics_v1,
                id_factory=lambda: uuid4().hex,
            )

        self.document_association_service = None
        if (
            self.association_runtime is not None
            and self.knowledge_base_operations_service is not None
        ):
            from app.application.data_services.document_associations import (
                DocumentAssociationService,
            )

            self.document_association_service = DocumentAssociationService(
                registry=self.entity_registry_service,
                operations=self.knowledge_base_operations_service,
                versions=self.knowledge_base_version_store,
                artifacts=self.knowledge_base_candidate_artifact_reader,
                vector_store=self.vector_store,
                document_available=self.document_available,
            )
            self.association_runtime.document_validator = self.document_association_service.validate
            self.association_runtime.document_current_validator = (
                self.document_association_service.validate_current
            )

        from app.application.data_services.data_platform_runtime import configure_data_platform

        configure_data_platform(self, settings, app_config)

    def _candidate_topic_blob(
        self,
        content: KnowledgeBaseContentVersion,
        item: ContentVersionManifestItem,
    ):
        kb_id = content.kb_id
        store = self.knowledge_base_version_store
        revision = store.get_revision(kb_id, item.revision_id)
        if not is_live_document_revision_binding(
            kb_id=kb_id,
            item=item,
            document=store.get_document(kb_id, item.document_id),
            revision=revision,
        ):
            raise ValueError("candidate document revision changed")
        payload = self.file_store.read_revision_blob(
            kb_id,
            revision.storage_ref,
            expected_content_hash=item.content_hash,
        )
        if len(payload) != revision.byte_size:
            raise ValueError("candidate document size changed")
        return payload, revision

    def _candidate_records_for_topics(
        self,
        content: KnowledgeBaseContentVersion,
        item: ContentVersionManifestItem,
    ):
        kb_id = content.kb_id
        payload, revision = self._candidate_topic_blob(content, item)
        return self.ingestion_service.preview_chunks(
            IngestionJob(
                job_id=item.revision_id,
                kb_id=kb_id,
                file_id=item.document_id,
                file_name=item.display_name,
                content_type=revision.media_type,
                content_hash=item.content_hash,
            ),
            payload,
            local_parser_router=self.candidate_chunk_preview_parser,
            artifact_binding=IngestionArtifactBindingV1(
                kb_id=kb_id,
                document_id=item.document_id,
                revision_id=item.revision_id,
                revision_number=item.revision_number,
                revision_content_hash=item.content_hash,
                content_version_id=content.content_version_id,
                content_manifest_hash=content.manifest_hash,
            ),
        ).records

    def document_available(self, kb_id: str, document_id: str) -> bool:
        """Apply one live document-state predicate to every retrieval backend."""

        if (
            not isinstance(kb_id, str)
            or not kb_id.strip()
            or not isinstance(document_id, str)
            or not document_id.strip()
        ):
            return False
        if not self.knowledge_base_release_pipeline_enabled:
            return self.kb_registry.get(kb_id) is not None and self.file_store.is_enabled(
                kb_id, document_id
            )
        store = self.knowledge_base_change_store
        if store is None:
            return False
        try:
            access = store.inspect_document_admission_state(kb_id, document_id)
            if (
                getattr(access, "kb_id", None) != kb_id
                or getattr(access, "document_id", None) != document_id
            ):
                return False
            migration_state = access.migration_state
            if migration_state not in {"legacy", "release_v1"}:
                return False
            kb_available = access.kb_status == "active" and not access.kb_emergency_disabled
            if not kb_available:
                return False
            document_available = (
                access.document_status == "active" and not access.document_emergency_disabled
            )
            if migration_state == "release_v1":
                return document_available
            legacy_enabled = self.file_store.is_enabled(kb_id, document_id)
            if access.document_status == "missing":
                return legacy_enabled
            return legacy_enabled and document_available
        except Exception:
            return False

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
            current_fingerprint=embedding_fingerprint(self.embedding_provider),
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
    main_enabled: bool,
    max_attempts: int,
    ttl_seconds: int,
) -> tuple[object | None, bool]:
    """Expose only the authoritative bounded clarification runtime."""

    if main_enabled:
        if authoritative is None:
            raise RuntimeError("RoutePlan main path requires bounded pending route state")
        return authoritative, True
    return None, False


def select_query_understanding_runtime(
    *,
    enabled: bool,
    legacy: object | None,
    dedicated: object | None,
) -> object | None:
    """Select the sole Query Routing understander at process start.

    Enabled mode is deliberately fail-closed: silently using the legacy model
    would make the rollout flag and audit trail lie about active behavior.
    """

    if not enabled:
        return legacy
    if dedicated is None:
        raise RuntimeError("Query Understanding Brain provider unavailable")
    return dedicated


def build_query_understanding_runtime(
    *,
    enabled: bool,
    legacy: object | None,
    dedicated_factory: Callable[[], object | None],
) -> tuple[object | None, object | None]:
    """Construct the dedicated provider only when the rollout is enabled."""

    if not enabled:
        return None, legacy
    dedicated = dedicated_factory()
    return dedicated, select_query_understanding_runtime(
        enabled=True,
        legacy=legacy,
        dedicated=dedicated,
    )


def build_document_rag_execution_evidence_runtime(
    *,
    evidence_assembler: EvidenceAssembler,
    registry: AgentRunRegistry,
    runtime_data_profile_id: str,
    observability_sink,
    knowledge_base_access_guard=None,
    require_knowledge_base_access_guard: bool = False,
    knowledge_base_evidence_membership_verifier=None,
    require_knowledge_base_evidence_membership: bool = False,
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

    from app.application.orchestration.execution_evidence_shadow import ExecutionEvidenceShadow

    return ExecutionEvidenceShadow(
        evidence_assembler=evidence_assembler,
        allowed_capability_ids=("knowledge_search",),
        source_ids_by_capability={"knowledge_search": source_id},
        runtime_data_profile_id=profile_id,
        safe_db_slots=(),
        observability_sink=observability_sink,
        knowledge_base_access_guard=knowledge_base_access_guard,
        require_knowledge_base_access_guard=require_knowledge_base_access_guard,
        knowledge_base_evidence_membership_verifier=(knowledge_base_evidence_membership_verifier),
        require_knowledge_base_evidence_membership=(require_knowledge_base_evidence_membership),
    )


@lru_cache
def get_container() -> Container:
    return Container()


def _business_analytics_db_path(analytics_config: dict) -> Path:
    configured = str(analytics_config.get("database_path") or "").strip()
    if not configured:
        return Path(__file__).resolve().parents[3] / "data" / "sales_smoke.db"
    path = Path(configured)
    if path.is_absolute():
        return path
    return Path(__file__).resolve().parents[5] / path


class _ReplaySettingsSecret:
    """Expose only the replay secret through the existing SecretProvider port."""

    def __init__(self, secret) -> None:
        self._secret = secret

    def get(self, name: str) -> str | None:
        if name != "REPLAY_ENCRYPTION_KEY":
            return None
        value = self._secret.get_secret_value().strip()
        return value or None
