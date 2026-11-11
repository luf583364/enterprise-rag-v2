"""Reviewable synthetic traces, exported only inside pytest's hermetic setup.

Run this test through pytest, not by importing and invoking its fixture directly.
The planner's branches are deterministic test code, never real model acceptance.
"""

import asyncio
from contextvars import copy_context
from decimal import Decimal
import json
import socket

from app.application.execution.execution_planning_model_sources import (
    execution_planning_request_binding,
)
from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.llm.model_runtime_scope import published_model_scope
from app.tests.test_business_planning_inputs import build, fixture


def test_export_paired_synthetic_business_planning_traces(monkeypatch, tmp_path, record_property):
    def no_network(*args, **kwargs):
        raise AssertionError("synthetic trace export forbids network connections")

    records = []
    for first, second in [("80", "2025-09"), ("120", "2025-11")]:
        with monkeypatch.context() as patch:
            h = fixture(patch, first=Decimal(first))
            events = []
            complete = h.model.complete
            execute = GovernedAnalyticsToolV2.execute_v2

            def recorded_complete(request):
                proposal = json.loads(complete(request))
                events.append(
                    {
                        "event": "planner_stub_proposal",
                        "input": h.inputs[-1],
                        "proposal": proposal,
                    }
                )
                return json.dumps(proposal)

            async def recorded_execute(
                self, node, context, typed_input, lineage, cancellation, **kwargs
            ):
                result = await execute(
                    self, node, context, typed_input, lineage, cancellation, **kwargs
                )
                events.append(
                    {
                        "event": "synthetic_tool_result",
                        "result_hash": canonical_sha256(result),
                        "query_period_start": typed_input.query_spec.period_start.isoformat(),
                        "query_period_end_exclusive": typed_input.query_spec.period_end_exclusive.isoformat(),
                    }
                )
                return result

            patch.setattr(h.model, "complete", recorded_complete)
            patch.setattr(GovernedAnalyticsToolV2, "execute_v2", recorded_execute)
            # Windows asyncio creates a local socketpair for its own wakeups.
            # Construct it first; deny every connection during the actual loop.
            with asyncio.Runner() as runner:
                with patch.context() as network_guard:
                    network_guard.setattr(socket.socket, "connect", no_network)
                    network_guard.setattr(socket.socket, "connect_ex", no_network)
                    with (
                        execution_planning_request_binding(h.binding),
                        published_model_scope(lambda purpose, evidence: h.model),
                    ):
                        outcome = runner.run(
                            build(h).run(cancellation=h.env.h.cancellation), context=copy_context()
                        )

            assert outcome.receipt.stop_reason == "completed"
            assert outcome.receipt.budget.execution.total_calls == len(h.calls) == 2
            assert outcome.receipt.budget.model_steps_used == len(h.inputs) == 3
            assert [q.params[0][:7] for q in h.calls] == ["2025-10", second]
            assert [e["event"] for e in events] == [
                "planner_stub_proposal",
                "synthetic_tool_result",
                "planner_stub_proposal",
                "synthetic_tool_result",
                "planner_stub_proposal",
            ]
            assert [len(v["observations"]) for v in h.inputs] == [0, 1, 2]
            assert h.inputs[1]["observations"][0]["points"][0]["value_decimal"] == first
            assert [e["proposal"]["action"] for e in events if "proposal" in e] == [
                "execute",
                "execute",
                "finish",
            ]
            records.append(
                {
                    "first_synthetic_value": first,
                    "events": events,
                    "actual_stub_sql_parameters": [list(q.params) for q in h.calls],
                    "stop_reason": outcome.receipt.stop_reason,
                    "final_budget": outcome.receipt.budget.model_dump(mode="json"),
                }
            )

    # Identical initial request; only the synthetic first result controls the stub branch.
    assert records[0]["events"][0]["input"] == records[1]["events"][0]["input"]
    payload = {
        "schema_version": "business-planning-synthetic-review-trace.v1",
        "classification": "SYNTHETIC_SQL_AND_MODEL_STUB_NOT_REAL_ACCEPTANCE",
        "limitations": [
            "Planner branches are hardcoded test doubles, not model capability evidence.",
            "SQL executor returns synthetic rows; no Oracle or real business query occurs.",
            "No real A/B acceptance, production permission, Evidence delivery or enablement is claimed.",
        ],
        "cases": records,
    }
    encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    assert all(
        value not in encoded
        for value in ["LF_CESHI", "ORDER_NUM", "BUY_COMPANY_NAME", "api_key", "Bearer "]
    )
    destination = tmp_path / "business-synthetic-traces.json"
    destination.write_text(encoded, encoding="utf-8")
    assert json.loads(destination.read_text(encoding="utf-8")) == payload
    record_property("synthetic_trace_path", str(destination))
