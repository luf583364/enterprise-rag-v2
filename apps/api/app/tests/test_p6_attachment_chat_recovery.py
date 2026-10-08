"""Formal QR and original attachment five-layer chain; synthetic stored bytes only."""

from types import SimpleNamespace

from app.application.attachment_full_text_primary_runtime import AttachmentFullTextPrimaryRuntime
from app.application.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.evidence_assembler import EvidenceAssembler
from app.application.execution_evidence_orchestrator import ExecutionEvidenceOrchestrator
from app.application.plan_executor import PlanExecutor
from app.application.route_plan_service import RoutePlanService
from app.application.temporary_attachment_execution_plan_compiler import (
    AttachmentFullTextExecutionPlanCompiler,
)
from app.application.temporary_attachment_full_text_tool import TemporaryAttachmentFullTextTool
from app.application.temporary_attachment_scope_resolver import TemporaryAttachmentScopeResolver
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
from app.tests.test_p6_attachment_single_goal_recovery import REF, QUERY, _Model, _candidate
from app.tests.test_route_plan_cutover import (
    _collect,
    _enable_shared_context,
    _ForbiddenTool,
    _answer_text,
)


def _chat_case(tmp_path, monkeypatch, *, owner_denied=False, mixed=False, malformed=False):
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                chat_attachment_full_text_analysis_v1=True, sales_logistics_analytics_v1=False
            ),
        ),
    )
    query = "分析附件；查询客户资料。" if mixed else QUERY
    candidate = _candidate(query)
    if mixed:
        candidate["goal_candidates"][0].update(
            requirement_span={"start": 0, "end": 5},
            standalone_query=query[:5],
        )
        candidate["unmapped_requirements"] = [
            {
                "candidate_id": "other-purpose",
                "ordinal": 2,
                "requirement_span": {"start": 5, "end": len(query)},
                "safe_reason_code": "CAPABILITY_NOT_AVAILABLE",
            }
        ]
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
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        multi_goal_route_entry_enabled=True,
        analysis_directive_enabled=True,
        multi_goal_execution_enabled=True,
    )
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
    )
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


def test_mixed_attachment_requirement_chat_refuses_without_flattening_or_execution(
    tmp_path, monkeypatch
):
    events, model, plans, calls, results, delivered = _chat_case(tmp_path, monkeypatch, mixed=True)
    assert len(model.calls) == len(plans) == 1
    assert "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE" in plans[0].reason_codes
    assert plans[0].grant is None and not calls and not results and not delivered
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert isinstance(events[-1], DoneEvent)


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
