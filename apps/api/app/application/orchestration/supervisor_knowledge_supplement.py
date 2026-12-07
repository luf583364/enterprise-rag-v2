"""Persist one supplemental attempt without replacing the original Goal receipt."""

from dataclasses import replace

from app.application.execution.bounded_knowledge_capability import read_knowledge_parent
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1
from app.domain.agent_run.knowledge_coverage_feedback import KnowledgeCoverageFeedbackV1
from app.domain.agent_run.knowledge_evidence_gap import KnowledgeEvidenceGapV1
from app.domain.agent_run.knowledge_supplement import KnowledgeSupplementRequestV1


def build_knowledge_supplement_action(
    state: dict,
    *,
    goal_id: str,
    requirement_id: str,
    subject_id: str | None = None,
) -> KnowledgeSupplementRequestV1:
    material = state.get("knowledge_material")
    parent = state.get("knowledge_parent")
    if not isinstance(material, dict) or not isinstance(parent, dict):
        raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_PARENT_REQUIRED")
    feedbacks = [
        KnowledgeCoverageFeedbackV1.model_validate(item)
        for item in state.get("knowledge_coverage_feedback", ())
        if (item.get("goal_id"), item.get("requirement_id"), item.get("subject_id"))
        == (goal_id, requirement_id, subject_id)
    ]
    gaps = [
        KnowledgeEvidenceGapV1.model_validate(item)
        for item in state.get("knowledge_evidence_gaps", ())
        if (item.get("goal_id"), item.get("requirement_id"), item.get("subject_id"))
        == (goal_id, requirement_id, subject_id)
    ]
    if len(feedbacks) != 1 or len(gaps) != 1:
        raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_GAP_NOT_UNIQUE")
    _, compilation = read_knowledge_parent(parent)
    action = KnowledgeSupplementRequestV1.from_material(
        feedbacks[0], gaps[0], material, compilation,
    )
    saved = state.get("knowledge_supplement_action")
    if saved is not None and saved != action.model_dump(mode="json"):
        raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_ACTION_CHANGED")
    return action


class SupervisorKnowledgeSupplement:
    def __init__(self, original, action):
        self.original, self.action = original, action
        self.attempt = original.store.read(original.run_id).get("attempt", 0)

    def _require_live(self, state=None):
        if state is None:
            self.original.check()
            state = self.original.store.read(self.original.run_id)
        self.original.store.require_live(state)
        if (state.get("attempt", 0) != self.attempt
                or state["status"] in {"completed", "failed"}):
            raise ExecutionScopeViolation("AGENT_ATTEMPT_CHANGED")

    def _entry(self, saved):
        retained = saved.get("supplements", {})
        if set(retained) - {self.action.feedback.goal_id}:
            raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_ALREADY_ATTEMPTED")
        entry = retained.get(self.action.feedback.goal_id)
        if entry is not None and entry["action"] != self.action.model_dump(mode="json"):
            raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_ALREADY_ATTEMPTED")
        return entry

    def restore(self, context, source_versions, *, at):
        self._require_live()
        saved = self.original._checkpoint(self.original.store.read(self.original.run_id), context)
        entry = self._entry(saved)
        if entry is not None and entry["in_flight"]:
            raise ExecutionScopeViolation("SUPERVISOR_RESULT_UNKNOWN")
        resumed = self.original.restore(context, source_versions, at=at)
        if resumed is None:
            raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_PARENT_REQUIRED")
        if entry is None:
            return resumed
        return replace(
            resumed, supplement_result=GoalToolResultV1.model_validate(entry["result"]),
            supplement_membership_receipt=(
                GoalMembershipReceiptV1.model_validate(entry["membership_receipt"])
                if entry.get("membership_receipt") is not None else None),
        )

    async def select_ready(self, context, ready, completed):
        self._require_live()
        if tuple(node.node_id for node in ready) != (self.action.node_id,):
            raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_NODE_MISMATCH")
        return (self.action.feedback.goal_id,)

    def dispatching(self, context, nodes):
        self._require_live()
        if tuple(node.node_id for node in nodes) != (self.action.node_id,):
            raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_NODE_MISMATCH")

        def reserve(state):
            self._require_live(state)
            saved = self.original._checkpoint(state, context)
            if self._entry(saved) is not None:
                raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_ALREADY_ATTEMPTED")
            saved.setdefault("supplements", {})[self.action.feedback.goal_id] = {
                "action": self.action.model_dump(mode="json"), "in_flight": True,
            }

        self.original.store.change(self.original.run_id, reserve)

    def record_results(self, context, results, *, budget, membership_receipts):
        self._require_live()
        if len(results) != 1 or results[0].node_id != self.action.node_id:
            raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_NODE_MISMATCH")
        result = results[0]
        receipt = membership_receipts.get(result.node_id)
        if result.status == "ok" and receipt is None:
            raise ExecutionScopeViolation("SUPERVISOR_RESULT_READMISSION_REQUIRED")

        def retain(state):
            self._require_live(state)
            saved = self.original._checkpoint(state, context)
            entry = self._entry(saved)
            if entry is None and result.status == "cancelled":
                return
            if entry is None or not entry["in_flight"]:
                raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_NOT_DISPATCHED")
            entry.update(
                in_flight=False, result=result.model_dump(mode="json"),
                membership_receipt=receipt.model_dump(mode="json") if receipt else None,
            )
            saved["used_calls"] = budget.total_calls
            saved["calls_by_tool"] = budget.calls_by_tool

        self.original.store.change(self.original.run_id, retain)
