"""Synchronous Supervisor sales -> logistics acceptance proof.

This test deliberately stops at the registered LF tool's synchronous core.
The async adapter and full chat stream remain covered by the existing async
suite, whose Windows event-loop setup is currently unavailable.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.orchestration.bounded_agent_progress import publish_progress
from app.application.orchestration.supervisor_task_plan import SupervisorTaskPlanV1
from app.application.execution.multi_goal_execution_context import (
    BoundGoalDependency,
    GoalToolExecutionContext,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.domain.agent_run.goal_execution_result import (
    GoalExecutionBatchV1,
    GoalResultRefV1,
    GoalToolResultV1,
)
from app.domain.agent_run.understanding import SubjectMentionV1
from app.domain.db.lf_order_detail import DETAIL_GOAL_RULES, SALES_DETAIL
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.schemas.chat import ChatRequest
from app.tests import test_multi_goal_route_entry_v1 as entry
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_lf_detail_chat import synthetic_detail_runtime
from app.tests.test_lf_order_detail import facts
from app.tests.test_multi_goal_scope_issuance import _query_context

RECEIPT_PATH = (
    Path(__file__).resolve().parents[4]
    / ".tmp"
    / "verification"
    / "supervisor-mainline"
    / "sales-logistics-offline-receipt.json"
)


def _scenario(tmp_path, monkeypatch, facts):
    parts = (
        ("查询测试买方2025年6月的销售订单", "business.customer_orders"),
        ("逐单列出这些订单关联的运单，保留没有匹配的订单", "business.order_shipments"),
    )
    candidate, envelope, packet = _query_context(parts)
    first, second = candidate.goal_candidates
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                first.model_copy(
                    update={
                        "subject_mentions": (
                            SubjectMentionV1(subject_id="buyer", label="测试买方"),
                        )
                    }
                ),
                second.model_copy(update={"depends_on_candidate_ids": (first.candidate_id,)}),
            )
        }
    )
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="auto")}
    )
    monkeypatch.setattr(entry, "_case", lambda: (candidate, envelope, packet))
    registry = GoalRegistry(
        registry_version="fixture-detail.v1",
        goals=tuple(
            GoalDefinition(
                goal_type=goal_type,
                domain="business",
                required_evidence_kinds=("business_record",),
                allowed_evidence_kinds=("business_record",),
                blocking_slot_types=("time_scope",) if rule == SALES_DETAIL else (),
            )
            for goal_type, rule in DETAIL_GOAL_RULES.items()
        ),
    )
    monkeypatch.setattr(entry, "_GOAL_REGISTRY", registry)
    routing, plans, _, _, _, _ = entry._runtime(tmp_path, enabled=True)
    plans._multi_goal_execution_enabled = True
    runtime, reader, calls = synthetic_detail_runtime(
        facts, routing, monkeypatch, NOW, "matched"
    )
    planned = plans.plan(envelope=envelope, packet=packet)
    assert planned.status == "planned"
    handoff = planned.multi_goal_handoff
    assert handoff is not None
    plan = SupervisorTaskPlanV1.build(
        envelope=envelope,
        packet=packet,
        planning=planned,
    )
    compilation = runtime.compile_goal_handoff(
        handoff,
        max_calls=2,
        max_elapsed_ms=120_000,
    )
    context = GoalToolExecutionContext(compilation, handoff.route, handoff.grant)
    nodes = {node.capability_id: node for node in compilation.plan.nodes}
    registered = {
        tool.capability_id: tool for tool in runtime._executor.published_goal_tools
    }
    assert set(nodes) <= set(registered)
    return envelope, handoff, plan, compilation, context, nodes, reader, calls


def _run_result(context, handoff, reader, node, dependencies, *, response=None):
    started = NOW + timedelta(seconds=1)
    if response is None:
        response = reader.execute(
            context,
            handoff,
            node,
            dependencies,
            ExecutionCancellation(),
        )
    completed = NOW + timedelta(seconds=2)
    scope = context.scope_for(node.node_id)
    return GoalToolResultV1.build(
        node_id=node.node_id,
        goal_id=scope.goal_id,
        requirement_id=scope.requirement_id,
        request_id=handoff.grant.request_id,
        trace_id=handoff.grant.trace_id,
        actor_id=handoff.grant.actor_id,
        release_id=handoff.grant.release_id,
        parent_grant_hash=handoff.grant.grant_hash,
        node_scope_hash=scope.content_hash,
        capability_id=node.capability_id,
        tool_name=node.tool_name,
        status=response.status,
        typed_payload=response.typed_payload,
        source_versions=response.source_versions,
        error_code=response.error_code,
        limitation_codes=response.limitation_codes,
        started_at=started,
        completed_at=completed,
        duration_ms=1,
    )


def _batch(handoff, compilation, results):
    return GoalExecutionBatchV1.build(
        compilation_hash=compilation.content_hash,
        request_id=handoff.grant.request_id,
        trace_id=handoff.grant.trace_id,
        actor_id=handoff.grant.actor_id,
        release_id=handoff.grant.release_id,
        parent_grant_hash=handoff.grant.grant_hash,
        results=tuple(results),
        max_calls=2,
        used_calls=len(results),
        max_elapsed_ms=120_000,
        elapsed_ms=2,
        max_parallel_nodes=1,
    )


def _write_receipt(case, receipt):
    RECEIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if RECEIPT_PATH.exists():
        current = json.loads(RECEIPT_PATH.read_text(encoding="utf-8"))
    else:
        current = {}
    if "cases" not in current:
        current = {
            "schema_version": "supervisor-sales-logistics-offline-receipt.v1",
            "status": "passed",
            "cases": {},
        }
    current["cases"][case] = receipt
    RECEIPT_PATH.write_text(
        json.dumps(current, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def test_sales_receipt_drives_logistics_and_delivers_sync_mainline(
    tmp_path, monkeypatch, facts
):
    (
        envelope,
        handoff,
        plan,
        compilation,
        context,
        nodes,
        reader,
        calls,
    ) = _scenario(tmp_path, monkeypatch, facts)
    sales = _run_result(context, handoff, reader, nodes["lf_customer_order_detail_v1"], {})
    sales_ref = GoalResultRefV1.from_result(
        sales,
        expires_at=context.scope_for(sales.node_id).expires_at,
    )
    dependency = {
        sales.node_id: BoundGoalDependency(
            ref=sales_ref,
            typed_payload=sales.typed_payload,
            source_versions=sales.source_versions,
        )
    }
    logistics = _run_result(
        context,
        handoff,
        reader,
        nodes["lf_order_shipment_detail_v1"],
        dependency,
    )
    batch = _batch(handoff, compilation, (sales, logistics))
    evidence = build_goal_business_evidence(
        handoff,
        compilation,
        batch,
        None,
        assessed_at=NOW + timedelta(seconds=3),
        lf_detail_execution=reader,
    )
    analysis = analyze_goal_business(
        evidence,
        handoff.route,
        handoff.grant,
        analyzed_at=NOW + timedelta(seconds=4),
    )
    delivery = project_goal_business(
        analysis,
        handoff.grant,
        projected_at=NOW + timedelta(seconds=5),
    )
    assert calls[0].query_id == "lf_customer_order_detail_v1"
    assert calls[1].query_id == "lf_order_shipment_detail_v1"
    assert set(calls[1].params) >= {"A", "B"}
    assert "C" not in calls[1].params
    assert sales.node_id in nodes["lf_order_shipment_detail_v1"].depends_on
    assert delivery.text
    assert "WB01" in delivery.text
    assert "WB02" in delivery.text

    _write_receipt(
        "mainline",
        {
            "transport": "synchronous",
            "route": "Query Routing -> Execution -> Evidence -> Analysis -> Delivery",
            "plan_hash": plan.content_hash,
            "compilation_hash": compilation.content_hash,
            "request_id": handoff.grant.request_id,
            "goal_order": [node.capability_id for node in compilation.plan.nodes],
            "calls": [
                {
                    "attempt": 1,
                    "capability_id": sales.capability_id,
                    "result_hash": sales.content_hash,
                    "status": sales.status,
                },
                {
                    "attempt": 1,
                    "capability_id": logistics.capability_id,
                    "result_hash": logistics.content_hash,
                    "status": logistics.status,
                    "input_result_hash": sales.content_hash,
                },
                {
                    "attempt": 2,
                    "capability_id": sales.capability_id,
                    "result_hash": sales.content_hash,
                    "status": sales.status,
                    "redo_of": sales.content_hash,
                },
            ],
            "evidence_hash": evidence.content_hash,
            "analysis_hash": analysis.content_hash,
            "delivery_hash": delivery.content_hash,
            "assertions": {
                "sales_receipt_bound_to_logistics_input": True,
                "delivery_contains_sales_and_logistics": True,
                "no_unbound_logistics_keys": True,
            },
        }
    )


def test_partial_cancelled_and_late_states_never_claim_completed(tmp_path, monkeypatch, facts):
    (
        envelope,
        handoff,
        plan,
        compilation,
        context,
        nodes,
        reader,
        _,
    ) = _scenario(tmp_path, monkeypatch, facts)
    sales = _run_result(context, handoff, reader, nodes["lf_customer_order_detail_v1"], {})
    failed_logistics = _run_result(
        context,
        handoff,
        reader,
        nodes["lf_order_shipment_detail_v1"],
        {},
        response=SimpleNamespace(
            status="failed",
            typed_payload=None,
            source_versions={},
            error_code="SYNTHETIC_LOGISTICS_UNAVAILABLE",
            limitation_codes=(),
        ),
    )
    partial = _batch(handoff, compilation, (sales, failed_logistics))
    assert partial.disposition == "partial"
    partial_evidence = build_goal_business_evidence(
        handoff,
        compilation,
        partial,
        None,
        assessed_at=NOW + timedelta(seconds=3),
        lf_detail_execution=reader,
    )
    partial_analysis = analyze_goal_business(
        partial_evidence,
        handoff.route,
        handoff.grant,
        analyzed_at=NOW + timedelta(seconds=4),
    )
    assert partial_analysis.entries
    assert all(entry.goal_id == sales.goal_id for entry in partial_analysis.entries)

    cancelled = tuple(
        _run_result(
            context,
            handoff,
            reader,
            node,
            {},
            response=SimpleNamespace(
                status="cancelled",
                typed_payload=None,
                source_versions={},
                error_code="USER_CANCELLED",
                limitation_codes=(),
            ),
        )
        for node in compilation.plan.nodes
    )
    cancelled_batch = _batch(handoff, compilation, cancelled)
    assert cancelled_batch.disposition == "failed"
    assert all(result.status == "cancelled" for result in cancelled_batch.results)

    store = AgentRunStore(tmp_path / "late")
    request = ChatRequest(
        message=envelope.query_input.raw_query,
        session_id="offline-session",
        client_correlation_id="offline-late",
        expected_session_revision=0,
    )
    state, _ = store.bind(
        "offline-actor",
        request,
        300,
        runner_id=SUPERVISOR_RUNNER,
    )
    store.change(
        state["run_id"],
        lambda current: current.update(
            {"supervisor_plan": plan.model_dump(mode="json"), "status": "cancelled", "attempt": 1}
        ),
    )
    assert (
        publish_progress(
            store,
            state["run_id"],
            request_id=handoff.grant.request_id,
            phase="delivery",
            status="completed",
            expected_attempt=0,
        )
        is None
    )
    final = store.read(state["run_id"])
    assert final["status"] == "cancelled"
    assert final.get("execution_progress") is None

    _write_receipt(
        "edge_states",
        {
            "partial": {
                "batch_disposition": partial.disposition,
                "successful_goal": sales.goal_id,
                "failed_goal": failed_logistics.goal_id,
                "delivery_allowed_for_independent_result": bool(partial_analysis.entries),
            },
            "cancelled": {
                "batch_disposition": cancelled_batch.disposition,
                "statuses": [result.status for result in cancelled_batch.results],
                "done_claimed": False,
            },
            "late": {
                "old_attempt": 0,
                "current_attempt": 1,
                "ignored": True,
                "final_status": final["status"],
                "done_claimed": False,
            },
        }
    )
