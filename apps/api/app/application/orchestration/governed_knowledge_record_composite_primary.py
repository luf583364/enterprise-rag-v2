"""One authorized order query and selected published rules through the five layers."""

import anyio

from app.application.execution.agent_tools import (
    BusinessLookupTool,
    KnowledgeSearchTool,
    ToolExecutionContext,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.access.database_query_access import (
    AuthorizedDatabaseQueryService,
    DatabaseQueryAccessDenied,
)
from app.application.execution.execution_control_context import (
    bind_execution_plan,
    build_execution_control_context,
)
from app.application.orchestration.governed_record_lookup_primary import (
    GovernedRecordLookupPrimary,
    GovernedRecordLookupPrimaryError,
    GovernedRecordLookupPrimaryResult,
)
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.db.slots import extract_slots
from app.domain.knowledge_base.errors import KnowledgeBaseReleaseError
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_grant import (
    KNOWLEDGE_RECORD_GOAL_TYPES,
    has_knowledge_record_composite_binding,
)


class GovernedKnowledgeRecordCompositePrimary(GovernedRecordLookupPrimary):
    """Specialize the same record Evidence/Analysis/Delivery path with required KB nodes."""

    def __init__(self, *, retrieval_service, membership_verifier, analysis_runner, **kwargs):
        super().__init__(analysis_runner=analysis_runner, **kwargs)
        self._retrieval = retrieval_service
        self._membership = membership_verifier

    async def run(
        self,
        *,
        envelope,
        route_plan,
        grant,
        context_packet,
        analysis_directive,
        analysis_directive_decision,
        knowledge_scope,
    ) -> GovernedRecordLookupPrimaryResult:
        started = self._clock()
        try:
            plan, context, requirements = self._compile_composite(
                envelope,
                route_plan,
                grant,
                context_packet,
                knowledge_scope,
                now=started,
            )
        except GovernedRecordLookupPrimaryError as exc:
            raise self._access_denied(
                exc,
                envelope=envelope,
                started_at=started,
                phase="authorization",
            ) from None
        except Exception:
            raise self._access_denied(
                GovernedRecordLookupPrimaryError("COMPOSITE_REQUEST_SCOPE_MISMATCH"),
                envelope=envelope,
                started_at=started,
                phase="authorization",
            ) from None
        if (
            analysis_directive is None
            or analysis_directive_decision is None
            or analysis_directive.analysis_kind != "grounded_answer"
            or analysis_directive_decision.outcome != "ready"
            or analysis_directive_decision.route_plan_id != route_plan.route_plan_id
            or analysis_directive_decision.route_plan_revision != route_plan.revision
            or analysis_directive_decision.directive_ref != analysis_directive.to_ref()
        ):
            raise GovernedRecordLookupPrimaryError(
                "COMPOSITE_ANALYSIS_DIRECTIVE_MISSING",
                terminal_stage="authorization",
                execution_invoked=False,
            )
        node = next(node for node in plan.nodes if node.tool_name == "business_lookup")
        try:
            access = await anyio.to_thread.run_sync(
                lambda: self._access_factory.bind(
                    grant=grant,
                    envelope=envelope,
                    route_plan=route_plan,
                    query=node.inputs["query"],
                    execution_plan=plan,
                    node=node,
                )
            )
            await self._revalidate_knowledge(knowledge_scope, stage="backend_read")
        except (DatabaseQueryAccessDenied, KnowledgeBaseReleaseError) as exc:
            raise self._access_denied(
                exc,
                envelope=envelope,
                started_at=started,
                phase="authorization",
            ) from None
        runtime = CurrentOrchestrationRuntime(
            PlanExecutor(
                [
                    BusinessLookupTool(
                        AuthorizedDatabaseQueryService(self._db_service, access),
                        query_slots=self._query_slots,
                    ),
                    KnowledgeSearchTool(
                        self._retrieval, membership_verifier=self._membership, clock=self._clock
                    ),
                ],
                clock=self._clock,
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
            # A valid DB table alone cannot satisfy a two-source request. Require
            # a displayed verified document claim, with its canonical citations.
            document_ids = {
                item.evidence_id
                for item in view.citations
                if item.source_type in {"chunk", "table_fact"}
            }
            if not any(
                block.kind in {"summary", "key_findings"}
                and block.binding.claim_ids
                and set(block.binding.evidence_ids) & document_ids
                for block in view.blocks
            ):
                raise GovernedRecordLookupPrimaryError(
                    "COMPOSITE_RULES_NOT_DELIVERABLE", terminal_stage="delivery"
                )
            started = self._clock()
            try:
                await self._revalidate_knowledge(knowledge_scope, stage="delivery")
                await anyio.to_thread.run_sync(access.revalidate)
            except (DatabaseQueryAccessDenied, KnowledgeBaseReleaseError) as exc:
                raise self._access_denied(
                    exc,
                    envelope=envelope,
                    started_at=started,
                    phase="delivery",
                ) from None
            return GovernedRecordLookupPrimaryResult(view, text, view.citations)
        finally:
            runtime.release(context.agent_run_id)

    async def _revalidate_knowledge(self, scope, *, stage):
        try:
            scope.require_current(self._clock())
        except ValueError:
            raise KnowledgeBaseReleaseError("KNOWLEDGE_BASE_SCOPE_EXPIRED") from None
        selected = {source.kb_id for source in scope.sources}
        await anyio.to_thread.run_sync(
            lambda: self._retrieval.revalidate_snapshot_access(
                stage=stage,
                snapshot_refs=tuple(
                    ref for ref in scope.snapshot.knowledge_bases if ref.kb_id in selected
                ),
                scope_grant=scope.grant,
                source_bindings=tuple(
                    KnowledgeBaseSourceBinding(**source.model_dump()) for source in scope.sources
                ),
                auth_session_id=scope.auth_session_id,
                identity_version=scope.identity_version,
            )
        )

    def _compile_composite(self, envelope, route, grant, packet, scope, *, now):
        if (
            route.disposition != "proceed"
            or tuple(sorted(goal.goal_type for goal in route.goals)) != KNOWLEDGE_RECORD_GOAL_TYPES
            or not has_knowledge_record_composite_binding(grant)
            or scope.grant != grant
            or not grant.issued_at <= now < grant.expires_at
            or route.scope.authorized_scope_grant_ref != grant.to_ref()
            or route.request_ref.query_envelope_hash != canonical_sha256(envelope)
            or route.request_ref.request_id != grant.request_id
            or route.request_ref.trace_id != grant.trace_id
            or route.request_ref.context_packet_id != packet.context_packet_id
            or packet.envelope.request_id != grant.request_id
            or packet.envelope.raw_query != envelope.query_input.raw_query
            or grant.actor_id != envelope.actor_context.actor_id
            or grant.role != envelope.actor_context.role
            or grant.attachment_refs
            or scope.sources == ()
        ):
            raise GovernedRecordLookupPrimaryError("COMPOSITE_REQUEST_SCOPE_MISMATCH")
        try:
            scope.require_current(now)
        except ValueError:
            raise GovernedRecordLookupPrimaryError("KNOWLEDGE_BASE_SCOPE_EXPIRED") from None
        db_goal = next(goal for goal in route.goals if goal.goal_type == "business.order.lookup")
        kb_goal = next(
            goal for goal in route.goals if goal.goal_type == "knowledge.question_answer"
        )
        if (
            any(goal.depends_on_goal_ids for goal in route.goals)
            or not db_goal.evidence_requirements
            or not kb_goal.evidence_requirements
            or any(req.evidence_kind != "business_record" for req in db_goal.evidence_requirements)
            or any(
                req.evidence_kind != "governed_document" for req in kb_goal.evidence_requirements
            )
        ):
            raise GovernedRecordLookupPrimaryError("COMPOSITE_REQUIREMENT_UNSUPPORTED")
        item = self._access_factory.catalog.match(extract_slots(db_goal.standalone_query))
        if item is None or item.db_slot not in grant.authorized_source_ids:
            raise GovernedRecordLookupPrimaryError("governed_database_query_not_registered")
        requirements = tuple(
            EvidenceRequirementSpec(
                requirement_id=req.requirement_id,
                evidence_kind=req.evidence_kind,
                subject_refs=req.subject_refs,
                minimum_distinct_items=1,
            )
            for goal in route.goals
            for req in goal.evidence_requirements
        )
        nodes = [
            ExecutionNode(
                node_id="record-lookup",
                tool_name="business_lookup",
                inputs={"query": db_goal.standalone_query, "goal_id": db_goal.goal_id},
                requirement_ids=[req.requirement_id for req in db_goal.evidence_requirements],
                source_ids=(item.db_slot,),
                entity_refs=db_goal.entity_refs,
            )
        ]
        nodes.extend(
            ExecutionNode(
                node_id=f"knowledge-{index}",
                tool_name="knowledge_search",
                inputs={"query": kb_goal.standalone_query, "goal_id": kb_goal.goal_id},
                requirement_ids=[req.requirement_id for req in kb_goal.evidence_requirements],
                source_ids=(source.source_id,),
                knowledge_base_ids=(source.kb_id,),
                document_ids=source.document_ids,
            )
            for index, source in enumerate(scope.sources)
        )
        plan = ExecutionPlan(
            execution_id=f"knowledge-record-execution:{grant.request_id}",
            shape="composite",
            nodes=nodes,
            dependencies={node.node_id: [] for node in nodes},
            approved_capabilities=["business_lookup", "knowledge_search"],
            source_binding_id=item.db_slot,
            required_evidence_ids=sorted(req.requirement_id for req in requirements),
            requirement_types={req.requirement_id: req.evidence_kind for req in requirements},
            max_calls=len(nodes),
            max_elapsed_ms=self._max_elapsed_ms,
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
                query_envelope_hash=route.request_ref.query_envelope_hash,
                context_packet_id=route.request_ref.context_packet_id,
                context_packet_revision=route.request_ref.context_packet_revision,
            ),
            runtime_ref=RuntimeRef(
                release_id=envelope.runtime_snapshot.release_id,
                runtime_data_profile_id="knowledge-record:"
                + canonical_sha256(
                    {
                        "database": item.db_slot,
                        "knowledge_snapshot": scope.snapshot.model_dump(mode="json"),
                    }
                )[:24],
                runtime_data_profile_version=envelope.runtime_snapshot.data_profile_version,
                capability_registry_version=grant.capability_registry_version,
                source_binding_version=grant.source_binding_version,
                policy_snapshot_version=route.policy_summary.policy_snapshot_version,
            ),
            route_plan_id=route.route_plan_id,
            route_plan_revision=route.revision,
            route_plan_hash=canonical_sha256(route),
        )
        return (
            plan,
            ToolExecutionContext(
                control=build_execution_control_context(plan, validated_at=now),
                effective_query=route.query_resolution.effective_query,
                session_id=envelope.conversation_context.conversation_session_id,
                knowledge_scope=scope,
            ),
            requirements,
        )
