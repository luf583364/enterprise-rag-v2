"""Request-local rendezvous with the shared scheduler; never a second scheduler."""

import asyncio
from datetime import UTC, datetime
from collections.abc import Callable

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.goal_execution_control import GoalExecutionResume
from app.application.execution.execution_progress import TRACE_QUERIES, query_activity
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1
from app.domain.db.lf_order_detail import SALES_DETAIL, SHIPMENT_DETAIL

_SPECIALISTS = {
    "business.customer_orders": "sales",
    "business.order_shipments": "logistics",
    "knowledge.question_answer": "rag",
}


class SupervisorGoalExecution:
    def __init__(self, *, store, run_id, check, on_activity: Callable[[dict], None] | None = None):
        self.on_activity = on_activity
        self.store, self.run_id, self.check = store, run_id, check
        self.attempt = store.read(run_id).get("attempt", 0)
        self._changed = asyncio.Event()
        self._lock = asyncio.Lock()
        self._selection = None
        self._ready = ()
        self._completed = ()
        self._task = None

    def _require_attempt_live(self, state=None):
        if state is None:
            state = self.store.read(self.run_id)
        if state.get("attempt", 0) != self.attempt:
            raise ExecutionScopeViolation("AGENT_ATTEMPT_CHANGED")
        self.store.require_live(state)
        if state.get("status") in {"completed", "failed"}:
            raise ExecutionScopeViolation("AGENT_ATTEMPT_CHANGED")
        return state

    def _checkpoint(self, state, context):
        saved = state.get("supervisor_goal_execution")
        if saved is None or saved.get("schema_version") != "supervisor-goal-execution.v1":
            raise ValueError("SUPERVISOR_EXECUTION_VERSION_UNSUPPORTED")
        if (
            saved["compilation_hash"] != context.compilation.content_hash
            or saved["grant_hash"] != context.grant.grant_hash
        ):
            raise ExecutionScopeViolation("SUPERVISOR_EXECUTION_BINDING_CHANGED")
        return saved

    def restore(self, context, source_versions, *, at):
        self.check()
        state = self._require_attempt_live()
        if state.get("supervisor_goal_execution") is None:

            def initialize(current):
                self._require_attempt_live(current)
                current["supervisor_goal_execution"] = {
                    "schema_version": "supervisor-goal-execution.v1",
                    "compilation_hash": context.compilation.content_hash,
                    "grant_hash": context.grant.grant_hash,
                    "started_at": at.isoformat(),
                    "results": {},
                    "membership_receipts": {},
                    "in_flight": [],
                    "in_flight_goals": {},
                    "dispatch_batches": 0,
                    "used_calls": 0,
                    "calls_by_tool": {},
                    "reuse_count": 0,
                }

            self.store.change(self.run_id, initialize)
            return None
        saved = self._checkpoint(state, context)
        if saved["in_flight"]:
            raise ValueError("SUPERVISOR_RESULT_UNKNOWN")
        results, receipts = [], {}
        for identity, raw in saved["results"].items():
            result = GoalToolResultV1.model_validate(raw)
            if identity != result.node_id or result.completed_at > at:
                raise ValueError("SUPERVISOR_RESULT_CHANGED")
            if result.status in {"ok", "empty"}:
                if result.capability_id not in {SALES_DETAIL, SHIPMENT_DETAIL, "knowledge_search"}:
                    raise ExecutionScopeViolation("SUPERVISOR_RESULT_READMISSION_REQUIRED")
                if not result.source_versions or result.source_versions != source_versions.get(
                    result.goal_id
                ):
                    raise ExecutionScopeViolation("SUPERVISOR_RESULT_SOURCE_CHANGED")
                if result.capability_id == "knowledge_search" and result.status == "ok":
                    raw_receipt = saved.get("membership_receipts", {}).get(result.node_id)
                    if raw_receipt is None:
                        raise ExecutionScopeViolation("SUPERVISOR_RESULT_READMISSION_REQUIRED")
                    receipts[result.node_id] = GoalMembershipReceiptV1.model_validate(raw_receipt)
            results.append(result)
        started = datetime.fromisoformat(saved["started_at"])
        calls = saved["calls_by_tool"]
        if (
            started.utcoffset() != at.utcoffset()
            or started > at
            or saved["used_calls"] != sum(calls.values())
            or not set(calls) <= {node.tool_name for node in context.compilation.plan.nodes}
            or saved["used_calls"] < sum(result.status in {"ok", "empty"} for result in results)
        ):
            raise ValueError("SUPERVISOR_EXECUTION_BUDGET_CHANGED")
        return GoalExecutionResume(tuple(results), calls, started, receipts)

    async def select_ready(self, context, ready, completed):
        self.check()
        goals = {goal.goal_id: goal for goal in context.route.goals}
        scopes = {scope.node_id: scope for scope in context.compilation.node_scopes}
        self._completed = tuple(self._result_projection(result) for result in completed)
        self._ready = tuple(
            {
                "goal_id": scopes[node.node_id].goal_id,
                "goal_type": goals[scopes[node.node_id].goal_id].goal_type,
                "specialist": _SPECIALISTS.get(
                    goals[scopes[node.node_id].goal_id].goal_type, "registered-capability"
                ),
                "depends_on_goal_ids": [scopes[parent].goal_id for parent in node.depends_on],
            }
            for node in ready
        )
        self._selection = asyncio.get_running_loop().create_future()
        self._changed.set()
        return await self._selection

    def dispatching(self, context, nodes):
        self.check()
        node_ids = [node.node_id for node in nodes]

        def reserve(state):
            self._require_attempt_live(state)
            saved = self._checkpoint(state, context)
            if saved["in_flight"] or any(identity in saved["results"] for identity in node_ids):
                raise ValueError("SUPERVISOR_RESULT_ALREADY_DISPATCHED")
            saved["in_flight"] = node_ids
            scopes = {scope.node_id: scope.goal_id for scope in context.compilation.node_scopes}
            saved["in_flight_goals"] = {
                node_id: scopes[node_id] for node_id in node_ids if node_id in scopes
            }
            saved["dispatch_batches"] += 1

        self.store.change(self.run_id, reserve)
        if self.on_activity:
            for node in nodes:
                if node.capability_id in TRACE_QUERIES:
                    self.on_activity(query_activity(self.run_id, self.attempt, node))

    def record_results(self, context, results, *, budget, membership_receipts):
        self.check()

        def retain(state):
            self._require_attempt_live(state)
            saved = self._checkpoint(state, context)
            for result in results:
                previous = saved["results"].get(result.node_id)
                current = result.model_dump(mode="json")
                if previous is not None and previous != current:
                    raise ValueError("SUPERVISOR_RESULT_CHANGED")
                saved["results"][result.node_id] = current
                if result.node_id in membership_receipts:
                    saved.setdefault("membership_receipts", {})[result.node_id] = (
                        membership_receipts[result.node_id].model_dump(mode="json")
                    )
                if result.status in {"ok", "empty"} and result.capability_id in {
                    SALES_DETAIL,
                    SHIPMENT_DETAIL,
                }:
                    versions = result.source_versions
                    if (
                        versions.get("rule") != result.capability_id
                        or not versions.get("definition")
                        or not versions.get("revision")
                    ):
                        raise ValueError("SUPERVISOR_RULE_PROOF_MISSING")
                    bindings = state.setdefault("supervisor_lf_bindings", {})
                    prior = bindings.get(result.capability_id)
                    if prior is not None and prior != versions:
                        raise ExecutionScopeViolation("SUPERVISOR_RESULT_SOURCE_CHANGED")
                    bindings[result.capability_id] = dict(versions)
            saved["in_flight"] = [
                identity for identity in saved["in_flight"] if identity not in saved["results"]
            ]
            saved["in_flight_goals"] = {
                node_id: goal_id
                for node_id, goal_id in saved.get("in_flight_goals", {}).items()
                if node_id in saved["in_flight"]
            }
            saved["used_calls"] = budget.total_calls
            saved["calls_by_tool"] = budget.calls_by_tool

        self.store.change(self.run_id, retain)
        if self.on_activity:
            nodes = {node.node_id: node for node in context.compilation.plan.nodes}
            for result in results:
                node = nodes[result.node_id]
                if (
                    node.capability_id in TRACE_QUERIES
                    and result.capability_id == node.capability_id
                    and result.request_id == context.grant.request_id
                    and result.actor_id == context.grant.actor_id
                    and result.release_id == context.grant.release_id
                    and result.parent_grant_hash == context.grant.grant_hash
                ):
                    self.on_activity(query_activity(self.run_id, self.attempt, node, result))
        self._completed = tuple(self._result_projection(result) for result in results)

    @staticmethod
    def _result_projection(result):
        return {
            "goal_id": result.goal_id,
            "status": result.status,
            "result_ref": result.content_hash,
            "error_code": result.error_code,
        }

    def observation(self, *, reused=()):
        saved = self.store.read(self.run_id).get("supervisor_goal_execution", {})
        return {
            "status": "goals_ready",
            "verified": False,
            "ready_goals": list(self._ready),
            "completed": list(self._completed),
            "reused": list(reused),
            "used_calls": saved.get("used_calls", 0),
            "next_action": "Select goal_ids only from ready_goals using execute_plan_goals. "
            "Results are execution receipts, not verified answers. Keep every original requirement. "
            "An empty ready set or a tool success does not authorize final delivery.",
        }

    async def advance(self, goal_ids, invoke):
        async with self._lock:
            return await self._advance(goal_ids, invoke)

    async def _advance(self, goal_ids, invoke):
        self.check()
        self._require_attempt_live()
        if self._task is None:
            saved = self.store.read(self.run_id).get("supervisor_goal_execution", {})
            if saved.get("in_flight"):
                raise ValueError("SUPERVISOR_RESULT_UNKNOWN")
            self._task = asyncio.create_task(invoke())
        await self._wait()
        if self._task.done():
            return await self._task
        if not goal_ids:
            return self.observation()
        if len(set(goal_ids)) != len(goal_ids):
            return {"status": "invalid_parameters", "reason_code": "GOAL_CONTROL_SELECTION_INVALID"}
        ready = {item["goal_id"] for item in self._ready}
        completed = {item["goal_id"]: item for item in self._completed}
        requested = set(goal_ids)
        if requested <= completed.keys():

            def retain_reuse(state):
                self._require_attempt_live(state)
                state["supervisor_goal_execution"].update(
                    reuse_count=state["supervisor_goal_execution"]["reuse_count"] + 1
                )

            self.store.change(self.run_id, retain_reuse)
            return self.observation(reused=tuple(completed[identity] for identity in goal_ids))
        if not requested <= ready:
            return {
                **self.observation(),
                "status": "invalid_parameters",
                "reason_code": "GOAL_CONTROL_SELECTION_NOT_READY",
            }
        self._changed.clear()
        self._ready = ()
        self._selection.set_result(tuple(goal_ids))
        await self._wait()
        return await self._task if self._task.done() else self.observation()

    async def _wait(self):
        notice = asyncio.create_task(self._changed.wait())
        try:
            await asyncio.wait((self._task, notice), return_when=asyncio.FIRST_COMPLETED)
        finally:
            notice.cancel()
            await asyncio.gather(notice, return_exceptions=True)
        self.check()
        self._require_attempt_live()

    async def close(self):
        if self._task is not None:
            if not self._task.done():
                self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
