from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.application.reporting.governed_standard_report_coordinator as coordinator_module
from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.reporting.governed_standard_report_coordinator import (
    GovernedStandardReportCoordinator,
    GovernedStandardReportError,
    GovernedStandardReportRuntimeInput,
    _unique_limitations,
)
from app.domain.agent_run.analysis_output import AnalysisLimitationV1
from app.application.delivery.governed_sales_delivery import GovernedStandardDeliveryCoordinator
from app.application.execution.plan_executor import PlanExecutor
from app.application.reporting.report_service import ReportService
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import CapabilityRef, RequestRef
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.tests.test_governed_sales_analysis import _coordinator as _analysis_coordinator
from app.tests.test_governed_sales_evidence_pipeline import _standard_batch
from app.tests.test_governed_analytics_execution_v2 import _standard_report_compilation
from app.tests.test_standard_logistics_report_plan_compiler import (
    _logistics_report_compilation,
)


@pytest.mark.parametrize(
    ("granularity", "exact_date"),
    (
        ("day", date(2025, 1, 2)),
        ("week", date(2025, 1, 6)),
        ("month", date(2025, 1, 1)),
    ),
)
def test_shared_coordinator_rejects_logistics_off_and_selects_logistics_on(
    monkeypatch: pytest.MonkeyPatch,
    granularity: str,
    exact_date: date,
) -> None:
    compilation, report_plan = _logistics_report_compilation(
        monkeypatch,
        granularity,
        exact_date,
    )
    grant = compilation.inputs[0].scope_grant
    runtime_input = GovernedStandardReportRuntimeInput(
        query_envelope=SimpleNamespace(
            request_context=SimpleNamespace(
                received_at=datetime(2025, 1, 3, tzinfo=UTC),
                request_id=report_plan.request_id,
                trace_id=report_plan.trace_id,
            )
        ),
        context_packet=SimpleNamespace(),
        route_plan=SimpleNamespace(),
    )
    disabled_probe = _ClosureSelectionProbe()
    disabled_audit = _AuditProbe()
    disabled = _coordinator_with_probe(
        disabled_probe,
        enabled=False,
        audit=disabled_audit,
    )
    with pytest.raises(
        GovernedStandardReportError,
        match="GOVERNED_LOGISTICS_REPORTS_V1_DISABLED",
    ):
        asyncio.run(
            disabled.generate(
                runtime_input=runtime_input,
                grant=grant,
                report_request_plan=report_plan,
            )
        )
    assert disabled_probe.query_ids == []
    assert [item["action"] for item in disabled_audit.events] == ["request_refused"]
    assert disabled_audit.events[0]["reason_code"] == ("GOVERNED_LOGISTICS_REPORTS_V1_DISABLED")
    assert disabled_audit.events[0]["outcome"] == "refused"

    enabled_probe = _ClosureSelectionProbe()
    audit = _AuditProbe()
    enabled = _coordinator_with_probe(enabled_probe, enabled=True, audit=audit)
    with pytest.raises(RuntimeError, match="stop after family selection"):
        asyncio.run(
            enabled.generate(
                runtime_input=runtime_input,
                grant=grant,
                report_request_plan=report_plan,
            )
        )
    assert enabled_probe.query_ids == ["shipment_count_by_outbound_month"]
    assert [item["action"] for item in audit.events] == ["request_resolved"]
    assert audit.events[0]["request_id"] == report_plan.request_id
    assert audit.events[0]["trace_id"] == report_plan.trace_id


def _coordinator_with_probe(probe, *, enabled: bool, audit=None):
    return GovernedStandardReportCoordinator(
        orchestration=SimpleNamespace(),
        closure_provider=probe,
        analysis_coordinator=SimpleNamespace(),
        delivery_coordinator=SimpleNamespace(),
        report_service=SimpleNamespace(),
        audit_store=audit or _AuditProbe(),
        organization_id="org-1",
        governed_logistics_reports_v1_enabled=enabled,
    )


class _AuditProbe:
    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []

    def append_audit(self, **kwargs) -> str:
        self.events.append(kwargs)
        return "report-audit:test"


def test_standard_snapshot_merges_same_limitation_code_across_metric_outputs() -> None:
    first = AnalysisLimitationV1(
        limitation_id="limitation:first",
        code="POLICY_FILTER_COUNTS_UNAVAILABLE",
        message="POLICY_FILTER_COUNTS_UNAVAILABLE",
        severity="warning",
        related_claim_ids=("claim:first",),
        related_data_view_ids=("view:first",),
        evidence_ids=("evidence:first",),
    )
    second = first.model_copy(
        update={
            "limitation_id": "limitation:second",
            "related_claim_ids": ("claim:second",),
            "related_data_view_ids": ("view:second",),
            "evidence_ids": ("evidence:second",),
        }
    )

    (merged,) = _unique_limitations(
        (SimpleNamespace(limitations=(first,)), SimpleNamespace(limitations=(second,)))
    )

    assert merged.related_claim_ids == ("claim:first", "claim:second")
    assert merged.related_data_view_ids == ("view:first", "view:second")
    assert merged.evidence_ids == ("evidence:first", "evidence:second")


class _ClosureSelectionProbe:
    def __init__(self) -> None:
        self.query_ids: list[str] = []

    def resolve(self, *, query_id, **_kwargs):
        self.query_ids.append(query_id)
        raise RuntimeError("stop after family selection")


def test_real_coordinator_completes_logistics_five_layer_chain_into_v4(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    compilation, report_plan = _logistics_report_compilation(
        monkeypatch,
        "day",
        date(2025, 1, 2),
    )
    batch = _standard_batch(compilation)
    first = compilation.inputs[0]
    closure = SimpleNamespace(
        source_id=first.resolved_policies.source_ids[0],
        data_profile=first.data_profile,
        source_binding=first.source_binding,
        data_quality_gate=first.data_quality_gate,
        schema_fingerprint="schema:test-logistics",
        row_policy_refs=first.row_policy_refs,
        field_policy_refs=first.field_policy_refs,
    )
    metric_sources = tuple(
        SimpleNamespace(
            query_id=item.query_spec.query_id,
            directive=item.analysis_directive,
            closure=closure,
        )
        for item in compilation.inputs[:2]
    )
    monkeypatch.setattr(
        coordinator_module,
        "_metric_sources",
        lambda **_kwargs: (metric_sources, SimpleNamespace()),
    )
    monkeypatch.setattr(
        coordinator_module,
        "compile_standard_logistics_report_plan",
        lambda **_kwargs: compilation,
    )
    monkeypatch.setattr(
        coordinator_module,
        "_runtime_lineage",
        lambda *_args: first.runtime_lineage,
    )
    monkeypatch.setattr(
        coordinator_module,
        "_execution_request_ref",
        lambda *_args: batch.request_ref,
    )
    monkeypatch.setattr(coordinator_module, "canonical_sha256", lambda _value: "f" * 64)

    engine = make_engine(f"sqlite:///{(tmp_path / 'reports.db').as_posix()}")
    init_db(engine)
    report_store = SqliteReportStore(make_session_factory(engine))
    orchestration = _SuccessfulOrchestration(batch)
    renderer = _CanonicalHtmlRenderer()
    audit = _AuditProbe()
    analysis, _ = _analysis_coordinator()
    coordinator = GovernedStandardReportCoordinator(
        orchestration=orchestration,
        closure_provider=_ClosureProvider(metric_sources),
        analysis_coordinator=analysis,
        delivery_coordinator=GovernedStandardDeliveryCoordinator(),
        report_service=ReportService(report_store),
        audit_store=audit,
        organization_id="org-1",
        html_renderer=renderer,
        clock=lambda: batch.completed_at + timedelta(seconds=1),
        governed_logistics_reports_v1_enabled=True,
    )
    runtime_input = GovernedStandardReportRuntimeInput(
        query_envelope=SimpleNamespace(
            request_context=SimpleNamespace(
                received_at=datetime(2025, 1, 3, tzinfo=UTC),
                request_id=report_plan.request_id,
                trace_id=report_plan.trace_id,
            ),
            actor_context=SimpleNamespace(actor_id=first.scope_grant.actor_id),
        ),
        context_packet=SimpleNamespace(),
        route_plan=SimpleNamespace(
            route_plan_id=report_plan.route_plan_ref.artifact_id,
            revision=report_plan.route_plan_ref.revision,
            request_ref=batch.request_ref,
            query_resolution=SimpleNamespace(effective_query="logistics daily report"),
        ),
    )

    result = asyncio.run(
        coordinator.generate(
            runtime_input=runtime_input,
            grant=first.scope_grant,
            report_request_plan=report_plan,
        )
    )

    assert result.report_snapshot.report_family == "logistics_standard_v1"
    assert result.report_snapshot.report_profile_ref == report_plan.request.report_profile_ref
    assert result.request_association.request_id == report_plan.request_id
    assert result.request_association.report_snapshot_ref == result.report_snapshot.to_ref()
    assert (
        report_store.get_snapshot_v4_request_association(
            report_plan.request_id,
            actor_id=first.scope_grant.actor_id,
        )
        == result.request_association
    )
    assert {
        item.analysis_input.directive.metric_refs[0].metric_id
        for item in result.evidence.metric_results
    } == {"shipment_count", "delivery_quantity_total"}
    assert renderer.report_family == "logistics_standard_v1"
    assert (
        report_store.get_snapshot_v4(
            result.report_snapshot.report_snapshot_id,
            revision=result.report_snapshot.revision,
        )
        == result.report_snapshot
    )
    assert orchestration.released == [batch.request_ref.agent_run_id]
    assert [item["action"] for item in audit.events] == [
        "request_resolved",
        "execution_submitted",
        "execution_completed",
        "snapshot_created",
    ]


class _SuccessfulOrchestration:
    def __init__(self, batch) -> None:
        self.batch = batch
        self.released: list[str] = []

    async def execute_v2(self, *_args, **_kwargs):
        return self.batch

    def release(self, agent_run_id: str) -> None:
        self.released.append(agent_run_id)


@pytest.mark.parametrize(
    ("query", "claim_limit", "expected_count", "cutoff"),
    (
        ("生成2025年6月销售月报", None, 32, None),
        ("生成2025年1月销售月报", None, 33, None),
        ("生成2025年第三季度销售报告", None, 5, None),
        ("生成2025年6月销售月报", 24, None, None),
        ("请生成本月销售月报，统计截至目前", None, 17, datetime(2025, 12, 15, 4, 30, tzinfo=UTC)),
    ),
)
def test_network_v3_normal_entry_resolves_compiles_and_persists_report(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    query: str,
    claim_limit: int | None,
    expected_count: int | None,
    cutoff: datetime | None,
) -> None:
    import socket

    from app.domain.query_routing.hashing import canonical_sha256
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.schemas.chat import ChatRequest
    from app.tests.test_network_ingress import PREFERENCE, _build, _context
    from app.tests.test_route_plan_contract import _goal, _plan

    def forbid_network(*_args, **_kwargs):
        raise AssertionError("synthetic report must not call an external service")

    _, _, _, sources, common = _standard_report_compilation(monkeypatch, "day")
    catalog, grant, runtime, _, _ = common
    request = ChatRequest(
        message=query, session_id="conversation-1", workspace_mode="business", **PREFERENCE
    )
    built = _build(request, _context(request))
    payload = built.model_dump()
    payload["request_context"].update(request_id=grant.request_id, trace_id=grant.trace_id)
    if cutoff is not None:
        payload["request_context"]["received_at"] = cutoff
    payload["actor_context"]["actor_id"] = grant.actor_id
    payload["network_context"].update(
        request_id=grant.request_id, trace_id=grant.trace_id, actor_id=grant.actor_id
    )
    envelope = type(built).model_validate(payload)
    route = _plan()
    route_payload = route.model_dump()
    route_payload["request_ref"].update(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        query_envelope_hash=canonical_sha256(envelope),
        context_packet_id="context:standard-sales-evidence",
        context_packet_revision=1,
    )
    route_payload["query_resolution"]["effective_query"] = query
    route_payload["scope"]["authorized_scope_grant_ref"] = grant.to_ref().model_dump()
    goal = _goal().model_dump()
    goal.update(goal_type="delivery.report_request", standalone_query=query)
    route_payload["goals"] = [goal]
    route = type(route).model_validate(route_payload)
    monkeypatch.setattr(coordinator_module, "_metric_sources", lambda **_kwargs: (sources, catalog))
    monkeypatch.setattr(coordinator_module, "_runtime_lineage", lambda *_args: runtime)
    compiled = []
    real_compile = coordinator_module.compile_standard_sales_report_plan

    def capture_compilation(**kwargs):
        result = real_compile(**kwargs)
        compiled.append(result)
        return result

    monkeypatch.setattr(
        coordinator_module, "compile_standard_sales_report_plan", capture_compilation
    )

    class SyntheticRows(_SuccessfulOrchestration):
        async def execute_v2(self, *_args, **_kwargs):
            self.batch = _standard_batch(compiled[-1])
            return self.batch

    orchestration = SyntheticRows(None)
    engine = make_engine(f"sqlite:///{(tmp_path / 'reports.db').as_posix()}")
    init_db(engine)
    store = SqliteReportStore(make_session_factory(engine))
    analyzer, _ = _analysis_coordinator()
    audit = _AuditProbe()
    delivery = GovernedStandardDeliveryCoordinator()
    real_deliver = delivery.deliver

    def checked_delivery(output, **kwargs):
        result = real_deliver(output, **kwargs)
        if output.outcome == "not_ready":
            assert claim_limit == 24
            assert output.reason_codes == ("ANALYSIS_V3_SNAPSHOT_BLOCKED_BY_BUDGET",)
            assert result[0].reason_codes == ("DELIVERY_ANALYSIS_OUTPUT_NOT_READY",)
        else:
            assert result[0].plan is not None, (output.reason_codes, result[0].reason_codes)
        return result

    monkeypatch.setattr(delivery, "deliver", checked_delivery)
    coordinator = GovernedStandardReportCoordinator(
        orchestration=orchestration,
        closure_provider=_ClosureProvider(sources),
        analysis_coordinator=analyzer,
        delivery_coordinator=delivery,
        report_service=ReportService(store),
        audit_store=audit,
        organization_id="org-1",
        html_renderer=_CanonicalHtmlRenderer(),
        clock=lambda: grant.issued_at + timedelta(seconds=11),
        sales_report_interaction_v1_enabled=True,
        analysis_budget=None
        if claim_limit is None
        else AnalysisBudget(
            max_claims=claim_limit,
            max_comparison_cells=128,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        ),
    )
    with asyncio.Runner() as runner:
        # Windows initializes its event-loop wakeup socket before the application guard.
        runner.get_loop()
        monkeypatch.setattr(socket.socket, "connect", forbid_network)
        monkeypatch.setattr(socket, "create_connection", forbid_network)
        execution = coordinator.generate(
            runtime_input=GovernedStandardReportRuntimeInput(
                query_envelope=envelope,
                route_plan=route,
                context_packet=SimpleNamespace(
                    envelope=SimpleNamespace(agent_run_id="agent-run:standard-sales-evidence")
                ),
            ),
            grant=grant,
        )
        if claim_limit is not None:
            with pytest.raises(
                GovernedStandardReportError, match="STANDARD_REPORT_DELIVERY_NOT_READY"
            ):
                runner.run(execution)
            assert all(item["action"] != "snapshot_created" for item in audit.events)
            assert orchestration.released == ["agent-run:standard-sales-evidence"]
            engine.dispose()
            return
        result = runner.run(execution)
    assert len(compiled) == 1
    for item in compiled[0].inputs:
        assert item.query_envelope_ref.artifact_schema_version == "query-envelope.v3"
        assert item.query_envelope_ref.artifact_id == grant.request_id
        assert item.query_envelope_ref.revision == 1
        assert item.query_envelope_ref.artifact_hash == canonical_sha256(envelope)
        assert type(item).model_validate_json(item.model_dump_json()) == item
    assert len(result.evidence.metric_results) == 3
    amount_input = next(
        item.analysis_input
        for item in result.evidence.metric_results
        if item.analysis_input.directive.metric_refs[0].metric_id == "sales_amount_total"
    )
    assert amount_input.budget.max_claims == 64
    assert len(amount_input.evidence.items) == expected_count
    if cutoff is not None:
        window = result.report_snapshot.reporting_period.primary_window
        assert window.start_at.isoformat() == "2025-12-01T00:00:00+08:00"
        assert window.end_at_exclusive == cutoff
        periods = [i.report_window for i in compiled[0].inputs]
        primary = [w for w in periods if w.window_role == "primary"]
        assert len(primary) == 3
        assert all(w.start_at == window.start_at and w.end_at_exclusive == cutoff for w in primary)
        daily = sorted((w for w in periods if w.window_role == "trend"), key=lambda w: w.start_at)
        assert len(daily) == 15 and daily[0].start_at == window.start_at
        assert all(a.end_at_exclusive == b.start_at for a, b in zip(daily, daily[1:]))
        assert daily[-1].end_at_exclusive == cutoff
    assert result.report_snapshot.report_family == "sales_standard_v1"
    assert (
        store.get_snapshot_v4(
            result.report_snapshot.report_snapshot_id, revision=result.report_snapshot.revision
        )
        == result.report_snapshot
    )
    assert result.request_association.request_id == grant.request_id
    assert audit.events[-1]["action"] == "snapshot_created"
    assert orchestration.released == ["agent-run:standard-sales-evidence"]
    engine.dispose()


class _CanonicalHtmlRenderer:
    def __init__(self) -> None:
        self.report_family: str | None = None

    def render_export(self, model, *, max_detail_rows: int) -> bytes:
        assert max_detail_rows == 100_000
        self.report_family = model.report.report_type
        return b"<html>logistics report</html>"


def test_composite_execution_control_accepts_all_three_report_query_specs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, report_plan, policy, _, common = _standard_report_compilation(
        monkeypatch,
        "day",
    )
    _, grant, runtime, row_refs, field_refs = common
    first = compilation.inputs[0]
    request = RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        agent_run_id="run:shared-report-coordinator",
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=report_plan.query_envelope_ref.artifact_hash,
        context_packet_id="context:shared-report-coordinator",
        context_packet_revision=1,
    )
    binding = bind_execution_plan_v2(
        compilation.plan,
        binding_id="binding:shared-report-coordinator",
        grant=grant,
        request_ref=request,
        runtime_ref=runtime,
        query_spec=first.query_spec,
        data_profiles=(first.data_profile,),
        source_bindings=(first.source_binding,),
        row_policies=row_refs,
        field_policies=field_refs,
        route_plan_id=report_plan.route_plan_ref.artifact_id,
        route_plan_revision=report_plan.route_plan_ref.revision,
        route_plan_hash=report_plan.route_plan_ref.artifact_hash,
    )
    control = build_execution_control_context_v2(
        compilation.plan,
        context_id="control:shared-report-coordinator",
        binding=binding,
        grant=grant,
        query_spec=first.query_spec,
        data_profiles=(first.data_profile,),
        source_bindings=(first.source_binding,),
        row_policies=row_refs,
        field_policies=field_refs,
        validated_at=grant.issued_at,
    )
    context = ToolExecutionContextV2(
        control=control,
        effective_query="governed sales daily report",
        source_ids=first.resolved_policies.source_ids,
        entity_refs=first.resolved_policies.entity_ids,
        period_start=policy.primary_window.start_at.date(),
        period_end=(policy.primary_window.end_at_exclusive - timedelta(microseconds=1)).date(),
    )
    tool = _ReportQueryProbe()
    batch = asyncio.run(
        PlanExecutor([], tools_v2=[tool], clock=lambda: grant.issued_at).execute_v2(
            compilation.plan,
            context,
            compilation.node_inputs,
            runtime,
        )
    )

    assert len(tool.query_ids) == len(compilation.plan.nodes)
    assert set(tool.query_ids) == {
        "sales_order_count_by_month",
        "sales_amount_total_by_month",
        "sales_actual_payable_by_month",
    }
    assert {item.status for item in batch.results} == {"failed"}


class _ReportQueryProbe:
    tool_name = "descriptive_analytics"
    supports_timezone_aware_datetime_parameters = True
    capability_ref = CapabilityRef(
        capability_id="descriptive_analytics",
        capability_version="v2",
        adapter_id="report-query-probe",
        adapter_version="v1",
    )

    def __init__(self) -> None:
        self.query_ids: list[str] = []

    async def execute_v2(
        self,
        _node,
        _context,
        typed_input,
        _runtime_lineage_ref,
        _cancellation: ExecutionCancellation,
        **_kwargs,
    ):
        assert isinstance(typed_input, GovernedAnalyticsExecutionInputV2)
        self.query_ids.append(typed_input.query_spec.query_id)
        raise RuntimeError("probe stops after the execution-control boundary")


def test_shared_coordinator_audits_execution_submission_and_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, report_plan, policy, metric_sources, common = _standard_report_compilation(
        monkeypatch,
        "day",
    )
    catalog, grant, runtime, _, _ = common
    request_ref = RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        agent_run_id="run:audit-failure",
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=report_plan.query_envelope_ref.artifact_hash,
        context_packet_id="context:audit-failure",
        context_packet_revision=1,
    )
    monkeypatch.setattr(coordinator_module, "_period_policy", lambda *_args, **_kwargs: policy)
    monkeypatch.setattr(coordinator_module, "_runtime_lineage", lambda *_args: runtime)
    monkeypatch.setattr(
        coordinator_module,
        "_metric_sources",
        lambda **_kwargs: (metric_sources, catalog),
    )
    monkeypatch.setattr(
        coordinator_module,
        "compile_standard_sales_report_plan",
        lambda **_kwargs: compilation,
    )
    monkeypatch.setattr(
        coordinator_module,
        "_execution_request_ref",
        lambda *_args: request_ref,
    )
    monkeypatch.setattr(coordinator_module, "canonical_sha256", lambda _value: "f" * 64)
    envelope = SimpleNamespace(
        request_context=SimpleNamespace(
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            received_at=grant.issued_at,
        ),
        actor_context=SimpleNamespace(actor_id=grant.actor_id),
    )
    runtime_input = GovernedStandardReportRuntimeInput(
        query_envelope=envelope,
        context_packet=SimpleNamespace(),
        route_plan=SimpleNamespace(
            request_ref=request_ref,
            query_resolution=SimpleNamespace(effective_query="sales report"),
            route_plan_id=report_plan.route_plan_ref.artifact_id,
            revision=report_plan.route_plan_ref.revision,
        ),
    )
    orchestration = _FailingOrchestration()
    audit = _AuditProbe()
    coordinator = GovernedStandardReportCoordinator(
        orchestration=orchestration,
        closure_provider=_ClosureProvider(metric_sources),
        analysis_coordinator=SimpleNamespace(),
        delivery_coordinator=SimpleNamespace(),
        report_service=SimpleNamespace(),
        audit_store=audit,
        organization_id="org-1",
        clock=lambda: grant.issued_at,
    )

    with pytest.raises(RuntimeError, match="execution failed"):
        asyncio.run(
            coordinator.generate(
                runtime_input=runtime_input,
                grant=grant,
                report_request_plan=report_plan,
            )
        )

    assert [item["action"] for item in audit.events] == [
        "request_resolved",
        "execution_submitted",
        "execution_failed",
    ]
    assert {item["request_id"] for item in audit.events} == {grant.request_id}
    assert {item["trace_id"] for item in audit.events} == {grant.trace_id}
    assert audit.events[-1]["outcome"] == "failed"
    assert orchestration.released == [request_ref.agent_run_id]


class _ClosureProvider:
    def __init__(self, metric_sources) -> None:
        self._closures = {item.query_id: item.closure for item in metric_sources}

    def resolve(self, *, query_id, **_kwargs):
        return self._closures[query_id]


class _FailingOrchestration:
    def __init__(self) -> None:
        self.released: list[str] = []

    async def execute_v2(self, *_args, **_kwargs):
        raise RuntimeError("execution failed")

    def release(self, agent_run_id: str) -> None:
        self.released.append(agent_run_id)
