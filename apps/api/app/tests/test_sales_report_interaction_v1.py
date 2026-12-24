from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.application.execution.standard_sales_report_plan_compiler import (
    compile_standard_sales_report_plan,
)
from app.domain.agent_run.understanding import DeliverableSpec
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.request_plan_v1 import ReportRequestPlanV1
from app.domain.reporting.request_plan_v2 import (
    StandardReportRequestV2,
    ReportRequestPlanV2,
    resolve_period_selection_v2,
    period_policy_v2,
)
from app.tests.test_governed_analytics_execution_v2 import _standard_report_compilation


def _compilation_v2(monkeypatch, query="最近一个月销售报表"):
    _, old_plan, _, sources, common = _standard_report_compilation(monkeypatch, "day")
    period = resolve_period_selection_v2(
        query,
        as_of=datetime(2025, 12, 15, tzinfo=ZoneInfo("Asia/Shanghai")),
        timezone="Asia/Shanghai",
    )
    profile = {"family": "sales_standard_v1", "granularity": period.period_type, "revision": 2}
    request = StandardReportRequestV2(
        report_family_id="sales_standard_v1",
        main_period=period,
        period_mode=period.period_mode,
        timezone="Asia/Shanghai",
        locale="zh-CN",
        deliverable_spec=DeliverableSpec(response_mode="analysis_and_report", report_mode="auto"),
        report_profile_ref=VersionedArtifactRefV1(
            artifact_id=f"report-profile:sales_standard_v1:{period.period_type}",
            artifact_schema_version="report-profile.v1",
            revision=2,
            artifact_hash=canonical_sha256(profile),
        ),
    )
    plan = ReportRequestPlanV2.model_validate(
        {
            **old_plan.model_dump(exclude={"request", "schema_version"}),
            "request": request.model_dump(),
        }
    )
    catalog, grant, runtime, row_refs, field_refs = common
    compilation = compile_standard_sales_report_plan(
        report_request_plan=plan,
        period_policy=period_policy_v2(request),
        catalog=catalog,
        metric_sources=sources,
        grant=grant,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
    )
    return compilation, plan


def test_v2_month_uses_existing_tools_within_budget_and_exact_daily_windows(monkeypatch):
    compilation, plan = _compilation_v2(monkeypatch)
    assert len(compilation.plan.nodes) == 36
    assert plan.to_ref().artifact_schema_version == "report-request-plan.v2"
    assert {item.report_window.schema_version for item in compilation.inputs} == {
        "analytics-report-window.v2"
    }
    trend = [item for item in compilation.inputs if item.report_window.window_role == "trend"]
    assert len(trend) == 30
    assert all(item.query_spec.metric_ids == ("sales_amount_total",) for item in trend)
    assert all(
        item.report_window.end_at_exclusive - item.report_window.start_at == timedelta(days=1)
        for item in trend
    )
    assert all(node.tool_name == "descriptive_analytics" for node in compilation.plan.nodes)
    for item in compilation.inputs:
        restored = type(item).model_validate_json(item.model_dump_json())
        assert restored.content_hash == item.content_hash
        assert restored.report_window == item.report_window
    with pytest.raises(ValidationError):
        ReportRequestPlanV1.model_validate(plan.model_dump())


def test_report_window_json_roundtrip_preserves_v1_and_rejects_wrong_offset(monkeypatch):
    compilation, *_ = _standard_report_compilation(monkeypatch, "day")
    window = compilation.inputs[0].report_window
    restored = type(window).model_validate_json(window.model_dump_json())
    assert restored == window
    assert restored.start_at.tzinfo.key == window.timezone
    payload = window.model_dump(mode="json")
    payload["start_at"] = payload["start_at"].replace("+08:00", "+09:00")
    with pytest.raises(ValidationError, match="timezone mismatch"):
        type(window).model_validate(payload)


def test_network_report_execution_preserves_closure_and_rejects_scope_or_hash_changes(monkeypatch):
    compilation, _ = _compilation_v2(monkeypatch, "生成2025年6月销售月报")
    current = compilation.inputs[0]
    values = current.model_dump(exclude={"schema_version", "content_hash"})
    values["query_envelope_ref"]["artifact_schema_version"] = "query-envelope.v3"
    network_input = type(current).create(**values)
    assert type(current).model_validate_json(network_input.model_dump_json()) == network_input
    assert network_input.report_window == current.report_window
    assert network_input.scope_grant == current.scope_grant
    assert network_input.resolved_policies == current.resolved_policies
    for schema in ("query-envelope.v2", "query-envelope.v99"):
        with pytest.raises(ValidationError, match="QueryEnvelope ref"):
            type(current).create(
                **{
                    **values,
                    "query_envelope_ref": {
                        **values["query_envelope_ref"],
                        "artifact_schema_version": schema,
                    },
                }
            )
    inline_input = type(current).create(**{**values, "report_window": None})
    assert inline_input.query_envelope_ref == network_input.query_envelope_ref
    with pytest.raises(ValidationError, match="QueryEnvelope ref"):
        type(current).create(
            **{
                **values,
                "query_envelope_ref": {
                    **values["query_envelope_ref"],
                    "artifact_id": "another-request",
                },
            }
        )
    with pytest.raises(ValidationError, match="RoutePlan ref"):
        type(current).create(
            **{
                **values,
                "route_plan_ref": {
                    **values["route_plan_ref"],
                    "artifact_schema_version": "route-plan.v2",
                },
            }
        )
    for field in ("artifact_hash", "revision"):
        payload = network_input.model_dump(mode="json")
        payload["query_envelope_ref"][field] = "f" * 64 if field == "artifact_hash" else 2
        with pytest.raises(ValidationError, match="content hash mismatch"):
            type(current).model_validate(payload)
    payload = network_input.model_dump(mode="json")
    payload["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        type(current).model_validate(payload)


def test_raw_period_and_explicit_delivery_negation_outrank_rewritten_context():
    from app.application.reporting.report_request_resolver import ReportRequestResolver
    from app.tests.test_goal_routing_service import _envelope

    resolver = ReportRequestResolver(sales_interaction_enabled=True)
    result = resolver.resolve(
        envelope=_envelope("只生成2025年6月销售报告"), context_query="生成2024年3月销售报告"
    )
    assert result.request.main_period.period_start.isoformat() == "2025-06-01"
    assert result.request.deliverable_spec.response_mode == "report_only"
    declined = resolver.resolve(
        envelope=_envelope("不要生成销售报告，直接回答"), context_query="生成2025年6月销售报告"
    )
    assert declined.status == "not_report"


@pytest.mark.parametrize("interaction_enabled", [False, True])
@pytest.mark.parametrize(
    "query",
    [
        "请出销售月报，数据截至目前",
        "生成本月销售月报，截至当前",
        "销售月度报告统计到现在",
        "请做截止到现在的销售月报",
    ],
)
def test_standard_month_freezes_request_instant(interaction_enabled, query):
    from app.application.reporting.report_request_resolver import ReportRequestResolver
    from app.application.reporting.governed_standard_report_coordinator import _period_policy
    from app.tests.test_goal_routing_service import _envelope

    received = datetime.fromisoformat("2026-06-30T16:08:11.123456+00:00")
    envelope = _envelope(query)
    envelope = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(update={"received_at": received})
        }
    )
    result = ReportRequestResolver(sales_interaction_enabled=interaction_enabled).resolve(
        envelope=envelope
    )
    assert result.status == "resolved" and result.request.period_mode == "current_to_date"
    assert isinstance(result.request, StandardReportRequestV2) == interaction_enabled
    period = _period_policy(result.request, as_of=received)
    assert period.primary_window.start_at.isoformat() == "2026-07-01T00:00:00+08:00"
    assert period.primary_window.end_at_exclusive == received
    assert (
        period.comparison_window.end_at_exclusive.isoformat() == "2026-06-01T00:08:11.123456+08:00"
    )


@pytest.mark.parametrize("interaction_enabled", [False, True])
@pytest.mark.parametrize(
    "query",
    [
        "生成销售月报，截至目前，只汇总上半月",
        "截至目前的销售月报，截止到12号",
        "生成上个月的销售月报，截至目前",
        "生成2025年8月销售月报，截至当前",
        "生成销售月报截至目前，只给销售订单数",
        "生成本月销售成本月报，截至目前",
        "生成销售月报，截至目前先不要查",
        "销售月报截至今天中午12点",
        "销售月报，截至今日09:30",
        "截止目前的销售月报，统计截止到昨天",
        "截至目前生成销售月报，从2026-07-15开始",
        "生成销售月报，附当月发生成本",
        "请做销售月报，另外统计本期产生成本",
    ],
)
def test_cutoff_cannot_override_conflicting_period_or_scope(interaction_enabled, query):
    from app.application.reporting.report_request_resolver import ReportRequestResolver
    from app.tests.test_goal_routing_service import _envelope

    resolution = ReportRequestResolver(sales_interaction_enabled=interaction_enabled).resolve(
        envelope=_envelope(query)
    )
    assert resolution.status in {"clarify", "unsupported"} and resolution.request is None


@pytest.mark.parametrize("interaction_enabled", [False, True])
def test_current_period_never_falls_back_to_last_month_at_midnight(interaction_enabled):
    from app.application.reporting.report_request_resolver import ReportRequestResolver
    from app.tests.test_goal_routing_service import _envelope

    envelope = _envelope("生成截至目前的销售月报")
    midnight = datetime.fromisoformat("2026-06-30T16:00:00+00:00")
    request = envelope.request_context.model_copy(update={"received_at": midnight})
    result = ReportRequestResolver(sales_interaction_enabled=interaction_enabled).resolve(
        envelope=envelope.model_copy(update={"request_context": request})
    )
    assert result.status == "clarify" and result.request is None
    assert result.missing_requirement == "time_scope"


def test_current_month_respects_versioned_cutoff_and_short_comparison_policy():
    from app.application.reporting.report_request_resolver import ReportRequestResolver
    from app.tests.test_goal_routing_service import _envelope, NOW

    v1 = ReportRequestResolver()
    v2 = ReportRequestResolver(sales_interaction_enabled=True)
    month = _envelope("生成本月销售月报")
    assert v1.resolve(envelope=month).request.period_mode == "current_to_date"
    implicit = v2.resolve(envelope=month).request.main_period
    assert implicit.cutoff_at is None
    assert implicit.period_end_exclusive == NOW.astimezone(ZoneInfo("Asia/Shanghai")).date()

    last_day = datetime.fromisoformat("2024-03-31T06:15:00+00:00")
    envelope = _envelope("销售月报，截至目前")
    request = envelope.request_context.model_copy(update={"received_at": last_day})
    envelope = envelope.model_copy(update={"request_context": request})
    unavailable = v1.resolve(envelope=envelope)
    assert unavailable.status == "unsupported" and unavailable.request is None
    assert unavailable.reason_code == "REPORT_CURRENT_TO_DATE_COMPARISON_UNAVAILABLE"
    period = period_policy_v2(v2.resolve(envelope=envelope).request)
    assert period.primary_window.end_at_exclusive == last_day
    assert period.comparison_window is None
    assert period.comparison_unavailable_reason == "REPORT_COMPARISON_PROGRESS_UNAVAILABLE"


@pytest.mark.parametrize("interaction_enabled", [False, True])
@pytest.mark.parametrize("month", ["7月", "七月份"])
def test_named_month_without_year_never_becomes_previous_completed_report(
    interaction_enabled, month
):
    from app.application.reporting.report_request_resolver import ReportRequestResolver
    from app.tests.test_goal_routing_service import _envelope

    resolver = ReportRequestResolver(sales_interaction_enabled=interaction_enabled)
    result = resolver.resolve(envelope=_envelope(f"生成{month}销售月报"))
    assert result.status == "clarify"
    assert result.missing_requirement == "time_scope"
    assert result.request is None


@pytest.mark.parametrize("interaction_enabled", [False, True])
@pytest.mark.parametrize("month", ["去年7月", "2025年七月份", "2025年7月"])
def test_report_month_uses_year_from_request(interaction_enabled, month):
    from app.application.reporting.report_request_resolver import ReportRequestResolver
    from app.tests.test_goal_routing_service import _envelope

    result = ReportRequestResolver(sales_interaction_enabled=interaction_enabled).resolve(
        envelope=_envelope(f"生成{month}销售月报")
    )
    assert result.status == "resolved"
    assert result.request.main_period.period_start.isoformat() == "2025-07-01"


def test_v2_exact_windows_reach_evidence_analysis_and_presentation(monkeypatch):
    from app.tests.test_governed_sales_evidence_pipeline import _standard_result
    from app.tests.test_governed_sales_analysis import _coordinator
    from app.application.reporting.governed_standard_report_coordinator import _reporting_period
    from app.application.delivery.report_snapshot_v4_projection import build_report_presentation_v4
    from app.application.delivery.governed_sales_delivery import GovernedStandardDeliveryCoordinator
    from app.domain.agent_run.delivery_v1 import DeliveryRequestV1

    compilation, plan = _compilation_v2(monkeypatch, "最近三天销售报表")
    evidence = _standard_result(compilation)
    analyzer, _ = _coordinator()
    outputs = tuple(
        analyzer.analyze(item.analysis_input, produced_at=item.analysis_input.handoff_at)
        for item in evidence.metric_results
    )
    assert len(outputs) == 3
    delivery = GovernedStandardDeliveryCoordinator()
    plans = []
    for output, pipeline in zip(outputs, evidence.metric_results, strict=True):
        request = DeliveryRequestV1(
            delivery_request_id=f"delivery:{output.analysis_output_id}",
            request_ref=output.request_ref,
            surface="chat",
            format="view_model",
            detail_level="standard",
            locale="zh-CN",
            timezone="Asia/Shanghai",
            requested_at=output.produced_at,
        )
        result, _, _ = delivery.deliver(
            output,
            delivery_request=request,
            citation_catalog=pipeline.citation_catalog,
            analysis_directive=pipeline.analysis_input.directive,
            frozen_at=output.produced_at,
        )
        plans.append(result.plan)
    presentation = build_report_presentation_v4(
        reporting_period=_reporting_period(plan.request, period_policy_v2(plan.request)),
        metric_definition_versions=tuple(
            item.analysis_input.directive.metric_refs[0] for item in evidence.metric_results
        ),
        dimension_definition_versions=tuple(
            dict.fromkeys(
                ref
                for item in evidence.metric_results
                for ref in item.analysis_input.directive.dimension_refs
            )
        ),
        analysis_outputs=outputs,
        citation_catalogs=tuple(item.citation_catalog for item in evidence.metric_results),
        delivery_plans=tuple(plans),
    )
    assert len(presentation.kpis) == 3
    assert (
        next(
            item for item in presentation.kpis if item.metric_id == "sales_order_count"
        ).comparison_rate
        is not None
    )


def test_report_interaction_jobs_reuse_store_preserve_owner_and_cancel_token(tmp_path: Path):
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
    from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
    from app.application.reporting.report_service import ReportService
    from app.domain.agent_run.budget import ExecutionCancellation

    engine = make_engine(f"sqlite:///{tmp_path / 'tasks.db'}")
    init_db(engine)
    store = SqliteReportStore(make_session_factory(engine))
    service = ReportService(store)
    token = ExecutionCancellation()
    service.start_interaction_task(
        request_id="request-one", actor_id="actor-one", session_id="session-one", cancellation=token
    )
    assert service.get_interaction_task("request-one", actor_id="other") is None
    assert store.get_job("report-interaction:" + canonical_sha256("request-one")[:32]) is None
    service.update_interaction_task(
        "request-one", actor_id="actor-one", state="rendering", analysis_ready=True
    )
    assert service.cancel_interaction_task("request-one", actor_id="other") is None
    assert not token.is_cancelled
    assert service.cancel_interaction_task("request-one", actor_id="actor-one").state == "cancelled"
    assert token.is_cancelled
    assert service.get_interaction_task("request-one", actor_id="actor-one").analysis_ready
    service.update_interaction_task("request-one", actor_id="actor-one", state="ready")
    assert service.get_interaction_task("request-one", actor_id="actor-one").state == "cancelled"
    token = ExecutionCancellation()
    service.start_interaction_task(
        request_id="request-two", actor_id="actor-one", session_id="session-one", cancellation=token
    )
    restarted = ReportService(store)
    assert (
        restarted.get_interaction_task("request-two", actor_id="actor-one").state == "interrupted"
    )
    service.start_interaction_task(
        request_id="retry-limited",
        actor_id="actor-one",
        session_id="session-one",
        cancellation=ExecutionCancellation(),
    )
    for attempt in (2, 3):
        service.update_interaction_task(
            "retry-limited", actor_id="actor-one", state="failed", analysis_ready=True
        )
        service.retry_interaction_task(
            "retry-limited", actor_id="actor-one", cancellation=ExecutionCancellation()
        )
        assert (
            service.get_interaction_task("retry-limited", actor_id="actor-one").attempt == attempt
        )
    service.update_interaction_task(
        "retry-limited", actor_id="actor-one", state="failed", analysis_ready=True
    )
    with pytest.raises(ValueError, match="retry unavailable"):
        service.retry_interaction_task(
            "retry-limited", actor_id="actor-one", cancellation=ExecutionCancellation()
        )
    engine.dispose()


def test_missing_comparison_does_not_discard_verified_primary(monkeypatch):
    from app.tests.test_governed_sales_evidence_pipeline import _standard_result
    from app.tests.test_governed_sales_analysis import _coordinator

    compilation, _ = _compilation_v2(monkeypatch, "2024年1月2日销售日报")
    assert not any(
        item.report_window.window_role == "previous_period" for item in compilation.inputs
    )
    evidence = _standard_result(compilation)
    assert "previous_period" in {item.section_id for item in evidence.omitted_sections}
    analyzer, _ = _coordinator()
    for pipeline in evidence.metric_results:
        output = analyzer.analyze(
            pipeline.analysis_input, produced_at=pipeline.analysis_input.handoff_at
        )
        assert output.outcome == "deliverable_with_limitations"
        assert any(
            view.title_key == "analysis.report.primary" for view in output.verified_data_views
        )
        assert not any(
            view.title_key == "analysis.report.previous_period"
            for view in output.verified_data_views
        )
        assert not any(
            calc.formula_id == "period_percent_change"
            for calc in output.verified_snapshot.calculations
        )


@pytest.mark.parametrize(
    "status,report_only", [("pending", False), ("failed", False), ("ready", True)]
)
def test_verified_summary_does_not_publish_premature_downloads_or_report_only_prose(
    status, report_only
):
    from app.tests.test_report_snapshot_v4_projection import _v4
    from app.tests.test_governed_sales_delivery import _deliver
    from app.application.delivery.governed_sales_delivery import build_report_answer_view

    report, output, catalog, plan = _v4()
    _, answer, _ = _deliver(output, catalog=catalog)
    view = build_report_answer_view(
        answer=answer,
        delivery_plan=plan,
        analysis_output=output,
        citation_catalog=catalog,
        report=report,
        artifact_status=status,
        report_only=report_only,
    )
    assert {artifact.status for artifact in view.artifacts} == {status}
    assert all(
        action.enabled == (status == "ready")
        for block in view.blocks
        if block.kind == "actions"
        for action in block.actions
    )
    if report_only:
        assert view.report_summary is None
        assert {block.kind for block in view.blocks} == {"artifact", "actions"}
    else:
        assert len(view.report_summary.kpis) == 3
        assert view.report_summary.snapshot_ref == report.to_ref()
    assert output.verified_snapshot.to_ref() == output.verified_snapshot_ref


def test_summary_stream_precedes_slow_artifact_and_keeps_one_final_result():
    import asyncio
    from app.tests.test_report_snapshot_v4_projection import _v4
    from app.tests.test_governed_sales_delivery import _deliver
    from app.application.delivery.governed_sales_delivery import build_report_answer_view
    from app.application.execution.execution_progress import (
        ProgressiveReportObserverV1,
        ReportSummaryReadyV1,
        ObservedResult,
        stream_execution_progress,
    )
    from app.schemas.events import ReportSummaryEvent

    report, output, catalog, plan = _v4()
    _, answer, _ = _deliver(output, catalog=catalog)
    kwargs = dict(
        answer=answer,
        delivery_plan=plan,
        analysis_output=output,
        citation_catalog=catalog,
        report=report,
    )
    pending = build_report_answer_view(**kwargs, artifact_status="pending")
    ready = build_report_answer_view(**kwargs)
    assert ReportSummaryEvent(view_model=pending).schema_version == "report-delivery-progress.v1"
    with pytest.raises(ValidationError):
        ReportSummaryEvent(view_model=ready)

    async def run():
        release = asyncio.Event()

        async def execute():
            ProgressiveReportObserverV1(lambda: None).publish(pending)
            await release.wait()
            return ready

        stream = stream_execution_progress(execute, request_id=pending.request_id)
        assert (await anext(stream)).phase == "planning"
        event = await asyncio.wait_for(anext(stream), timeout=2)
        assert isinstance(event, ReportSummaryReadyV1)
        assert event.view_model == pending
        release.set()
        rest = [item async for item in stream]
        assert sum(isinstance(item, ObservedResult) for item in rest) == 1
        assert rest[-1].value == ready

    asyncio.run(run())


def test_new_interaction_flag_defaults_off_and_configuration_mirrors_match(monkeypatch):
    import yaml
    from app.core.config import FeatureFlags
    from app.tests.test_governed_reporting_config import _flags_with_dependencies
    from app.tests._configuration_surface_fixtures import (
        local_environment_text,
        local_application_config,
    )

    key = "FF_V2_SALES_REPORT_INTERACTION_V1"
    monkeypatch.delenv(key, raising=False)
    assert not FeatureFlags(_env_file=None).sales_report_interaction_v1
    with pytest.raises(ValidationError):
        FeatureFlags(_env_file=None, sales_report_interaction_v1=True)
    assert _flags_with_dependencies(
        governed_standard_reports_v1=True,
        sales_report_interaction_v1=True,
        execution_progress_sse_v1=True,
        delivery_view_sse_v1=True,
    ).sales_report_interaction_v1
    root = Path(__file__).resolve().parents[4]
    assert f"{key}=false" in (root / ".env.example").read_text(encoding="utf-8")
    assert f"{key}=true" in local_environment_text(root)
    assert (
        yaml.safe_load(
            (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
        )["feature_flags"]["sales_report_interaction_v1"]
        is False
    )
    assert local_application_config(root)["feature_flags"]["sales_report_interaction_v1"] is True


@pytest.mark.parametrize("opt_in", [False, True])
def test_progressive_summary_requires_explicit_client_version(monkeypatch, opt_in):
    import asyncio
    from types import SimpleNamespace
    from app.application.conversation import chat_service
    from app.application.execution.execution_progress import ProgressiveReportObserverV1
    from app.application.delivery.governed_sales_delivery import build_report_answer_view
    from app.schemas.chat import ChatRequest
    from app.tests.test_report_snapshot_v4_projection import _v4
    from app.tests.test_governed_sales_delivery import _deliver

    report, output, catalog, plan = _v4()
    _, answer, _ = _deliver(output, catalog=catalog)
    pending = build_report_answer_view(
        answer=answer,
        delivery_plan=plan,
        analysis_output=output,
        citation_catalog=catalog,
        report=report,
        artifact_status="pending",
    )
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(flags=SimpleNamespace(execution_progress_sse_v1=True)),
    )
    request = ChatRequest(
        message="销售报告",
        session_id="session",
        execution_progress_version="execution-task-progress.v2",
        report_delivery_progress_version="report-delivery-progress.v1" if opt_in else None,
    )

    async def run():
        async def execute():
            ProgressiveReportObserverV1(lambda: None).publish(pending)
            return "ready"

        return [
            event
            async for event in chat_service._primary_progress_events(
                execute, request, pending.request_id
            )
        ]

    events = asyncio.run(run())
    assert sum(getattr(event, "type", None) == "report_summary" for event in events) == int(opt_in)
    with pytest.raises(ValidationError, match="requires execution"):
        ChatRequest(
            message="销售报告", report_delivery_progress_version="report-delivery-progress.v1"
        )


def test_period_policy_keeps_primary_when_equal_progress_is_unavailable(monkeypatch):
    _, plan = _compilation_v2(monkeypatch)
    period = resolve_period_selection_v2(
        "本月销售报告",
        as_of=datetime(2025, 3, 31, tzinfo=ZoneInfo("Asia/Shanghai")),
        timezone="Asia/Shanghai",
    )
    policy = period_policy_v2(plan.request.model_copy(update={"main_period": period}))
    assert policy.primary_window.start_at.month == 3
    assert policy.comparison_window is None
    assert policy.comparison_unavailable_reason == "REPORT_COMPARISON_PROGRESS_UNAVAILABLE"
    no_comparison = period.model_copy(update={"comparison": "none"})
    policy = period_policy_v2(plan.request.model_copy(update={"main_period": no_comparison}))
    assert policy.comparison_window is None
    assert policy.comparison_unavailable_reason == "REPORT_COMPARISON_NOT_REQUESTED"


def test_failed_artifact_retry_reuses_frozen_snapshot_without_execution_or_analysis(tmp_path):
    import asyncio
    from types import SimpleNamespace
    from app.tests.test_report_snapshot_v4_projection import _v4
    from app.tests.test_governed_sales_delivery import _deliver
    from app.tests._report_export_fixtures import export_context
    from app.application.delivery.governed_sales_delivery import build_report_answer_view
    from app.application.reporting.governed_standard_report_coordinator import (
        GovernedStandardReportCoordinator,
    )
    from app.domain.agent_run.budget import ExecutionCancellation

    snapshot, output, catalog, plan = _v4()
    _, answer, _ = _deliver(output, catalog=catalog)
    failed_view = build_report_answer_view(
        answer=answer,
        delivery_plan=plan,
        analysis_output=output,
        citation_catalog=catalog,
        report=snapshot,
        artifact_status="failed",
    )
    container, _, _, _ = export_context(tmp_path)
    reports = container.report_service
    request_id, actor_id = output.request_ref.request_id, output.request_ref.actor_id
    reports.start_interaction_task(
        request_id=request_id,
        actor_id=actor_id,
        session_id="session",
        cancellation=ExecutionCancellation(),
    )
    reports.update_interaction_task(
        request_id, actor_id=actor_id, state="failed", analysis_ready=True
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("retry cannot query or analyze")

    html = SimpleNamespace(
        render_export=lambda *args, **kwargs: (
            b"<!doctype html><html><body>verified report</body></html>"
        )
    )
    coordinator = GovernedStandardReportCoordinator(
        orchestration=SimpleNamespace(execute_v2=forbidden),
        closure_provider=SimpleNamespace(resolve=forbidden),
        analysis_coordinator=SimpleNamespace(analyze=forbidden),
        delivery_coordinator=SimpleNamespace(),
        report_service=reports,
        audit_store=SimpleNamespace(),
        organization_id="org",
        html_renderer=html,
        clock=lambda: snapshot.frozen_at,
        sales_report_interaction_v1_enabled=True,
    )
    coordinator._pending_artifacts[request_id] = (
        snapshot,
        snapshot.creator_provenance.authorization_ref.expires_at,
        failed_view,
    )
    with pytest.raises(KeyError):
        coordinator.pending_artifact_snapshot(request_id, actor_id="other")
    result = asyncio.run(coordinator.retry_artifact(request_id, actor_id=actor_id))
    assert result.content_hash == snapshot.content_hash
    assert reports.get_interaction_task(request_id, actor_id=actor_id).state == "ready"
    assert (
        reports.get_snapshot_v4_by_request_id(request_id, actor_id=actor_id).content_hash
        == snapshot.content_hash
    )


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize(
    ("query", "as_of_month"),
    [("最近一个季度销售报告", False), ("请给我本月销售月报，截至目前", True)],
)
def test_report_period_selection_reaches_current_multi_goal_entry_without_asking_model_to_invent_scope(
    enabled,
    query,
    as_of_month,
):
    from app.tests.test_goal_routing_service import _Model, _registries, _packet, _envelope, NOW
    from app.application.query_routing.goal_routing_service import GoalRoutingService
    from app.domain.agent_run.understanding import SemanticUnderstanding

    model = _Model(RuntimeError("no semantic provider in this test"))
    goals, agents = _registries("agent_run_registry.smoke.yaml")
    service = GoalRoutingService(
        goal_registry=goals,
        agent_registry=agents,
        semantic_understanding=SemanticUnderstanding(model, contract_version="v2"),
        reference_date=NOW.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        multi_goal_route_entry_enabled=True,
        governed_standard_reports_v1_enabled=True,
        sales_report_interaction_v1_enabled=enabled,
        semantic_task_context_enabled=as_of_month,
        clock=lambda: NOW,
        grant_id_factory=lambda: "grant-report",
    )
    from app.domain.db.catalog import P0_SALES_DEFAULT_METRIC_IDS

    checks = []
    if as_of_month:
        service.attach_data_query_rule_guard(
            lambda _, ids: checks.append(ids),
            enable_single_lf_projection=True,
            goal_analytics_available=True,
        )
    result = service.route(packet=_packet(query), envelope=_envelope(query))
    if enabled:
        assert result.status == "proceed"
        assert isinstance(result.report_request, StandardReportRequestV2)
        if as_of_month:
            assert result.report_request.main_period.period_type == "month"
            assert result.report_request.main_period.cutoff_at == NOW
            assert checks == [P0_SALES_DEFAULT_METRIC_IDS]
        else:
            assert result.report_request.main_period.period_type == "quarter"
        assert (
            result.model_dump()["report_request"]["schema_version"] == "standard-report-request.v2"
        )
        assert result.goals[-1].goal_type == "delivery.report_request"
        assert not model.calls
    elif as_of_month:
        assert result.status == "reject" and result.grant is None
        assert result.reason_codes == ("REPORT_GRANULARITY_NOT_SUPPORTED",)
        assert not model.calls and not checks
    else:
        assert result.report_request is None
        assert model.calls
