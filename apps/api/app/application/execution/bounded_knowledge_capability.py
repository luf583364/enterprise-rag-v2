"""Execution observation over the existing governed knowledge runtime.

Only verified Delivery objects enter the retained result. The model receives
status and references, never a second copy of enterprise facts or credentials.
"""

from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from pydantic import TypeAdapter
import time
from hashlib import sha256
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_selection import (
    GoalSelectionRequestV1,
    GoalSelectionResultV1,
    GoalExecutionSelectionBatchV1,
)
from app.domain.agent_run.goal_selection_analysis import GoalDeliveryProjectionV4
from app.domain.query_routing.hashing import canonical_sha256
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, WarningEvent


async def prepare_knowledge_parent(request, *, legacy, kwargs, check):
    """Routing reads the original request/context once; preparation does no tool IO."""
    captured = None

    def receive(handoff, compilation):
        nonlocal captured
        captured = {
            "handoff": TypeAdapter(MultiGoalRouteHandoffV1).dump_python(handoff, mode="json"),
            "compilation": compilation.model_dump(mode="json"),
        }

    check()
    async for _ in legacy(
        request,
        **{**kwargs, "goal_selection_parent_consumer": receive, "goal_selection_check": check},
    ):
        check()
    check()
    if captured is None:
        raise ValueError("GOAL_SELECTION_ORIGINAL_PLAN_UNAVAILABLE")
    return {**captured, "content_hash": canonical_sha256(captured)}


def read_knowledge_parent(snapshot):
    if (
        canonical_sha256({k: v for k, v in snapshot.items() if k != "content_hash"})
        != snapshot["content_hash"]
    ):
        raise ValueError("GOAL_SELECTION_PARENT_CHANGED")
    return (
        TypeAdapter(MultiGoalRouteHandoffV1).validate_python(snapshot["handoff"]),
        GoalExecutionPlanCompilationV1.model_validate(snapshot["compilation"]),
    )


def original_knowledge_goals(handoff):
    result = []
    for goal in handoff.route.goals:
        if goal.domain != "knowledge":
            continue
        span = goal.requirement_span_ref
        excerpt = handoff.packet.effective_query[span.start : span.end]
        if sha256(excerpt.encode()).hexdigest() != span.text_sha256:
            raise ValueError("GOAL_SELECTION_ORIGINAL_REQUIREMENT_CHANGED")
        result.append(
            {
                "goal_id": goal.goal_id,
                "ordinal": goal.ordinal,
                "goal_type": goal.goal_type,
                "requirement_id": goal.requirement_id,
                "request_excerpt": excerpt,
                "depends_on_goal_ids": list(goal.depends_on_goal_ids),
            }
        )
    return result


def retained_goal_dependencies(parent, selected_goal_ids, retained):
    handoff, compilation = read_knowledge_parent(parent)
    selected = set(selected_goal_ids)
    needed = {
        dep
        for goal in handoff.route.goals
        if goal.goal_id in selected
        for dep in goal.depends_on_goal_ids
        if dep not in selected
    }
    found = {}
    for item in retained.values():
        if (
            canonical_sha256({k: v for k, v in item.items() if k != "content_hash"})
            != item["content_hash"]
        ):
            raise ValueError("AGENT_KNOWLEDGE_RESULT_CHANGED")
        if not item.get("execution_batch"):
            continue
        batch = GoalExecutionSelectionBatchV1.model_validate(item["execution_batch"])
        selection = GoalSelectionRequestV1.model_validate(item["selection"])
        receipt = GoalSelectionResultV1.model_validate(item["selection_result"])
        selection.require_matches(handoff.route, handoff.grant, compilation)
        receipt.require_matches(
            selection, handoff.route, grant=handoff.grant, compilation=compilation, batch=batch
        )
        refs = {ref.source_goal_id: ref for ref in receipt.tool_result_refs}
        for result in batch.results:
            if result.goal_id in needed and result.goal_id in refs:
                pair = (refs[result.goal_id], result)
                if result.goal_id in found and found[result.goal_id] != pair:
                    raise ValueError("GOAL_SELECTION_DEPENDENCY_AMBIGUOUS")
                found[result.goal_id] = pair
    pairs = [found[goal.goal_id] for goal in handoff.route.goals if goal.goal_id in found]
    return tuple(pair[0] for pair in pairs), tuple(pair[1] for pair in pairs)


def reserve_knowledge_budget(state, parent, selection_key, *, now=None):
    now = time.time() if now is None else now
    handoff, compilation = read_knowledge_parent(parent)
    plan = compilation.plan
    if plan is None:
        raise ValueError("GOAL_SELECTION_PLAN_UNAVAILABLE")
    budget = state.get("knowledge_execution_budget")
    if budget is None:
        deadlines = [now + plan.max_elapsed_ms / 1000]
        deadlines.extend(
            value.timestamp()
            for value in (handoff.grant.expires_at, handoff.grant.authorization_revalidate_at)
            if value is not None
        )
        if state.get("deadline") is not None:
            deadlines.append(state["deadline"])
        budget = {
            "parent_hash": parent["content_hash"],
            "deadline": min(deadlines),
            "max_calls": plan.max_calls,
            "spent_calls": 0,
            "in_flight": None,
        }
        state["knowledge_execution_budget"] = budget
    if budget["parent_hash"] != parent["content_hash"] or budget["max_calls"] != plan.max_calls:
        raise ValueError("GOAL_SELECTION_BUDGET_PARENT_MISMATCH")
    if budget["in_flight"] is not None:
        raise ValueError("GOAL_SELECTION_UNSETTLED_RESERVATION")
    remaining = budget["max_calls"] - budget["spent_calls"]
    if now >= budget["deadline"] or remaining <= 0:
        raise ValueError("GOAL_SELECTION_BUDGET_EXHAUSTED")
    budget["in_flight"] = {"selection_key": selection_key, "reserved_calls": remaining}


def settle_knowledge_budget(state, selection_key, used_calls):
    budget = state["knowledge_execution_budget"]
    reservation = budget["in_flight"]
    if (
        reservation is None
        or reservation["selection_key"] != selection_key
        or type(used_calls) is not int
        or not 0 <= used_calls <= reservation["reserved_calls"]
    ):
        raise ValueError("GOAL_SELECTION_BUDGET_SETTLEMENT_MISMATCH")
    budget["spent_calls"] += used_calls
    budget["in_flight"] = None


async def run_knowledge_capability(
    request,
    *,
    parent,
    selection,
    query,
    gap,
    legacy,
    kwargs,
    check,
    pin_citations,
    remaining_calls=None,
    deadline=None,
    dependency_results=(),
):
    """Execute only selected original Goal nodes, then retain their verified Delivery."""
    target = (query or request.message).strip()
    expected_request = kwargs["request_id_override"]
    handoff, compilation = read_knowledge_parent(parent)
    expected_trace = handoff.envelope.request_context.trace_id
    selection.require_matches(handoff.route, handoff.grant, compilation)
    if handoff.envelope.request_context.request_id != expected_request:
        raise ValueError("GOAL_SELECTION_PARENT_REQUEST_MISMATCH")
    events = []
    citations = {}
    done = False
    failed = False
    limited = False
    receipt = None
    projection = None
    used_calls = None
    execution_batch = None

    def retain(items):
        pin_citations(items)
        for item in items:
            prior = citations.get(item.citation_id)
            if prior is not None and prior.model_dump() != item.model_dump():
                # A canonical object can supersede its exact legacy projection.
                left = prior.model_dump(exclude_none=True)
                right = item.model_dump(exclude_none=True)
                if any(left[key] != right[key] for key in left.keys() & right.keys()):
                    raise ValueError("AGENT_CITATION_CONFLICT")
                if len(left) >= len(right):
                    continue
            citations[item.citation_id] = item

    def receive(value):
        if value.request_id != expected_request or value.trace_id != expected_trace:
            raise PermissionError("AGENT_KNOWLEDGE_REQUEST_CHANGED")
        raise ValueError("GOAL_SELECTION_UNEXPECTED_DELIVERY_SCHEMA")

    def receive_selection(value, delivered, actual_calls, batch):
        nonlocal receipt, projection, used_calls, execution_batch
        used_calls = actual_calls
        execution_batch = (
            GoalExecutionSelectionBatchV1.model_validate(batch.model_dump(mode="json"))
            if batch is not None
            else None
        )
        receipt = GoalSelectionResultV1.model_validate(value.model_dump(mode="json"))
        receipt.require_matches(
            selection,
            handoff.route,
            grant=handoff.grant,
            compilation=compilation,
            batch=execution_batch,
        )
        if (
            execution_batch is None
            and (actual_calls != 0 or delivered is not None or receipt.tool_result_refs)
            or execution_batch is not None
            and actual_calls != execution_batch.used_calls
        ):
            raise ValueError("GOAL_SELECTION_EXECUTION_RECEIPT_MISMATCH")
        if receipt.selection_ref != selection.selection_ref:
            raise ValueError("GOAL_SELECTION_RECEIPT_MISMATCH")
        if delivered is not None:
            projection = GoalDeliveryProjectionV4.model_validate(delivered.model_dump(mode="json"))
            if (
                projection.request_id != expected_request
                or projection.trace_id != expected_trace
                or projection.selection_context.selection_ref != selection.selection_ref
                or len(receipt.delivery_refs) != 1
                or receipt.delivery_refs[0].artifact_hash != projection.content_hash
                or not receipt.verified_analysis_refs
            ):
                raise ValueError("GOAL_SELECTION_DELIVERY_MISMATCH")
            from app.application.conversation.chat_service import _project_primary_citation

            retain(tuple(_project_primary_citation(item) for item in projection.citation_catalog))

    options = {
        **kwargs,
        "delivery_view_consumer": receive,
        "delivery_view_attempted": lambda: None,
        "goal_selection_parent": handoff,
        "execution_goal_selection": selection,
        "goal_selection_result_consumer": receive_selection,
        "goal_selection_check": check,
        "goal_selection_remaining_calls": remaining_calls,
        "goal_selection_deadline": deadline,
        "goal_selection_dependency_results": dependency_results,
    }
    check()
    async for event in legacy(request, **options):
        check()
        if event.type == "start":
            if event.request_id != expected_request or event.session_id != request.session_id:
                raise PermissionError("AGENT_KNOWLEDGE_REQUEST_CHANGED")
        elif event.type == "done":
            if event.request_id != expected_request:
                raise PermissionError("AGENT_KNOWLEDGE_REQUEST_CHANGED")
            done = True
        elif event.type in {"answer_view", "report_summary"}:
            receive(event.view_model)
        elif event.type == "verified_section":
            raise ValueError("GOAL_SELECTION_UNEXPECTED_DELIVERY_SCHEMA")
        elif event.type == "citations":
            retain(event.items)
        elif event.type == "task_progress":
            failed = failed or event.progress.status in {"failed", "refused"}
            limited = limited or event.progress.status == "limited"
        elif event.type == "route":
            failed = failed or event.flags.get("route_plan_disposition") == "reject"
        elif event.type == "error":
            failed = True
        elif event.type in {"answer_delta", "warning"}:
            events.append(event.model_dump(mode="json"))
    check()
    verified = projection is not None and receipt is not None
    terminal_receipt = (
        receipt is not None and receipt.sufficiency_ref is not None and done and not failed
    )
    status = (
        "failed" if failed or not done or not verified else "limited" if limited else "completed"
    )
    if projection is not None:
        status = {"ready": status, "partial": "limited", "refused": "refused", "failed": "failed"}[
            projection.outcome
        ]
        if failed or not done:
            status = "failed"
        from app.application.delivery.goal_delivery_projection import render_goal_delivery_text

        events = [event for event in events if event["type"] == "warning"]
        events.append(
            AnswerDeltaEvent(content=render_goal_delivery_text(projection)).model_dump(mode="json")
        )
    elif terminal_receipt and receipt.outcome in {"insufficient", "refused"}:
        status = "refused"
    # Unverified free text is never promoted by calling the knowledge tool.
    if not verified:
        events = (
            [event for event in events if event["type"] == "warning"] if terminal_receipt else []
        )
        citations = {}
    entry = {
        "query": target,
        "gap": gap,
        "status": status,
        "events": events,
        "view": None,
        "sections": [],
        "citations": [item.model_dump(mode="json") for item in citations.values()],
        "limitation_refs": [
            {"goal_id": item.goal_id, "reason_code": code}
            for item in projection.entries
            for code in item.limitation_codes
        ]
        if projection
        else [],
        "coverage_entries": [
            {
                "goal_id": item.goal_id,
                "requirement_id": item.requirement_id,
                "outcome": item.outcome,
                "reason_codes": list(item.reason_codes),
                "claim_ids": [claim.claim_id for claim in item.claims],
            }
            for item in projection.entries
        ]
        if projection
        else [],
        "selection": selection.model_dump(mode="json"),
        "selection_result": receipt.model_dump(mode="json") if receipt else None,
        "used_calls": used_calls,
        "execution_batch": execution_batch.model_dump(mode="json")
        if execution_batch is not None
        else None,
        "projection": projection.model_dump(mode="json") if projection else None,
        "reason_codes": list(projection.reason_codes)
        if projection
        else (
            list(dict.fromkeys(event["code"] for event in events))
            or ["AGENT_KNOWLEDGE_VERIFIED_RESULT_UNAVAILABLE"]
        ),
    }
    return {**entry, "content_hash": canonical_sha256(entry)}


def knowledge_observation(key, result):
    return {
        "schema_version": "bounded-knowledge-observation.v1",
        "status": result["status"],
        "result_ref": {"artifact_id": key, "revision": 1, "artifact_hash": result["content_hash"]},
        "coverage": {
            "scope": "requested_knowledge_subtask",
            "status": result["status"],
            "limitation_refs": result["limitation_refs"],
            "entries": result.get("coverage_entries", []),
        },
        "reason_codes": [
            code for code in result["reason_codes"] if code.isupper() and len(code) <= 100
        ],
        **(
            {"original_goal_selection": result["selection_result"]}
            if result.get("selection_result")
            else {}
        ),
        "next_action": "The governed result is retained for Delivery. Check the remaining original requirements. "
        "Only select another unmet original Goal; gap explains the missing requirement. "
        "Existing evidence recovery stays inside that original Execution; query cannot create new goals. "
        "A completed subtask is not completion of the whole request; do not repeat it or invent facts.",
    }


def pending_original_goals(state):
    if not state.get("knowledge_parent"):
        return ()
    handoff, _ = read_knowledge_parent(state["knowledge_parent"])
    completed = set()
    for result in state.get("capability_results", {}).values():
        if result.get("selection_result") and result["status"] == "completed":
            completed.update(
                GoalSelectionResultV1.model_validate(result["selection_result"]).executed_goal_ids
            )
    return tuple(goal.goal_id for goal in handoff.route.goals if goal.goal_id not in completed)


def retained_knowledge_events(result):
    if (
        canonical_sha256({key: value for key, value in result.items() if key != "content_hash"})
        != result["content_hash"]
    ):
        raise ValueError("AGENT_KNOWLEDGE_RESULT_CHANGED")
    if result["view"] is not None:
        cls = (
            AnswerViewModelV2
            if result["view"]["schema_version"] == "answer-view-model.v2"
            else AnswerViewModelV1
        )
        cls.model_validate(result["view"])
    if result.get("projection") is not None:
        projection = GoalDeliveryProjectionV4.model_validate(result["projection"])
        receipt = GoalSelectionResultV1.model_validate(result["selection_result"])
        selection = GoalSelectionRequestV1.model_validate(result["selection"])
        if (
            projection.selection_context.selection_ref != selection.selection_ref
            or receipt.selection_ref != selection.selection_ref
            or not receipt.delivery_refs
            or receipt.delivery_refs[0].artifact_hash != projection.content_hash
        ):
            raise ValueError("GOAL_SELECTION_DELIVERY_MISMATCH")
    for event in result["events"]:
        if event["type"] == "answer_delta":
            yield AnswerDeltaEvent.model_validate(event)
        elif event["type"] == "warning":
            yield WarningEvent.model_validate(event)
    if result["citations"]:
        yield CitationsEvent(items=result["citations"])
