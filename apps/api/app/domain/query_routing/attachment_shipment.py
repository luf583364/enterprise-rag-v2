"""The only mixed attachment profile admitted by the detail continuation contract."""

from dataclasses import dataclass

from app.domain.context.temporary_attachment_scope import TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
from app.domain.query_routing.hashing import canonical_sha256


@dataclass(frozen=True)
class AttachmentShipmentSelection:
    original_query_hash: str
    attachment_question: str
    shipment_question: str
    attachment_requirement_id: str
    shipment_requirement_id: str

    @classmethod
    def from_candidate(cls, candidate, query):
        goals = candidate.goal_candidates
        if (
            len(goals) != 2
            or candidate.unmapped_requirements
            or candidate.shared_constraints
            or candidate.deliverable_spec.response_mode not in {"answer_only", "inline_analysis"}
            or candidate.deliverable_spec.report_mode != "none"
            or candidate.deliverable_spec.export_formats
        ):
            return None
        by_type = {goal.goal_type: goal for goal in goals}
        if set(by_type) != {TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, "business.order_shipments"}:
            return None
        attachment = by_type[TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL]
        shipment = by_type["business.order_shipments"]
        if (
            any(g.depends_on_candidate_ids for g in goals)
            or attachment.subject_mentions
            or attachment.per_goal_constraints
            or any(c.kind != "business_identifier" for c in shipment.per_goal_constraints)
        ):
            return None
        if attachment.output_intent not in {"answer", "summary"} or shipment.output_intent not in {
            "answer",
            "list",
        }:
            return None

        def excerpt(goal):
            return query[goal.requirement_span.start : goal.requirement_span.end].strip()

        return cls(
            canonical_sha256(query),
            excerpt(attachment),
            excerpt(shipment),
            attachment.candidate_id,
            shipment.candidate_id,
        )

    def attachment_input(self, envelope, packet):
        return self._input(envelope, packet, self.attachment_question)

    def shipment_input(self, envelope, packet):
        from app.domain.query_routing.query_envelope import RequestedResources

        child, local = self._input(envelope, packet, self.shipment_question)
        child = child.model_copy(
            update={
                "requested_resources": RequestedResources(selection_mode="auto"),
                "workspace_preference": "auto",
            }
        )
        return child, local

    def _input(self, envelope, packet, text):
        if canonical_sha256(envelope.query_input.raw_query) != self.original_query_hash:
            raise ValueError("MIXED_ATTACHMENT_PARENT_CHANGED")
        child = envelope.model_copy(
            update={"query_input": envelope.query_input.model_copy(update={"raw_query": text})}
        )
        plan = packet.query_plan.model_copy(
            update={"raw_query": text, "effective_query": text, "history_scope": "none"}
        )
        local = packet.model_copy(
            update={
                "effective_query": text,
                "query_plan": plan,
                "selected_turns": [],
                "recent_window": [],
                "memory_summary": "",
                "envelope": packet.envelope.model_copy(update={"raw_query": text}),
            }
        )
        return child, local
