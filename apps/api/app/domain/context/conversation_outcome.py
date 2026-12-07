"""Internal conversation outcome used to select safe model history."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


CONVERSATION_OUTCOME_KEY = "_conversation_outcome"
HISTORY_RECALL_VALIDATED_KEY = "_history_recall_validated"

ConversationOutcomeStatus = Literal[
    "ready",
    "partial",
    "clarification",
    "refused",
    "failed",
]


class StoredConversationOutcomeV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["stored-conversation-outcome.v1"] = "stored-conversation-outcome.v1"
    status: ConversationOutcomeStatus
    reason_codes: tuple[str, ...] = Field(default_factory=tuple, max_length=64)


def stored_conversation_outcome(
    status: ConversationOutcomeStatus,
    *,
    reason_codes: tuple[str, ...] = (),
) -> dict[str, Any]:
    return StoredConversationOutcomeV1(
        status=status,
        reason_codes=tuple(dict.fromkeys(code for code in reason_codes if code)),
    ).model_dump(mode="json")


def assistant_delivery_failure_reason(structured_result: dict[str, Any] | None) -> str | None:
    """Project an existing typed terminal outcome into the message delivery status.

    Done closes the transport, including refused/failed answers. It must not turn
    those outcomes into successful history. Legacy text, clarification, partial
    answers and explicit cancellation retain their existing completion semantics.
    """
    if not isinstance(structured_result, dict):
        return None
    raw_outcome = structured_result.get(CONVERSATION_OUTCOME_KEY)
    if raw_outcome is None:
        return None
    try:
        outcome = StoredConversationOutcomeV1.model_validate(raw_outcome)
    except ValidationError:
        return "conversation_outcome_invalid"
    if outcome.status not in {"failed", "refused"}:
        return None
    return next(iter(outcome.reason_codes), f"assistant_{outcome.status}")


def assistant_is_history_eligible(structured_result: dict[str, Any] | None) -> bool:
    """Return whether a completed assistant result may enter future model context.

    Legacy text-only successful answers have no outcome marker and remain readable.
    Once either the internal outcome or an AnswerView status exists, failed and
    refused results fail closed and are excluded from model history.
    """

    if not isinstance(structured_result, dict):
        return True

    raw_outcome = structured_result.get(CONVERSATION_OUTCOME_KEY)
    if raw_outcome is not None:
        try:
            outcome = StoredConversationOutcomeV1.model_validate(raw_outcome)
        except ValidationError:
            return False
        return outcome.status in {"ready", "partial", "clarification"}

    answer_view = structured_result.get("answer_view_model")
    if answer_view is None:
        return True
    if not isinstance(answer_view, dict):
        return False
    return answer_view.get("status") in {"ready", "partial"}
