"""Governed Execution-to-Evidence adapter over one authorized retrieval result.

This module has no database, vector-store, retrieval-service or memory-service
dependency.  It receives the result after Legacy execution, runs only pure
adapters and the Evidence contracts without comparison persistence.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from time import perf_counter_ns

from dataclasses import dataclass

from app.application.execution.capability_result_capture import (
    CapturedCapabilityResult,
    capture_capability_result as capture_capability_result,
)
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.conversation.legacy_capability_projector import (
    CanonicalCapabilityProjection,
    CapabilityId,
    LegacyCapabilityProjection,
    LegacyCapabilityProjector,
    LegacyCapabilityResult,
)
from app.application.access.knowledge_base_access_guard import (
    KnowledgeBaseAccessGuard,
    KnowledgeBaseAccessTarget,
    KnowledgeBaseSourceBinding,
)
from app.application.evidence.knowledge_base_evidence_membership import (
    KnowledgeBaseEvidenceMembershipDenied,
    KnowledgeBaseEvidenceMembershipVerifier,
)
from app.application.orchestration.single_invocation_bridge import SingleInvocationBridge
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import (
    BudgetUsage,
    CapabilityRef,
    DependencySummary,
    DocumentExcerptsPayload,
    ExecutionMetrics,
    ExecutionResultBatch,
    Freshness,
    NodeRef,
    PayloadDescriptor,
    PlanRef,
    PolicyProof,
    RequestRef,
    RequirementBinding,
    RuntimeRef,
    SafeToolError,
    ScopeGrantRef,
    SourceProvenance,
    TemporalScope,
    ToolResultEnvelope,
    derive_batch_status,
    describe_inline_payload,
    summarize_content,
    summarize_failures,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyDecision,
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
)
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.ports import EvidenceIngressContext
from app.application.data_services.capability_projection_types import SafeResultDimensionProjection
from app.domain.observability.execution_evidence_trace import (
    ExecutionEvidenceTraceRecorder,
)
from app.domain.observability.sink import NullSink, ObservabilitySink
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.retrieval.evidence import EvidencePack


@dataclass(frozen=True)
class ExecutionEvidenceShadowRunResult:
    """Request-local artifacts for the next passive Shadow stage."""

    comparison_record: None
    evidence: GovernedEvidenceBundle
    sufficiency: EvidenceSufficiencyDecision
    legacy_projection: LegacyCapabilityProjection


class ExecutionEvidenceShadow:
    """Best-effort passive Shadow with a hard capability/source allowlist."""

    def __init__(
        self,
        *,
        # Compatibility-only constructor slot for existing primary fixtures.
        # It is ignored: this runtime has no comparison service or persistence.
        comparison_service: object | None = None,
        evidence_assembler: EvidenceAssembler,
        allowed_capability_ids: tuple[str, ...],
        source_ids_by_capability: dict[str, str],
        runtime_data_profile_id: str,
        safe_db_slots: tuple[str, ...] = (),
        observability_sink: ObservabilitySink | None = None,
        projector: LegacyCapabilityProjector | None = None,
        bridge: SingleInvocationBridge | None = None,
        sufficiency_judge: EvidenceSufficiencyJudge | None = None,
        knowledge_base_access_guard: KnowledgeBaseAccessGuard | None = None,
        require_knowledge_base_access_guard: bool = False,
        knowledge_base_evidence_membership_verifier: (
            KnowledgeBaseEvidenceMembershipVerifier | None
        ) = None,
        require_knowledge_base_evidence_membership: bool = False,
    ) -> None:
        del comparison_service
        approved = tuple(sorted(set(allowed_capability_ids)))
        unknown = set(approved) - {
            "business_lookup",
            "knowledge_search",
            "descriptive_analytics",
        }
        if unknown:
            raise ValueError("Shadow capability allowlist contains unsupported ids")
        if not runtime_data_profile_id.strip():
            raise ValueError("Shadow requires an explicit runtime data profile id")
        self._assembler = evidence_assembler
        self._allowed = frozenset(approved)
        self._sources = dict(source_ids_by_capability)
        self._profile_id = runtime_data_profile_id.strip()
        self._safe_db_slots = frozenset(item.strip() for item in safe_db_slots if item.strip())
        self._sink = observability_sink or NullSink()
        self._projector = projector or LegacyCapabilityProjector()
        self._bridge = bridge or SingleInvocationBridge()
        self._judge = sufficiency_judge or EvidenceSufficiencyJudge()
        self._knowledge_base_access_guard = knowledge_base_access_guard
        self._require_knowledge_base_access_guard = bool(require_knowledge_base_access_guard)
        self._knowledge_base_evidence_membership_verifier = (
            knowledge_base_evidence_membership_verifier
        )
        self._require_knowledge_base_evidence_membership = bool(
            require_knowledge_base_evidence_membership
        )
        if self._require_knowledge_base_access_guard and self._knowledge_base_access_guard is None:
            raise ValueError("document Evidence requires the real-time access guard")
        if (
            self._require_knowledge_base_evidence_membership
            and self._knowledge_base_evidence_membership_verifier is None
        ):
            raise ValueError("document Evidence requires immutable membership verification")

    def observe_best_effort(
        self,
        observation: CapturedCapabilityResult,
        *,
        envelope: QueryEnvelope | None,
        route_plan: RoutePlan | None,
        grant: AuthorizedScopeGrant | None,
        context_packet: ContextPacket | None,
        analysis_directive: AnalysisDirective | None = None,
        analysis_directive_decision: AnalysisDirectiveDecision | None = None,
    ):
        """Never raises into the Legacy response path."""

        del analysis_directive, analysis_directive_decision
        try:
            return self.observe(
                observation,
                envelope=envelope,
                route_plan=route_plan,
                grant=grant,
                context_packet=context_packet,
            )
        except Exception:
            return None

    def observe(
        self,
        observation: CapturedCapabilityResult,
        *,
        envelope: QueryEnvelope | None,
        route_plan: RoutePlan | None,
        grant: AuthorizedScopeGrant | None,
        context_packet: ContextPacket | None,
    ):
        result = self.run(
            observation,
            envelope=envelope,
            route_plan=route_plan,
            grant=grant,
            context_packet=context_packet,
        )
        return result.comparison_record if result is not None else None

    def run(
        self,
        observation: CapturedCapabilityResult,
        *,
        envelope: QueryEnvelope | None,
        route_plan: RoutePlan | None,
        grant: AuthorizedScopeGrant | None,
        context_packet: ContextPacket | None,
        orchestration_runtime: str = "passive-shadow",
        knowledge_base_source_bindings: tuple[KnowledgeBaseSourceBinding, ...] = (),
        auth_session_id: str | None = None,
        identity_version: str | None = None,
    ):
        if observation.capability_id not in self._allowed:
            return None
        if envelope is None or route_plan is None or grant is None or context_packet is None:
            return None
        if route_plan.disposition != "proceed" or grant.scope_outcome == "denied":
            return None
        grant_ref = route_plan.scope.authorized_scope_grant_ref
        if grant_ref is None or grant_ref != grant.to_ref():
            return None
        if (
            grant.request_id != envelope.request_context.request_id
            or grant.trace_id != envelope.request_context.trace_id
            or grant.actor_id != envelope.actor_context.actor_id
            or observation.completed_at > grant.expires_at
        ):
            return None
        capability_id = observation.capability_id
        if capability_id not in grant.authorized_capability_ids:
            return None
        if capability_id == "business_lookup":
            db_slot = str(getattr(observation.result, "query_meta", {}).get("db_slot") or "")
            if not db_slot or db_slot not in self._safe_db_slots:
                return None
        source_id = self._sources.get(capability_id)
        if not source_id or source_id not in grant.authorized_source_ids:
            return None

        expected_kbs = _expected_knowledge_base_ids(observation, grant)
        guarded_context_supplied = bool(
            knowledge_base_source_bindings or auth_session_id or identity_version
        )
        if self._require_knowledge_base_access_guard or guarded_context_supplied:
            if (
                self._knowledge_base_access_guard is None
                or not knowledge_base_source_bindings
                or not auth_session_id
                or not identity_version
            ):
                raise ValueError("document Evidence real-time access context is incomplete")
            for expected_kb in expected_kbs:
                _source_binding_for_kb(knowledge_base_source_bindings, expected_kb)
        projections: list[
            tuple[
                CapturedCapabilityResult,
                LegacyCapabilityProjection,
                CanonicalCapabilityProjection,
                str | None,
            ]
        ] = []
        if capability_id == "knowledge_search" and len(expected_kbs) > 1:
            for expected_kb in expected_kbs:
                scoped_observation = _knowledge_observation_for_kb(observation, expected_kb)
                dual = self._bridge.consume_existing(
                    scoped_observation.result,
                    legacy_consumer=lambda result, kb=expected_kb: self._projector.project_legacy(
                        capability_id,
                        result,
                        expected_knowledge_base_id=kb,
                    ),
                    shadow_consumer=lambda result, kb=expected_kb: self._projector.project_v1(
                        capability_id,
                        result,
                        expected_knowledge_base_id=kb,
                    ),
                )
                if dual.shadow_projection is None:
                    return None
                projections.append(
                    (
                        scoped_observation,
                        dual.legacy_projection,
                        dual.shadow_projection,
                        expected_kb,
                    )
                )
        else:
            expected_kb = expected_kbs[0] if expected_kbs else None
            dual = self._bridge.consume_existing(
                observation.result,
                legacy_consumer=lambda result: self._projector.project_legacy(
                    capability_id,
                    result,
                    expected_knowledge_base_id=expected_kb,
                ),
                shadow_consumer=lambda result: self._projector.project_v1(
                    capability_id,
                    result,
                    expected_knowledge_base_id=expected_kb,
                ),
            )
            if dual.shadow_projection is None:
                return None
            projections.append(
                (
                    observation,
                    dual.legacy_projection,
                    dual.shadow_projection,
                    expected_kb,
                )
            )
        legacy = _merge_legacy_projections(tuple(item[1] for item in projections))
        projected = _merge_canonical_projections(tuple(item[2] for item in projections))
        refs = _build_refs(
            capability_id,
            envelope=envelope,
            route_plan=route_plan,
            grant=grant,
            context_packet=context_packet,
            runtime_data_profile_id=self._profile_id,
        )
        requirements = _requirements(route_plan, capability_id)
        if not requirements:
            return None
        plan = _shadow_plan(
            capability_id,
            refs=refs,
            requirements=requirements,
            source_id=source_id,
            source_bindings=knowledge_base_source_bindings,
            knowledge_base_ids=expected_kbs,
            artifact_prefix=(
                "document-primary"
                if orchestration_runtime == "document-rag-primary.v1"
                else "shadow"
            ),
        )
        # PlanRef is intentionally derived after the frozen single-node plan is
        # built. It is not a claim that the Legacy scheduler ran this plan.
        refs = refs.with_plan(plan)
        _first_result, batch = _build_batch(
            tuple((item[0], item[2], item[3]) for item in projections),
            refs=refs,
            plan=plan,
            requirements=requirements,
            grant=grant,
            source_id=source_id,
            source_bindings=knowledge_base_source_bindings,
            artifact_prefix=(
                "document-primary"
                if orchestration_runtime == "document-rag-primary.v1"
                else "shadow"
            ),
        )

        trace = ExecutionEvidenceTraceRecorder(
            self._sink,
            request_ref=refs.request,
            orchestration_runtime=orchestration_runtime,
            release_id=refs.runtime.release_id,
            root_parent_span_id=envelope.request_context.root_span_id,
        )
        # This records the real Legacy capability timing carried by the one
        # result plus the real batch-sealing timestamp; it does not re-execute.
        trace.record_execution_batch(plan, batch)

        if self._require_knowledge_base_access_guard or guarded_context_supplied:
            _require_execution_batch_access(
                guard=self._knowledge_base_access_guard,
                batch=batch,
                grant=grant,
                source_bindings=knowledge_base_source_bindings,
                auth_session_id=auth_session_id,
                identity_version=identity_version,
                checked_at=datetime.now(UTC),
            )

        if (
            self._require_knowledge_base_evidence_membership
            or self._knowledge_base_evidence_membership_verifier is not None
        ):
            _require_execution_batch_membership(
                verifier=self._knowledge_base_evidence_membership_verifier,
                batch=batch,
            )

        normalization_started_at, normalization_tick = _stage_start()
        processing = self._assembler.ingest(
            batch,
            EvidenceIngressContext(
                request_ref=refs.request,
                plan_ref=refs.plan,
                scope_grant_ref=refs.grant,
                runtime_ref=refs.runtime,
                expected_batch_id=batch.batch_id,
                expected_batch_revision=batch.revision,
                expected_batch_hash=batch.batch_hash,
            ),
        )
        _record_stage(
            trace,
            "normalization",
            normalization_started_at,
            normalization_tick,
            object_ref=f"execution-batch:{batch.batch_id}",
            object_hash=batch.batch_hash,
            item_count=len(processing.candidates),
            used_calls=projected.data_access_count,
            max_calls=batch.budget_usage.max_calls,
        )

        validation_started_at, validation_tick = _stage_start()
        admission = EvidenceAdmissionGate(
            default_admission_policy(policy_snapshot_version=refs.runtime.policy_snapshot_version)
        ).admit(processing, assessed_at=datetime.now(UTC))
        _record_stage(
            trace,
            "evidence_validation",
            validation_started_at,
            validation_tick,
            object_ref=f"evidence-admission:{admission.result_hash[:32]}",
            object_hash=admission.result_hash,
            item_count=len(admission.items),
            used_calls=projected.data_access_count,
            max_calls=batch.budget_usage.max_calls,
        )

        coverage_started_at, coverage_tick = _stage_start()
        assessed_at = datetime.now(UTC)
        bundle = self._assembler.assemble_bundle(
            admission,
            requirements,
            built_at=assessed_at,
        )
        _record_stage(
            trace,
            "coverage",
            coverage_started_at,
            coverage_tick,
            object_ref=f"evidence-bundle:{bundle.bundle_id}.{bundle.revision}",
            object_hash=bundle.bundle_hash,
            item_count=len(bundle.items),
            used_calls=projected.data_access_count,
            max_calls=batch.budget_usage.max_calls,
        )

        sufficiency_started_at, sufficiency_tick = _stage_start()
        bundle_ref = _artifact_ref(bundle)
        decision = self._judge.judge(
            bundle,
            SufficiencyEvaluationContext(
                expected_bundle_ref=bundle_ref,
                request_ref=refs.request,
                plan_ref=refs.plan,
                scope_grant_ref=refs.grant,
                runtime_ref=refs.runtime,
                assessed_at=assessed_at,
                delta_attempts_used=0,
                remaining_calls=0,
                remaining_elapsed_ms=0,
            ),
        )
        _record_stage(
            trace,
            "sufficiency",
            sufficiency_started_at,
            sufficiency_tick,
            object_ref=f"sufficiency:{decision.decision_id}",
            object_hash=decision.decision_hash,
            item_count=len(decision.requirement_coverage),
            used_calls=projected.data_access_count,
            max_calls=batch.budget_usage.max_calls,
            status=("denied" if decision.outcome == "refused" else "ok"),
            reason_codes=decision.reason_codes,
        )
        return ExecutionEvidenceShadowRunResult(
            comparison_record=None,
            evidence=bundle,
            sufficiency=decision,
            legacy_projection=legacy,
        )


@dataclass(frozen=True)
class _ShadowRefs:
    request: RequestRef
    grant: ScopeGrantRef
    runtime: RuntimeRef
    route_plan_id: str
    route_plan_revision: int
    route_plan_hash: str
    policy_snapshot_version: str
    plan: PlanRef | None = None

    def with_plan(self, plan: ExecutionPlan) -> "_ShadowRefs":
        plan_ref = PlanRef(
            route_plan_id=self.route_plan_id,
            route_plan_revision=self.route_plan_revision,
            route_plan_hash=self.route_plan_hash,
            execution_plan_id=plan.execution_id,
            execution_plan_revision=plan.revision,
            execution_plan_hash=canonical_sha256(plan),
        )
        return _ShadowRefs(
            request=self.request,
            grant=self.grant,
            runtime=self.runtime,
            route_plan_id=self.route_plan_id,
            route_plan_revision=self.route_plan_revision,
            route_plan_hash=self.route_plan_hash,
            policy_snapshot_version=self.policy_snapshot_version,
            plan=plan_ref,
        )


def _build_refs(
    capability_id: str,
    *,
    envelope: QueryEnvelope,
    route_plan: RoutePlan,
    grant: AuthorizedScopeGrant,
    context_packet: ContextPacket,
    runtime_data_profile_id: str,
) -> _ShadowRefs:
    del capability_id
    if route_plan.request_ref.query_envelope_hash != canonical_sha256(envelope):
        raise ValueError("Shadow QueryEnvelope lineage mismatch")
    if route_plan.request_ref.context_packet_id != context_packet.context_packet_id:
        raise ValueError("Shadow ContextPacket lineage mismatch")
    request = RequestRef(
        request_id=envelope.request_context.request_id,
        trace_id=envelope.request_context.trace_id,
        agent_run_id=context_packet.envelope.agent_run_id,
        actor_id=envelope.actor_context.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=route_plan.request_ref.query_envelope_hash,
        context_packet_id=route_plan.request_ref.context_packet_id,
        context_packet_revision=route_plan.request_ref.context_packet_revision,
    )
    grant_ref = ScopeGrantRef(
        grant_id=grant.grant_id,
        grant_version=grant.grant_version,
        grant_hash=grant.grant_hash,
        scope_outcome=grant.scope_outcome,
        issued_at=grant.issued_at,
        expires_at=grant.expires_at,
    )
    runtime = RuntimeRef(
        release_id=envelope.runtime_snapshot.release_id,
        runtime_data_profile_id=runtime_data_profile_id,
        runtime_data_profile_version=envelope.runtime_snapshot.data_profile_version,
        capability_registry_version=envelope.runtime_snapshot.capability_registry_version,
        source_binding_version=envelope.runtime_snapshot.source_binding_version,
        policy_snapshot_version=route_plan.policy_summary.policy_snapshot_version,
    )
    return _ShadowRefs(
        request=request,
        grant=grant_ref,
        runtime=runtime,
        route_plan_id=route_plan.route_plan_id,
        route_plan_revision=route_plan.revision,
        route_plan_hash=canonical_sha256(route_plan),
        policy_snapshot_version=route_plan.policy_summary.policy_snapshot_version,
    )


def _requirements(
    route_plan: RoutePlan,
    capability_id: CapabilityId,
) -> tuple[EvidenceRequirementSpec, ...]:
    accepted_kinds = {
        "business_lookup": {"business_record"},
        "knowledge_search": {"governed_document"},
        "descriptive_analytics": {"aggregate_metric", "comparison_baseline"},
    }[capability_id]
    values = {
        item.requirement_id: EvidenceRequirementSpec(
            requirement_id=item.requirement_id,
            evidence_kind=item.evidence_kind,
            subject_refs=item.subject_refs,
            minimum_distinct_items=1,
        )
        for goal in route_plan.goals
        for item in goal.evidence_requirements
        if item.evidence_kind in accepted_kinds
    }
    return tuple(values[key] for key in sorted(values))


def _shadow_plan(
    capability_id: CapabilityId,
    *,
    refs: _ShadowRefs,
    requirements: tuple[EvidenceRequirementSpec, ...],
    source_id: str,
    source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
    knowledge_base_ids: tuple[str, ...],
    artifact_prefix: str,
) -> ExecutionPlan:
    requirement_ids = [item.requirement_id for item in requirements]
    entity_refs = tuple(sorted({value for item in requirements for value in item.subject_refs}))
    fingerprint = canonical_sha256(
        {
            "route_plan_id": refs.route_plan_id,
            "capability_id": capability_id,
            "requirements": requirement_ids,
            "source_id": source_id,
            "source_bindings": tuple((item.source_id, item.kb_id) for item in source_bindings),
            "knowledge_base_ids": knowledge_base_ids,
        }
    )
    node_scopes: tuple[str | None, ...] = (
        tuple(knowledge_base_ids) if knowledge_base_ids else (None,)
    )
    nodes = [
        ExecutionNode(
            node_id=f"{artifact_prefix}-node-{fingerprint[:16]}-{index}",
            tool_name=capability_id,
            capability_id=capability_id,
            requirement_ids=requirement_ids,
            source_ids=(
                (
                    _source_binding_for_kb(source_bindings, knowledge_base_id).source_id
                    if source_bindings and knowledge_base_id is not None
                    else source_id
                ),
            ),
            entity_refs=entity_refs,
            knowledge_base_ids=((knowledge_base_id,) if knowledge_base_id is not None else ()),
        )
        for index, knowledge_base_id in enumerate(node_scopes, start=1)
    ]
    return ExecutionPlan(
        execution_id=f"{artifact_prefix}-plan-{fingerprint[:20]}",
        revision=1,
        shape=("single" if len(nodes) == 1 else "composite"),
        nodes=nodes,
        dependencies={node.node_id: [] for node in nodes},
        approved_capabilities=[capability_id],
        source_binding_id=source_id,
        required_evidence_ids=requirement_ids,
        requirement_types={item.requirement_id: item.evidence_kind for item in requirements},
        max_calls=len(nodes),
        max_elapsed_ms=5_000,
    )


def _build_batch(
    projections: tuple[
        tuple[CapturedCapabilityResult, CanonicalCapabilityProjection, str | None],
        ...,
    ],
    *,
    refs: _ShadowRefs,
    plan: ExecutionPlan,
    requirements: tuple[EvidenceRequirementSpec, ...],
    grant: AuthorizedScopeGrant,
    source_id: str,
    source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
    artifact_prefix: str,
) -> tuple[ToolResultEnvelope, ExecutionResultBatch]:
    if refs.plan is None:
        raise ValueError("Shadow plan ref is missing")
    if len(projections) != len(plan.nodes):
        raise ValueError("Shadow projection count must match Execution nodes")
    values = tuple(
        _build_tool_result(
            observation,
            projected,
            refs=refs,
            node=node,
            requirements=requirements,
            grant=grant,
            source_id=(
                _source_binding_for_kb(source_bindings, expected_knowledge_base_id).source_id
                if source_bindings and expected_knowledge_base_id is not None
                else source_id
            ),
            expected_knowledge_base_id=expected_knowledge_base_id,
        )
        for (observation, projected, expected_knowledge_base_id), node in zip(
            projections,
            plan.nodes,
            strict=True,
        )
    )
    started_at = min(item.execution_metrics.started_at for item in values)
    completed_at = max(item.execution_metrics.completed_at for item in values)
    batch = ExecutionResultBatch(
        batch_id=(
            f"{artifact_prefix}-batch-"
            f"{canonical_sha256(tuple(item.envelope_hash for item in values))[:20]}"
        ),
        revision=1,
        idempotency_key=f"{artifact_prefix}:{refs.request.request_id}:{plan.execution_id}",
        request_ref=refs.request,
        plan_ref=refs.plan,
        scope_grant_ref=refs.grant,
        runtime_ref=refs.runtime,
        execution_round=1,
        execution_mode="initial",
        superstep=0,
        status=derive_batch_status(values),
        results=values,
        dependency_summary=DependencySummary(
            total_nodes=len(values),
            terminal_nodes=len(values),
            dependency_blocked_nodes=0,
            max_parallel_nodes=len(values),
        ),
        budget_usage=BudgetUsage(
            max_calls=len(values),
            used_calls=len(values),
            max_elapsed_ms=max(5_000, max(item.execution_metrics.duration_ms for item in values)),
            elapsed_ms=max(item.execution_metrics.duration_ms for item in values),
        ),
        failure_summary=summarize_failures(values),
        content_summary=summarize_content(values),
        started_at=started_at,
        completed_at=completed_at,
    )
    return values[0], batch


def _build_tool_result(
    observation: CapturedCapabilityResult,
    projected: CanonicalCapabilityProjection,
    *,
    refs: _ShadowRefs,
    node: ExecutionNode,
    requirements: tuple[EvidenceRequirementSpec, ...],
    grant: AuthorizedScopeGrant,
    source_id: str,
    expected_knowledge_base_id: str | None,
) -> ToolResultEnvelope:
    status = _tool_status(projected)
    payload = projected.payload if status == "ok" else None
    descriptor = (
        describe_inline_payload(
            projected.payload,
            item_count=projected.item_count,
            data_classification="confidential",
        )
        if status == "ok"
        else PayloadDescriptor(
            payload_kind=projected.payload.payload_kind,
            storage_mode="none",
            data_classification="confidential",
            item_count=0,
            content_hash=canonical_sha256(None),
        )
    )
    entity_refs = tuple(
        sorted(
            {
                value
                for requirement in requirements
                for value in requirement.subject_refs
                if value in grant.authorized_entity_ids
            }
        )
    )
    filtered = bool(
        getattr(observation.result, "missing_fields", ())
        or "field_access_filtered" in projected.warning_codes
    )
    limitation_codes = set(projected.limitation_codes)
    if filtered:
        limitation_codes.add("POLICY_FILTER_COUNTS_UNAVAILABLE")
    provenance, document_ids = _tool_result_provenance(
        observation=observation,
        projected=projected,
        runtime=refs.runtime,
        source_id=source_id,
        status=status,
    )
    started_at = observation.completed_at - timedelta(milliseconds=observation.duration_ms)
    return ToolResultEnvelope(
        tool_call_id=f"shadow-call-{canonical_sha256((refs.request.request_id, node.node_id))[:20]}",
        idempotency_key=f"shadow:{refs.request.request_id}:{node.node_id}",
        request_ref=refs.request,
        plan_ref=refs.plan,
        scope_grant_ref=refs.grant,
        runtime_ref=refs.runtime,
        node_ref=NodeRef(
            node_id=node.node_id,
            attempt=1,
            execution_round=1,
            superstep=0,
        ),
        capability_ref=CapabilityRef(
            capability_id=observation.capability_id,
            capability_version="legacy-compatible.v1",
            adapter_id=f"legacy-{observation.capability_id}-adapter",
            adapter_version="v1",
        ),
        status=status,
        requirement_bindings=tuple(
            RequirementBinding(
                requirement_id=item.requirement_id,
                evidence_kind=item.evidence_kind,
                subject_refs=item.subject_refs,
            )
            for item in requirements
        ),
        policy_proof=PolicyProof(
            grant_id=refs.grant.grant_id,
            grant_version=refs.grant.grant_version,
            grant_hash=refs.grant.grant_hash,
            authorized_capability_id=observation.capability_id,
            authorized_source_ids=(source_id,),
            authorized_entity_refs=tuple(sorted(grant.authorized_entity_ids)),
            decision=("filtered" if filtered else "allowed"),
            row_policy_refs=grant.row_policy_refs,
            field_policy_refs=grant.field_policy_refs,
            redacted_field_count=None,
            removed_row_count=None,
            output_classification="confidential",
            policy_snapshot_version=refs.runtime.policy_snapshot_version,
        ),
        provenance=provenance,
        entity_refs=entity_refs,
        knowledge_base_ids=(
            (expected_knowledge_base_id,) if expected_knowledge_base_id is not None else ()
        ),
        document_ids=document_ids,
        temporal_scope=_temporal_scope(observation.result),
        freshness=(
            Freshness(status="known", data_as_of=projected.data_as_of)
            if projected.data_as_of is not None
            else Freshness(
                status=("unknown" if status in {"ok", "empty"} else "not_applicable"),
                reason_code=("SOURCE_FRESHNESS_NOT_EXPOSED" if status in {"ok", "empty"} else None),
            )
        ),
        payload_descriptor=descriptor,
        payload=payload,
        warning_codes=projected.warning_codes,
        limitation_codes=tuple(sorted(limitation_codes)),
        execution_metrics=ExecutionMetrics(
            started_at=started_at,
            completed_at=observation.completed_at,
            duration_ms=observation.duration_ms,
        ),
        error=(
            None
            if status in {"ok", "empty"}
            else SafeToolError(
                code=("LEGACY_ACCESS_DENIED" if status == "denied" else "LEGACY_EXECUTION_FAILED"),
                message_key=(
                    "tool.legacy_access_denied"
                    if status == "denied"
                    else "tool.legacy_execution_failed"
                ),
                retryable=False,
            )
        ),
    )


def _tool_result_provenance(
    *,
    observation: CapturedCapabilityResult,
    projected: CanonicalCapabilityProjection,
    runtime: RuntimeRef,
    source_id: str,
    status: str,
) -> tuple[tuple[SourceProvenance, ...], tuple[str, ...]]:
    if status not in {"ok", "empty"}:
        return (), ()
    payload = projected.payload
    lineages = (
        tuple(
            excerpt.knowledge_base_lineage
            for excerpt in payload.excerpts
            if excerpt.knowledge_base_lineage is not None
        )
        if isinstance(payload, DocumentExcerptsPayload)
        else ()
    )
    if not lineages:
        return (
            (
                SourceProvenance(
                    source_kind=_source_kind(observation.capability_id),
                    source_id=source_id,
                    source_version=_source_version(projected, runtime),
                    release_id=runtime.release_id,
                    snapshot_id=(
                        _snapshot_id(projected, runtime)
                        if observation.capability_id != "knowledge_search"
                        else None
                    ),
                    index_version=projected.index_version,
                    connector_id=f"legacy-{observation.capability_id}-adapter",
                    connector_version="v1",
                    data_profile_id=runtime.runtime_data_profile_id,
                    data_profile_version=runtime.runtime_data_profile_version,
                    retrieved_at=observation.completed_at,
                ),
            ),
            (),
        )

    snapshot_bindings = {
        (
            item.kb_id,
            item.kb_release_id,
            item.content_version_id,
            item.document_index_version_id,
        )
        for item in lineages
    }
    if len(snapshot_bindings) != 1:
        raise ValueError("document excerpts must resolve to one pinned knowledge-base snapshot")
    values: dict[tuple[str, str, str], SourceProvenance] = {}
    for lineage in lineages:
        index_version = (
            lineage.document_index_version_id
            if lineage.source_kind == "chunk"
            else lineage.table_fact_index_version_id
        )
        if index_version is None:
            raise ValueError("knowledge-base lineage index is missing")
        source_kind = "vector_index" if lineage.source_kind == "chunk" else "knowledge_document"
        key = (source_kind, lineage.document_id, index_version)
        values[key] = SourceProvenance(
            source_kind=source_kind,
            source_id=source_id,
            source_version=f"kb-release:{lineage.kb_release_id}",
            release_id=runtime.release_id,
            snapshot_id=lineage.content_version_id,
            index_version=index_version,
            document_id=lineage.document_id,
            connector_id="pinned-knowledge-base-adapter",
            connector_version="v1",
            data_profile_id=runtime.runtime_data_profile_id,
            data_profile_version=runtime.runtime_data_profile_version,
            retrieved_at=observation.completed_at,
        )
    return (
        tuple(values[key] for key in sorted(values)),
        tuple(sorted({item.document_id for item in lineages})),
    )


def _tool_status(projected: CanonicalCapabilityProjection):
    if projected.result_status in {"completed", "partial"}:
        return "ok" if projected.item_count else "empty"
    if projected.result_status == "denied":
        return "denied"
    return "failed"


def _source_binding_for_kb(
    bindings: tuple[KnowledgeBaseSourceBinding, ...],
    kb_id: str,
) -> KnowledgeBaseSourceBinding:
    matches = tuple(item for item in bindings if item.kb_id == kb_id)
    if len(matches) != 1:
        raise ValueError("knowledge-base source binding is missing or ambiguous")
    return matches[0]


def _require_execution_batch_membership(
    *,
    verifier: KnowledgeBaseEvidenceMembershipVerifier | None,
    batch: ExecutionResultBatch,
) -> None:
    if verifier is None:
        raise KnowledgeBaseEvidenceMembershipDenied(
            "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE"
        )
    lineages = []
    for result in batch.results:
        payload = result.payload
        if not isinstance(payload, DocumentExcerptsPayload) or not payload.excerpts:
            continue
        if any(item.knowledge_base_lineage is None for item in payload.excerpts):
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
            )
        lineages.extend(item.knowledge_base_lineage for item in payload.excerpts)
    if not lineages:
        return
    try:
        verifier.require_membership(tuple(lineages))
    except KnowledgeBaseEvidenceMembershipDenied:
        raise
    except Exception:
        raise KnowledgeBaseEvidenceMembershipDenied(
            "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE"
        ) from None


def _require_execution_batch_access(
    *,
    guard: KnowledgeBaseAccessGuard | None,
    batch: ExecutionResultBatch,
    grant: AuthorizedScopeGrant,
    source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
    auth_session_id: str | None,
    identity_version: str | None,
    checked_at: datetime,
) -> None:
    if guard is None or not auth_session_id or not identity_version:
        raise ValueError("document Evidence real-time access context is incomplete")
    values: dict[tuple[str, str, str], KnowledgeBaseAccessTarget] = {}
    for result in batch.results:
        payload = result.payload
        if not isinstance(payload, DocumentExcerptsPayload):
            continue
        for excerpt in payload.excerpts:
            lineage = excerpt.knowledge_base_lineage
            if lineage is None:
                raise ValueError("pinned document Evidence requires immutable lineage")
            index_version = (
                lineage.document_index_version_id
                if lineage.source_kind == "chunk"
                else lineage.table_fact_index_version_id
            )
            source_ids = {
                item.source_id
                for item in result.provenance
                if item.document_id == lineage.document_id and item.index_version == index_version
            }
            if len(source_ids) != 1:
                raise ValueError("document Evidence source provenance is ambiguous")
            source_id = next(iter(source_ids))
            binding = _source_binding_for_kb(source_bindings, lineage.kb_id)
            if binding.source_id != source_id:
                raise ValueError("document Evidence source binding mismatch")
            target = KnowledgeBaseAccessTarget(
                kb_id=lineage.kb_id,
                document_id=lineage.document_id,
                source_id=source_id,
                row_policy_refs=grant.row_policy_refs,
                field_policy_refs=grant.field_policy_refs,
            )
            values[(target.kb_id, target.document_id or "", target.source_id)] = target
    checked_kb_ids = {target.kb_id for target in values.values()}
    for binding in source_bindings:
        if binding.kb_id in checked_kb_ids:
            continue
        document_ids: tuple[str | None, ...] = (
            binding.document_ids if binding.document_ids else (None,)
        )
        for document_id in document_ids:
            target = KnowledgeBaseAccessTarget(
                kb_id=binding.kb_id,
                document_id=document_id,
                source_id=binding.source_id,
                row_policy_refs=grant.row_policy_refs,
                field_policy_refs=grant.field_policy_refs,
            )
            values[(target.kb_id, target.document_id or "", target.source_id)] = target
    if not values:
        return
    guard.require_access(
        stage="evidence_ingress",
        grant=grant,
        actor_id=grant.actor_id,
        auth_session_id=auth_session_id,
        identity_version=identity_version,
        targets=tuple(values[key] for key in sorted(values)),
        source_bindings=source_bindings,
        checked_at=checked_at,
    )


def _source_kind(capability_id: CapabilityId):
    if capability_id == "knowledge_search":
        return "knowledge_document"
    if capability_id == "descriptive_analytics":
        return "analytics_snapshot"
    return "governed_database"


def _source_version(
    projected: CanonicalCapabilityProjection,
    runtime: RuntimeRef,
) -> str:
    if projected.data_as_of is not None:
        return f"data-as-of:{projected.data_as_of.isoformat()}"
    return runtime.runtime_data_profile_version


def _snapshot_id(
    projected: CanonicalCapabilityProjection,
    runtime: RuntimeRef,
) -> str:
    return (
        "snapshot-"
        + canonical_sha256(
            {
                "source_version": _source_version(projected, runtime),
                "profile": runtime.runtime_data_profile_version,
            }
        )[:20]
    )


def _expected_knowledge_base_ids(
    observation: CapturedCapabilityResult,
    grant: AuthorizedScopeGrant,
) -> tuple[str, ...]:
    if observation.capability_id != "knowledge_search":
        return ()
    values = {
        item.kb_id for item in getattr(observation.result, "items", ()) if str(item.kb_id).strip()
    }
    values.update(
        str(item).strip()
        for item in getattr(observation.result, "searched_resource_ids", ())
        if str(item).strip()
    )
    if not values and len(grant.knowledge_base_ids) == 1:
        values.add(grant.knowledge_base_ids[0])
    if not values or not values <= set(grant.knowledge_base_ids):
        raise ValueError("Shadow knowledge base exceeds the ScopeGrant")
    return tuple(sorted(values))


def _knowledge_observation_for_kb(
    observation: CapturedCapabilityResult,
    knowledge_base_id: str,
) -> CapturedCapabilityResult:
    if not isinstance(observation.result, EvidencePack):
        raise TypeError("knowledge_search requires EvidencePack")
    source = observation.result
    items = [item for item in source.items if item.kb_id == knowledge_base_id]
    versions = {
        str(item.index_version).strip()
        for item in items
        if item.index_version is not None and str(item.index_version).strip()
    }
    if len(versions) > 1:
        raise ValueError("one knowledge base result cannot cross index versions")
    index_version = next(iter(versions), None)
    if index_version is None and len(_expected_pack_resources(source)) == 1:
        index_version = source.index_version
    unavailable_source_count = (
        max(source.unavailable_source_count, len(set(source.failed_resource_ids)))
        if items
        else int(knowledge_base_id in source.failed_resource_ids)
    )
    scoped = source.model_copy(
        update={
            "index_version": index_version,
            "items": items,
            "table_fact_hits": sum(item.source_type == "table_fact" for item in items),
            "vector_hits": sum(item.source_type == "chunk" for item in items),
            "retrieved_count": len(items),
            "searched_resource_ids": [knowledge_base_id],
            "hit_resource_ids": ([knowledge_base_id] if items else []),
            "failed_resource_ids": (
                [knowledge_base_id] if knowledge_base_id in source.failed_resource_ids else []
            ),
            "partial_result": unavailable_source_count > 0,
            "unavailable_source_count": unavailable_source_count,
        }
    )
    return CapturedCapabilityResult(
        capability_id=observation.capability_id,
        result=scoped,
        duration_ms=observation.duration_ms,
        completed_at=observation.completed_at,
    )


def _expected_pack_resources(pack: EvidencePack) -> tuple[str, ...]:
    values = {item.kb_id for item in pack.items if str(item.kb_id).strip()}
    values.update(item for item in pack.searched_resource_ids if str(item).strip())
    return tuple(sorted(values))


def _merge_legacy_projections(
    projections: tuple[LegacyCapabilityProjection, ...],
) -> LegacyCapabilityProjection:
    if not projections:
        raise ValueError("at least one Legacy projection is required")
    return LegacyCapabilityProjection(
        capability_id=projections[0].capability_id,
        result_status=_merged_projection_status(tuple(item.result_status for item in projections)),
        dimensions=_merge_dimensions(tuple(item.dimensions for item in projections)),
        item_count=sum(item.item_count for item in projections),
        data_access_count=len(projections),
    )


def _merge_canonical_projections(
    projections: tuple[CanonicalCapabilityProjection, ...],
) -> CanonicalCapabilityProjection:
    if not projections:
        raise ValueError("at least one canonical projection is required")
    first = projections[0]
    return CanonicalCapabilityProjection(
        capability_id=first.capability_id,
        result_status=_merged_projection_status(tuple(item.result_status for item in projections)),
        dimensions=_merge_dimensions(tuple(item.dimensions for item in projections)),
        # The aggregate payload is comparison-only. Execution/Evidence consumes
        # each per-KB typed payload from the batch built above.
        payload=first.payload,
        item_count=sum(item.item_count for item in projections),
        data_access_count=len(projections),
        data_as_of=None,
        index_version=None,
        warning_codes=tuple(sorted({code for item in projections for code in item.warning_codes})),
        limitation_codes=tuple(
            sorted({code for item in projections for code in item.limitation_codes})
        ),
    )


def _merged_projection_status(statuses: tuple[str, ...]):
    if any(item == "denied" for item in statuses):
        return "denied"
    if any(item == "cancelled" for item in statuses):
        return "cancelled"
    if all(item == "completed" for item in statuses):
        return "completed"
    if any(item == "failed" for item in statuses):
        return "partial" if any(item in {"completed", "partial"} for item in statuses) else "failed"
    return "partial"


def _merge_dimensions(
    groups: tuple[tuple[SafeResultDimensionProjection, ...], ...],
) -> tuple[SafeResultDimensionProjection, ...]:
    by_kind: dict[str, list[SafeResultDimensionProjection]] = {}
    for group in groups:
        for item in group:
            by_kind.setdefault(item.dimension, []).append(item)
    merged: list[SafeResultDimensionProjection] = []
    for dimension in sorted(by_kind):
        values = by_kind[dimension]
        observed = [item for item in values if item.status == "observed"]
        if observed:
            merged.append(
                SafeResultDimensionProjection(
                    dimension=dimension,
                    status="observed",
                    fingerprint=canonical_sha256(
                        [item.model_dump(mode="json") for item in observed]
                    ),
                    item_count=sum(item.item_count for item in observed),
                    semantic_ids=tuple(
                        sorted(
                            {semantic_id for item in observed for semantic_id in item.semantic_ids}
                        )
                    ),
                )
            )
        else:
            merged.append(
                SafeResultDimensionProjection(
                    dimension=dimension,
                    status=(
                        "not_applicable"
                        if all(item.status == "not_applicable" for item in values)
                        else "unavailable"
                    ),
                )
            )
    return tuple(merged)


def _temporal_scope(result: LegacyCapabilityResult) -> TemporalScope:
    facts = getattr(result, "narrative_facts", None)
    data_range = facts.get("data_range") if isinstance(facts, dict) else None
    if not isinstance(data_range, dict):
        return TemporalScope()
    try:
        return TemporalScope(
            period_start=date.fromisoformat(str(data_range.get("start"))),
            period_end=date.fromisoformat(str(data_range.get("end"))),
            timezone=str(data_range.get("timezone") or "Asia/Shanghai"),
        )
    except (TypeError, ValueError):
        return TemporalScope()


def _artifact_ref(bundle):
    from app.domain.agent_run.execution_result import ArtifactRef

    return ArtifactRef(
        artifact_id=bundle.bundle_id,
        revision=bundle.revision,
        artifact_hash=bundle.bundle_hash,
    )


def _stage_start() -> tuple[datetime, int]:
    return datetime.now(UTC), perf_counter_ns()


def _record_stage(
    trace: ExecutionEvidenceTraceRecorder,
    kind,
    started_at: datetime,
    started_tick: int,
    *,
    object_ref: str,
    object_hash: str,
    item_count: int,
    used_calls: int,
    max_calls: int = 1,
    status: str = "ok",
    reason_codes: tuple[str, ...] = (),
) -> None:
    trace.record_stage(
        kind,
        started_at=started_at,
        completed_at=datetime.now(UTC),
        duration_ms=max(0, (perf_counter_ns() - started_tick) // 1_000_000),
        status=status,
        object_ref=object_ref,
        object_hash=object_hash,
        reason_codes=reason_codes,
        item_count=item_count,
        used_calls=used_calls,
        max_calls=max_calls,
    )
