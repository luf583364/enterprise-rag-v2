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
from app.domain.query.classifier import classify_query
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
    across documents and databases, so an explicit knowledge workspace takes
    precedence for them. With ``workspace_preference=auto`` and no selected
    knowledge resource, a brand lookup remains a deterministic business signal.
    """

    def decide(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
    ) -> RoutingPreferenceDecision:
        if packet.query_plan.action == "memory_read":
            return RoutingPreferenceDecision(constraint="semantic")

        requested = envelope.requested_resources
        selected_knowledge_resource = bool(
            requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
        )
        explicit_knowledge = envelope.workspace_preference == "knowledge" or (
            envelope.workspace_preference == "auto" and selected_knowledge_resource
        )

        slots = extract_slots(packet.effective_query)
        protected_identifier = slots.order_number or slots.express_no or slots.driver_name
        if protected_identifier:
            return RoutingPreferenceDecision(
                constraint="business_identifier",
                reason_code="PROTECTED_BUSINESS_IDENTIFIER_SELECTED",
                business_identifier=protected_identifier,
            )

        # A product grade is a business identifier only in automatic routing.
        # In an explicit knowledge workspace it is more often the document's
        # retrieval subject, and forcing business routing would skip the KB
        # before the model candidate and hard goal adjudicator can be applied.
        if explicit_knowledge:
            return RoutingPreferenceDecision(
                constraint="knowledge",
                reason_code="EXPLICIT_KNOWLEDGE_SCOPE_SELECTED",
            )

        if slots.brand_number and slots.query_type == "order_by_brand":
            return RoutingPreferenceDecision(
                constraint="business_identifier",
                reason_code="PROTECTED_BUSINESS_IDENTIFIER_SELECTED",
                business_identifier=slots.brand_number,
            )

        # Introductions are knowledge retrieval even when semantic
        # understanding mistakes a company name for an analytics entity. Reuse
        # the shared query classifier so this rule is not tied to one company.
        if classify_query(packet.effective_query).query_type == "introduction":
            return RoutingPreferenceDecision(
                constraint="knowledge",
                reason_code="INTRODUCTION_KNOWLEDGE_QUERY",
            )

        return RoutingPreferenceDecision(constraint="semantic")
