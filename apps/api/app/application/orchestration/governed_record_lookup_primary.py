"""One authorized DB execution through the existing Evidence/Analysis/Delivery chain."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import BoundedSemaphore

import anyio

from app.application.execution.agent_tools import BusinessLookupTool, ToolExecutionContext
from app.application.analysis.analysis_shadow_runner import AnalysisShadowRunner
from app.application.analysis.analysis_output_adapter_v1 import (
    DB_RECORD_FRESHNESS_LIMITATION_MESSAGE,
)
from app.application.analysis.business_record_data_view_projector import (
    BusinessRecordDataViewProjector,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.access.database_query_access import (
    AuthorizedDatabaseQueryService,
    DatabaseQueryAccessDenied,
)
from app.application.delivery.delivery_shadow_v1 import DeliveryShadowV1
from app.application.orchestration.document_rag_primary_runtime import document_compatibility_text
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.execution.execution_control_context import (
    bind_execution_plan,
    build_execution_control_context,
)
from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceOrchestrator,
)
from app.application.conversation.legacy_capability_projector import LegacyCapabilityProjection
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.answer_view_model import AnswerViewModelV1, CitationItemV2
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.plan_validator import PlanValidator
from app.domain.db.result_status import DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.observability.sink import NullSink, ObservabilitySink
from app.domain.observability.span import SpanRecord
from app.domain.query_routing.analysis_directive import AnalysisDirective, AnalysisDirectiveDecision
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


class GovernedRecordLookupPrimaryError(RuntimeError):
    def __init__(
        self,
        code: str,
        *,
        reason_codes: tuple[str, ...] = (),
        terminal_stage: str = "execution",
        execution_invoked: bool = True,
    ) -> None:
        self.code = code
        self.reason_codes = tuple(dict.fromkeys((code, *reason_codes)))
        self.terminal_stage = terminal_stage
        self.execution_invoked = execution_invoked
        super().__init__(code)


@dataclass(frozen=True)
class GovernedRecordLookupPrimaryResult:
    view_model: AnswerViewModelV1
    compatibility_text: str
    citations: tuple[CitationItemV2, ...]


class GovernedRecordLookupPrimary:
    def __init__(
        self,
        *,
        db_service,
        access_factory,
        evidence_assembler: EvidenceAssembler | None = None,
        analysis_runner: AnalysisShadowRunner | None = None,
        observability_sink: ObservabilitySink | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        max_elapsed_ms: int = 30_000,
        max_concurrent_queries: int = 4,
        query_slots: BoundedSemaphore | None = None,
    ) -> None:
        self._db_service = db_service
        self._access_factory = access_factory
        self._sink = observability_sink or NullSink()
        self._assembler = evidence_assembler or EvidenceAssembler(default_normalizer_registry())
        self._analysis = analysis_runner or AnalysisShadowRunner(
            data_view_projector=BusinessRecordDataViewProjector(),
            delivery_shadow=DeliveryShadowV1(observability_sink=observability_sink or NullSink()),
        )
        self._clock = clock
        self._max_elapsed_ms = max_elapsed_ms
        if max_concurrent_queries < 1:
            raise ValueError("max_concurrent_queries must be positive")
        self._query_slots = (
            query_slots if query_slots is not None else BoundedSemaphore(max_concurrent_queries)
        )

    async def run(
        self,
        *,
        envelope: QueryEnvelope,
        route_plan: RoutePlan,
        grant: AuthorizedScopeGrant,
        context_packet: ContextPacket,
        analysis_directive: AnalysisDirective | None,
        analysis_directive_decision: AnalysisDirectiveDecision | None,
    ) -> GovernedRecordLookupPrimaryResult:
        now = self._clock()
        plan, context, requirements = self._compile(
            envelope, route_plan, grant, context_packet, now=now
        )
        if (
            analysis_directive is None
            or analysis_directive_decision is None
            or analysis_directive_decision.outcome != "ready"
            or analysis_directive_decision.route_plan_id != route_plan.route_plan_id
            or analysis_directive_decision.route_plan_revision != route_plan.revision
            or analysis_directive_decision.directive_ref != analysis_directive.to_ref()
        ):
            raise GovernedRecordLookupPrimaryError("GOVERNED_RECORD_ANALYSIS_DIRECTIVE_MISSING")
        try:
            access = await anyio.to_thread.run_sync(
                lambda: self._access_factory.bind(
                    grant=grant,
                    envelope=envelope,
                    route_plan=route_plan,
                    query=context.effective_query,
                )
            )
        except DatabaseQueryAccessDenied as exc:
            raise self._access_denied(
                exc, envelope=envelope, started_at=now, phase="authorization"
            ) from None
        service = AuthorizedDatabaseQueryService(self._db_service, access)
        runtime = CurrentOrchestrationRuntime(
            PlanExecutor(
                [BusinessLookupTool(service, query_slots=self._query_slots)], clock=self._clock
            ),
            clock=self._clock,
        )
        try:
            run = await self._run_evidence(
                runtime=runtime,
                plan=plan,
                context=context,
                requirements=requirements,
                route_plan=route_plan,
                grant=grant,
            )
            view, text = await self._deliver_evidence(
                run=run,
                envelope=envelope,
                route_plan=route_plan,
                analysis_directive=analysis_directive,
                analysis_directive_decision=analysis_directive_decision,
            )
            started_at = self._clock()
            try:
                await anyio.to_thread.run_sync(access.revalidate)
            except DatabaseQueryAccessDenied as exc:
                raise self._access_denied(
                    exc, envelope=envelope, started_at=started_at, phase="delivery"
                ) from None
            return GovernedRecordLookupPrimaryResult(view, text, view.citations)
        finally:
            runtime.release(context.agent_run_id)

    async def _run_evidence(self, *, runtime, plan, context, requirements, route_plan, grant):
        """Single and composite record paths use the same governed execution boundary."""
        chain = ExecutionEvidenceOrchestrator(
            runtime=runtime,
            plan_validator=PlanValidator(
                approved_capabilities=set(plan.approved_capabilities),
                approved_source_bindings=set(grant.authorized_source_ids),
            ),
            evidence_assembler=self._assembler,
            admission_gate=EvidenceAdmissionGate(
                _record_admission_policy(route_plan.policy_summary.policy_snapshot_version)
            ),
        )
        run = await chain.run(
            plan,
            context,
            requirements,
            ExecutionRunOptions(
                idempotency_key=f"record-primary:{grant.request_id}:{canonical_sha256(plan)}",
                expected_plan_revision=plan.revision,
            ),
            assessed_at=self._clock(),
        )
        batch = run.execution_batches[0]
        if len(run.execution_batches) != 1 or len(batch.results) != len(plan.nodes):
            raise GovernedRecordLookupPrimaryError("GOVERNED_RECORD_EXECUTION_INCOMPLETE")
        for tool_result in batch.results:
            if tool_result.status != "ok":
                code = (
                    "GOVERNED_RECORD_LOOKUP_EMPTY"
                    if tool_result.status == "empty"
                    else tool_result.error.code
                    if tool_result.error is not None
                    else "GOVERNED_RECORD_EXECUTION_FAILED"
                )
                raise GovernedRecordLookupPrimaryError(code)
        rejected = any(
            decision.outcome == "rejected"
            for admission in run.admissions
            for decision in admission.decisions
        )
        if (
            rejected
            or not run.bundles[-1].items
            or run.final_decision.outcome
            not in {
                "sufficient",
                "stop_with_limitations",
            }
        ):
            raise GovernedRecordLookupPrimaryError(
                "GOVERNED_RECORD_EVIDENCE_NOT_READY",
                terminal_stage="evidence",
                reason_codes=tuple(
                    dict.fromkeys(
                        (
                            *run.final_decision.reason_codes,
                            *(
                                code
                                for admission in run.admissions
                                for decision in admission.decisions
                                if decision.outcome == "rejected"
                                for code in decision.reason_codes
                            ),
                        )
                    )
                ),
            )
        admitted_nodes = {
            item.candidate.node_id for admission in run.admissions for item in admission.items
        }
        if admitted_nodes != {node.node_id for node in plan.nodes} or any(
            coverage.status not in {"covered", "limited"}
            for coverage in run.bundles[-1].requirement_coverage
        ):
            raise GovernedRecordLookupPrimaryError(
                "GOVERNED_RECORD_EVIDENCE_INCOMPLETE", terminal_stage="evidence"
            )
        return run

    async def _deliver_evidence(
        self,
        *,
        run,
        envelope,
        route_plan,
        analysis_directive,
        analysis_directive_decision,
    ):
        batch = run.execution_batches[0]
        # This is a projection of the one executed batch for the existing
        # Analysis runner's comparison metadata. No legacy query is run.
        baseline = LegacyCapabilityProjection(
            capability_id="business_lookup",
            result_status="completed",
            dimensions=(),
            item_count=sum(result.payload_descriptor.item_count for result in batch.results),
            data_access_count=batch.budget_usage.used_calls,
        )
        views: list[AnswerViewModelV1] = []
        analysis = await anyio.to_thread.run_sync(
            lambda: self._analysis.run(
                route_plan=route_plan,
                evidence=run.bundles[-1],
                sufficiency=run.final_decision,
                legacy=baseline,
                analysis_directive=analysis_directive,
                analysis_directive_decision=analysis_directive_decision,
                execution_evidence_comparison_id=None,
                observed_at=self._clock(),
                locale=envelope.query_input.locale,
                timezone=envelope.query_input.timezone,
                delivery_view_consumer=views.append,
            )
        )
        if len(views) != 1 or views[0].status not in {"ready", "partial"}:
            raise GovernedRecordLookupPrimaryError(
                "GOVERNED_RECORD_ANALYSIS_NOT_DELIVERABLE",
                reason_codes=analysis.shadow.reason_codes,
                terminal_stage="analysis",
            )
        view = views[0]
        if not any(block.kind == "data_table" for block in view.blocks):
            raise GovernedRecordLookupPrimaryError(
                "GOVERNED_RECORD_TABLE_NOT_DELIVERABLE", terminal_stage="delivery"
            )
        if not any(
            item.code == DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN
            and item.message == DB_RECORD_FRESHNESS_LIMITATION_MESSAGE
            for block in view.blocks
            if block.kind == "limitations"
            for item in block.items
        ):
            raise GovernedRecordLookupPrimaryError(
                "GOVERNED_RECORD_FRESHNESS_LIMITATION_MISSING", terminal_stage="delivery"
            )
        text = document_compatibility_text(view)
        if not text:
            raise GovernedRecordLookupPrimaryError(
                "GOVERNED_RECORD_DELIVERY_EMPTY", terminal_stage="delivery"
            )
        return view, text

    def _access_denied(self, exc, *, envelope, started_at, phase):
        # SQL audit belongs to DbService. This records the control-plane stop,
        # including refusals before any SQL and revocation after verification.
        ended_at = self._clock()
        try:
            self._sink.record_span(
                SpanRecord(
                    trace_id=envelope.request_context.request_id,
                    name="business.record.authorization",
                    start_ts=started_at.isoformat(),
                    end_ts=ended_at.isoformat(),
                    duration_ms=max(0, int((ended_at - started_at).total_seconds() * 1000)),
                    status="denied",
                    release_id=envelope.runtime_snapshot.release_id,
                    attributes={
                        "reason_code": exc.code,
                        "terminal_stage": phase,
                        "execution_invoked": phase == "delivery",
                    },
                )
            )
        except Exception:
            pass  # Optional span transport cannot change the authorization decision.
        return GovernedRecordLookupPrimaryError(
            exc.code, terminal_stage=phase, execution_invoked=phase == "delivery"
        )

    def _compile(self, envelope, route_plan, grant, context_packet, *, now):
        route_ref = route_plan.request_ref
        if (
            route_plan.disposition != "proceed"
            or len(route_plan.goals) != 1
            or route_plan.goals[0].goal_type != "business.order.lookup"
            or grant.authorized_goal_types != ("business.order.lookup",)
            or "business_lookup" not in grant.authorized_capability_ids
            or len(grant.authorized_source_ids) != 1
            or grant.scope_outcome not in {"full", "partial"}
            or grant.knowledge_base_ids
            or grant.document_ids
            or grant.attachment_refs
            or not grant.issued_at <= now < grant.expires_at
        ):
            raise GovernedRecordLookupPrimaryError("GOVERNED_RECORD_SCOPE_INVALID")
        if (
            route_plan.scope.authorized_scope_grant_ref != grant.to_ref()
            or route_ref.request_id != grant.request_id
            or route_ref.trace_id != grant.trace_id
            or route_ref.query_envelope_hash != canonical_sha256(envelope)
            or route_ref.context_packet_id != context_packet.context_packet_id
            or context_packet.envelope.request_id != grant.request_id
            or context_packet.envelope.raw_query != envelope.query_input.raw_query
            or grant.actor_id != envelope.actor_context.actor_id
            or grant.role != envelope.actor_context.role
        ):
            raise GovernedRecordLookupPrimaryError("GOVERNED_RECORD_REQUEST_MISMATCH")
        goal = route_plan.goals[0]
        if not goal.evidence_requirements or any(
            item.evidence_kind != "business_record" for item in goal.evidence_requirements
        ):
            raise GovernedRecordLookupPrimaryError("GOVERNED_RECORD_REQUIREMENT_MISMATCH")
        requirements = tuple(
            EvidenceRequirementSpec(
                requirement_id=item.requirement_id,
                evidence_kind=item.evidence_kind,
                subject_refs=item.subject_refs,
                minimum_distinct_items=1,
            )
            for item in goal.evidence_requirements
        )
        source = grant.authorized_source_ids[0]
        node = ExecutionNode(
            node_id="record-lookup",
            tool_name="business_lookup",
            requirement_ids=[item.requirement_id for item in requirements],
            source_ids=(source,),
            entity_refs=goal.entity_refs,
        )
        plan = ExecutionPlan(
            execution_id=f"record-execution:{grant.request_id}",
            shape="single",
            nodes=[node],
            dependencies={node.node_id: []},
            approved_capabilities=["business_lookup"],
            source_binding_id=source,
            required_evidence_ids=sorted(item.requirement_id for item in requirements),
            requirement_types={item.requirement_id: item.evidence_kind for item in requirements},
            max_calls=1,
            max_elapsed_ms=self._max_elapsed_ms,
        )
        runtime_ref = RuntimeRef(
            release_id=envelope.runtime_snapshot.release_id,
            runtime_data_profile_id=f"database-source:{source}",
            runtime_data_profile_version=envelope.runtime_snapshot.data_profile_version,
            capability_registry_version=grant.capability_registry_version,
            source_binding_version=grant.source_binding_version,
            policy_snapshot_version=route_plan.policy_summary.policy_snapshot_version,
        )
        plan = bind_execution_plan(
            plan,
            grant=grant,
            request_ref=RequestRef(
                request_id=grant.request_id,
                trace_id=grant.trace_id,
                agent_run_id=grant.request_id,
                actor_id=grant.actor_id,
                workspace=grant.workspace,
                query_envelope_hash=route_ref.query_envelope_hash,
                context_packet_id=route_ref.context_packet_id,
                context_packet_revision=route_ref.context_packet_revision,
            ),
            runtime_ref=runtime_ref,
            route_plan_id=route_plan.route_plan_id,
            route_plan_revision=route_plan.revision,
            route_plan_hash=canonical_sha256(route_plan),
        )
        context = ToolExecutionContext(
            control=build_execution_control_context(plan, validated_at=now),
            effective_query=route_plan.query_resolution.effective_query,
            source_ids=(source,),
            entity_refs=goal.entity_refs,
            session_id=envelope.conversation_context.conversation_session_id,
        )
        return plan, context, requirements


def _record_admission_policy(policy_snapshot_version: str):
    """Only point record lookup accepts unknown source-update time, visibly limited."""
    policy = default_admission_policy(policy_snapshot_version=policy_snapshot_version)
    freshness = policy.freshness_policy.model_copy(
        update={
            "policy_id": "record-lookup-source-freshness",
            "policy_version": "2026-09-11.1",
            "rules": tuple(
                rule.model_copy(update={"unknown_effect": "accept_with_limitation"})
                if rule.candidate_kind == "business_record"
                else rule
                for rule in policy.freshness_policy.rules
            ),
        }
    )
    return policy.model_copy(
        update={
            "policy_id": "record-lookup-evidence-admission",
            "policy_version": "2026-09-11.1",
            "freshness_policy": freshness,
        }
    )
