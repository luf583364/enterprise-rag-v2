from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.query_routing.controlled_data_query_service import (
    ControlledDataQueryConflict,
    ControlledDataQueryDenied,
    ControlledDataQueryService,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimary,
)
from app.application.orchestration.governed_sales_artifact_codecs import (
    governed_analytics_artifact_codecs,
)
from app.application.data_services.lf_analytics_request import select_lf_metric_request
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
)
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.agent_run.state_v3 import AgentRunStateV3
from app.domain.agent_run.state_v4 import AgentRunStateV4
from app.domain.db.catalog import LF_SALES_SOURCE_ID
from app.domain.identity.models import UserRole, UserStatus
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    SalesDataQueryV1,
    LogisticsDataQueryV1,
    StructuredDataQueryEnvelopeV1,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_answer_view_model_contract_v2 import _answer
from app.tests.test_five_layer_runtime_v3 import _route_ready_state
from app.tests.test_query_envelope_service import _principal, _runtime

NOW = datetime(2026, 10, 19, tzinfo=UTC)


def _request(**updates):
    return SalesDataQueryV1.model_validate(
        {
            "rule_id": "sales_amount_total",
            "definition_hash": "a" * 64,
            "period_start": "2024-01-01",
            "period_end_exclusive": "2024-04-01",
            **updates,
        }
    )


def _context():
    return AuthorizationContext(
        actor_id="owner-1",
        actor_username="admin",
        user_status=UserStatus.ACTIVE,
        role_keys=("builtin:super_admin",),
        capability_keys=frozenset(),
        authorization_revision=2,
    )


def _service(primary, *, enabled=True, rule_access=None, source_id=LF_SALES_SOURCE_ID):
    registry = AgentRunRegistry(
        roles={
            "admin": RolePolicy(
                capabilities={"descriptive_analytics"},
                row_policy_refs=frozenset({"row-policy:analyst-smoke-v1"}),
                field_policy_refs=frozenset({"field-policy:analyst-smoke-v1"}),
            )
        },
        sources=[
            SourceRegistration(
                source_id=source_id,
                source_type="analytics",
                status="enabled" if enabled else "disabled",
            )
        ],
    )
    goal_registry = GoalRegistry.from_yaml(
        Path(__file__).parents[2] / "config/goal_registry.example.yaml"
    )
    return ControlledDataQueryService(
        primary=primary,
        authorization=AuthorizedScopeService(registry),
        resource_authorization=ResourceAuthorizationRuntimeService(mode="legacy"),
        validator=RoutePlanValidator(goal_registry),
        rule_access=rule_access
        or (
            lambda actor, rule_id: SimpleNamespace(
                rule_id=rule_id,
                rule_version="1",
                definition_hash="a" * 64,
            )
        ),
        clock=lambda: NOW,
    )


def _kwargs(request_id="request-1"):
    return dict(
        principal=_principal("owner-1", UserRole.ADMIN),
        authorization_context=_context(),
        runtime_snapshot=_runtime(),
        request_id=request_id,
        root_span_id="span-1",
    )


@pytest.mark.parametrize(
    "updates",
    [
        {"sql": "SELECT * FROM orders"},
        {"grant": {"role": "admin"}},
        {"source_id": "other-source"},
        {"rule_id": "shipment_count"},
        {"rule_version": "2"},
        {"period_start": "2024-01-02"},
        {"period_start": "2023-12-01"},
        {"period_end_exclusive": "2026-02-01"},
        {"period_end_exclusive": "2024-01-01"},
        {"granularity": "day"},
    ],
)
def test_contract_rejects_execution_authority_and_unpublished_parameters(updates):
    with pytest.raises(ValidationError):
        _request(**updates)


@pytest.mark.parametrize(
    "metric",
    [
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
        "shipment_count",
        "delivery_quantity_total",
    ],
)
def test_typed_query_uses_existing_scope_validator_and_primary_without_memory_or_nlp(
    monkeypatch, metric
):
    answer = _answer()[-1]
    observed = []

    def forbidden(*args, **kwargs):
        raise AssertionError("structured query must not reparse natural language")

    monkeypatch.setattr(
        "app.application.query_routing.analysis_directive_service.select_lf_analytics_request",
        forbidden,
    )

    class Primary:
        async def run(self, **kwargs):
            observed.append(kwargs)
            envelope, packet, route = (
                kwargs["query_envelope"],
                kwargs["context_packet"],
                kwargs["route_plan"],
            )
            assert type(envelope) is StructuredDataQueryEnvelopeV1
            assert (
                StructuredDataQueryEnvelopeV1.model_validate_json(envelope.model_dump_json())
                == envelope
            )
            assert envelope.conversation_context is None
            assert envelope.data_query.definition_hash == "a" * 64
            assert packet.envelope.session_id is None
            assert not packet.selected_turns and packet.total_turns == 0
            assert route.request_ref.query_envelope_hash == canonical_sha256(envelope)
            selection = select_lf_metric_request(envelope.data_query.rule_id)
            directive = AnalysisDirectiveService().build_v2(route, selection=selection).directive
            assert directive.metric_refs[0].metric_id == metric
            assert directive.requested_output_shapes == ("answer", "table", "chart")
            return answer

    selection = select_lf_metric_request(metric)
    request = _request().model_dump(exclude={"schema_version", "rule_id"})
    request_type = (
        SalesDataQueryV1 if selection.subject_ref == "sales_order" else LogisticsDataQueryV1
    )
    result = asyncio.run(
        _service(Primary(), source_id=selection.source_id).query(
            request_type(rule_id=metric, **request),
            **_kwargs(answer.request_id),
        )
    )
    assert result.answer_view == answer
    assert result.source_id == selection.source_id
    assert observed[0]["grant"].authorized_source_ids == (selection.source_id,)
    assert observed[0]["route_plan"].goals[0].evidence_requirements[0].subject_refs == (
        selection.subject_ref,
    )
    assert result.schema_version == (
        "sales-data-result.v1"
        if selection.subject_ref == "sales_order"
        else "logistics-data-result.v1"
    )


def test_logistics_contract_rejects_sales_metrics_extra_authority_and_invalid_periods():
    request = _request().model_dump(exclude={"schema_version", "rule_id"})
    for update in (
        {"rule_id": "sales_order_count"},
        {"sql": "select secret"},
        {"period_start": "2023-01-01"},
        {"period_start": "2024-01-02"},
        {"schema_version": "sales-data-query.v1"},
    ):
        with pytest.raises(ValidationError):
            LogisticsDataQueryV1.model_validate({**request, "rule_id": "shipment_count", **update})


def test_logistics_query_cannot_use_a_sales_only_grant():
    request = LogisticsDataQueryV1(
        **_request().model_dump(exclude={"schema_version", "rule_id"}), rule_id="shipment_count"
    )

    class Primary:
        async def run(self, **kwargs):
            pytest.fail("logistics must not execute with a sales-only grant")

    with pytest.raises(ControlledDataQueryDenied):
        asyncio.run(_service(Primary()).query(request, **_kwargs()))


@pytest.mark.parametrize("change_during_query", [False, True])
def test_typed_query_checks_definition_before_and_after_shared_execution(change_during_query):
    current = SimpleNamespace(
        rule_id="sales_amount_total", rule_version="1", definition_hash="a" * 64
    )
    calls = []

    class Primary:
        async def run(self, **kwargs):
            calls.append(kwargs)
            current.definition_hash = "b" * 64
            return _answer()[-1]

    if not change_during_query:
        current.definition_hash = "b" * 64
    with pytest.raises(ControlledDataQueryConflict):
        asyncio.run(
            _service(Primary(), rule_access=lambda *args: current).query(_request(), **_kwargs())
        )
    assert len(calls) == int(change_during_query)


def test_query_requires_explicit_definition_hash():
    request = _request().model_dump()
    request.pop("definition_hash")
    with pytest.raises(ValidationError):
        SalesDataQueryV1.model_validate(request)


def test_unavailable_source_is_denied_before_primary():
    class Primary:
        async def run(self, **kwargs):
            raise AssertionError("denied query must not enter execution")

    with pytest.raises(ControlledDataQueryDenied):
        asyncio.run(_service(Primary(), enabled=False).query(_request(), **_kwargs()))


@pytest.mark.parametrize(
    "query,metric",
    [
        ("2024年1月销售额", "sales_amount_total"),
        ("2024年1月物流运单数", "shipment_count"),
        ("2024年1月实际出库量", "delivery_quantity_total"),
    ],
)
def test_rule_revocation_before_delivery_prevents_return_of_completed_answer(query, metric):
    calls = []

    def guard(envelope, rules):
        calls.append(rules)
        if len(calls) == 2:
            raise ControlledDataQueryDenied("DATA_QUERY_RULE_REVOKED")

    primary = GovernedAnalyticsChatPrimary(
        runtime=None,
        artifacts=None,
        closure_provider=None,
        query_access_guard=guard,
    )

    async def completed(**kwargs):
        return _answer()[-1]

    primary._run = completed
    route = SimpleNamespace(query_resolution=SimpleNamespace(effective_query=query))
    with pytest.raises(ControlledDataQueryDenied):
        asyncio.run(
            primary.run(
                query_envelope=object(), context_packet=object(), route_plan=route, grant=object()
            )
        )
    assert calls == [(metric,), (metric,)]


def test_new_ingress_codec_is_exact_and_old_state_schema_still_rejects_it():
    codecs = governed_analytics_artifact_codecs()
    structured = next(
        c for c in codecs if c.artifact_schema_version == "structured-data-query-envelope.v1"
    )
    assert structured.model_type is StructuredDataQueryEnvelopeV1
    state = _route_ready_state().model_dump()
    state["query_envelope_ref"]["artifact_schema_version"] = "structured-data-query-envelope.v1"
    with pytest.raises(ValidationError):
        AgentRunStateV3.model_validate(state)
    state["schema_version"] = "agent-run-state.v4"
    assert (
        AgentRunStateV4.model_validate(state).query_envelope_ref.artifact_schema_version
        == "structured-data-query-envelope.v1"
    )


@pytest.mark.parametrize(
    "metric", ["sales_amount_total", "shipment_count", "delivery_quantity_total"]
)
def test_structured_request_compiles_and_seals_real_artifacts_before_shared_runtime(
    monkeypatch, metric
):
    from app.application.orchestration.artifact_resolver import RequestScopedArtifactResolver
    from app.tests.test_governed_analytics_execution_v2 import _fixture

    selection = select_lf_metric_request(metric)
    _, closure, *_ = _fixture(monkeypatch, selection.query_id)
    observed = []

    class RuntimeReached(Exception):
        pass

    class Runtime:
        async def run_v4(self, state, options, *, control):
            observed.append(state)
            assert state.lifecycle == "route_ready"
            assert (
                state.query_envelope_ref.artifact_schema_version
                == "structured-data-query-envelope.v1"
            )
            raise RuntimeReached

        def release_v4(self, *args, **kwargs):
            pass

    primary = GovernedAnalyticsChatPrimary(
        runtime=Runtime(),
        artifacts=RequestScopedArtifactResolver(
            governed_analytics_artifact_codecs(), clock=lambda: NOW
        ),
        closure_provider=SimpleNamespace(resolve=lambda **kwargs: closure),
        clock=lambda: NOW,
    )
    monkeypatch.setattr(
        "app.application.orchestration.governed_analytics_chat_primary.select_lf_analytics_request",
        lambda *args: pytest.fail("structured request must bypass text selector"),
    )
    with pytest.raises(RuntimeReached):
        request_type = (
            SalesDataQueryV1 if selection.subject_ref == "sales_order" else LogisticsDataQueryV1
        )
        request = request_type(
            rule_id=metric, **_request().model_dump(exclude={"schema_version", "rule_id"})
        )
        asyncio.run(_service(primary, source_id=selection.source_id).query(request, **_kwargs()))
    assert len(observed) == 1


def test_tool_rule_guard_blocks_before_database_and_revoked_result_after_database(monkeypatch):
    from datetime import date
    from app.application.execution.governed_analytics_execution_v2 import (
        compile_governed_lf_analytics_execution_v2,
    )
    from app.application.execution.governed_analytics_tool_v2 import (
        GovernedAnalyticsToolV2,
        GovernedAnalyticsToolError,
    )
    from app.domain.agent_run.budget import ExecutionCancellation
    from app.tests.test_governed_analytics_execution_v2 import _fixture, _ref

    catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = _fixture(
        monkeypatch, "sales_amount_total_by_month"
    )
    typed, _ = compile_governed_lf_analytics_execution_v2(
        execution_input_id="test-tool-rule",
        catalog=catalog,
        query_id="sales_amount_total_by_month",
        closure=closure,
        grant=grant,
        query_envelope_ref=_ref(grant.request_id, "structured-data-query-envelope.v1", "c"),
        route_plan_ref=_ref("route:test-tool-rule", "route-plan.v1", "d"),
        directive=directive,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
        resolved_policies=policies,
        period_start=date(2025, 1, 1),
        period_end_exclusive=date(2025, 3, 1),
    )
    calls = []

    def denied(resolved):
        calls.append("denied")
        raise PermissionError("private authorization detail")

    executor = SimpleNamespace(execute=lambda *args, **kwargs: calls.append("sql") or [])
    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=lambda resolved: catalog,
        executor=executor,
        runtime_closure_provider=object(),
        query_access_guard=denied,
    )
    with pytest.raises(GovernedAnalyticsToolError, match="DATA_QUERY_ACCESS_DENIED"):
        tool._preflight(
            node=object(), context=object(), typed_input=typed, runtime_lineage_ref=runtime, now=NOW
        )
    assert calls == ["denied"]
    monkeypatch.setattr(tool, "_preflight", lambda **kwargs: typed)
    monkeypatch.setattr(
        tool, "_compile", lambda resolved: (SimpleNamespace(db_slot="sales_db"), object())
    )
    with pytest.raises(GovernedAnalyticsToolError, match="DATA_QUERY_ACCESS_DENIED"):
        asyncio.run(
            tool.execute_v2(
                object(),
                object(),
                typed,
                runtime,
                ExecutionCancellation(),
                idempotency_key="tool:test",
                execution_round=1,
                superstep=1,
            )
        )
    assert calls == ["denied", "sql", "denied"]


def test_slow_lf_preflight_runs_in_bounded_worker_without_blocking_other_requests():
    import threading
    import anyio

    started, finished, release = threading.Event(), threading.Event(), threading.Event()

    def resolve(**kwargs):
        started.set()
        release.wait(1)
        finished.set()
        return "exact-closure"

    primary = GovernedAnalyticsChatPrimary(
        runtime=None, artifacts=None, closure_provider=SimpleNamespace(resolve=resolve)
    )

    async def exercise():
        async def another_request():
            while not started.is_set():
                await anyio.sleep(0.001)
            assert not finished.is_set(), "schema probe blocked the event loop"
            release.set()

        result, _ = await asyncio.gather(
            primary._resolve_closure(query_id="sales_amount_total_by_month"), another_request()
        )
        return result

    try:
        assert asyncio.run(exercise()) == "exact-closure"
    finally:
        release.set()


def test_lf_preflight_timeout_is_explicit_and_does_not_enter_business_execution(monkeypatch):
    import threading

    release = threading.Event()

    def resolve(**kwargs):
        release.wait(1)
        return "late-closure"

    monkeypatch.setattr(
        "app.application.orchestration.governed_analytics_chat_primary.AgentExecutionBudget",
        lambda: SimpleNamespace(max_elapsed_ms=5),
    )
    primary = GovernedAnalyticsChatPrimary(
        runtime=None, artifacts=None, closure_provider=SimpleNamespace(resolve=resolve)
    )
    try:
        with pytest.raises(Exception, match="LF_ANALYTICS_PREFLIGHT_TIMEOUT"):
            asyncio.run(primary._resolve_closure(query_id="sales_amount_total_by_month"))
    finally:
        release.set()


def test_cancelled_preflights_keep_worker_limit_until_driver_finishes():
    import threading
    import anyio

    release = threading.Event()
    started = []

    def resolve(**kwargs):
        started.append(1)
        release.wait(2)
        return "finished"

    primary = GovernedAnalyticsChatPrimary(
        runtime=None, artifacts=None, closure_provider=SimpleNamespace(resolve=resolve)
    )

    async def exercise():
        tasks = [
            asyncio.create_task(primary._resolve_closure(query_id="sales_amount_total_by_month"))
            for _ in range(4)
        ]
        try:
            with anyio.fail_after(1):
                while len(started) < 4:
                    await anyio.sleep(0.001)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            with pytest.raises(Exception, match="LF_ANALYTICS_PREFLIGHT_BUSY"):
                await primary._resolve_closure(query_id="sales_amount_total_by_month")
            assert len(started) == 4
        finally:
            release.set()
            await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(exercise())
