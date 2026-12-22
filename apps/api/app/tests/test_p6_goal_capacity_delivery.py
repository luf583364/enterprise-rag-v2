"""Eight/ten original requirements survive a bounded fake-source execution."""

from datetime import datetime
from threading import BoundedSemaphore

import pytest

from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.data_services.db_service import DbService
from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.domain.agent_run.understanding import retain_unregistered_requirements
from app.domain.db.catalog import build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent, DoneEvent, RouteEvent
from app.tests import test_goal_database_query_access as order_fixture
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_db_catalog_policy import _config_with_catalog, _order_catalog_item
from app.tests.test_route_plan_cutover import (
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
    _collect,
    _enable_shared_context,
)

NOW = order_fixture.NOW


def _capacity_case(monkeypatch, total):
    # The original fixture still calls the real issuer, composer and compiler.
    original_context = order_fixture._query_context
    order_ids = tuple(f"RD{index:08d}" for index in range(1, total - 1))

    def context(_parts):
        candidate, envelope, packet = original_context(
            (
                ("导出完整产品清单", "unapproved.product.export"),
                *((f"订单 {number} 详情", "business.order.lookup") for number in order_ids),
                ("将前述订单结果生成报告", "delivery.report_request"),
            )
        )
        candidate = retain_unregistered_requirements(
            candidate,
            registered_goal_types=frozenset(
                item.goal_type for item in order_fixture._REGISTRY.goals
            ),
        )
        return candidate, envelope, packet

    original_compiler = order_fixture.MultiGoalExecutionPlanCompiler

    class FixtureCompiler(original_compiler):
        def compile(self, **options):
            return super().compile(**{**options, "max_calls": len(order_ids)})

    monkeypatch.setattr(order_fixture, "_query_context", context)
    monkeypatch.setattr(order_fixture, "MultiGoalExecutionPlanCompiler", FixtureCompiler)
    catalog = build_query_catalog(_config_with_catalog(_order_catalog_item(roles=["viewer"])))
    sink = RecordingAuditSink()
    service = DbService(
        InMemorySqlExecutor({("sales_order", number): [[number]] for number in order_ids}),
        catalog=catalog,
        observability_sink=sink,
    )
    handoff, context, tool, _, _, compilation = order_fixture._case(
        two_orders=True,
        include_report=True,
        service=service,
    )
    # This synthetic source explicitly has a finite pool sized to this bounded
    # request. It does not exercise a production database concurrency setting.
    tool._slots = BoundedSemaphore(len(order_ids))
    return order_ids, handoff, context, tool, compilation, sink


def _assert_requirements_and_rows(text, total, order_ids):
    outer = [text.index(f"### {ordinal}.") for ordinal in range(1, total + 1)]
    assert outer == sorted(outer)
    assert "能力尚未就绪" in text
    for ordinal, number in enumerate(order_ids, start=2):
        next_section = text.index(f"### {ordinal + 1}.")
        own = text[text.index(f"### {ordinal}.") : next_section]
        assert f"- ORDERNUM：{number}" in own.splitlines()
        assert f"【{ordinal - 1}】" in own
        assert all(
            f"- ORDERNUM：{other}" not in own.splitlines() for other in order_ids if other != number
        )
        assert text.splitlines().count(f"- ORDERNUM：{number}") == 1
    unknown = text[: text.index("### 2.")]
    assert "- ORDERNUM：" not in unknown and "【" not in unknown
    report = text[text.index(f"### {total}.") :]
    assert "能力尚未就绪" in report and "- ORDERNUM：" not in report and "【" not in report


@pytest.mark.anyio
@pytest.mark.parametrize("total", [8, 10])
async def test_capacity_compiles_and_delivers_every_original_requirement(monkeypatch, total):
    numbers, handoff, context, tool, compilation, sink = _capacity_case(monkeypatch, total)
    assert len(handoff.route.goals) == total - 1
    assert len(handoff.route.unmapped_requirements) == 1
    assert handoff.route.unmapped_requirements[0].ordinal == 1
    report = handoff.route.goals[-1]
    assert report.ordinal == total and report.depends_on_goal_ids == tuple(
        item.goal_id for item in handoff.route.goals[:-1]
    )
    bound = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(bound.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    assert batch.disposition == "ok" and batch.used_calls == batch.max_calls == total - 2
    assert len(sink.records) == total - 2 and all(item.outcome == "ok" for item in sink.records)
    assert [item.typed_payload.records[0].values["ORDERNUM"] for item in batch.results] == list(
        numbers
    )
    status = build_goal_evidence_status_batch(
        handoff.route,
        compilation,
        batch,
        handoff.grant,
        assessed_at=NOW,
    )
    assert tuple(item.ordinal for item in status.entries) == tuple(range(1, total + 1))
    assert status.entries[0].goal_id is None and status.entries[0].outcome == "unsupported"
    evidence = build_goal_business_evidence(
        handoff, compilation, batch, tool._factory, assessed_at=NOW
    )
    analysis = analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=NOW)
    business = project_goal_business(analysis, handoff.grant, projected_at=NOW)
    assert (
        len(business.citations)
        == len({item.citation_id for item in business.citations})
        == total - 2
    )
    for number, entry in zip(numbers, analysis.entries, strict=True):
        assert entry.payload.records[0].values["ORDERNUM"] == number
        assert number in entry.citations[0].preview_text
        assert all(
            other not in entry.citations[0].preview_text for other in numbers if other != number
        )
    delivery = GoalCompositeDeliveryProjectionV1.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=status,
        business=business,
        report_enabled=True,
        projected_at=NOW,
    )
    assert delivery.outcome == "partial"  # The unmapped export remains a terminal requirement.
    assert delivery.citation_catalog == business.citations
    _assert_requirements_and_rows(delivery.text, total, numbers)
    assert (
        GoalCompositeDeliveryProjectionV1.model_validate(delivery.model_dump(mode="json"))
        == delivery
    )


@pytest.mark.parametrize("total", [8, 10])
@pytest.mark.parametrize("report_enabled", [False, True])
def test_capacity_chat_sse_keeps_requirements_and_goal_local_citations(
    monkeypatch, total, report_enabled
):
    _enable_shared_context(monkeypatch)
    numbers, handoff, _, tool, _, sink = _capacity_case(monkeypatch, total)

    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is not None else NOW.replace(tzinfo=None)

    class RouteService(_FixedRoutePlanService):
        def terminate_multi_goal_handoff(self, _handoff):
            raise AssertionError("bounded, authorized capacity case must not abort")

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", FixtureClock)
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(order_fixture._REGISTRY),
            clock=lambda: NOW,
            multi_goal_order_lookup_enabled=True,
        ),
        goal_validator=MultiGoalRoutePlanValidator(order_fixture._REGISTRY),
        clock=lambda: NOW,
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=RouteService(
            RoutePlanningResult(
                status="planned",
                authorization_outcome="full",
                multi_goal_handoff=handoff,
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_database_query_access_factory=tool._factory,
        goal_report_delivery_enabled=report_enabled,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    answer = _answer_text(events)
    _assert_requirements_and_rows(answer, total, numbers)
    citations = next(item for item in events if isinstance(item, CitationsEvent))
    assert len(sink.records) == len(citations.items) == total - 2
    assert len({item.citation_id for item in citations.items}) == total - 2
    for number, citation in zip(numbers, citations.items, strict=True):
        assert citation.source_type == "db_row" and number in citation.preview_text
        assert all(other not in citation.preview_text for other in numbers if other != number)
    assert (
        next(item for item in events if isinstance(item, RouteEvent)).reason
        == "multi_goal_delivery_v1"
    )
    assert isinstance(events[-1], DoneEvent) and not runtime._goal_replay
