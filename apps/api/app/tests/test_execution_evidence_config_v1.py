from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import yaml

from app.application.container import (
    build_analysis_shadow_comparison_runtime,
    build_analysis_shadow_evaluation_runtime,
    build_delivery_shadow_runtime,
    build_document_rag_execution_evidence_runtime,
    build_execution_evidence_comparison_runtime,
    build_execution_evidence_shadow_runtime,
    validate_query_routing_runtime_dependencies,
)
from app.application.evidence_assembler import EvidenceAssembler
from app.application.chat_service import run_chat_stream
from app.core.config import FeatureFlags, Settings
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.observability.sink import NullSink
from app.schemas.chat import ChatRequest
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)

_ROOT = Path(__file__).resolve().parents[4]
_FLAG_ENV = "FF_V2_EXECUTION_EVIDENCE_COMPARISON"
_FLAG_FIELD = "execution_evidence_comparison"
_SHADOW_FLAG_ENV = "FF_V2_EXECUTION_EVIDENCE_SHADOW"
_SHADOW_FLAG_FIELD = "execution_evidence_shadow"
_ANALYSIS_SHADOW_FLAG_ENV = "FF_V2_ANALYSIS_SHADOW_V1"
_ANALYSIS_SHADOW_FLAG_FIELD = "analysis_shadow_v1"
_ANALYSIS_DIRECTIVE_FLAG_ENV = "FF_V2_ANALYSIS_DIRECTIVE_V1"
_ANALYSIS_DIRECTIVE_FLAG_FIELD = "analysis_directive_v1"
_ANALYSIS_REVIEW_FLAG_ENV = "FF_V2_ANALYSIS_SHADOW_REVIEW_V1"
_ANALYSIS_REVIEW_FLAG_FIELD = "analysis_shadow_review_v1"
_DELIVERY_FLAG_ENV = "FF_V2_DELIVERY_VIEW_MODEL_V1"
_DELIVERY_FLAG_FIELD = "delivery_view_model_v1"
_DELIVERY_SSE_FLAG_ENV = "FF_V2_DELIVERY_VIEW_SSE_V1"
_DELIVERY_SSE_FLAG_FIELD = "delivery_view_sse_v1"
_DOCUMENT_PRIMARY_FLAG_ENV = "FF_V2_DOCUMENT_RAG_PRIMARY_V1"
_DOCUMENT_PRIMARY_FLAG_FIELD = "document_rag_primary_v1"
_SHADOW_ALLOWLIST = "business_lookup,knowledge_search,descriptive_analytics"


def test_comparison_flag_defaults_off_and_retention_defaults_30_days() -> None:
    flags = FeatureFlags(_env_file=None)
    settings = Settings(_env_file=None)

    assert flags.execution_evidence_comparison is False
    assert flags.execution_evidence_shadow is False
    assert flags.analysis_shadow_v1 is False
    assert flags.analysis_directive_v1 is False
    assert flags.analysis_shadow_review_v1 is False
    assert flags.delivery_view_model_v1 is False
    assert flags.delivery_view_sse_v1 is False
    assert flags.document_rag_primary_v1 is False
    assert settings.execution_evidence_comparison_retention_days == 30
    assert settings.execution_evidence_shadow_capabilities == ""
    assert settings.execution_evidence_shadow_safe_db_slots == ""
    assert settings.analysis_shadow_retention_days == 30
    assert settings.analysis_shadow_max_claims == 256
    assert settings.analysis_shadow_max_comparison_cells == 4096
    assert settings.analysis_shadow_max_duration_ms == 15_000


def test_local_intended_flag_can_be_enabled_explicitly(monkeypatch) -> None:
    monkeypatch.setenv(_FLAG_ENV, "true")
    monkeypatch.setenv(_ANALYSIS_SHADOW_FLAG_ENV, "true")
    monkeypatch.setenv(_ANALYSIS_DIRECTIVE_FLAG_ENV, "true")
    monkeypatch.setenv(_ANALYSIS_REVIEW_FLAG_ENV, "true")
    monkeypatch.setenv(_DELIVERY_FLAG_ENV, "true")
    monkeypatch.setenv(_DELIVERY_SSE_FLAG_ENV, "true")
    monkeypatch.setenv(_DOCUMENT_PRIMARY_FLAG_ENV, "true")

    flags = FeatureFlags(_env_file=None)
    assert flags.execution_evidence_comparison is True
    assert flags.analysis_shadow_v1 is True
    assert flags.analysis_directive_v1 is True
    assert flags.analysis_shadow_review_v1 is True
    assert flags.delivery_view_model_v1 is True
    assert flags.delivery_view_sse_v1 is True
    assert flags.document_rag_primary_v1 is True


def test_enabled_comparison_requires_sqlite_observability_and_trace() -> None:
    safe = FeatureFlags(
        _env_file=None,
        execution_evidence_comparison=True,
        observability=True,
        trace_lineage=True,
    )
    validate_query_routing_runtime_dependencies(safe, persistence_backend="sqlite")

    with pytest.raises(RuntimeError, match="requires SQLite"):
        validate_query_routing_runtime_dependencies(safe, persistence_backend="memory")
    for missing in ("observability", "trace_lineage"):
        with pytest.raises(RuntimeError, match="missing dependencies"):
            validate_query_routing_runtime_dependencies(
                safe.model_copy(update={missing: False}),
                persistence_backend="sqlite",
            )


def test_disabled_comparison_preserves_memory_compatibility() -> None:
    validate_query_routing_runtime_dependencies(
        FeatureFlags(_env_file=None),
        persistence_backend="memory",
    )


def test_dynamic_kb_catalog_requires_trusted_query_and_scope_boundaries() -> None:
    safe = FeatureFlags(
        _env_file=None,
        dynamic_kb_scope_catalog=True,
        authorized_scope_grant=True,
        query_envelope_v1=True,
    )
    validate_query_routing_runtime_dependencies(safe, persistence_backend="memory")

    for missing in ("authorized_scope_grant", "query_envelope_v1"):
        with pytest.raises(RuntimeError, match="dynamic KB scope catalog"):
            validate_query_routing_runtime_dependencies(
                safe.model_copy(update={missing: False}),
                persistence_backend="memory",
            )


def test_enabled_shadow_requires_the_complete_trusted_runtime() -> None:
    safe = FeatureFlags(
        _env_file=None,
        authorized_scope_grant=True,
        conversation_memory_actions=True,
        execution_evidence_comparison=True,
        execution_evidence_shadow=True,
        goal_routing_v1=True,
        observability=True,
        pending_route_state=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        shared_context_tool=True,
        trace_lineage=True,
    )
    validate_query_routing_runtime_dependencies(safe, persistence_backend="sqlite")

    with pytest.raises(RuntimeError, match="Shadow missing dependencies"):
        validate_query_routing_runtime_dependencies(
            safe.model_copy(update={"execution_evidence_comparison": False}),
            persistence_backend="sqlite",
        )
    with pytest.raises(RuntimeError, match="requires SQLite"):
        validate_query_routing_runtime_dependencies(safe, persistence_backend="memory")


def test_analysis_shadow_requires_governed_shadow_route_and_observability() -> None:
    safe = FeatureFlags(
        _env_file=None,
        analysis_shadow_v1=True,
        authorized_scope_grant=True,
        conversation_memory_actions=True,
        execution_evidence_comparison=True,
        execution_evidence_shadow=True,
        goal_routing_v1=True,
        observability=True,
        pending_route_state=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        shared_context_tool=True,
        trace_lineage=True,
    )
    validate_query_routing_runtime_dependencies(safe, persistence_backend="sqlite")

    for missing in (
        "execution_evidence_shadow",
        "execution_evidence_comparison",
        "observability",
        "route_plan_v1",
        "trace_lineage",
    ):
        with pytest.raises(RuntimeError):
            validate_query_routing_runtime_dependencies(
                safe.model_copy(update={missing: False}),
                persistence_backend="sqlite",
            )
    with pytest.raises(RuntimeError, match="requires SQLite"):
        validate_query_routing_runtime_dependencies(safe, persistence_backend="memory")


def test_analysis_directive_requires_the_trusted_routing_runtime() -> None:
    safe = FeatureFlags(
        _env_file=None,
        analysis_directive_v1=True,
        authorized_scope_grant=True,
        conversation_memory_actions=True,
        goal_routing_v1=True,
        pending_route_state=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        shared_context_tool=True,
    )
    validate_query_routing_runtime_dependencies(safe, persistence_backend="sqlite")

    for missing in ("goal_routing_v1", "query_envelope_v1", "route_plan_v1"):
        with pytest.raises(RuntimeError):
            validate_query_routing_runtime_dependencies(
                safe.model_copy(update={missing: False}),
                persistence_backend="sqlite",
            )


def test_analysis_review_requires_shadow_observability_and_sqlite() -> None:
    safe = FeatureFlags(
        _env_file=None,
        analysis_shadow_review_v1=True,
        analysis_shadow_v1=True,
        authorized_scope_grant=True,
        conversation_memory_actions=True,
        execution_evidence_comparison=True,
        execution_evidence_shadow=True,
        goal_routing_v1=True,
        observability=True,
        pending_route_state=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        shared_context_tool=True,
        trace_lineage=True,
    )
    validate_query_routing_runtime_dependencies(safe, persistence_backend="sqlite")

    for missing in ("analysis_shadow_v1", "observability"):
        with pytest.raises(RuntimeError):
            validate_query_routing_runtime_dependencies(
                safe.model_copy(update={missing: False}),
                persistence_backend="sqlite",
            )
    with pytest.raises(RuntimeError, match="review requires SQLite"):
        validate_query_routing_runtime_dependencies(
            safe,
            persistence_backend="memory",
        )


def test_delivery_view_model_requires_v2_analysis_and_observability() -> None:
    safe = FeatureFlags(
        _env_file=None,
        analysis_directive_v1=True,
        analysis_shadow_v1=True,
        authorized_scope_grant=True,
        conversation_memory_actions=True,
        delivery_view_model_v1=True,
        execution_evidence_comparison=True,
        execution_evidence_shadow=True,
        goal_routing_v1=True,
        observability=True,
        pending_route_state=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        shared_context_tool=True,
        trace_lineage=True,
    )
    validate_query_routing_runtime_dependencies(safe, persistence_backend="sqlite")

    for missing in ("analysis_directive_v1", "analysis_shadow_v1", "observability"):
        with pytest.raises(RuntimeError):
            validate_query_routing_runtime_dependencies(
                safe.model_copy(update={missing: False}),
                persistence_backend="sqlite",
            )


def test_delivery_view_sse_requires_delivery_view_model() -> None:
    with pytest.raises(RuntimeError, match="Delivery View SSE missing dependencies"):
        validate_query_routing_runtime_dependencies(
            FeatureFlags(_env_file=None, delivery_view_sse_v1=True),
            persistence_backend="sqlite",
        )


def test_document_rag_primary_requires_governed_core_not_passive_observers() -> None:
    safe = FeatureFlags(
        _env_file=None,
        analysis_directive_v1=True,
        analysis_shadow_v1=True,
        authorized_resource_routing=True,
        authorized_scope_grant=True,
        conversation_memory_actions=True,
        delivery_view_model_v1=True,
        delivery_view_sse_v1=True,
        document_rag_primary_v1=True,
        dynamic_kb_scope_catalog=True,
        execution_evidence_comparison=True,
        execution_evidence_shadow=True,
        goal_routing_v1=True,
        observability=True,
        pending_route_state=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        shared_context_tool=True,
        trace_lineage=True,
    )
    validate_query_routing_runtime_dependencies(safe, persistence_backend="sqlite")

    for missing in (
        "analysis_directive_v1",
        "authorized_resource_routing",
        "delivery_view_model_v1",
    ):
        with pytest.raises(RuntimeError, match="Document RAG Primary"):
            validate_query_routing_runtime_dependencies(
                safe.model_copy(update={missing: False}),
                persistence_backend="sqlite",
            )


def test_document_rag_primary_does_not_require_shadow_comparison_or_sse() -> None:
    """Primary governance must remain available when passive observers are off."""

    primary_only = FeatureFlags(
        _env_file=None,
        analysis_directive_v1=True,
        analysis_shadow_v1=False,
        authorized_resource_routing=True,
        authorized_scope_grant=True,
        conversation_memory_actions=True,
        delivery_view_model_v1=True,
        delivery_view_sse_v1=False,
        document_rag_primary_v1=True,
        dynamic_kb_scope_catalog=True,
        execution_evidence_comparison=False,
        execution_evidence_shadow=False,
        goal_routing_v1=True,
        observability=True,
        pending_route_state=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        shared_context_tool=True,
        trace_lineage=True,
    )

    validate_query_routing_runtime_dependencies(
        primary_only,
        # RoutePlan's bounded pending state still legitimately requires SQLite;
        # this assertion isolates Primary from passive comparison dependencies.
        persistence_backend="sqlite",
    )


def test_shadow_runtime_builder_is_real_disabled_and_non_production_only() -> None:
    registry = AgentRunRegistry.from_yaml(_ROOT / "apps/api/config/agent_run_registry.example.yaml")
    assembler = EvidenceAssembler(default_normalizer_registry())
    assert (
        build_execution_evidence_shadow_runtime(
            enabled=False,
            comparison_service=None,
            evidence_assembler=assembler,
            registry=registry,
            capability_csv="",
            safe_db_slot_csv="",
            runtime_data_profile_id="production",
            observability_sink=NullSink(),
        )
        is None
    )

    with pytest.raises(RuntimeError, match="limited to smoke/validation_snapshot"):
        build_execution_evidence_shadow_runtime(
            enabled=True,
            comparison_service=object(),
            evidence_assembler=assembler,
            registry=registry,
            capability_csv=_SHADOW_ALLOWLIST,
            safe_db_slot_csv="",
            runtime_data_profile_id="production",
            observability_sink=NullSink(),
        )
    runtime = build_execution_evidence_shadow_runtime(
        enabled=True,
        comparison_service=object(),
        evidence_assembler=assembler,
        registry=registry,
        capability_csv=_SHADOW_ALLOWLIST,
        safe_db_slot_csv="",
        runtime_data_profile_id="smoke",
        observability_sink=NullSink(),
    )
    assert runtime is not None


def test_document_primary_execution_builder_needs_no_comparison_store() -> None:
    registry = AgentRunRegistry.from_yaml(
        _ROOT / "apps/api/config/agent_run_registry.example.yaml"
    )

    runtime = build_document_rag_execution_evidence_runtime(
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        registry=registry,
        runtime_data_profile_id="production",
        observability_sink=NullSink(),
    )

    assert runtime is not None
    assert runtime._comparison is None
    assert runtime._allowed == frozenset({"knowledge_search"})


def test_disabled_comparison_does_not_change_chat_completion() -> None:
    events = []

    async def collect() -> None:
        async for event in run_chat_stream(ChatRequest(message="浜у搧浠嬬粛")):
            events.append(event)

    asyncio.run(collect())

    assert events[-1].type.value == "done"


def test_container_runtime_builder_has_real_enabled_and_disabled_boundaries(
    tmp_path: Path,
) -> None:
    assert build_execution_evidence_comparison_runtime(
        enabled=False,
        session_factory=None,
        replay_access=None,
        retention_days=30,
    ) == (None, None)

    engine = make_engine(f"sqlite:///{(tmp_path / 'wiring.db').as_posix()}")
    init_db(engine)
    store, service = build_execution_evidence_comparison_runtime(
        enabled=True,
        session_factory=make_session_factory(engine),
        replay_access=None,
        retention_days=30,
    )
    assert store is not None
    assert service is not None

    analysis_store, analysis_service = build_analysis_shadow_comparison_runtime(
        enabled=False,
        session_factory=None,
    )
    assert analysis_store is None
    assert analysis_service is None
    analysis_store, analysis_service = build_analysis_shadow_comparison_runtime(
        enabled=True,
        session_factory=make_session_factory(engine),
    )
    assert analysis_store is not None
    assert analysis_service is not None
    assert build_analysis_shadow_evaluation_runtime(
        enabled=False,
        comparison_store=None,
        session_factory=None,
    ) == (None, None)
    review_store, evaluation_service = build_analysis_shadow_evaluation_runtime(
        enabled=True,
        comparison_store=analysis_store,
        session_factory=make_session_factory(engine),
    )
    assert review_store is not None
    assert evaluation_service is not None
    assert (
        build_delivery_shadow_runtime(
            enabled=False,
            observability_sink=None,
        )
        is None
    )
    assert (
        build_delivery_shadow_runtime(
            enabled=True,
            observability_sink=NullSink(),
        )
        is not None
    )
    with pytest.raises(RuntimeError, match="requires Observability"):
        build_delivery_shadow_runtime(
            enabled=True,
            observability_sink=None,
        )


def test_flag_and_retention_are_synchronized_across_all_config_surfaces() -> None:
    root_env = local_environment_text(_ROOT)
    example_env = (_ROOT / ".env.example").read_text(encoding="utf-8")
    local_yaml = local_application_config(_ROOT)
    example_yaml = yaml.safe_load(
        (_ROOT / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert f"{_FLAG_ENV}=false" in example_env
    assert f"{_SHADOW_FLAG_ENV}=false" in example_env
    assert f"{_ANALYSIS_SHADOW_FLAG_ENV}=false" in example_env
    assert f"{_ANALYSIS_DIRECTIVE_FLAG_ENV}=false" in example_env
    assert f"{_ANALYSIS_REVIEW_FLAG_ENV}=false" in example_env
    assert f"{_DELIVERY_FLAG_ENV}=false" in example_env
    assert f"{_DELIVERY_SSE_FLAG_ENV}=false" in example_env
    assert f"{_DOCUMENT_PRIMARY_FLAG_ENV}=false" in example_env
    assert "EXECUTION_EVIDENCE_SHADOW_CAPABILITIES=" in example_env
    assert "EXECUTION_EVIDENCE_SHADOW_SAFE_DB_SLOTS=" in example_env
    assert "EXECUTION_EVIDENCE_COMPARISON_RETENTION_DAYS=30" in example_env
    assert "ANALYSIS_SHADOW_RETENTION_DAYS=30" in example_env
    assert "ANALYSIS_SHADOW_MAX_CLAIMS=256" in example_env
    assert "ANALYSIS_SHADOW_MAX_COMPARISON_CELLS=4096" in example_env
    assert "ANALYSIS_SHADOW_MAX_DURATION_MS=15000" in example_env
    assert example_yaml["feature_flags"][_FLAG_FIELD] is False
    assert example_yaml["feature_flags"][_SHADOW_FLAG_FIELD] is False
    assert example_yaml["feature_flags"][_ANALYSIS_SHADOW_FLAG_FIELD] is False
    assert example_yaml["feature_flags"][_ANALYSIS_DIRECTIVE_FLAG_FIELD] is False
    assert example_yaml["feature_flags"][_ANALYSIS_REVIEW_FLAG_FIELD] is False
    assert example_yaml["feature_flags"][_DELIVERY_FLAG_FIELD] is False
    assert example_yaml["feature_flags"][_DELIVERY_SSE_FLAG_FIELD] is False
    assert example_yaml["feature_flags"][_DOCUMENT_PRIMARY_FLAG_FIELD] is False
    assert example_yaml[_FLAG_FIELD]["retention_days"] == 30
    assert example_yaml[_SHADOW_FLAG_FIELD]["capabilities"] == []
    assert example_yaml[_SHADOW_FLAG_FIELD]["safe_db_slots"] == []
    assert example_yaml["analysis_shadow"] == {
        "retention_days": 30,
        "max_claims": 256,
        "max_comparison_cells": 4096,
        "max_duration_ms": 15_000,
    }
    if root_env is not None:
        assert f"{_FLAG_ENV}=false" in root_env
        assert f"{_SHADOW_FLAG_ENV}=false" in root_env
        assert f"{_ANALYSIS_SHADOW_FLAG_ENV}=false" in root_env
        assert f"{_ANALYSIS_DIRECTIVE_FLAG_ENV}=true" in root_env
        assert f"{_ANALYSIS_REVIEW_FLAG_ENV}=false" in root_env
        assert f"{_DELIVERY_FLAG_ENV}=true" in root_env
        assert f"{_DELIVERY_SSE_FLAG_ENV}=false" in root_env
        assert f"{_DOCUMENT_PRIMARY_FLAG_ENV}=true" in root_env
        assert f"EXECUTION_EVIDENCE_SHADOW_CAPABILITIES={_SHADOW_ALLOWLIST}" in root_env
        assert "EXECUTION_EVIDENCE_SHADOW_SAFE_DB_SLOTS=" in root_env
        assert "EXECUTION_EVIDENCE_COMPARISON_RETENTION_DAYS=30" in root_env
        assert "ANALYSIS_SHADOW_RETENTION_DAYS=30" in root_env
        assert "ANALYSIS_SHADOW_MAX_CLAIMS=256" in root_env
        assert "ANALYSIS_SHADOW_MAX_COMPARISON_CELLS=4096" in root_env
        assert "ANALYSIS_SHADOW_MAX_DURATION_MS=15000" in root_env
    if local_yaml is not None:
        assert local_yaml["feature_flags"][_FLAG_FIELD] is False
        assert local_yaml["feature_flags"][_SHADOW_FLAG_FIELD] is False
        assert local_yaml["feature_flags"][_ANALYSIS_SHADOW_FLAG_FIELD] is False
        assert local_yaml["feature_flags"][_ANALYSIS_DIRECTIVE_FLAG_FIELD] is True
        assert local_yaml["feature_flags"][_ANALYSIS_REVIEW_FLAG_FIELD] is False
        assert local_yaml["feature_flags"][_DELIVERY_FLAG_FIELD] is True
        assert local_yaml["feature_flags"][_DELIVERY_SSE_FLAG_FIELD] is False
        assert local_yaml["feature_flags"][_DOCUMENT_PRIMARY_FLAG_FIELD] is True
        assert local_yaml[_FLAG_FIELD]["retention_days"] == 30
        assert local_yaml[_SHADOW_FLAG_FIELD]["capabilities"] == [
            "business_lookup",
            "knowledge_search",
            "descriptive_analytics",
        ]
        assert local_yaml[_SHADOW_FLAG_FIELD]["safe_db_slots"] == []
        assert local_yaml["analysis_shadow"] == example_yaml["analysis_shadow"]
