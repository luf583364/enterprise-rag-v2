import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.application.execution.agent_tools import (
    ToolExecutionContext,
    ToolResultEnvelope as LegacyToolResultEnvelope,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.execution_control_context import build_execution_control_context
from app.application.execution.execution_result_validator import ExecutionResultValidationError
from app.application.orchestration.fixed_e0_primary_runtime import (
    BatchFirstDocumentAnalysis,
    BatchFirstDocumentDelivery,
    FixedE0PrimaryRuntime,
    FixedE0PrimaryRuntimeError,
    build_fixed_e0_primary_runtime,
)
from app.application.orchestration.fixed_e0_chat_primary import _validated_single_knowledge_binding
from app.application.execution.fixed_e0_skill_plan_compiler import FixedE0SkillPlanCompiler
from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.execution.plan_executor import PlanExecutor
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.skills.skill_catalog_provider import get_builtin_skill_catalog_provider
from app.core.config import FeatureFlags
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    DocumentExcerpt,
    DocumentExcerptsPayload,
    RequestRef,
    RuntimeRef,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import AgentRunNextActionV2, AgentRunStateV2
from app.domain.agent_run.task_progress import (
    TaskProgressProjectorV1,
    build_task_progress_projector_v1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import DeliveryPreference, RequestedResources
from app.domain.query_routing.route_plan import (
    AuthorizedScopeGrantRef,
    EvidenceRequirement,
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef as RouteRequestRef,
    RoutePlan,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.retrieval.evidence import KnowledgeBaseEvidenceLineageV1
from app.domain.skill_runtime.fixed_e0_compile import FixedE0SkillCompileRequestV1
from app.domain.skill_runtime.fixed_e0_primary import FixedE0PrimaryContextPacketV1
from app.tests._configuration_surface_fixtures import configuration_surface_path

NOW = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)


class _SourceReader:
    def capability_ids_for(self, source_binding_id: str):
        return frozenset({"knowledge_text_search"}) if source_binding_id == "kb-default" else None


class _KnowledgeSearchTool:
    tool_name = "knowledge_search"

    def __init__(self) -> None:
        self.calls = 0

    async def execute(
        self,
        node: ExecutionNode,
        context: ToolExecutionContext,
    ) -> LegacyToolResultEnvelope:
        self.calls += 1
        lineage = KnowledgeBaseEvidenceLineageV1(
            source_kind="chunk",
            kb_id="kb-default",
            kb_release_id="kb-release-1",
            content_version_id="content-version-1",
            document_index_version_id="document-index-1",
            document_id="doc-1",
            document_revision_id="revision-1",
            chunk_id="chunk-1",
            content_hash="c" * 64,
        )
        return LegacyToolResultEnvelope(
            tool_call_id="call-knowledge-1",
            agent_run_id=context.agent_run_id,
            context_packet_id=context.context_packet_id,
            node_id=node.node_id,
            tool_name=node.tool_name,
            status="ok",
            source_versions={"kb-default": "document-index-1"},
            permission_scope=context.role,
            typed_payload=DocumentExcerptsPayload(
                excerpts=(
                    DocumentExcerpt(
                        excerpt_id="excerpt-1",
                        source_type="chunk",
                        text="Employees are entitled to paid annual leave under company policy.",
                        knowledge_base_id="kb-default",
                        file_id="doc-1",
                        page=1,
                        source_span="p1:c1",
                        retrieval_score=0.99,
                        knowledge_base_lineage=lineage,
                    ),
                ),
                embedding_fingerprint="embedding-v1",
            ),
        )


def _grant(**overrides: object) -> AuthorizedScopeGrant:
    values: dict[str, object] = {
        "grant_id": "grant-primary-1",
        "request_id": "request-primary-1",
        "trace_id": "request-primary-1",
        "actor_id": "user-primary-1",
        "role": "viewer",
        "workspace": "knowledge",
        "knowledge_query_capability_granted": True,
        "capability_registry_version": "cap-v1",
        "data_profile_version": "profile-v1",
        "source_binding_version": "binding-v1",
        "requested_goal_types": ("knowledge.question_answer",),
        "authorized_goal_types": ("knowledge.question_answer",),
        "authorized_capability_ids": ("knowledge_search",),
        "authorized_source_ids": ("kb-default",),
        "knowledge_base_ids": ("kb-default",),
        "scope_outcome": "full",
        "issued_at": NOW - timedelta(minutes=1),
        "expires_at": NOW + timedelta(minutes=5),
    }
    values.update(overrides)
    return AuthorizedScopeGrant(**values)


def _request_ref() -> RequestRef:
    return RequestRef(
        request_id="request-primary-1",
        trace_id="request-primary-1",
        agent_run_id="run-primary-1",
        actor_id="user-primary-1",
        workspace="knowledge",
        query_envelope_hash="a" * 64,
        context_packet_id="packet-primary-1",
        context_packet_revision=1,
    )


def _route_plan(*, grant: AuthorizedScopeGrant | None = None) -> RoutePlan:
    grant = grant or _grant()
    return RoutePlan(
        route_plan_id="route-primary-1",
        revision=1,
        disposition="proceed",
        request_ref=RouteRequestRef(
            request_id="request-primary-1",
            trace_id="request-primary-1",
            query_envelope_hash="a" * 64,
            context_packet_id="packet-primary-1",
            context_packet_revision=1,
        ),
        query_resolution=QueryResolution(
            effective_query="公司的年休假制度是什么",
            dialogue_act="request_information",
            conversation_action="new_query",
            relation_type="standalone",
        ),
        goals=(
            GoalSpec(
                goal_id="goal-primary-1",
                ordinal=1,
                domain="knowledge",
                goal_type="knowledge.question_answer",
                objective="回答知识库问题",
                standalone_query="公司的年休假制度是什么",
                evidence_requirements=(
                    EvidenceRequirement(
                        requirement_id="knowledge-evidence",
                        evidence_kind="governed_document",
                        required=True,
                        must_cite=True,
                    ),
                ),
                confidence=1.0,
                reason_codes=("ROUTE_READY",),
            ),
        ),
        scope=RouteScope(
            scope_intent=ScopeIntent(
                requested_resource_refs=RequestedResources(), derivation="explicit_user_selection"
            ),
            authorized_scope_grant_ref=AuthorizedScopeGrantRef(
                grant_id="grant-primary-1",
                grant_version="grant.v1",
                grant_hash=grant.to_execution_ref().grant_hash,
                expires_at=NOW + timedelta(minutes=5),
            ),
            scope_outcome="full",
        ),
        delivery_intent=DeliveryPreference(mode="answer", stream=False),
        policy_summary=PolicySummary(
            semantic_confidence=1.0,
            goal_registry_version="goal-v1",
            slot_schema_version="slot-v1",
            policy_snapshot_version="policy-v1",
        ),
    )


def _packet(*, grant: AuthorizedScopeGrant | None = None) -> FixedE0PrimaryContextPacketV1:
    grant = grant or _grant()
    route = _route_plan(grant=grant)
    routing_analysis = AnalysisDirectiveService().build(route)
    assert routing_analysis.directive is not None
    request = _request_ref()
    catalog = get_builtin_skill_catalog_provider().get_release()
    compile_request = FixedE0SkillCompileRequestV1.build(
        compile_request_id="compile-primary-1",
        catalog_release_ref=catalog.to_ref(),
        skill_pin=catalog.entries[0].skill_pin,
        request_ref=request,
        route_plan_id=route.route_plan_id,
        route_plan_revision=route.revision,
        route_plan_hash=canonical_sha256(route),
        route_goal_type="knowledge.question_answer",
        scope_grant=grant,
        runtime_ref=RuntimeRef(
            release_id="release-v1",
            runtime_data_profile_id="profile",
            runtime_data_profile_version="profile-v1",
            capability_registry_version="cap-v1",
            source_binding_version="binding-v1",
            policy_snapshot_version="policy-v1",
        ),
        source_binding_id="kb-default",
        requested_at=NOW,
    )
    compilation = FixedE0SkillPlanCompiler(
        get_builtin_skill_catalog_provider(), _SourceReader(), True, clock=lambda: NOW
    ).compile(compile_request)
    return FixedE0PrimaryContextPacketV1.build(
        context_packet_id=request.context_packet_id,
        revision=request.context_packet_revision,
        request_ref=request,
        compile_request=compile_request,
        compilation=compilation,
        route_plan=route,
        analysis_directive=routing_analysis.directive,
        analysis_directive_decision=routing_analysis.decision,
        evidence_requirements=(
            EvidenceRequirementSpec(
                requirement_id="knowledge-evidence",
                evidence_kind="document_support",
                minimum_distinct_items=1,
            ),
        ),
        created_at=NOW,
    )


def test_primary_context_is_hash_sealed_and_exactly_binds_p2_to_route_lineage() -> None:
    packet = _packet()

    assert packet.compilation.compile_request_hash == packet.compile_request.content_hash
    assert packet.to_ref().artifact_id == packet.request_ref.context_packet_id
    with pytest.raises(Exception):
        packet.locale = "en-US"  # type: ignore[misc]
    raw = packet.model_dump(mode="json")
    raw["content_hash"] = "0" * 64
    with pytest.raises(ValueError, match="content hash mismatch"):
        FixedE0PrimaryContextPacketV1.model_validate(raw)


def test_primary_context_rejects_route_request_lineage_mismatch() -> None:
    packet = _packet()
    raw = packet.model_dump(mode="json")
    raw["route_plan"]["request_ref"]["context_packet_id"] = "other-packet"
    with pytest.raises(ValueError, match="route request lineage mismatch"):
        FixedE0PrimaryContextPacketV1.model_validate(raw)


def test_primary_context_rejects_analysis_routing_authority_mismatch() -> None:
    packet = _packet()
    raw = packet.model_dump(mode="json")
    raw["analysis_directive_decision"]["route_plan_id"] = "other-route"

    with pytest.raises(ValueError, match="Analysis routing authority mismatch"):
        FixedE0PrimaryContextPacketV1.model_validate(raw)


def test_primary_factory_is_a_real_default_off_boundary() -> None:
    assert (
        build_fixed_e0_primary_runtime(
            flags=FeatureFlags(skill_fixed_e0_primary_v1=False),
            orchestration_runtime=object(),
            evidence_assembler=object(),
            evidence_admission_gate=object(),
        )
        is None
    )


def test_primary_feature_switch_is_present_in_every_required_configuration_surface() -> None:
    root = Path(__file__).parents[4]
    expectations = {
        configuration_surface_path(root, ".env"): "FF_V2_SKILL_FIXED_E0_PRIMARY_V1=true",
        root / ".env.example": "FF_V2_SKILL_FIXED_E0_PRIMARY_V1=false",
        configuration_surface_path(
            root, "apps/api/config/application.local.yaml"
        ): "skill_fixed_e0_primary_v1: true",
        root / "apps/api/config/application.example.yaml": "skill_fixed_e0_primary_v1: false",
    }
    for path, expected in expectations.items():
        assert expected in path.read_text(encoding="utf-8"), path


def test_fixed_e0_cockpit_switch_is_present_in_every_required_configuration_surface() -> None:
    root = Path(__file__).parents[4]
    expectations = {
        configuration_surface_path(root, ".env"): "FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1=true",
        root / ".env.example": "FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1=false",
        configuration_surface_path(
            root, "apps/api/config/application.local.yaml"
        ): "skill_fixed_e0_chat_primary_v1: true",
        root / "apps/api/config/application.example.yaml": "skill_fixed_e0_chat_primary_v1: false",
    }
    for path, expected in expectations.items():
        assert expected in path.read_text(encoding="utf-8"), path


def test_primary_does_not_import_the_executor_or_a_shadow_runtime() -> None:
    source = (
        Path(__file__).parents[1] / "application" / "orchestration" / "fixed_e0_primary_runtime.py"
    ).read_text(encoding="utf-8")

    assert "from app.application.execution.plan_executor import" not in source
    assert "ExecutionEvidenceShadow" not in source
    assert "ExecutionEvidenceOrchestrator" not in source
    assert "request_bounded_delta" not in source


def test_cockpit_adapter_binds_shared_context_by_request_and_route_lineage(monkeypatch) -> None:
    query_envelope = SimpleNamespace(
        request_context=SimpleNamespace(request_id="request-1", trace_id="request-1"),
        query_input=SimpleNamespace(raw_query="company leave policy"),
    )
    context_packet = SimpleNamespace(
        context_packet_id="context-1",
        envelope=SimpleNamespace(request_id="request-1", raw_query="a different query"),
    )
    monkeypatch.setattr(
        "app.application.orchestration.fixed_e0_chat_primary.canonical_sha256",
        lambda value: "query-hash" if value is query_envelope else "other-hash",
    )
    route_plan = SimpleNamespace(
        disposition="proceed",
        goals=(SimpleNamespace(goal_type="knowledge.question_answer"),),
        request_ref=SimpleNamespace(
            request_id="request-1",
            trace_id="request-1",
            query_envelope_hash="query-hash",
            context_packet_id="context-1",
            context_packet_revision=1,
        ),
    )

    with pytest.raises(Exception, match="FIXED_E0_CONTEXT_REQUEST_MISMATCH"):
        _validated_single_knowledge_binding(
            query_envelope=query_envelope,
            context_packet=context_packet,
            route_plan=route_plan,
            grant=SimpleNamespace(),
            resource_routing=SimpleNamespace(),
        )


def test_cockpit_adapter_has_no_direct_tool_or_executor_import() -> None:
    source = (
        Path(__file__).parents[1] / "application" / "orchestration" / "fixed_e0_chat_primary.py"
    ).read_text(encoding="utf-8")

    assert "from app.application.execution.agent_tools import" not in source
    assert "from app.application.execution.plan_executor import" not in source
    assert "from app.infrastructure" not in source


def test_primary_uses_one_macro_run_and_refuses_before_any_retry_on_execution_failure() -> None:
    class _FailingRuntime:
        runtime_id = "test-fixed-e0-failing-runtime.v1"

        def __init__(self) -> None:
            self.calls = 0
            self.error: str | None = None

        async def execute(self, plan, context, options, *, cancellation=None):
            del plan, context, options, cancellation
            self.calls += 1
            raise FixedE0PrimaryRuntimeError("SIMULATED_EXECUTION_FAILURE")

        def release(self, agent_run_id: str) -> None:
            del agent_run_id

    runtime = _FailingRuntime()
    primary = FixedE0PrimaryRuntime(
        flags=FeatureFlags(skill_fixed_e0_primary_v1=True),
        orchestration_runtime=runtime,
        evidence_assembler=object(),
        evidence_admission_gate=object(),
        clock=lambda: NOW,
    )
    packet = _packet()
    state = asyncio.run(
        primary.run(
            packet=packet,
            query_envelope_ref=ArtifactRef(
                artifact_id="query-primary-1", revision=1, artifact_hash="a" * 64
            ),
        )
    )

    assert runtime.calls == 1
    assert state.lifecycle == "refused"
    assert state.reason_codes[-1] == "SIMULATED_EXECUTION_FAILURE"


def test_task_progress_is_a_read_only_projection_of_sealed_plan_batch_and_state_facts() -> None:
    packet = _packet()
    plan = packet.compilation.execution_plan
    state = AgentRunStateV2(
        state_id="state-primary-1",
        agent_run_id=packet.request_ref.agent_run_id,
        revision=1,
        lifecycle="route_ready",
        request_ref=packet.request_ref,
        query_envelope_ref=ArtifactRef(
            artifact_id="query-primary-1", revision=1, artifact_hash="a" * 64
        ),
        context_packet_ref=packet.to_ref(),
        route_plan_ref=ArtifactRef(
            artifact_id=packet.route_plan.route_plan_id,
            revision=1,
            artifact_hash=canonical_sha256(packet.route_plan),
        ),
        execution_plan_ref=ArtifactRef(
            artifact_id=plan.execution_id,
            revision=plan.revision,
            artifact_hash=canonical_sha256(plan),
        ),
        scope_grant_ref=packet.compile_request.scope_grant.to_execution_ref(),
        runtime_ref=packet.compile_request.runtime_ref,
        budget_state=ExecutionBudgetState(
            max_calls=1, used_calls=0, max_elapsed_ms=30_000, elapsed_ms=0
        ),
        next_action=AgentRunNextActionV2(action="execute_plan", reason_code="FIXED_E0_ROUTE_READY"),
        reason_codes=("FIXED_E0_ROUTE_READY",),
        created_at=NOW,
        updated_at=NOW,
    )

    view = TaskProgressProjectorV1().project(state=state, plan=plan, batches=(), generated_at=NOW)

    assert [item.status for item in view.phases] == ["running", "pending", "pending", "pending"]
    assert build_task_progress_projector_v1(enabled=False) is None


def test_fixed_e0_primary_reaches_delivery_ready_through_real_plan_executor() -> None:
    class _RecordingAnalysis:
        def __init__(self) -> None:
            self.delegate = BatchFirstDocumentAnalysis()
            self.error: str | None = None

        def run(self, **kwargs):
            try:
                return self.delegate.run(**kwargs)
            except Exception as exc:
                self.error = repr(exc)
                raise FixedE0PrimaryRuntimeError("TEST_ANALYSIS_FAILED") from exc

    class _RecordingDelivery:
        def __init__(self) -> None:
            self.delegate = BatchFirstDocumentDelivery()
            self.error: str | None = None
            self.result = None

        def run(self, **kwargs):
            try:
                self.result = self.delegate.run(**kwargs)
                return self.result
            except Exception as exc:
                self.error = repr(exc)
                raise FixedE0PrimaryRuntimeError("TEST_DELIVERY_FAILED") from exc

    tool = _KnowledgeSearchTool()
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor([tool], clock=lambda: NOW),
        clock=lambda: NOW,
    )
    analysis = _RecordingAnalysis()
    delivery = _RecordingDelivery()
    admission_runtime_refs = []

    def admission_gate(runtime_ref):
        admission_runtime_refs.append(runtime_ref)
        return EvidenceAdmissionGate(
            default_admission_policy(policy_snapshot_version=runtime_ref.policy_snapshot_version)
        )

    primary = FixedE0PrimaryRuntime(
        flags=FeatureFlags(skill_fixed_e0_primary_v1=True),
        orchestration_runtime=runtime,
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        evidence_admission_gate=admission_gate,
        analysis_service=analysis,
        delivery_service=delivery,
        clock=lambda: NOW,
    )

    packet = _packet()
    delivered = asyncio.run(
        primary.run_to_delivery(
            packet=packet,
            query_envelope_ref=ArtifactRef(
                artifact_id="query-primary-1", revision=1, artifact_hash="a" * 64
            ),
        )
    )
    state = delivered.state

    assert isinstance(runtime, CurrentOrchestrationRuntime)
    assert tool.calls == 1
    assert state.lifecycle == "delivery_ready", (
        state.reason_codes,
        state.safe_errors,
        None,
        analysis.error,
        delivery.error,
    )
    assert len(state.execution_batch_refs) == 1
    assert state.evidence_bundle_ref is not None
    assert state.analysis_output_ref is not None
    assert state.delivery_plan_ref is not None
    assert state.answer_view_ref is not None
    assert delivery.result is not None
    assert len(delivery.result.delivery_plan.citation_ids) == 1
    assert len(delivery.result.answer_view.citations) == 1
    assert (
        delivery.result.answer_view.citations[0].citation_id
        == (delivery.result.delivery_plan.citation_ids[0])
    )
    assert delivered.delivery_artifact == delivery.result
    assert admission_runtime_refs == [packet.compile_request.runtime_ref]

    plan = packet.compilation.execution_plan
    node = plan.nodes[0]
    context = ToolExecutionContext(
        control=build_execution_control_context(
            plan,
            validated_at=packet.compile_request.scope_grant.issued_at,
        ),
        effective_query=packet.route_plan.query_resolution.effective_query,
        knowledge_base_id=node.knowledge_base_ids[0],
        source_ids=tuple(node.source_ids),
    )
    replay = asyncio.run(
        runtime.execute(
            plan,
            context,
            ExecutionRunOptions(
                idempotency_key=f"fixed-e0:{packet.request_ref.agent_run_id}:{plan.execution_id}:r1",
                expected_plan_revision=plan.revision,
                execution_round=1,
                superstep=0,
            ),
        )
    )
    assert tool.calls == 1
    assert replay.plan_ref.execution_plan_revision == plan.revision
    assert replay.plan_ref.execution_plan_hash == canonical_sha256(plan)
    assert packet.compilation.compile_request_hash == packet.compile_request.content_hash
    assert packet.compilation.catalog_release_ref == packet.compile_request.catalog_release_ref
    assert packet.compilation.skill_pin == packet.compile_request.skill_pin
    assert packet.compilation.skill_pin.skill_version == "1.2.0"
    assert packet.compilation.skill_pin.skill_version != "latest"
    assert replay.scope_grant_ref == packet.compile_request.scope_grant.to_execution_ref()
    assert replay.runtime_ref == packet.compile_request.runtime_ref
    assert replay.budget_usage.max_calls == plan.max_calls == 1
    assert replay.budget_usage.used_calls == 1
    assert replay.results[0].idempotency_key == (
        f"{replay.idempotency_key}:{node.node_id}:attempt-1"
    )
    assert replay.results[0].policy_proof.grant_hash == replay.scope_grant_ref.grant_hash
    assert replay.results[0].policy_proof.authorized_capability_id == "knowledge_search"
    assert replay.results[0].document_ids == ("doc-1",)
    assert replay.results[0].provenance[0].document_id == "doc-1"
    assert "FIXED_E0_EVIDENCE_LIMITED" in state.reason_codes
    assert "FIXED_E0_ANALYSIS_READY" in state.reason_codes
    assert "FIXED_E0_DELIVERY_READY" in state.reason_codes


def test_real_p3_runtime_rejects_authorization_or_stale_version_before_tool_call() -> None:
    packet = _packet()
    plan = packet.compilation.execution_plan
    node = plan.nodes[0]
    tool = _KnowledgeSearchTool()
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor([tool], clock=lambda: NOW),
        clock=lambda: NOW,
    )
    unauthorized = ToolExecutionContext(
        control=build_execution_control_context(
            plan,
            validated_at=packet.compile_request.scope_grant.issued_at,
        ),
        effective_query=packet.route_plan.query_resolution.effective_query,
        knowledge_base_id="kb-not-authorized",
        source_ids=tuple(node.source_ids),
    )
    denied = asyncio.run(
        runtime.execute(
            plan,
            unauthorized,
            ExecutionRunOptions(
                idempotency_key="fixed-e0:authorization-denied",
                expected_plan_revision=plan.revision,
            ),
        )
    )
    assert tool.calls == 0
    assert denied.results[0].status == "denied"
    assert denied.results[0].error is not None
    assert denied.results[0].error.code == "KB_SCOPE_MISMATCH"

    authorized = unauthorized.model_copy(update={"knowledge_base_id": "kb-default"})
    with pytest.raises(ExecutionResultValidationError, match="STALE_PLAN_REVISION"):
        asyncio.run(
            runtime.execute(
                plan,
                authorized,
                ExecutionRunOptions(
                    idempotency_key="fixed-e0:stale-plan",
                    expected_plan_revision=plan.revision + 1,
                ),
            )
        )
    assert tool.calls == 0


def test_real_p3_runtime_does_not_widen_an_explicit_document_filter() -> None:
    packet = _packet(grant=_grant(document_ids=("doc-allowed",)))
    plan = packet.compilation.execution_plan
    node = plan.nodes[0]
    assert node.document_ids == ("doc-allowed",)
    tool = _KnowledgeSearchTool()
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor([tool], clock=lambda: NOW),
        clock=lambda: NOW,
    )
    context = ToolExecutionContext(
        control=build_execution_control_context(
            plan,
            validated_at=packet.compile_request.scope_grant.issued_at,
        ),
        effective_query=packet.route_plan.query_resolution.effective_query,
        knowledge_base_id="kb-default",
        source_ids=tuple(node.source_ids),
        document_ids=tuple(node.document_ids),
    )

    batch = asyncio.run(
        runtime.execute(
            plan,
            context,
            ExecutionRunOptions(
                idempotency_key="fixed-e0:document-filter",
                expected_plan_revision=plan.revision,
            ),
        )
    )

    assert tool.calls == 1
    assert batch.results[0].status == "failed"
    assert batch.results[0].error is not None
    assert batch.results[0].error.code == "DOCUMENT_SCOPE_MISMATCH"
    assert batch.results[0].payload is None
