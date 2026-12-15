"""The registered range tool uses the existing scheduler, SQL authority and five layers."""

from dataclasses import replace

import pytest

from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_result import OrderRangeRecordsPayloadV1
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.domain.db.order_range_catalog import with_order_range_catalog, RANGE_COLUMNS
from app.domain.db.order_range_query import OrderRangeQueryV1
from app.domain.db.sql_builder import require_catalog_compiled_query
from app.tests.test_goal_database_query_access import _case, NOW


def _rows(product="A12"):
    return [
        ["order:1", "2025-07-01", 500, "line:1", product, "id:1", "code:1", "sku:1", 2, 10, 0, 3],
        ["order:1", "2025-07-01", 500, "line:2", product, "id:1", "code:1", "sku:2", 3, 11, 0, 3],
        ["order:2", "2025-07-31", 900, "line:3", product, "id:2", "code:2", "sku:3", 4, 12, 0, 3],
    ]


def _range_case(product="A12", *, enabled=True, rows=None):
    query = f"查询牌号 {product} 2025年7月的订单，输出数量、销售单价、销售总额、成交方式、采购单价、采购总额、交期。"
    case = _case(range_query=query, enabled=enabled)
    handoff, context, tool, state, sink, compilation = case
    state.queries = []

    class Executor:
        def execute(self, compiled, *, cancellation_token=None):
            require_catalog_compiled_query(compiled, tool._factory.access_factory.catalog)
            state.queries.append(compiled)
            return _rows(product) if rows is None else rows

    tool._service._executor = Executor()
    return case


async def _execute(case):
    handoff, context, tool, *_ = case
    bound = await tool.bind_request(context, handoff)
    return await PlanExecutor(
        (), goal_tools=(bound.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)


@pytest.mark.anyio
@pytest.mark.parametrize("product", ["A12", "B88"])
async def test_range_query_reaches_sql_and_delivers_two_grains(product):
    case = _range_case(product)
    handoff, context, tool, state, sink, _ = case
    batch = await _execute(case)
    assert batch.disposition == "ok", batch
    assert state.queries[0].params == (product, "2025-07-01", "2025-08-01")
    assert tuple(state.queries[0].columns) == RANGE_COLUMNS
    payload = batch.results[0].typed_payload
    assert isinstance(payload, OrderRangeRecordsPayloadV1)
    assert len(payload.headers.records) == 2 and len(payload.items.records) == 3
    assert payload.missing_fields == (
        "deal_mode",
        "purchase_price",
        "purchase_total",
        "delivery_date",
    )
    evidence = build_goal_business_evidence(
        handoff, context.compilation, batch, tool._factory, assessed_at=NOW
    )
    analysis = analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=NOW)
    delivery = project_goal_business(analysis, handoff.grant, projected_at=NOW)
    assert delivery.schema_version == "goal-business-delivery-projection.v2"
    assert delivery.text.count("销售订单总额：500") == 1
    assert "采购总额" in delivery.text and "缺少" in delivery.text
    assert "包含该订单其它商品" in delivery.text
    assert len(delivery.citations) == 5
    assert "sale_count" not in delivery.citations[0].preview_text
    assert "order_total" not in delivery.citations[2].preview_text
    assert sink.records[-1].outcome == "ok"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "fault",
    [
        "date",
        "orphan",
        "duplicate",
        "parent_conflict",
        "budget",
        "incomplete",
        "product",
        "outside",
    ],
)
async def test_range_invalid_or_incomplete_rows_never_become_an_answer(fault):
    rows = _rows()
    if fault == "date":
        rows[0][1] = None
    elif fault == "orphan":
        rows[0][-2] = 1
    elif fault == "duplicate":
        rows[1][3] = rows[0][3]
    elif fault == "parent_conflict":
        rows[1][2] = 501
    elif fault == "budget":
        for row in rows:
            row[-1] = 101
    elif fault == "incomplete":
        rows.pop()
    elif fault == "product":
        rows[0][4] = "OTHER"
    else:
        rows[0][1] = "2025-08-01"
    case = _range_case(rows=rows)
    batch = await _execute(case)
    assert batch.results[0].status == "failed"
    assert batch.results[0].typed_payload is None


@pytest.mark.anyio
async def test_empty_range_still_preserves_parameter_proof_and_missing_fields():
    case = _range_case(rows=[[None] * 10 + [0, 0]])
    handoff, context, tool, *_ = case
    batch = await _execute(case)
    assert batch.results[0].status == "ok"
    evidence = build_goal_business_evidence(
        handoff, context.compilation, batch, tool._factory, assessed_at=NOW
    )
    analysis = analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=NOW)
    delivery = project_goal_business(analysis, handoff.grant, projected_at=NOW)
    assert "范围内未返回记录" in delivery.text
    assert "缺少" in delivery.text and not delivery.citations


def test_range_disabled_does_not_schedule_or_bind():
    _, context, tool, state, _, compilation = _range_case(enabled=False)
    assert context is None and compilation.plan is None
    assert not state.queries and not tool._accesses


def test_range_switch_off_keeps_old_order_capability_but_blocks_new_tool():
    handoff, context, tool, _, sink, compilation = _case(
        range_query="查询牌号 B88 2025年7月订单", range_enabled=False
    )
    assert "business_lookup" in handoff.grant.authorized_capability_ids
    assert "business_order_range_lookup" not in handoff.grant.authorized_capability_ids
    assert context is None and compilation.plan is None and not sink.records
    assert tool._factory.range_profile_version is None


def test_snapshot_profile_cannot_register_raw_range_query():
    from app.domain.db.catalog import QueryCatalog

    _, _, tool, *_ = _range_case()
    original = tool._factory.access_factory.catalog
    catalog = QueryCatalog([original.all()[0]])
    assert (
        with_order_range_catalog(catalog, source_profile="validation_snapshot", enabled=True)
        is catalog
    )
    assert (
        with_order_range_catalog(catalog, source_profile="or-ep-operational.v1", enabled=False)
        is catalog
    )
    policy_catalog = QueryCatalog(
        [replace(catalog.all()[0], row_filters={"viewer": "TENANT_ID = 1"})]
    )
    assert (
        with_order_range_catalog(
            policy_catalog, source_profile="or-ep-operational.v1", enabled=True
        )
        is policy_catalog
    )


def test_range_parameter_tampering_and_profile_change_are_rejected():
    handoff, context, tool, *_ = _range_case()
    node = context.compilation.plan.nodes[0]
    access = tool._factory.bind(context=context, handoff=handoff, node=node)
    tampered = access.range_query.model_dump(mode="json")
    tampered["selector_value"] = "B88"
    with pytest.raises(ValueError):
        OrderRangeQueryV1.model_validate(tampered)
    tool._factory.range_profile_version = "lf-other-version"
    from app.application.access.database_query_access import DatabaseQueryAccessDenied

    with pytest.raises(DatabaseQueryAccessDenied):
        access.revalidate()


@pytest.mark.anyio
@pytest.mark.parametrize("fault", ["revoke", "cancel", "timeout", "audit", "concurrency"])
async def test_range_preserves_runtime_controls(fault):
    from app.domain.agent_run.budget import ExecutionCancellation
    from app.domain.db.executor import SqlExecutionError
    from app.domain.observability.sink import NullSink

    case = _range_case()
    handoff, context, tool, state, _, _ = case
    token = ExecutionCancellation()

    class Executor:
        def execute(self, query, *, cancellation_token=None):
            assert cancellation_token is token
            if fault == "revoke":
                state.databases = ()
            if fault == "cancel":
                token.cancel()
            if fault == "timeout":
                raise SqlExecutionError("oracle_statement_timeout", "bounded timeout")
            return _rows()

    tool._service._executor = Executor()
    if fault == "audit":
        tool._service._observability_sink = NullSink()
    if fault == "concurrency":
        assert tool._slots.acquire(blocking=False) and tool._slots.acquire(blocking=False)
    binding = await tool.bind_request(context, handoff)
    response = await binding.tool.execute_goal(
        context.for_node(context.compilation.plan.nodes[0], at=NOW), {}, token
    )
    assert response.status in {"denied", "failed"}
    assert response.typed_payload is None
    assert (
        response.error_code
        == {
            "revoke": "GOVERNED_DATABASE_ACCESS_DENIED",
            "cancel": "EXECUTION_CANCELLED",
            "timeout": "ORACLE_STATEMENT_TIMEOUT",
            "audit": "AUDIT_PERSISTENCE_UNAVAILABLE",
            "concurrency": "DATABASE_CONCURRENCY_LIMIT",
        }[fault]
    )


@pytest.mark.anyio
@pytest.mark.parametrize("fault", ["parameter", "catalog", "actor", "mask", "source", "version"])
async def test_range_evidence_rejects_tampering_after_execution(fault):
    from app.domain.agent_run.goal_execution_result import GoalToolResultV1, GoalExecutionBatchV1

    case = _range_case()
    handoff, context, tool, state, _, _ = case
    batch = await _execute(case)
    result = batch.results[0]
    payload = result.typed_payload
    if fault == "parameter":
        changed = payload.query.model_dump(exclude={"content_hash"})
        changed["requested_fields"] = ("order_total",)
        payload = payload.model_copy(update={"query": OrderRangeQueryV1.build(**changed)})
    elif fault == "catalog":
        payload = payload.model_copy(update={"catalog_hash": "0" * 64})
    elif fault == "actor":
        state.session.revoked_at = NOW
    elif fault == "source":
        state.databases = ()
    elif fault == "version":
        tool._factory.range_profile_version = "changed"
    else:
        catalog = tool._factory.access_factory.catalog
        catalog._items[-1] = replace(catalog._items[-1], sensitive_fields=("order_total",))
    from app.application.access.database_query_access import DatabaseQueryAccessDenied

    with pytest.raises((ValueError, DatabaseQueryAccessDenied)):
        changed = GoalToolResultV1.build(
            **(
                result.model_dump(exclude={"schema_version", "content_hash"})
                | {"typed_payload": payload}
            )
        )
        edited = GoalExecutionBatchV1.build(
            **(
                batch.model_dump(exclude={"schema_version", "content_hash", "disposition"})
                | {"results": (changed,)}
            )
        )
        build_goal_business_evidence(
            handoff, context.compilation, edited, tool._factory, assessed_at=NOW
        )


def test_range_chat_uses_existing_delivery_and_citation_events(monkeypatch):
    from datetime import datetime
    from app.application.orchestration.current_orchestration_runtime import (
        CurrentOrchestrationRuntime,
    )
    from app.application.execution.goal_execution_resolver import GoalExecutionResolver
    from app.application.query_routing.multi_goal_route_plan_validator import (
        MultiGoalRoutePlanValidator,
    )
    from app.application.query_routing.route_plan_service import RoutePlanningResult
    from app.domain.query_routing.route_plan_validator import RoutePlanValidator
    from app.schemas.chat import ChatRequest
    from app.schemas.events import CitationsEvent
    from app.tests.test_goal_database_query_access import _REGISTRY
    from app.tests.test_route_plan_cutover import (
        _enable_shared_context,
        _collect,
        _FixedRoutePlanService,
        _ForbiddenTool,
        _answer_text,
    )

    _enable_shared_context(monkeypatch)
    handoff, _, tool, _, sink, _ = _range_case()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is not None else NOW.replace(tzinfo=None)

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", Clock)

    class RouteService(_FixedRoutePlanService):
        def terminate_multi_goal_handoff(self, _handoff):
            return None

    runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(_REGISTRY),
            clock=lambda: NOW,
            multi_goal_order_lookup_enabled=True,
            record_range_lookup_enabled=True,
            governed_order_range_lookup_enabled=True,
        ),
        goal_validator=MultiGoalRoutePlanValidator(_REGISTRY, record_range_lookup_enabled=True),
        clock=lambda: NOW,
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=RouteService(
            RoutePlanningResult(
                status="planned", authorization_outcome="full", multi_goal_handoff=handoff
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_database_query_access_factory=tool._factory,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    assert "销售订单总额：500" in _answer_text(events)
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    assert len(citations.items) == 5 and len(sink.records) == 1


def test_order_range_flag_default_and_configuration_mirrors(monkeypatch):
    from pathlib import Path
    import yaml
    from app.core.config import FeatureFlags
    from app.tests._configuration_surface_fixtures import configuration_surface_path

    monkeypatch.delenv("FF_V2_GOVERNED_ORDER_RANGE_LOOKUP_V1", raising=False)
    assert not FeatureFlags(_env_file=None).governed_order_range_lookup_v1
    with pytest.raises(ValueError, match="FF_V2_GOVERNED_ORDER_RANGE_LOOKUP_V1 requires"):
        FeatureFlags(_env_file=None, governed_order_range_lookup_v1=True)
    root = Path(__file__).resolve().parents[4]
    for name, value in ((".env", "true"), (".env.example", "false")):
        lines = configuration_surface_path(root, name).read_text(encoding="utf-8").splitlines()
        index = lines.index(f"FF_V2_GOVERNED_ORDER_RANGE_LOOKUP_V1={value}")
        assert lines[index - 1].startswith("#") and "关闭" in lines[index - 1]
    for name, value in (("local", True), ("example", False)):
        path = configuration_surface_path(root, f"apps/api/config/application.{name}.yaml")
        assert (
            yaml.safe_load(path.read_text(encoding="utf-8"))["feature_flags"][
                "governed_order_range_lookup_v1"
            ]
            is value
        )


def test_month_then_year_continuation_closes_the_same_typed_sql_parameters(monkeypatch):
    from types import SimpleNamespace
    from app.domain.db.order_range_query import build_order_range_query
    from app.domain.db.sql_builder import compile_lookup_parameters
    from app.tests.test_route_clarification_diagnostics import _runtime
    from app.tests.test_multi_goal_slot_continuation import _reply

    original = "查询牌号 B88 的订单记录，输出数量、采购总额。"
    service, model, _, _, envelope, packet = _runtime(original)
    service._goal_routing._record_range_lookup_enabled = True
    captured = []
    resolve = service._goal_routing.resolve_slot_reply

    def capture(**kwargs):
        result = resolve(**kwargs)
        captured.append(result[0].resolved)
        return result

    monkeypatch.setattr(service._goal_routing, "resolve_slot_reply", capture)
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "clarify"
    second = _reply(service, envelope, packet, first, request_id="range:month", text="7月份")
    assert second.status == "clarify"
    assert captured[-1].goal_resolutions[0].time_scope is None
    _reply(service, envelope, packet, second, request_id="range:year", text="2025年")
    resolved = captured[-1]
    candidate = resolved.candidate.goal_candidates[0]
    goal = SimpleNamespace(
        goal_id="goal:1",
        standalone_query=candidate.standalone_query,
        resolved_slot_refs=resolved.goal_resolutions[0].resolved_slot_refs,
    )
    query = build_order_range_query(
        goal=goal,
        resolved=resolved,
        goal_ids={candidate.candidate_id: goal.goal_id},
        data_profile_version="test:operational",
    )
    _, _, tool, *_ = _range_case()
    item = tool._factory.access_factory.catalog.all()[-1]
    sql = compile_lookup_parameters(item, query.sql_parameters(), role="viewer")
    assert sql.params == ("B88", "2025-07-01", "2025-08-01")
    assert query.requested_fields == ("sale_count", "purchase_total")
    assert len(model.calls) == 1


def test_range_policy_and_source_templates_do_not_accept_unreviewed_overrides():
    from app.application.access.database_query_access import DatabaseQueryAccessDenied
    from app.domain.db.catalog import QueryCatalog

    handoff, context, tool, *_ = _range_case()
    catalog = tool._factory.access_factory.catalog
    assert (
        with_order_range_catalog(
            QueryCatalog([]), source_profile="or-ep-operational.v1", enabled=True
        ).all()
        == []
    )
    catalog._items[-1] = replace(catalog._items[-1], sql="SELECT * FROM UNAPPROVED")
    with pytest.raises(DatabaseQueryAccessDenied):
        tool._factory.bind(context=context, handoff=handoff, node=context.compilation.plan.nodes[0])


@pytest.mark.anyio
async def test_range_preserves_masked_order_amount_without_inventing_values():
    case = _range_case()
    handoff, context, tool, *_ = case
    catalog = tool._factory.access_factory.catalog
    catalog._items[-1] = replace(catalog._items[-1], sensitive_fields=("order_total",))
    batch = await _execute(case)
    assert batch.results[0].typed_payload.headers.records[0].values["order_total"] == "***"
    evidence = build_goal_business_evidence(
        handoff, context.compilation, batch, tool._factory, assessed_at=NOW
    )
    analysis = analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=NOW)
    delivery = project_goal_business(analysis, handoff.grant, projected_at=NOW)
    assert "500" not in delivery.text and "900" not in delivery.text
