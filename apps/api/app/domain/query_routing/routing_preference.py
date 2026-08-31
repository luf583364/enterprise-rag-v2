"""Selection-aware policy seam for Query Routing.

The policy decides only whether an explicit workspace/resource selection may
constrain semantic understanding. It never selects tools, databases, retrievers
or provider-specific capabilities.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from app.domain.agent_run.models import ContextPacket
from app.domain.db.slots import extract_slots
from app.domain.query_routing.query_envelope import QueryEnvelope

RoutingConstraint = Literal["semantic", "knowledge", "business_identifier"]


@dataclass(frozen=True)
class RoutingPreferenceDecision:
    """A bounded policy result consumed inside the Query Routing layer."""

    constraint: RoutingConstraint
    reason_code: str | None = None
    business_identifier: str | None = None

    def __post_init__(self) -> None:
        if self.constraint == "business_identifier" and not self.business_identifier:
            raise ValueError("business_identifier constraint requires an identifier")
        if self.constraint != "business_identifier" and self.business_identifier is not None:
            raise ValueError("only business_identifier constraint may carry an identifier")


class RoutingPreferencePolicy(Protocol):
    """Replaceable policy boundary for manual selection and future auto mode."""

    def decide(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
    ) -> RoutingPreferenceDecision: ...


class SelectionAwareRoutingPolicy:
    """Honor explicit knowledge scope without weakening protected DB slots.

    Order, waybill and explicitly phrased driver identifiers are governed,
    deterministic business signals. Product grades/model numbers are ambiguous
    across documents and databases, so they do not override an explicit
    knowledge selection. With ``workspace_preference=auto`` and no selected
    knowledge resource, semantic understanding remains authoritative.
    """

    def decide(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
    ) -> RoutingPreferenceDecision:
        if packet.query_plan.action == "memory_read":
            return RoutingPreferenceDecision(constraint="semantic")

        slots = extract_slots(packet.effective_query)
        protected_identifier = (
            slots.order_number
            or slots.express_no
            or slots.driver_name
            or (
                slots.brand_number
                if slots.query_type == "order_by_brand"
                else None
            )
        )
        if protected_identifier:
            return RoutingPreferenceDecision(
                constraint="business_identifier",
                reason_code="PROTECTED_BUSINESS_IDENTIFIER_SELECTED",
                business_identifier=protected_identifier,
            )

        requested = envelope.requested_resources
        selected_knowledge_resource = bool(
            requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
        )
        explicit_knowledge = envelope.workspace_preference == "knowledge" or (
            envelope.workspace_preference == "auto" and selected_knowledge_resource
        )
        if explicit_knowledge:
            return RoutingPreferenceDecision(
                constraint="knowledge",
                reason_code="EXPLICIT_KNOWLEDGE_SCOPE_SELECTED",
            )

        return RoutingPreferenceDecision(constraint="semantic")
