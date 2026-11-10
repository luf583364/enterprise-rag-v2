"""Deterministic guardrails between semantic interpretation and routing."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.resolver import ResolvedUnderstanding
from app.domain.db.slots import extract_slots
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
)
from app.domain.skill_runtime.office import OFFICE_CAPABILITY_ID, OFFICE_GOAL_TYPE


# Authorization capabilities are policy concepts, not execution tool IDs. This
# mapping stays outside the Goal Registry so semantic outcomes remain decoupled
# from authorization and execution implementation choices.
GOAL_CAPABILITY_REQUIREMENTS: dict[str, frozenset[str]] = {
    OFFICE_GOAL_TYPE: frozenset({OFFICE_CAPABILITY_ID}),
    "knowledge.question_answer": frozenset({"knowledge_search"}),
    "web.search": frozenset({"web.search"}),
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL: frozenset({TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID}),
    TEMPORARY_ATTACHMENT_TARGETED_GOAL: frozenset({TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID}),
    "business.order.lookup": frozenset({"business_lookup"}),
    "business.customer_orders": frozenset({"business_lookup"}),
    "business.order_shipments": frozenset({"business_lookup"}),
    "business.order_grade": frozenset({"business_lookup"}),
    "business.product_sales_trend": frozenset({"business_lookup"}),
    "business.descriptive_analysis": frozenset({"descriptive_analytics"}),
    "business.comparison": frozenset({"descriptive_analytics"}),
    "conversation.social_reply": frozenset(),
    "conversation.history_recall": frozenset(),
    "delivery.report_request": frozenset({"report_generation"}),
}


class AuthorizationContext(BaseModel):
    """Server-derived authorization input; LLM output never populates this."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: str
    allowed_capabilities: set[str] = Field(default_factory=set)


class UnderstandingPolicyDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action: Literal["approved", "clarify", "history_recall", "fallback"]
    workspace: Literal["knowledge", "business", "hybrid", "general_chat", "clarify"]
    execution_policy: Literal["route", "conversation_history", "clarification", "legacy_fallback"]
    reason_codes: list[str] = Field(default_factory=list)
    missing_slots: list[str] = Field(default_factory=list)


class UnderstandingPolicy:
    """Apply workspace, authorization, resolution and slot gates in fixed order."""

    def __init__(self, *, strict_model_failure: bool = False) -> None:
        self._strict_model_failure = strict_model_failure

    def decide(
        self,
        *,
        packet: ContextPacket,
        resolved: ResolvedUnderstanding,
        authorization: AuthorizationContext,
        explicit_workspace: str | None = None,
    ) -> UnderstandingPolicyDecision:
        if packet.query_plan.action == "memory_read":
            return UnderstandingPolicyDecision(
                action="history_recall",
                workspace="knowledge",
                execution_policy="conversation_history",
                reason_codes=["CHAT_HISTORY_RECALL"],
            )

        candidate = resolved.candidate
        if candidate.confidence < 0.6 or candidate.workspace_candidate == "clarify":
            if self._strict_model_failure:
                return UnderstandingPolicyDecision(
                    action="clarify",
                    workspace="clarify",
                    execution_policy="clarification",
                    reason_codes=["SEMANTIC_CANDIDATE_UNAVAILABLE"],
                    missing_slots=["semantic_understanding"],
                )
            return UnderstandingPolicyDecision(
                action="fallback",
                workspace="clarify",
                execution_policy="legacy_fallback",
                reason_codes=["SEMANTIC_CANDIDATE_UNAVAILABLE"],
            )

        workspace = _workspace(explicit_workspace, candidate.workspace_candidate)
        reasons = ["EXPLICIT_WORKSPACE"] if explicit_workspace else ["SEMANTIC_WORKSPACE"]
        capabilities = set(candidate.capability_candidates)
        if capabilities and not capabilities.issubset(authorization.allowed_capabilities):
            return UnderstandingPolicyDecision(
                action="clarify",
                workspace=workspace,
                execution_policy="clarification",
                reason_codes=[*reasons, "CAPABILITY_DENIED"],
            )
        reasons.append("CAPABILITY_ALLOWED")

        missing = list(resolved.missing_slots)
        if (
            "business_lookup" in capabilities
            and not extract_slots(packet.effective_query).has_valid_slot
        ):
            missing.append("order_identifier")
        if missing:
            return UnderstandingPolicyDecision(
                action="clarify",
                workspace=workspace,
                execution_policy="clarification",
                reason_codes=[*reasons, "REQUIRED_SLOT_MISSING"],
                missing_slots=list(dict.fromkeys(missing)),
            )
        return UnderstandingPolicyDecision(
            action="approved",
            workspace=workspace,
            execution_policy="route",
            reason_codes=[*reasons, "RESOLUTION_COMPLETE"],
        )


def _workspace(
    explicit_workspace: str | None,
    candidate_workspace: str,
) -> Literal["knowledge", "business", "hybrid", "general_chat", "clarify"]:
    if explicit_workspace in {"knowledge", "business"}:
        return explicit_workspace
    if candidate_workspace in {"knowledge", "business", "hybrid", "general_chat", "clarify"}:
        return candidate_workspace
    return "clarify"
