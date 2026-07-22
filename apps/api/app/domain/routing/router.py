"""Two-stage domain router (P3, fix package 三).

Stage 1 here: decide the domain (doc / db / chat / hybrid / clarify) with
explicit `reason_codes`, so routing is auditable and no longer "multiple guards
each mutate route" (V1). Deterministic + business-slot-first (iron law #5): a
DB slot (order number / brand) always wins and is never overridden. Stage 2
(in-domain planners) is the retrieval planner / db_service / etc. The LoRA
router stays shadow (reused from V1, never overrides this).

This is the contract; wiring it into chat_service replaces the minimal
`_is_doc_route` check (Codex).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.domain.db.slots import DbSlots

Route = Literal["doc", "db", "chat", "hybrid", "clarify"]


class RouteDecision(BaseModel):
    route: Route
    reason_codes: list[str] = Field(default_factory=list)


def decide_route(
    query: str,
    *,
    kb_id: str | None,
    slots: DbSlots,
    dialogue_act: str,
    must_retrieve: bool = True,
) -> RouteDecision:
    has_db_slot = slots.has_valid_slot
    has_db_intent = slots.query_type != "unknown"
    has_doc = bool(kb_id)

    if dialogue_act == "clarify" and not has_db_intent:
        return RouteDecision(route="clarify", reason_codes=["CLARIFY_DIALOGUE_ACT"])

    if has_db_slot and has_doc:
        return RouteDecision(
            route="hybrid", reason_codes=["HYBRID_DOC_AND_DB", *_db_reason(slots), "DOC_KB_BOUND"]
        )
    if has_db_slot:
        return RouteDecision(route="db", reason_codes=_db_reason(slots))
    if has_db_intent and not has_doc:
        return RouteDecision(route="db", reason_codes=["DB_INTENT_MISSING_SLOT"])
    # Resolver-declared no-retrieval turns (today: exact-match greetings) stay
    # conversational even with a KB bound — retrieving top-k neighbours for
    # "你好" only manufactures meaningless citations. Placed after the slot
    # checks so business slots still outrank everything (iron law #5).
    if not must_retrieve:
        return RouteDecision(route="chat", reason_codes=["CHAT_GREETING_NO_RETRIEVAL"])
    if has_doc:
        return RouteDecision(route="doc", reason_codes=["DOC_KB_BOUND"])
    return RouteDecision(route="chat", reason_codes=["CHAT_FALLBACK_NO_SLOT_NO_KB"])


def _db_reason(slots: DbSlots) -> list[str]:
    if slots.express_no:
        return ["DB_EXPRESS_ID_FOUND"]
    if slots.order_number:
        return ["DB_ORDER_ID_FOUND"]
    if slots.brand_number:
        return ["DB_BRAND_FOUND"]
    if slots.driver_name:
        return ["DB_DRIVER_NAME_FOUND"]
    return ["DB_SLOT_FOUND"]
