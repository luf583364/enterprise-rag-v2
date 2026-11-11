"""Report execution checks precise datetime support on its selected SQL slot."""

import asyncio
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.orchestration.governed_analytics_chat_primary import (
    request_catalog_for_execution_input,
)
from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2
from app.application.data_services.lf_runtime_closure import ResolvedLfRuntimeClosure
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef
from app.domain.db.catalog import QueryCatalog
from app.domain.db.executor import RoutingSqlExecutor
from app.domain.db.sql_builder import SqlQuery
from app.infrastructure.db.oracle_executor import OracleConfig, OracleSqlExecutor
from app.tests.test_oracle_executor import _Connection, _Engine, _Result
from app.tests.test_sales_report_interaction_v1 import _compilation_v2


class _SyntheticSql:
    def __init__(self, precise: bool | None) -> None:
        if precise is not None:
            self.supports_timezone_aware_datetime_parameters = precise
        self.calls: list[SqlQuery] = []

    def execute(self, query: SqlQuery, *, cancellation_token=None) -> list[list]:
        self.calls.append(query)
        assert cancellation_token is not None
        boundaries = tuple(datetime.fromisoformat(value) for value in query.params)
        assert boundaries and all(value.utcoffset() is not None for value in boundaries)
        return [[min(boundaries).strftime("%Y-%m"), Decimal("3")]]


def _report_node_context(monkeypatch):
    compilation, report_plan = _compilation_v2(monkeypatch, "2025年6月1日销售日报")
    node = compilation.plan.nodes[0]
    typed_input = compilation.node_inputs[node.node_id]
    plan = ExecutionPlan.model_validate(
        {
            **compilation.plan.model_dump(),
            "shape": "single",
            "nodes": [node],
            "dependencies": {node.node_id: []},
            "required_evidence_ids": node.requirement_ids,
            "requirement_types": {
                key: compilation.plan.requirement_types[key] for key in node.requirement_ids
            },
            "max_calls": 1,
        }
    )
    grant = typed_input.scope_grant
    request_ref = RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        agent_run_id="run:report-precise-datetime",
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=report_plan.query_envelope_ref.artifact_hash,
        context_packet_id="context:report-precise-datetime",
        context_packet_revision=1,
    )
    artifacts = {
        "grant": grant,
        "query_spec": typed_input.query_spec,
        "data_profiles": (typed_input.data_profile,),
        "source_bindings": (typed_input.source_binding,),
        "row_policies": typed_input.row_policy_refs,
        "field_policies": typed_input.field_policy_refs,
    }
    binding = bind_execution_plan_v2(
        plan,
        binding_id="binding:report-precise-datetime",
        request_ref=request_ref,
        runtime_ref=typed_input.runtime_lineage,
        route_plan_id=report_plan.route_plan_ref.artifact_id,
        route_plan_revision=report_plan.route_plan_ref.revision,
        route_plan_hash=report_plan.route_plan_ref.artifact_hash,
        **artifacts,
    )
    control = build_execution_control_context_v2(
        plan,
        context_id="control:report-precise-datetime",
        binding=binding,
        validated_at=grant.issued_at,
        **artifacts,
    )
    window = typed_input.report_window
    assert window is not None
    context = ToolExecutionContextV2(
        control=control,
        effective_query="synthetic daily sales report",
        source_ids=typed_input.resolved_policies.source_ids,
        entity_refs=typed_input.resolved_policies.entity_ids,
        period_start=window.start_at.date(),
        period_end=(window.end_at_exclusive - timedelta(microseconds=1)).date(),
    )
    return plan, node, typed_input, context


@pytest.mark.parametrize(
    (
        "selected_precise",
        "unrelated_precise",
        "selected_present",
        "expected_status",
        "catalog_available",
    ),
    [
        pytest.param(True, False, True, "ok", True, id="selected-supported-unrelated-unsupported"),
        pytest.param(
            False, True, True, "denied", True, id="selected-unsupported-unrelated-supported"
        ),
        pytest.param(None, True, False, "denied", True, id="selected-slot-missing"),
        pytest.param(True, None, True, "ok", True, id="unrelated-capability-missing"),
        pytest.param(True, True, True, "denied", False, id="server-catalog-unavailable"),
    ],
)
def test_real_report_tool_routes_precise_datetime_support_to_selected_slot(
    monkeypatch,
    selected_precise,
    unrelated_precise,
    selected_present,
    expected_status,
    catalog_available,
):
    plan, node, typed_input, context = _report_node_context(monkeypatch)
    catalog = request_catalog_for_execution_input(typed_input)
    selected_slot = catalog.execution_db_slot(typed_input.query_spec.query_id)
    selected = _SyntheticSql(selected_precise)
    unrelated = _SyntheticSql(unrelated_precise)
    executors = {"unrelated-synthetic-slot": unrelated}
    if selected_present:
        executors[selected_slot] = selected
    router = RoutingSqlExecutor(executors)
    closure = ResolvedLfRuntimeClosure(
        query_id=typed_input.query_spec.query_id,
        source_id=typed_input.query_spec.source_id,
        data_profile=typed_input.data_profile,
        source_binding=typed_input.source_binding,
        data_quality_gate=typed_input.data_quality_gate,
        schema_fingerprint=typed_input.data_profile.schema_fingerprint,
        row_policy_refs=typed_input.row_policy_refs,
        field_policy_refs=typed_input.field_policy_refs,
    )

    def server_catalog(resolved):
        if not catalog_available:
            raise ValueError("synthetic server catalog unavailable")
        return request_catalog_for_execution_input(resolved)

    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=server_catalog,
        executor=router,
        runtime_closure_provider=SimpleNamespace(resolve=lambda **_: closure),
        clock=lambda: typed_input.scope_grant.issued_at,
    )
    batch = asyncio.run(
        PlanExecutor(
            [], tools_v2=[tool], clock=lambda: typed_input.scope_grant.issued_at
        ).execute_v2(
            plan,
            context,
            {node.node_id: typed_input},
            typed_input.runtime_lineage,
        )
    )

    assert len(batch.results) == 1
    result = batch.results[0]
    assert result.status == expected_status
    assert unrelated.calls == []
    if expected_status == "ok":
        assert result.error is None
        assert len(selected.calls) == 1
        assert selected.calls[0].db_slot == selected_slot
        assert result.payload.observations[0].report_window == typed_input.report_window
        assert result.payload.observations[0].value_decimal == Decimal("3")
    else:
        assert selected.calls == []
        assert result.error is not None
        assert result.error.code == "PRECISE_DATETIME_UNAVAILABLE"


def test_real_report_tool_reaches_fixed_oracle_fallback_in_readonly_transaction(monkeypatch):
    plan, node, typed_input, context = _report_node_context(monkeypatch)
    catalog = request_catalog_for_execution_input(typed_input)
    selected_slot = catalog.execution_db_slot(typed_input.query_spec.query_id)
    window = typed_input.report_window
    assert window is not None
    aliases = catalog.execution_result_aliases(typed_input.query_spec.query_id)
    connection = _Connection(
        _Result(((window.start_at.strftime("%Y-%m"), Decimal("3")),), columns=aliases)
    )
    oracle = OracleSqlExecutor(
        OracleConfig(user="readonly", dsn="synthetic", query_timeout=20),
        catalog=QueryCatalog([]),
        engine=_Engine(connection),
    )
    closure = ResolvedLfRuntimeClosure(
        query_id=typed_input.query_spec.query_id,
        source_id=typed_input.query_spec.source_id,
        data_profile=typed_input.data_profile,
        source_binding=typed_input.source_binding,
        data_quality_gate=typed_input.data_quality_gate,
        schema_fingerprint=typed_input.data_profile.schema_fingerprint,
        row_policy_refs=typed_input.row_policy_refs,
        field_policy_refs=typed_input.field_policy_refs,
    )
    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=request_catalog_for_execution_input,
        executor=RoutingSqlExecutor({selected_slot: oracle}),
        runtime_closure_provider=SimpleNamespace(resolve=lambda **_: closure),
        clock=lambda: typed_input.scope_grant.issued_at,
    )

    batch = asyncio.run(
        PlanExecutor(
            [], tools_v2=[tool], clock=lambda: typed_input.scope_grant.issued_at
        ).execute_v2(
            plan,
            context,
            {node.node_id: typed_input},
            typed_input.runtime_lineage,
        )
    )

    assert len(batch.results) == 1
    result = batch.results[0]
    assert result.status == "ok"
    assert result.error is None
    assert len(connection.calls) == 2
    assert connection.calls[0] == ("SET TRANSACTION READ ONLY", None)
    sql, params = connection.calls[1]
    assert "TO_TIMESTAMP(SUBSTR(:p0, 1, 26)," in sql
    assert "TO_TIMESTAMP(SUBSTR(:p1, 1, 26)," in sql
    assert "%s" not in sql
    assert params == {
        "p0": window.start_at.isoformat(timespec="microseconds"),
        "p1": window.end_at_exclusive.isoformat(timespec="microseconds"),
    }
    assert connection.driver.call_timeout == typed_input.query_spec.budget.timeout_ms
    observation = result.payload.observations[0]
    assert observation.report_window == window
    assert observation.period_start == window.start_at.date()
    assert observation.period_end == (window.end_at_exclusive - timedelta(microseconds=1)).date()
    assert observation.value_decimal == Decimal("3")
