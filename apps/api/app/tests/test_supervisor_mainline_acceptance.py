"""Minimal synchronous Supervisor mainline acceptance receipt."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from app.api.sessions import _to_message_dto
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.orchestration import bounded_agent_online as online
from app.application.orchestration.supervisor_task_plan import build_supervisor_state
from app.application.execution.multi_goal_execution_context import BoundGoalDependency
from app.domain.agent_run.goal_execution_result import GoalResultRefV1
from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
from app.domain.context.session_store import StoredConversationMessage
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_supervisor_sales_logistics_offline import (
    _batch,
    _run_result,
    _scenario,
)
from app.tests.test_lf_order_detail import facts as _facts_fixture


@pytest.fixture
def facts():
    yield from _facts_fixture.__wrapped__()


RECEIPT_PATH = (
    Path(__file__).resolve().parents[4]
    / ".tmp"
    / "verification"
    / "supervisor-mainline"
    / "mainline-acceptance-receipt.json"
)
SSE_REPLAY_PATH = (
    Path(__file__).resolve().parents[4]
    / ".tmp"
    / "verification"
    / "supervisor-mainline"
    / "cross-exit-sse-replay"
    / "supervisor-mainline-replay.json"
)


def test_supervisor_mainline_acceptance_emits_one_bound_receipt(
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
        _,
    ) = _scenario(tmp_path, monkeypatch, facts)

    sales = _run_result(
        context,
        handoff,
        reader,
        nodes["lf_customer_order_detail_v1"],
        {},
    )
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

    request_id = handoff.grant.request_id
    run_id = "a" * 64
    state = {
        "schema_version": "bounded-chat-run.v1",
        "run_id": run_id,
        "session_id": envelope.conversation_context.conversation_session_id,
        "status": "completed",
        "created_at": 1.0,
        "updated_at": 2.0,
        "deadline": None,
        "attempt": 1,
        "attempt_start": 0,
        "model_calls": 0,
        "error": None,
        "files": [],
        "events": [
            {"type": "start", "request_id": request_id},
            {
                "type": "answer_view",
                "view_model": {
                    "status": "ready",
                    "content_hash": delivery.content_hash,
                },
            },
        ],
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {
            "results": {
                result.goal_id: {
                    "goal_id": result.goal_id,
                    "status": result.status,
                    "content_hash": result.content_hash,
                }
                for result in (sales, logistics)
            },
            "in_flight": [],
            "in_flight_goals": {},
        },
    }
    supervisor_state = build_supervisor_state(state, request_id=request_id)
    assert supervisor_state is not None
    progress = ExecutionTaskProgressV2(
        request_id=request_id,
        agent_run_id=run_id,
        sequence=1,
        plan_revision=1,
        phase="delivery",
        status="completed",
        supervisor_plan=plan.public_projection(),
        supervisor_state=supervisor_state,
    )
    run_view = online.view(state)
    record = StoredConversationMessage(
        message_id="mainline-acceptance",
        session_id=envelope.conversation_context.conversation_session_id,
        role="assistant",
        content=delivery.text,
        citations=None,
        structured_result={
            "version": "message-structured-result.v1",
            "supervisor_plan": plan.public_projection().model_dump(mode="json"),
            "supervisor_state": supervisor_state.model_dump(mode="json"),
            "execution_progress": progress.model_dump(mode="json"),
        },
        request_id=request_id,
        ordinal=1,
        actor_id=handoff.grant.actor_id,
        idempotency_key="turn:mainline-acceptance:assistant",
        delivery_status="complete",
        error_code=None,
        created_at="now",
    )
    history = _to_message_dto(record)
    history_result = history.structured_result
    assert history_result is not None

    receipt = {
        "schema_version": "supervisor-mainline-acceptance-receipt.v1",
        "status": "passed",
        "transport": "synchronous",
        "request_id": request_id,
        "stages": {
            "plan": {
                "status": "planned",
                "hash": plan.content_hash,
            },
            "execution": {
                "status": batch.disposition,
                "compilation_hash": compilation.content_hash,
                "result_hashes": [sales.content_hash, logistics.content_hash],
                "dependency_input_hash": dependency[sales.node_id].ref.result_hash,
            },
            "evidence": {
                "status": "ready",
                "hash": evidence.content_hash,
            },
            "analysis": {
                "status": "verified",
                "hash": analysis.content_hash,
            },
            "delivery": {
                "status": "ready",
                "hash": delivery.content_hash,
            },
            "run": {
                "status": run_view["status"],
                "plan_hash": run_view["supervisor_plan"].plan_hash,
                "delivery_status": run_view["supervisor_state"].delivery_status,
            },
            "progress": {
                "status": progress.status,
                "plan_hash": progress.supervisor_plan.plan_hash,
                "state_hash": progress.supervisor_state.content_hash,
            },
            "history": {
                "delivery_status": history.delivery_status,
                "plan_hash": history_result.supervisor_plan.plan_hash,
                "state_hash": history_result.supervisor_state.content_hash,
            },
        },
        "assertions": {
            "sales_receipt_bound_to_logistics_input": (
                dependency[sales.node_id].ref.result_hash == sales.content_hash
                and sales.node_id in nodes["lf_order_shipment_detail_v1"].depends_on
            ),
            "one_plan_hash_across_run_progress_history": (
                run_view["supervisor_plan"].plan_hash
                == progress.supervisor_plan.plan_hash
                == history_result.supervisor_plan.plan_hash
                == plan.content_hash
            ),
            "delivery_hash_reaches_run_state": (
                run_view["supervisor_state"].answer_view_hash == delivery.content_hash
            ),
            "completed_status_is_bound": (
                run_view["status"] == "completed"
                and progress.status == "completed"
                and history.delivery_status == "complete"
            ),
        },
    }

    assert receipt["assertions"] == {
        "sales_receipt_bound_to_logistics_input": True,
        "one_plan_hash_across_run_progress_history": True,
        "delivery_hash_reaches_run_state": True,
        "completed_status_is_bound": True,
    }
    assert receipt["stages"]["evidence"]["hash"]
    assert receipt["stages"]["analysis"]["hash"]
    assert receipt["stages"]["delivery"]["hash"]

    RECEIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_PATH.write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    SSE_REPLAY_PATH.parent.mkdir(parents=True, exist_ok=True)
    SSE_REPLAY_PATH.write_text(
        json.dumps(
            {
                "name": "supervisor-mainline-backend-to-web",
                "expected": "success",
                "events": [
                    {
                        "type": "start",
                        "request_id": request_id,
                        "session_id": envelope.conversation_context.conversation_session_id,
                        "timestamp": NOW.isoformat(),
                    },
                    {
                        "type": "task_progress",
                        "progress": progress.model_dump(mode="json"),
                    },
                    {"type": "answer_delta", "content": delivery.text},
                    {
                        "type": "done",
                        "request_id": request_id,
                        "latency_ms": 0,
                        "message_id": None,
                    },
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
