"""V3 orders retain the current QueryCatalog and original database control plane."""

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from threading import BoundedSemaphore
from types import SimpleNamespace

import pytest
import yaml

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.access.database_query_access import DatabaseQueryAccessDenied
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.data_services.db_service import DbService
from app.application.execution.goal_business_lookup_tool import GoalBusinessLookupTool
from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.access.goal_database_query_access import GoalDatabaseQueryAccessFactory
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.execution.multi_goal_execution_plan_compiler import (
    MultiGoalExecutionPlanCompiler,
)
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanService
from app.core.app_config import DatabaseSlotConfig
from app.core.config import FeatureFlags
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.domain.agent_run.goal_execution_plan import GoalNodeScopeBindingV1
from app.domain.agent_run.goal_continuation import (
    CompletedGoalRecordV1,
    GoalContinuationCheckpointV1,
    GoalContinuationRefV1,
    GoalExecutionBatchV2,
    continuation_authority_hash,
)
from app.application.conversation.goal_continuation_service import (
    capture_completed_goals,
    goal_semantics_hash,
)
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resolver import DeterministicResolver
from app.domain.db.catalog import build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_registry_provider import source_binding_version
from app.domain.observability.sink import NullSink
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_database_query_access import access_fixture, NOW
from app.tests.test_db_catalog_policy import _config_with_catalog, _order_catalog_item
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests.test_multi_goal_slot_isolation import _REGISTRY as _SLOT_REGISTRY
from app.tests.test_route_plan_cutover import (
    _enable_shared_context,
    _collect,
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
)
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent
from app.tests._configuration_surface_fixtures import configuration_surface_path


_REGISTRY = GoalRegistry(
    registry_version="orders-with-report",
    goals=(
        *_SLOT_REGISTRY.goals,
        GoalDefinition(goal_type="delivery.report_request", domain="business"),
    ),
)


def _case(
    *,
    enabled=True,
    two_orders=False,
    include_report=False,
    service=None,
    report_count=1,
    actor_context=None,
    access_factory=None,
    now=None,
    range_query=None,
    range_enabled=True,
):
    at = now or NOW
    if access_factory is None:
        old, state, factory = access_fixture()
        actor_context = actor_context or old.envelope.actor_context
    else:
        assert actor_context is not None
        state, factory = SimpleNamespace(now=at), access_factory
    parts = tuple(
        (query, "business.order.lookup")
        for query in (
            ("订单 RD0792504250068 详情", "订单 RD87654321 详情")
            if two_orders
            else (range_query or "订单 RD0792504250068 详情",)
        )
    )
    candidate, envelope, packet = _query_context(
        parts
        + tuple(
            (
                "将前述订单结果生成报告" + (str(index) if report_count > 1 else ""),
                "delivery.report_request",
            )
            for index in range(1, report_count + 1)
        )
        if include_report
        else parts,
    )
    if include_report:
        dependency_ids = tuple(
            goal.candidate_id
            for goal in candidate.goal_candidates
            if goal.goal_type != "delivery.report_request"
        )
        candidate = candidate.model_copy(
            update={
                "goal_candidates": tuple(
                    goal.model_copy(
                        update={
                            "output_intent": "report",
                            "depends_on_candidate_ids": dependency_ids,
                        }
                    )
                    if goal.goal_type == "delivery.report_request"
                    else goal
                    for goal in candidate.goal_candidates
                )
            }
        )
        envelope = envelope.model_copy(
            update={
                "delivery_preference": envelope.delivery_preference.model_copy(
                    update={"mode": "report"}
                )
            }
        )
    registry = AgentRunRegistry.model_validate(
        {
            "roles": {
                "viewer": {
                    "capabilities": [
                        "business_lookup",
                        *(["report_generation"] if include_report else []),
                    ]
                }
            },
            "sources": [
                {
                    "source_id": "sales_db",
                    "source_type": "analytics",
                    "status": "enabled",
                    "capabilities": ["governed_database_lookup"],
                }
            ],
        }
    )
    envelope = envelope.model_copy(
        update={
            "actor_context": actor_context,
            "runtime_snapshot": envelope.runtime_snapshot.model_copy(
                update={
                    "source_binding_version": source_binding_version(registry),
                }
            ),
        }
    )
    resolved = DeterministicResolver(
        reference_date=at.date(), record_range_lookup_enabled=bool(range_query)
    ).resolve_goals(candidate, packet, goal_registry=_REGISTRY)
    ids = {item.candidate_id: f"goal:{item.ordinal}" for item in candidate.goal_candidates}
    grant = AuthorizedScopeService(
        registry,
        record_query_source_bindings={"sales_order": "sales_db", "order_by_brand": "sales_db"},
        governed_order_range_lookup_enabled=bool(range_query) and range_enabled,
        upper_grant_decorator=lambda _envelope, upper, _at: upper.model_copy(
            update={
                "authorization_mode": "enforce",
                "authorization_revision": actor_context.authorization_revision,
            }
        ),
    ).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        goal_registry=_REGISTRY,
        grant_id="grant:orders",
        issued_at=at,
    )
    validator = RoutePlanValidator(_REGISTRY)
    route = RoutePlanService(
        goal_routing=SimpleNamespace(_record_range_lookup_enabled=True) if range_query else None,
        validator=validator,
        clarification=None,
        pending_enabled=False,
        clock=lambda: at,
    ).compose_v3(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        goal_registry=_REGISTRY,
        grant=grant,
    )
    handoff = MultiGoalRouteHandoffV1(route, grant, envelope, packet, resolved, ids)
    factory.catalog = build_query_catalog(
        _config_with_catalog(_order_catalog_item(roles=["viewer"]))
    )
    if range_query:
        from app.domain.db.order_range_catalog import with_order_range_catalog

        factory.catalog = with_order_range_catalog(
            factory.catalog, source_profile="or-ep-operational.v1", enabled=True
        )
    provider = SimpleNamespace(snapshot=lambda _context: state.registry)
    state.registry = registry
    databases = {
        "sales_db": DatabaseSlotConfig(
            enabled=True,
            driver="oracle+oracledb",
            user="synthetic-user",
            dsn="synthetic-dsn",
        )
    }
    goal_factory = GoalDatabaseQueryAccessFactory(
        factory,
        registry=provider,
        databases=databases,
        range_profile_version=envelope.runtime_snapshot.data_profile_version
        if range_query and range_enabled
        else None,
    )
    sink = RecordingAuditSink()
    service = service or DbService(
        InMemorySqlExecutor(
            {
                ("sales_order", "RD0792504250068"): [["RD0792504250068"]],
                ("sales_order", "RD87654321"): [["RD87654321"]],
            }
        ),
        catalog=factory.catalog,
        observability_sink=sink,
    )
    from app.application.execution.goal_business_lookup_tool import GoalOrderRangeLookupTool

    tool = (GoalOrderRangeLookupTool if range_query else GoalBusinessLookupTool)(
        service, access_factory=goal_factory, query_slots=BoundedSemaphore(2)
    )
    compiler = MultiGoalExecutionPlanCompiler(
        resolver=GoalExecutionResolver(
            validator,
            clock=lambda: at,
            multi_goal_order_lookup_enabled=enabled,
            record_range_lookup_enabled=bool(range_query),
            governed_order_range_lookup_enabled=bool(range_query) and range_enabled,
        ),
        validator=MultiGoalRoutePlanValidator(
            _REGISTRY, record_range_lookup_enabled=bool(range_query)
        ),
        goal_tools=(tool,),
    )
    compilation = compiler.compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    context = GoalToolExecutionContext(compilation, route, grant) if compilation.plan else None
    return handoff, context, tool, state, sink, compilation


def test_order_switch_off_keeps_the_goal_unavailable_and_does_not_bind_database():
    _, context, tool, _, _, compilation = _case(enabled=False)
    assert context is None and compilation.plan is None
    assert compilation.decisions[0].disposition == "unavailable"
    assert tool._accesses == {}


@pytest.mark.anyio
async def test_two_order_nodes_use_original_executor_and_isolate_their_bound_parameters():
    handoff, context, tool, _, sink, _ = _case(two_orders=True)
    binding = await tool.bind_request(context, handoff)
    executor = PlanExecutor(
        (), goal_tools=(binding.tool,), goal_execution_enabled=True, clock=lambda: NOW
    )
    batch = await executor.execute_goals(context=context)
    assert batch.disposition == "ok"
    assert [result.typed_payload.records[0].values["ORDERNUM"] for result in batch.results] == [
        "RD0792504250068",
        "RD87654321",
    ]
    assert all(result.source_versions["catalog_hash"] for result in batch.results)
    assert len(sink.records) == 2 and all(record.outcome == "ok" for record in sink.records)


@pytest.mark.parametrize("change", ["session", "revision", "source", "catalog", "config", "expiry"])
def test_current_goal_database_access_rejects_changed_authority(change):
    handoff, context, tool, state, _, _ = _case()
    access = tool._factory.bind(
        context=context, handoff=handoff, node=context.compilation.plan.nodes[0]
    )
    if change == "session":
        state.session.revoked_at = NOW
    elif change == "revision":
        state.formal.authorization_revision += 1
    elif change == "source":
        state.databases = ()
    elif change == "catalog":
        catalog = tool._factory.access_factory.catalog
        catalog._items[0] = replace(catalog._items[0], max_rows=2)
    elif change == "config":
        tool._factory.databases["sales_db"].readonly = False
    else:
        state.now = context.grant.expires_at + timedelta(seconds=1)
    with pytest.raises(DatabaseQueryAccessDenied):
        access.revalidate()


@pytest.mark.anyio
async def test_scope_revocation_during_sql_never_returns_rows():
    handoff, context, tool, state, sink, _ = _case()

    class RevokingExecutor:
        def execute(self, query):
            assert query.params == ("RD0792504250068",)
            state.databases = ()
            return [{"ORDERNUM": "RD0792504250068"}]

    tool._service._executor = RevokingExecutor()
    binding = await tool.bind_request(context, handoff)
    response = await binding.tool.execute_goal(
        context.for_node(context.compilation.plan.nodes[0], at=NOW),
        {},
        ExecutionCancellation(),
    )
    assert response.status == "denied" and response.typed_payload is None
    assert sink.records[-1].outcome == "denied"


@pytest.mark.anyio
@pytest.mark.parametrize("fault", ["concurrency", "audit", "timeout"])
async def test_original_executor_keeps_order_adapter_failures_explicit_and_fact_free(fault):
    handoff, context, tool, _, _, _ = _case()
    if fault == "audit":
        tool._service._observability_sink = NullSink()
    elif fault == "timeout":

        def provider_timeout(*_args, **_kwargs):
            raise TimeoutError()

        tool._service = SimpleNamespace(query=provider_timeout)
    else:
        assert tool._slots.acquire(blocking=False) and tool._slots.acquire(blocking=False)
    try:
        binding = await tool.bind_request(context, handoff)
        batch = await PlanExecutor(
            (), goal_tools=(binding.tool,), goal_execution_enabled=True, clock=lambda: NOW
        ).execute_goals(context)
    finally:
        if fault == "concurrency":
            tool._slots.release()
            tool._slots.release()
    result = batch.results[0]
    assert result.typed_payload is None and result.status == (
        "timeout" if fault == "timeout" else "failed"
    )
    assert (
        result.error_code
        == {
            "concurrency": "DATABASE_CONCURRENCY_LIMIT",
            "audit": "AUDIT_PERSISTENCE_UNAVAILABLE",
            "timeout": "TOOL_TIMEOUT",
        }[fault]
    )
    with pytest.raises(ValueError, match="GOAL_BUSINESS_NO_ADMISSIBLE_RESULTS"):
        build_goal_business_evidence(
            handoff, context.compilation, batch, tool._factory, assessed_at=NOW
        )


def test_order_switch_is_default_off_synchronized_and_requires_governed_access(monkeypatch):
    monkeypatch.delenv("FF_V2_MULTI_GOAL_ORDER_LOOKUP_V1", raising=False)
    assert FeatureFlags(_env_file=None).multi_goal_order_lookup_v1 is False
    root = Path(__file__).resolve().parents[4]
    for filename, value in ((".env", "true"), (".env.example", "false")):
        lines = (
            (configuration_surface_path(root, filename)).read_text(encoding="utf-8").splitlines()
        )
        index = lines.index(f"FF_V2_MULTI_GOAL_ORDER_LOOKUP_V1={value}")
        assert lines[index - 1].startswith("#") and "关闭" in lines[index - 1]
    for filename, value in (("application.local.yaml", True), ("application.example.yaml", False)):
        values = yaml.safe_load(
            (configuration_surface_path(root, str(Path("apps/api/config") / filename))).read_text(
                encoding="utf-8"
            )
        )
        assert values["feature_flags"]["multi_goal_order_lookup_v1"] is value
    with pytest.raises(ValueError, match="FF_V2_MULTI_GOAL_ORDER_LOOKUP_V1 requires"):
        FeatureFlags(_env_file=None, multi_goal_order_lookup_v1=True)
    enabled = FeatureFlags(
        _env_file=None,
        multi_goal_order_lookup_v1=True,
        multi_goal_execution_v1=True,
        governed_record_lookup_v1=True,
        enterprise_resource_authorization_v1=True,
        resource_authorization_v2=True,
        resource_authorization_runtime_mode="enforce",
        enterprise_identity_rbac_v1=True,
        query_envelope_v1=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
        route_plan_v1=True,
        pending_route_state=True,
        knowledge_base_snapshot_pinning=True,
        multi_goal_route_entry_v1=True,
        goal_execution_resolution_v1=True,
        analysis_directive_v1=True,
        delivery_view_model_v1=True,
    )
    assert enabled.multi_goal_order_lookup_v1 is True


def test_catalog_role_allowlist_is_still_required_with_formal_business_capability():
    handoff, context, tool, _, _, _ = _case()
    catalog = tool._factory.access_factory.catalog
    catalog._items[0] = replace(catalog._items[0], roles=("admin",))
    with pytest.raises(DatabaseQueryAccessDenied):
        tool._factory.bind(context=context, handoff=handoff, node=context.compilation.plan.nodes[0])


def test_context_or_order_node_cannot_be_swapped_after_binding():
    handoff, context, tool, _, _, _ = _case(two_orders=True)
    access = tool._factory.bind(
        context=context, handoff=handoff, node=context.compilation.plan.nodes[0]
    )
    with pytest.raises(DatabaseQueryAccessDenied):
        replace(
            access, node=access.node.model_copy(update={"inputs": {"query": "订单 RD99999999"}})
        ).revalidate()
    with pytest.raises(DatabaseQueryAccessDenied):
        replace(access, catalog_hash=canonical_sha256("other-catalog")).revalidate()


@pytest.mark.anyio
async def test_governed_order_records_complete_evidence_analysis_and_delivery():
    handoff, context, tool, state, _, _ = _case(two_orders=True)
    binding = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(binding.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    evidence = build_goal_business_evidence(
        handoff,
        context.compilation,
        batch,
        tool._factory,
        assessed_at=NOW,
    )
    analysis = analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=NOW)
    projection = project_goal_business(analysis, handoff.grant, projected_at=NOW)
    assert "RD0792504250068" in projection.text and "RD87654321" in projection.text
    assert len(projection.citations) == 2
    assert "【1】" in projection.text and "【2】" in projection.text
    assert "db:goal:" not in projection.text
    assert projection.citations[0].citation_id != projection.citations[1].citation_id
    assert all(citation.source_type == "db_row" for citation in projection.citations)
    assert evidence.entries[0].evidence_ids != evidence.entries[1].evidence_ids
    state.databases = ()
    with pytest.raises(DatabaseQueryAccessDenied):
        build_goal_business_evidence(
            handoff, context.compilation, batch, tool._factory, assessed_at=NOW
        )


@pytest.mark.anyio
async def test_evidence_rejects_policy_overflow_or_unmasked_sensitive_fields():
    handoff, context, tool, _, _, _ = _case()
    catalog = tool._factory.access_factory.catalog
    catalog._items[0] = replace(catalog._items[0], sensitive_fields=("ORDERNUM",))
    binding = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(binding.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    result = batch.results[0]
    assert result.typed_payload.records[0].values["ORDERNUM"] == "***"
    evidence = build_goal_business_evidence(
        handoff, context.compilation, batch, tool._factory, assessed_at=NOW
    )
    assert "RD0792504250068" not in evidence.entries[0].citations[0].preview_text
    for overflow in (False, True):
        record = result.typed_payload.records[0].model_copy(
            update={
                "values": {"ORDERNUM": "***" if overflow else "RD0792504250068"},
            }
        )
        records = (
            (record, record.model_copy(update={"record_id": "forged-row-2"}))
            if overflow
            else (record,)
        )
        payload = result.typed_payload.model_copy(update={"records": records})
        changed = result.model_dump(exclude={"content_hash"})
        changed["typed_payload"] = payload
        changed_result = GoalToolResultV1.build(
            **{key: value for key, value in changed.items() if key != "schema_version"}
        )
        changed_batch = batch.model_dump(exclude={"content_hash", "schema_version", "disposition"})
        changed_batch["results"] = (changed_result,)
        with pytest.raises(ValueError, match="GOAL_BUSINESS_RESULT_POLICY_MISMATCH"):
            build_goal_business_evidence(
                handoff,
                context.compilation,
                GoalExecutionBatchV1.build(**changed_batch),
                tool._factory,
                assessed_at=NOW,
            )


@pytest.mark.anyio
async def test_empty_query_result_has_no_factual_rows_or_citations():
    handoff, context, tool, _, _, _ = _case()
    tool._service._executor = InMemorySqlExecutor({})
    binding = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(binding.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    evidence = build_goal_business_evidence(
        handoff, context.compilation, batch, tool._factory, assessed_at=NOW
    )
    projection = project_goal_business(
        analyze_goal_business(
            evidence,
            handoff.route,
            handoff.grant,
            analyzed_at=NOW,
        ),
        handoff.grant,
        projected_at=NOW,
    )
    assert projection.analysis.entries[0].outcome == "empty" and projection.citations == ()
    assert "本次授权查询范围内没有匹配记录" in projection.text
    assert "ORDERNUM：" not in projection.text and "【" not in projection.text


@pytest.mark.anyio
@pytest.mark.parametrize("missing", [("采购单价", "采购总额"), ("成交方式", "计量单位")])
async def test_requested_missing_fields_survive_verified_business_delivery(monkeypatch, missing):
    handoff, context, tool, _, _, _ = _case()
    query = tool._service.query

    def request_fields(*args, **kwargs):
        return query(*args, **kwargs, requested_fields=list(missing))

    monkeypatch.setattr(tool._service, "query", request_fields)
    binding = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(binding.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    evidence = build_goal_business_evidence(
        handoff, context.compilation, batch, tool._factory, assessed_at=NOW
    )
    projection = project_goal_business(
        analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=NOW),
        handoff.grant,
        projected_at=NOW,
    )
    assert projection.analysis.entries[0].payload.missing_fields == missing
    assert "缺少所需字段" in projection.text
    assert all(field in projection.text for field in missing)
    assert len(projection.citations) == 1 and "RD0792504250068" in projection.text


@pytest.mark.anyio
async def test_same_request_replay_revalidates_source_without_executing_orders_again():
    handoff, _, tool, state, sink, _ = _case(two_orders=True)
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(_REGISTRY), clock=lambda: NOW, multi_goal_order_lookup_enabled=True
        ),
        goal_validator=MultiGoalRoutePlanValidator(_REGISTRY),
        clock=lambda: NOW,
    )
    first = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    second = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert first.batch == second.batch and len(sink.records) == 2
    state.session.revoked_at = NOW
    with pytest.raises(ExecutionScopeViolation):
        await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)


@pytest.mark.anyio
async def test_order_rows_are_not_checkpointed_and_old_checkpoints_trigger_current_lookup():
    handoff, context, tool, _, sink, _ = _case()
    binding = await tool.bind_request(context, handoff)
    executor = PlanExecutor(
        (), goal_tools=(binding.tool,), goal_execution_enabled=True, clock=lambda: NOW
    )
    batch = await executor.execute_goals(context)
    pending = SimpleNamespace(
        current_request_id=context.request_id,
        actor_id=context.grant.actor_id,
        route_plan_id=context.route.route_plan_id,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        expires_at=NOW + timedelta(minutes=1),
    )
    assert capture_completed_goals(context, batch, pending=pending, now=NOW) is None
    result = batch.results[0]
    original_scope = context.scope_for(result.node_id)
    scope = GoalNodeScopeBindingV1.build(
        **{
            **original_scope.model_dump(exclude={"content_hash", "goal_grant"}),
            "goal_grant": original_scope.goal_grant,
            "request_id": "previous-request",
            "parent_grant_hash": "a" * 64,
        }
    )
    payload = result.typed_payload.model_copy(
        update={
            "records": (
                result.typed_payload.records[0].model_copy(
                    update={"values": {"ORDERNUM": "previous-marker"}}
                ),
            )
        }
    )
    old = GoalToolResultV1.build(
        **{
            **result.model_dump(exclude={"content_hash"}),
            "request_id": "previous-request",
            "parent_grant_hash": "a" * 64,
            "node_scope_hash": scope.content_hash,
            "typed_payload": payload,
        }
    )
    checkpoint = GoalContinuationCheckpointV1.build(
        checkpoint_id="checkpoint:legacy-order",
        original_request_id="previous-request",
        route_plan_id=context.route.route_plan_id,
        actor_id=context.grant.actor_id,
        conversation_session_id="session-1",
        authority_hash=continuation_authority_hash(context.grant),
        records=(
            CompletedGoalRecordV1(
                scope=scope,
                result=old,
                goal_semantics_hash=goal_semantics_hash(context, result.goal_id),
            ),
        ),
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=1),
    )
    current = await executor.execute_goals(
        context,
        continuation=checkpoint,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        current_source_versions={result.goal_id: result.source_versions},
    )
    assert current.used_calls == 1 and len(sink.records) == 2
    assert current.schema_version == "goal-execution-batch.v1"
    assert current.results[0].typed_payload.records[0].values["ORDERNUM"] == "RD0792504250068"


@pytest.mark.anyio
@pytest.mark.parametrize("copied_success", [False, True])
async def test_v2_evidence_admits_current_orders_and_refuses_copied_success(copied_success):
    handoff, context, tool, _, _, _ = _case(two_orders=True)
    binding = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(binding.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    continued = _continued_order_batch(batch, copied_success=copied_success)
    if copied_success:
        with pytest.raises(ValueError, match="GOAL_BUSINESS_STALE_RESULT_REFUSED"):
            build_goal_business_evidence(
                handoff, context.compilation, continued, tool._factory, assessed_at=NOW
            )
    else:
        evidence = build_goal_business_evidence(
            handoff,
            context.compilation,
            continued,
            tool._factory,
            assessed_at=NOW,
        )
        assert (
            len(evidence.entries) == 1 and evidence.entries[0].goal_id == batch.results[0].goal_id
        )


def _continued_order_batch(batch, *, copied_success):
    result = batch.results[1]
    if not copied_success:
        result = GoalToolResultV1.build(
            **{
                **result.model_dump(exclude={"content_hash", "schema_version"}),
                "status": "failed",
                "typed_payload": None,
                "error_code": "GOAL_CONTINUATION_RESULT_UNAVAILABLE",
            }
        )
    receipt = GoalContinuationRefV1(
        checkpoint_id="checkpoint:legacy-order",
        checkpoint_hash="b" * 64,
        goal_id=result.goal_id,
        original_request_id="previous-request",
        original_result_hash="c" * 64,
        original_grant_hash="d" * 64,
        current_result_hash=result.content_hash,
        outcome="reused" if copied_success else "unavailable",
    )
    return GoalExecutionBatchV2.build(
        **{
            **batch.model_dump(exclude={"content_hash", "schema_version", "disposition"}),
            "results": (batch.results[0], result),
            "continuation_refs": (receipt,),
        }
    )


@pytest.mark.parametrize("enabled", [False, True])
def test_order_chat_handoff_delivers_canonical_citations_or_skips_disabled_queries(
    monkeypatch, enabled
):
    _enable_shared_context(monkeypatch)
    handoff, _, tool, _, sink, _ = _case(enabled=enabled, two_orders=True)

    class FixtureDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is not None else NOW.replace(tzinfo=None)

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", FixtureDateTime)

    class GoalRouteService(_FixedRoutePlanService):
        def terminate_multi_goal_handoff(self, _handoff):
            return None

    runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(_REGISTRY),
            clock=lambda: NOW,
            multi_goal_order_lookup_enabled=enabled,
        ),
        goal_validator=MultiGoalRoutePlanValidator(_REGISTRY),
        clock=lambda: NOW,
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=GoalRouteService(
            RoutePlanningResult(
                status="planned",
                authorization_outcome="full",
                multi_goal_handoff=handoff,
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_database_query_access_factory=tool._factory,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    answer = _answer_text(events)
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    if not enabled:
        assert not sink.records and not citations.items
        assert "当前没有已批准的执行能力" in answer
        return
    assert len(sink.records) == 2 and len(citations.items) == 2
    assert "RD0792504250068" in answer and "RD87654321" in answer
    assert "【1】" in answer and "【2】" in answer
    assert all(item.source_type == "db_row" for item in citations.items)


@pytest.mark.parametrize("copied_success", [False, True])
def test_v2_order_chat_delivers_new_execution_and_refuses_old_success(monkeypatch, copied_success):
    _enable_shared_context(monkeypatch)
    handoff, _, tool, _, sink, _ = _case(two_orders=True)

    class FixtureDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is not None else NOW.replace(tzinfo=None)

    class GoalRouteService(_FixedRoutePlanService):
        def terminate_multi_goal_handoff(self, _handoff):
            return None

    class ContinuationOutcomeRuntime(CurrentOrchestrationRuntime):
        async def execute_goal_handoff(self, handoff, **options):
            outcome = await super().execute_goal_handoff(handoff, **options)
            # The second result is a synthetic old receipt; the first remains
            # the exact newly executed result. This tests the chat ingress.
            return replace(
                outcome,
                batch=_continued_order_batch(
                    outcome.batch,
                    copied_success=copied_success,
                ),
            )

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", FixtureDateTime)
    runtime = ContinuationOutcomeRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(_REGISTRY), clock=lambda: NOW, multi_goal_order_lookup_enabled=True
        ),
        goal_validator=MultiGoalRoutePlanValidator(_REGISTRY),
        clock=lambda: NOW,
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=GoalRouteService(
            RoutePlanningResult(
                status="planned",
                authorization_outcome="full",
                multi_goal_handoff=handoff,
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_database_query_access_factory=tool._factory,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    answer = _answer_text(events)
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    # Order numbers may also occur in goal headings, which are not result rows.
    delivered_orders = [
        line.partition("：")[2] for line in answer.splitlines() if line.startswith("- ORDERNUM：")
    ]
    assert len(sink.records) == 2
    if copied_success:
        assert not citations.items and not delivered_orders
    else:
        assert len(citations.items) == 1 and citations.items[0].source_type == "db_row"
        assert delivered_orders == ["RD0792504250068"]
        assert citations.items[0].preview_text == "ORDERNUM=RD0792504250068"
        assert "来源：【1】" in answer and "【2】" not in answer
