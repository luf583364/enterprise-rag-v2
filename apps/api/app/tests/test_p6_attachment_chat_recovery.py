"""Formal QR and original attachment five-layer chain; synthetic stored bytes only."""

from types import SimpleNamespace

import pytest

from app.application.orchestration.attachment_full_text_primary_runtime import (
    AttachmentFullTextPrimaryRuntime,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceOrchestrator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanService
from app.application.execution.temporary_attachment_execution_plan_compiler import (
    AttachmentFullTextExecutionPlanCompiler,
)
from app.application.execution.temporary_attachment_full_text_tool import (
    TemporaryAttachmentFullTextTool,
)
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.domain.agent_run.plan_validator import PlanValidator
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
)
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.query_routing.query_envelope import RequestedResources, QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent, DoneEvent, RouteEvent
from app.tests.test_attachment_full_text_primary_runtime import _store
from app.tests.test_goal_routing_service import NOW, _envelope, _service
from app.tests.test_lf_order_detail import facts as facts
from app.tests.test_lf_detail_chat import synthetic_detail_runtime, run_planned
from app.tests.test_p6_attachment_single_goal_recovery import REF, QUERY, _Model, _candidate
from app.tests.test_route_plan_cutover import (
    _collect,
    _enable_shared_context,
    _ForbiddenTool,
    _answer_text,
)


def _chat_case(
    tmp_path,
    monkeypatch,
    *,
    owner_denied=False,
    mixed=False,
    malformed=False,
    question=None,
    shipment_allowed=None,
    capture=None,
    detail_facts=None,
):
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                chat_attachment_full_text_analysis_v1=True,
                sales_logistics_analytics_v1=False,
                goal_document_synthesis_v1=False,
            ),
        ),
    )
    query = question or ("分析附件；查询客户资料。" if mixed else QUERY)
    candidate = _candidate(query)
    if mixed:
        boundary = next(i + 1 for i, char in enumerate(query) if char in "；，")
        candidate["goal_candidates"][0].update(
            requirement_span={"start": 0, "end": boundary},
            standalone_query=query[:boundary],
        )
        candidate["unmapped_requirements"] = [
            {
                "candidate_id": "other-purpose",
                "ordinal": 2,
                "requirement_span": {"start": boundary, "end": len(query)},
                "safe_reason_code": "CAPABILITY_NOT_AVAILABLE",
            }
        ]
        if shipment_allowed is not None:
            candidate["workspace_candidate"] = "hybrid"
            candidate["unmapped_requirements"] = []
            candidate["goal_candidates"].append(
                {
                    "candidate_id": "shipment",
                    "ordinal": 2,
                    "goal_type": "business.order_shipments",
                    "objective": query[boundary:],
                    "standalone_query": query[boundary:],
                    "output_intent": "list",
                    "requirement_span": {"start": boundary, "end": len(query)},
                    "confidence": 1.0,
                }
            )
    model = _Model("{invalid" if malformed else candidate)
    store = _store(tmp_path)
    scope_resolver = TemporaryAttachmentScopeResolver(store)
    routing = _service(
        model,
        understanding_version="v2",
        attachment_full_text_analysis_enabled=True,
        temporary_attachment_scope_resolver=scope_resolver,
    )
    routing._multi_goal_route_entry_enabled = True
    clarification = None
    if shipment_allowed is not None:
        from app.tests import test_multi_goal_route_entry_v1 as fixtures
        from app.domain.query_routing.goal_registry import GoalDefinition

        engine = fixtures.make_engine(f"sqlite:///{(tmp_path / 'mixed-pending.db').as_posix()}")
        fixtures.init_db(engine)
        clarification = fixtures.RouteClarificationService(
            fixtures.SqlitePendingRouteStore(fixtures.make_session_factory(engine))
        )
        routing.attachment_shipment_continuation_enabled = True
        routing._goal_registry = routing._goal_registry.model_copy(
            update={
                "goals": (
                    *routing._goal_registry.goals,
                    GoalDefinition(
                        goal_type="business.order_shipments",
                        domain="business",
                        allowed_evidence_kinds=("business_record",),
                        required_evidence_kinds=("business_record",),
                    ),
                )
            }
        )

        def access(*args, **kwargs):
            if not shipment_allowed:
                raise PermissionError("data_query_rule_forbidden")
            return SimpleNamespace(source_id="logistics_lf_2024_2025")

        routing.lf_detail_rule_access = access
    envelope = _envelope(
        query,
        workspace_preference="knowledge",
        requested_resources=RequestedResources(
            selection_mode="scoped",
            attachment_refs=(REF,),
        ),
    )
    if owner_denied:
        values = envelope.model_dump(mode="json")
        values["actor_context"]["actor_id"] = "other-user"
        envelope = QueryEnvelope.model_validate(values)
    planned = []

    class ObservedRoutePlanService(RoutePlanService):
        def plan(self, **options):
            result = super().plan(**options)
            planned.append(result)
            return result

    planning = ObservedRoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(routing._goal_registry),
        clarification=clarification,
        pending_enabled=clarification is not None,
        clock=lambda: NOW,
        multi_goal_route_entry_enabled=True,
        analysis_directive_enabled=True,
        multi_goal_execution_enabled=True,
        **(
            {
                "knowledge_snapshot_service": fixtures.AuthorizedKnowledgeBaseSnapshotService(
                    fixtures._source(), clock=lambda: NOW
                ),
                "document_available": lambda *_: True,
            }
            if clarification
            else {}
        ),
    )
    if clarification:
        clarification.shipment_pending_access = planning.revalidate_pending_shipment
    detail_options = {}
    if detail_facts is not None:
        detail_facts.execute(
            "UPDATE EXPUSER.LF_CESHI SET ORDER_NUM='RD2025060001' WHERE ORDER_NUM='A'"
        )
        runtime, reader, detail_calls = synthetic_detail_runtime(
            detail_facts, routing, monkeypatch, NOW
        )
        detail_options.update(goal_orchestration_runtime=runtime, lf_detail_execution=reader)
        capture.update(runtime=runtime, reader=reader, detail_calls=detail_calls)
    tool = TemporaryAttachmentFullTextTool(store=store, scope_resolver=scope_resolver)
    tool_calls = []
    execute = tool.execute

    async def observed_execute(node, context):
        tool_calls.append(node.node_id)
        return await execute(node, context)

    monkeypatch.setattr(tool, "execute", observed_execute)
    executor = PlanExecutor((tool,), clock=lambda: NOW)
    execution = CurrentOrchestrationRuntime(executor, clock=lambda: NOW)
    primary_results = []

    def execution_evidence(runtime_ref):
        return ExecutionEvidenceOrchestrator(
            runtime=execution,
            plan_validator=PlanValidator(
                approved_capabilities={TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID},
                approved_source_bindings={TEMPORARY_ATTACHMENT_SOURCE_ID},
            ),
            evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
            admission_gate=EvidenceAdmissionGate(
                default_admission_policy(
                    policy_snapshot_version=runtime_ref.policy_snapshot_version,
                )
            ),
        )

    class ObservedPrimary(AttachmentFullTextPrimaryRuntime):
        async def run(self, **options):
            result = await super().run(**options)
            primary_results.append(result)
            return result

    primary = ObservedPrimary(
        runtime_data_profile_id="temporary-attachment-profile",
        execution_compiler=AttachmentFullTextExecutionPlanCompiler(
            scope_resolver,
            enabled=True,
            clock=lambda: NOW,
        ),
        execution_evidence_factory=execution_evidence,
        clock=lambda: NOW,
    )
    delivered = []

    class ForbiddenLegacyAdapter:
        def adapt(self, **_options):
            raise AssertionError("native attachment must not enter the legacy adapter")

    events = _collect(
        ChatRequest(message=query, session_id="session-1", workspace_mode="knowledge"),
        query_envelope=envelope,
        route_plan_service=planning,
        attachment_full_text_primary=primary,
        delivery_view_consumer=delivered.append,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        legacy_execution_intent_adapter=ForbiddenLegacyAdapter(),
        **detail_options,
    )
    if capture is not None:
        capture.update(planning=planning, envelope=envelope, clarification=clarification)
    return events, model, planned, tool_calls, primary_results, delivered


def test_single_attachment_chat_uses_one_v2_understanding_and_original_complete_chain(
    tmp_path, monkeypatch
):
    events, model, plans, calls, results, delivered = _chat_case(tmp_path, monkeypatch)
    assert model.calls == [(QUERY, [], True)]
    assert len(plans) == 1 and type(plans[0].plan) is RoutePlan
    assert plans[0].grant is not None and not isinstance(plans[0].grant, AuthorizedScopeGrantV3)
    assert plans[0].multi_goal_handoff is None and plans[0].plan.disposition == "proceed"
    assert len(calls) == len(results) == len(delivered) == 1
    result = results[0]
    assert delivered[0] == result.view_model
    assert result.evidence_bundle_ref.artifact_id.startswith("evidence-bundle-")
    assert result.analysis_artifact_ref.artifact_id.startswith("attachment-full-text-analysis-")
    assert result.delivery_plan_ref.artifact_id.startswith("delivery-plan-")
    assert delivered[0].citations and all(
        citation.source_type == "temporary_attachment" and citation.file_id == REF
        for citation in delivered[0].citations
    )
    assert (
        next(event for event in events if isinstance(event, RouteEvent)).reason
        == "attachment_full_text_primary"
    )
    assert _answer_text(events) == result.compatibility_text
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert isinstance(events[-1], DoneEvent)


def test_other_owner_attachment_chat_denies_before_original_executor(tmp_path, monkeypatch):
    events, model, plans, calls, results, delivered = _chat_case(
        tmp_path, monkeypatch, owner_denied=True
    )
    assert len(model.calls) == len(plans) == 1
    assert plans[0].grant is None or plans[0].grant.scope_outcome == "denied"
    assert not calls and not results and not delivered
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert isinstance(events[-1], DoneEvent)


@pytest.mark.parametrize(
    "question", ["分析附件；查询客户资料。", "总结这份附件，另外查一下那张订单的运单号。"]
)
def test_mixed_attachment_requirement_chat_refuses_without_flattening_or_execution(
    tmp_path, monkeypatch, question
):
    events, model, plans, calls, results, delivered = _chat_case(
        tmp_path, monkeypatch, mixed=True, question=question
    )
    assert len(model.calls) == len(plans) == 1
    assert "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE" in plans[0].reason_codes
    assert plans[0].grant is None and not calls and not results and not delivered
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert isinstance(events[-1], DoneEvent)


@pytest.mark.parametrize("allowed", [False, True])
def test_mixed_summary_delivers_before_waiting_only_for_authorized_logistics(
    tmp_path, monkeypatch, allowed, facts
):
    capture = {}
    query = "总结这份附件，另外查一下那张订单的运单号。"
    events, model, plans, calls, results, delivered = _chat_case(
        tmp_path,
        monkeypatch,
        question=query,
        mixed=True,
        shipment_allowed=allowed,
        capture=capture,
        detail_facts=facts if allowed else None,
    )
    assert len(model.calls) == len(calls) == len(results) == len(delivered) == 1, _answer_text(
        events
    )
    assert results[0].compatibility_text in _answer_text(events)
    assert ("物流明细未获准" in _answer_text(events)) is (not allowed)
    assert ("请补充" in _answer_text(events)) is allowed
    tokens = [
        event.clarification
        for event in events
        if isinstance(event, RouteEvent) and event.clarification
    ]
    assert bool(tokens) is allowed
    if allowed:
        pending = capture["clarification"]._store.find_open(
            actor_id=capture["envelope"].actor_context.actor_id, session_id="session-1", now=NOW
        )
        assert pending.attachment_delivery_hash == delivered[0].content_hash
        assert pending.unresolved_goal_types == ("business.order_shipments",)
        from app.domain.query_routing.pending_state import PendingRouteResume
        from app.tests.test_multi_goal_scope_issuance import _query_context

        planner = capture["planning"]
        env = capture["envelope"]
        fresh = env.model_copy(
            update={
                "query_input": env.query_input.model_copy(
                    update={"raw_query": "订单 RD2025060001"}
                ),
                "request_context": env.request_context.model_copy(
                    update={"request_id": "reply-2", "trace_id": "reply-2"}
                ),
                "requested_resources": RequestedResources(selection_mode="auto"),
                "workspace_preference": "auto",
            }
        )
        _, _, packet = _query_context((("订单 RD2025060001", "business.order_shipments"),))
        packet = packet.model_copy(
            update={
                "envelope": packet.envelope.model_copy(
                    update={
                        "request_id": "reply-2",
                        "session_id": "session-1",
                        "release_id": fresh.runtime_snapshot.release_id,
                    }
                )
            }
        )
        recovery = capture["clarification"].pending_task(
            envelope=fresh, goal_registry=planner._goal_routing._goal_registry, now=NOW
        )
        assert recovery.status == "awaiting_input"
        recovered = capture["clarification"].recover_pending_task(
            envelope=fresh,
            goal_registry=planner._goal_routing._goal_registry,
            pending_state_id=pending.pending_state_id,
            expected_revision=recovery.task.revision,
            now=NOW,
        )
        resume = PendingRouteResume(
            pending_route_state_id=pending.pending_state_id, resume_token=recovered.resume_token
        )
        assert (
            planner.prepare_subject_reply(
                envelope=fresh, continuation=resume, query_rewriter=None
            ).history_scope
            == "none"
        )
        continued = planner.plan(packet=packet, envelope=fresh, continuation=resume)
        assert continued.multi_goal_handoff is not None, (
            continued.status,
            continued.reason_codes,
            continued.clarification,
        )
        assert [g.goal_type for g in continued.multi_goal_handoff.route.goals] == [
            "business.order_shipments"
        ]
        assert not continued.multi_goal_handoff.grant.attachment_refs
        resumed = run_planned(
            continued, planner, fresh, packet, capture["runtime"], capture["reader"]
        )
        assert "WB01" in _answer_text(resumed) and len(capture["detail_calls"]) == 1, _answer_text(
            resumed
        )
        assert planner.plan(packet=packet, envelope=fresh, continuation=resume).status == "failed"
        assert len(model.calls) == len(results) == 1


def test_mixed_known_orders_show_each_order_without_reasking(tmp_path, monkeypatch, facts):
    capture = {}
    events, _, _, reads, _, views = _chat_case(
        tmp_path,
        monkeypatch,
        question="总结这份附件，另外查订单 RD2025060001 和 RD2025060002 的关联运单。",
        mixed=True,
        shipment_allowed=True,
        capture=capture,
        detail_facts=facts,
    )
    assert len(views) == len(reads) == len(capture["detail_calls"]) == 1, _answer_text(events)
    assert all(
        term in _answer_text(events)
        for term in ("WB01", "WB02", "RD2025060002", "本次可见范围内无匹配")
    ), _answer_text(events)
    assert not any(e.clarification for e in events if isinstance(e, RouteEvent))


@pytest.mark.parametrize("changed", ["actor", "session", "attachment", "rollback"])
def test_pending_mixed_request_cannot_resume_with_changed_scope(tmp_path, monkeypatch, changed):
    from app.domain.query_routing.pending_state import PendingRouteResume
    from app.tests.test_multi_goal_scope_issuance import _query_context

    capture = {}
    events, _, _, _, _, _ = _chat_case(
        tmp_path,
        monkeypatch,
        question="总结这份附件，另外查一下那张订单的运单号。",
        mixed=True,
        shipment_allowed=True,
        capture=capture,
    )
    token = next(e.clarification for e in events if isinstance(e, RouteEvent) and e.clarification)
    env = capture["envelope"]
    fresh = env.model_copy(
        update={
            "query_input": env.query_input.model_copy(update={"raw_query": "订单 RD2025060001"}),
            "request_context": env.request_context.model_copy(
                update={"request_id": "reply-2", "trace_id": "reply-2"}
            ),
            "requested_resources": RequestedResources(selection_mode="auto"),
        }
    )
    planner = capture["planning"]
    if changed == "actor":
        fresh = fresh.model_copy(
            update={
                "actor_context": fresh.actor_context.model_copy(update={"actor_id": "other-user"})
            }
        )
    elif changed == "session":
        fresh = fresh.model_copy(
            update={
                "conversation_context": fresh.conversation_context.model_copy(
                    update={"conversation_session_id": "other-session"}
                )
            }
        )
    elif changed == "attachment":
        fresh = fresh.model_copy(update={"requested_resources": env.requested_resources})
    else:
        planner._goal_routing.attachment_shipment_continuation_enabled = False
    _, _, packet = _query_context((("订单 RD2025060001", "business.order_shipments"),))
    resume = PendingRouteResume(
        pending_route_state_id=token.pending_route_state_id, resume_token=token.resume_token
    )
    result = planner.plan(packet=packet, envelope=fresh, continuation=resume)
    assert result.status == "failed" and result.multi_goal_handoff is None


def test_malformed_v2_understanding_is_routing_unavailable_without_permission_misreport(
    tmp_path, monkeypatch
):
    events, model, plans, calls, results, delivered = _chat_case(
        tmp_path, monkeypatch, malformed=True
    )
    assert len(model.calls) == len(plans) == 1
    assert plans[0].grant is None and not calls and not results and not delivered
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.terminal_stage == "routing"
    assert route.flags["execution_skipped"] is True
    assert "权限" not in _answer_text(events) and "授权" not in _answer_text(events)
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert isinstance(events[-1], DoneEvent)
