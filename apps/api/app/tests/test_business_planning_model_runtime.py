"""Real local policy/audit plumbing with synthetic SQL and fake HTTP only."""

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.application.execution.execution_planning_model_sources import (
    execution_planning_request_binding,
)
from app.infrastructure.llm.model_runtime_scope import published_model_scope
from app.infrastructure.persistence.tables import NetworkPolicyAuditRow
from app.tests.test_business_planning_inputs import fixture, build
from app.tests.test_dynamic_analysis_model_loop import ResultDrivenFakeClient
from app.tests.test_execution_planning_model_runtime import _runtime
from app.tests.test_network_mode_context import (
    configured as shared_configured,
    harness as shared_harness,
)

configured = shared_configured
harness = shared_harness


@pytest.mark.parametrize("first,second", [(Decimal("80"), "2025-09"), (Decimal("120"), "2025-11")])
def test_same_request_loop_uses_governed_transport_and_hash_only_audit(
    configured, monkeypatch, first, second
):
    client = ResultDrivenFakeClient()
    run = _runtime(configured, monkeypatch, observed=False, client=client, method="intranet")
    binding = next(
        b
        for b in run.runtime.snapshot.policy_bindings("intranet")
        if b.purpose == "analysis_planning"
    )
    h = fixture(monkeypatch, first=first, context=run.runtime.context, model_binding=binding)
    with execution_planning_request_binding(h.binding), published_model_scope(run.runtime.resolve):
        outcome = asyncio.run(build(h).run(cancellation=h.env.h.cancellation))
    assert outcome.receipt.stop_reason == "completed"
    assert [q.params[0][:7] for q in h.calls] == ["2025-10", second]
    assert len(client.calls) == outcome.receipt.budget.model_steps_used == 3
    assert configured.source_reads == 0
    with configured.sessions() as session:
        rows = session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.request_id == run.runtime.context.request_id,
                NetworkPolicyAuditRow.operation.like("business_planning_%"),
            )
        ).all()
    assert len(rows) == 24  # four hashes at both authorize boundaries of three calls
    assert {row.operation for row in rows} == {
        "business_planning_input",
        "business_planning_approval",
        "business_planning_destination",
        "business_planning_prompt",
    }
    # Every object identifier is exactly call hash : proof hash, never raw prompt/value.
    for row in rows:
        assert len(row.object_id) == 129 and row.object_id[64] == ":"
        assert all(c in "0123456789abcdef:" for c in row.object_id)


def test_audit_failure_prevents_fake_send_and_tool_dispatch(configured, monkeypatch):
    client = ResultDrivenFakeClient()
    run = _runtime(configured, monkeypatch, observed=False, client=client, method="intranet")
    binding = next(
        b
        for b in run.runtime.snapshot.policy_bindings("intranet")
        if b.purpose == "analysis_planning"
    )
    h = fixture(monkeypatch, context=run.runtime.context, model_binding=binding)

    def fail(*args, **kwargs):
        raise OperationalError("synthetic audit failure", {}, None)

    monkeypatch.setattr(configured.network_store, "record_decision", fail)
    with execution_planning_request_binding(h.binding), published_model_scope(run.runtime.resolve):
        outcome = asyncio.run(build(h).run(cancellation=h.env.h.cancellation))
    assert outcome.receipt.stop_reason == "planner_unavailable"
    assert outcome.receipt.budget.model_steps_used == 1
    assert client.calls == h.calls == []


def test_revocation_between_adapter_and_transport_checks_prevents_send(configured, monkeypatch):
    client = ResultDrivenFakeClient()
    run = _runtime(configured, monkeypatch, observed=False, client=client, method="intranet")
    binding = next(
        b
        for b in run.runtime.snapshot.policy_bindings("intranet")
        if b.purpose == "analysis_planning"
    )
    h = fixture(monkeypatch, context=run.runtime.context, model_binding=binding)
    request = client.request_json

    def revoked(*args, **kwargs):
        h.current[0] = None
        return request(*args, **kwargs)

    monkeypatch.setattr(client, "request_json", revoked)
    with execution_planning_request_binding(h.binding), published_model_scope(run.runtime.resolve):
        outcome = asyncio.run(build(h).run(cancellation=h.env.h.cancellation))
    assert outcome.receipt.stop_reason == "planner_unavailable"
    assert outcome.receipt.budget.model_steps_used == 1
    assert client.calls == h.calls == []
