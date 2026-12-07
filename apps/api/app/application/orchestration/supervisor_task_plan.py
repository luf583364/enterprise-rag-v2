"""One server-owned Routing result retained by the Supervisor run journal."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.supervisor_progress import (
    SupervisorGoalStateProjectionV1,
    SupervisorTaskPlanProjectionV1,
    SupervisorTaskStateProjectionV1,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope, QueryEnvelopeV2, QueryEnvelopeV3


class SupervisorTaskPlanV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["supervisor-task-plan.v1"] = "supervisor-task-plan.v1"
    envelope: QueryEnvelopeV3 | QueryEnvelopeV2 | QueryEnvelope
    packet: ContextPacket
    planning: RoutePlanningResult
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, *, envelope, packet, planning):
        values = dict(schema_version="supervisor-task-plan.v1", envelope=envelope,
                      packet=packet, planning=planning)
        payload = cls.model_construct(**values).model_dump(mode="json")
        return cls(**values, content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _bound(self):
        if self.content_hash != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"})):
            raise ValueError("SUPERVISOR_PLAN_CHANGED")
        handoff = self.planning.multi_goal_handoff
        if handoff is not None and (handoff.envelope != self.envelope or handoff.packet != self.packet):
            raise ValueError("SUPERVISOR_PLAN_BINDING_CHANGED")
        return self

    def require_current(self, envelope, request):
        type(self).model_validate(self.model_dump(mode="json"))
        if (envelope != self.envelope or request.message != self.packet.envelope.raw_query
                or request.session_id != self.envelope.conversation_context.conversation_session_id):
            raise PermissionError("SUPERVISOR_PLAN_REQUEST_CHANGED")
        handoff = self.planning.multi_goal_handoff
        grant = handoff.grant if handoff is not None else self.planning.grant
        now = datetime.now(UTC)
        if grant is not None and any(now >= expiry for expiry in (
            grant.expires_at, getattr(grant, "authorization_revalidate_at", None),
        ) if expiry is not None):
            raise PermissionError("SUPERVISOR_PLAN_AUTHORIZATION_EXPIRED")
        return self

    @property
    def requires_supervision(self):
        handoff = self.planning.multi_goal_handoff
        if handoff is None or self.planning.status != "planned" or handoff.route.clarification is not None:
            return False
        goals = handoff.route.goals
        supported = {"business.customer_orders", "business.order_shipments", "knowledge.question_answer"}
        return (bool(goals) and all(goal.goal_type in supported for goal in goals)
                and (len(goals) > 1 or goals[0].goal_type == "knowledge.question_answer"))

    def goal_projection(self):
        handoff = self.planning.multi_goal_handoff
        return [
            {"goal_id": goal.goal_id, "requirement_id": goal.requirement_id, "goal_type": goal.goal_type,
             "depends_on_goal_ids": list(goal.depends_on_goal_ids)}
            for goal in handoff.route.goals
        ] if handoff is not None else []

    def public_projection(self) -> SupervisorTaskPlanProjectionV1:
        handoff = self.planning.multi_goal_handoff
        goals = tuple(
            {
                "ordinal": goal.ordinal,
                "goal_id": goal.goal_id,
                "requirement_id": goal.requirement_id,
                "goal_type": goal.goal_type,
                "depends_on_goal_ids": tuple(goal.depends_on_goal_ids),
            }
            for goal in handoff.route.goals
        ) if handoff is not None else ()
        return SupervisorTaskPlanProjectionV1(
            plan_hash=self.content_hash,
            goals=goals,
        )


def build_supervisor_state(
    state: dict,
    *,
    request_id: str,
    phase: str | None = None,
    status: str | None = None,
) -> SupervisorTaskStateProjectionV1 | None:
    """Project persisted Supervisor receipts into the public Todo state."""
    raw_plan = state.get("supervisor_plan")
    if raw_plan is None:
        return None
    plan = SupervisorTaskPlanV1.model_validate(raw_plan)
    plan_projection = plan.public_projection()
    if not plan_projection.goals:
        return None

    execution = state.get("supervisor_goal_execution") or {}
    results = {}
    for raw_result in execution.get("results", {}).values():
        result = (
            raw_result
            if isinstance(raw_result, dict)
            else raw_result.model_dump(mode="json")
        )
        results[result["goal_id"]] = result
    in_flight_goals = set((execution.get("in_flight_goals") or {}).values())
    run_status = state.get("status")

    goals = []
    for goal in plan_projection.goals:
        result = results.get(goal.goal_id)
        if result is not None:
            result_status = result.get("status")
            goal_status = {
                "ok": "completed",
                "empty": "empty",
                "denied": "refused",
                "failed": "failed",
                "timeout": "failed",
                "cancelled": "cancelled",
                "blocked": "blocked",
            }.get(result_status, "failed")
            goals.append(
                SupervisorGoalStateProjectionV1(
                    **goal.model_dump(exclude={"schema_version"}),
                    status=goal_status,
                    result_hash=(
                        result.get("content_hash")
                        if goal_status
                        in {"completed", "empty", "refused", "failed", "cancelled"}
                        else None
                    ),
                    reason_code=result.get("error_code")
                    or (result.get("limitation_codes") or [None])[0],
                )
            )
            continue
        completed_results = {
            goal_id: item
            for goal_id, item in results.items()
            if item.get("status") in {"ok", "empty"}
        }
        failed_dependency = any(
            dependency in results
            and results[dependency].get("status") not in {"ok", "empty"}
            for dependency in goal.depends_on_goal_ids
        )
        if run_status == "cancelled" or status == "cancelled":
            goal_status = "cancelled"
        elif run_status == "failed" or status == "failed":
            goal_status = "failed"
        elif goal.goal_id in in_flight_goals:
            goal_status = "running"
        elif failed_dependency:
            goal_status = "blocked"
        elif all(dependency in completed_results for dependency in goal.depends_on_goal_ids):
            goal_status = "ready"
        else:
            goal_status = "pending"
        goals.append(
            SupervisorGoalStateProjectionV1(
                **goal.model_dump(exclude={"schema_version"}),
                status=goal_status,
            )
        )

    stages = _supervisor_stage_statuses(
        state,
        current_phase=phase,
        current_status=status,
    )
    answer_view = next(
        (
            event["view_model"]
            for event in reversed(state.get("events", ()))
            if event.get("type") == "answer_view"
            and isinstance(event.get("view_model"), dict)
        ),
        None,
    )
    answer_view_hash = answer_view.get("content_hash") if answer_view else None
    if answer_view_hash is not None and stages["delivery"] == "pending":
        stages["delivery"] = {
            "ready": "completed",
            "partial": "limited",
            "refused": "refused",
            "failed": "failed",
        }.get(answer_view.get("status"), stages["delivery"])
    return SupervisorTaskStateProjectionV1.build(
        request_id=request_id,
        agent_run_id=state["run_id"],
        attempt=state.get("attempt", 0),
        plan_hash=plan_projection.plan_hash,
        goals=tuple(goals),
        evidence_status=stages["evidence"],
        analysis_status=stages["analysis"],
        delivery_status=stages["delivery"],
        answer_view_hash=answer_view_hash,
    )


def _supervisor_stage_statuses(
    state: dict,
    *,
    current_phase: str | None,
    current_status: str | None,
) -> dict[str, str]:
    phases = ("evidence", "analysis", "delivery")
    phase_rank = {name: index for index, name in enumerate(phases)}
    model_operations = {
        item["operation_id"]
        for item in state.get("model_measurements", ())
        if item.get("operation_id")
    }
    operations = {}
    observed = []
    stage_statuses = {}
    latest = {}
    latest_phase = None
    for event in state.get("events", ()):
        if event.get("type") != "task_progress":
            continue
        latest = event.get("progress", {})
        latest_phase = latest.get("phase")
        changed = [
            item for item in latest.get("operations", ())
            if item != operations.get(item["operation_id"])
        ]
        operations.update(
            (item["operation_id"], item) for item in latest.get("operations", ())
        )
        if latest_phase == "planning":
            model_operations.update(
                item["operation_id"] for item in changed if item.get("kind") == "analyze"
            )
        if latest_phase == "analysis" and changed and all(
            item.get("kind") == "analyze" and item["operation_id"] in model_operations
            for item in changed
        ):
            latest_phase = "planning"
        observed.append(latest_phase)
        if latest_phase in phase_rank:
            stage_statuses[latest_phase] = latest.get("status", "running")
    if current_phase is None or current_phase == latest.get("phase"):
        current_phase = latest_phase
        if current_status is None:
            current_status = latest.get("status")
    if state.get("status") in {"failed", "cancelled"}:
        current_status = state["status"]
    if current_phase in phase_rank:
        observed.append(current_phase)
    latest_rank = max((phase_rank[item] for item in observed if item in phase_rank), default=-1)
    terminal_map = {
        "limited": "limited",
        "refused": "refused",
        "failed": "failed",
        "cancelled": "cancelled",
    }
    result = {}
    for stage in phases:
        if stage == current_phase:
            result[stage] = (
                terminal_map.get(current_status, "completed")
                if current_status in terminal_map
                else "completed" if current_status == "completed" else "running"
            )
        elif phase_rank[stage] < latest_rank:
            prior_status = stage_statuses.get(stage)
            if prior_status == "running" and current_status in {"failed", "cancelled"}:
                result[stage] = current_status
            elif prior_status is None and current_status in terminal_map:
                result[stage] = "pending"
            else:
                result[stage] = terminal_map.get(prior_status, "completed")
        elif stage in stage_statuses:
            prior_status = stage_statuses[stage]
            result[stage] = (
                terminal_map.get(current_status, prior_status)
                if prior_status == "running" else prior_status
            )
        else:
            result[stage] = "pending"
    return result


async def prepare_supervisor_plan(request, *, envelope, legacy, kwargs, check):
    captured = None

    def receive(planning, packet):
        nonlocal captured
        if captured is not None:
            raise ValueError("SUPERVISOR_PLAN_ALREADY_PREPARED")
        check()
        captured = SupervisorTaskPlanV1.build(envelope=envelope, packet=packet, planning=planning)

    check()
    async for _ in legacy(request, **{**kwargs, "supervisor_plan_consumer": receive}):
        check()
    check()
    if captured is None:
        raise ValueError("SUPERVISOR_PLAN_UNAVAILABLE")
    return captured.require_current(envelope, request)
