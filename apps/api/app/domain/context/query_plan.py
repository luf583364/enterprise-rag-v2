"""Contracts and deterministic rules for conversation query planning."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.chat import ChatTurn

QueryAction = Literal["pass_through", "rewrite", "memory_read", "clarify"]
RelationType = Literal[
    "standalone",
    "recent_context_followup",
    "history_recall",
    "distant_context_followup",
    "ambiguous",
]
ConversationAction = Literal[
    "new_question",
    "continue_topic",
    "recall_user",
    "recall_assistant",
    "verify_previous_answer",
    "correct_previous_answer",
    "clarify",
]


class HistorySelectionUnavailable(RuntimeError):
    """Current-input dependency selection failed before historical data was used."""


class SubjectReplySelectionUnavailable(HistorySelectionUnavailable):
    """A pending subject reply could not be classified; its intent stays open."""


_HISTORY_RECALL_RE = re.compile(
    r"(?:第(?:一|1)个问题|最开始(?:问|提)(?:的)?(?:问题)?|上(?:一|个)问题|刚才(?:问|提)(?:的)?(?:问题)?|"
    r"你刚才回答了什么|我都问过什么|第(?P<ordinal>\d+)个问题)"
)
_ASSISTANT_RECALL_RE = re.compile(r"你刚才回答了什么")
_RECENT_USER_RECALL_RE = re.compile(
    r"(?:刚才|刚刚).{0,4}(?:问|提).{0,3}(?:是什么(?:问题|啊|呀)?|什么问题|问了什么)"
)


class MemoryTarget(BaseModel):
    role: Literal["user", "assistant", "either"]
    selector: Literal["previous", "first", "ordinal", "latest_matching"]
    ordinal: int | None = None
    semantic_hint: str | None = None

    @model_validator(mode="after")
    def validate_selector_fields(self) -> MemoryTarget:
        if self.selector == "ordinal" and (self.ordinal is None or self.ordinal < 1):
            raise ValueError("ordinal selector requires a positive ordinal")
        if self.selector != "ordinal" and self.ordinal is not None:
            raise ValueError("ordinal is only valid with the ordinal selector")
        if self.selector == "latest_matching" and not (self.semantic_hint or "").strip():
            raise ValueError("latest_matching selector requires semantic_hint")
        return self


class QueryPlan(BaseModel):
    raw_query: str
    action: QueryAction
    relation_type: RelationType
    effective_query: str | None = None
    history_scope: Literal["none", "recent", "full"]
    router_required: bool = True
    execution_mode: Literal["normal", "conversation_history", "clarification"] = "normal"
    memory_target: MemoryTarget | None = None
    # A closed vocabulary for how the transcript is used.  It grants no
    # authority to answer, select tools, or generate executable input.
    conversation_action: ConversationAction = "new_question"
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)
    rule_hit: str | None = None
    reason_tags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_action_contract(self) -> QueryPlan:
        if self.action == "pass_through" and self.effective_query is not None:
            if self.effective_query.strip() != self.raw_query.strip():
                raise ValueError("pass_through must preserve the original query")
        if self.action == "rewrite" and not (self.effective_query or "").strip():
            raise ValueError("rewrite requires effective_query")
        if self.action in {"pass_through", "rewrite"} and (
            not self.router_required or self.execution_mode != "normal"
        ):
            raise ValueError("routable actions require router in normal mode")
        if self.action == "memory_read":
            if self.relation_type != "history_recall" or self.history_scope != "full":
                raise ValueError("memory_read requires full history_recall")
            if self.router_required or self.execution_mode != "conversation_history":
                raise ValueError("memory_read must bypass router in conversation_history mode")
            if self.memory_target is None:
                raise ValueError("memory_read requires memory_target")
            if self.conversation_action == "new_question":
                self.conversation_action = (
                    "recall_assistant" if self.memory_target.role == "assistant" else "recall_user"
                )
            if self.conversation_action not in {"recall_user", "recall_assistant"}:
                raise ValueError("memory_read requires a recall conversation_action")
        elif self.memory_target is not None:
            raise ValueError("memory_target is only valid for memory_read")
        if self.action == "clarify" and (
            self.router_required or self.execution_mode != "clarification"
        ):
            raise ValueError("clarify must bypass router in clarification mode")
        if self.action == "clarify" and self.conversation_action == "new_question":
            self.conversation_action = "clarify"
        if self.action == "clarify" and self.conversation_action != "clarify":
            raise ValueError("clarify requires the clarify conversation_action")
        if self.action == "rewrite" and self.conversation_action == "new_question":
            self.conversation_action = "continue_topic"
        if self.action == "pass_through" and self.conversation_action != "new_question":
            raise ValueError("pass_through only supports a new_question conversation_action")
        return self


def preserves_rewrite_query(original: str, rewritten: str) -> bool:
    """Allow context insertion, but retain the current non-deictic request in order."""

    core = re.sub(
        r"^(?:(?:我)?(?:最开始|第一个)(?:问的)?(?:那个|这个)?|"
        r"(?:那么|那|[他她它]们?|这个|那个|上述)(?:的)?)",
        "",
        original.strip(),
        count=1,
    ).strip("呢吗吧？?。！!，, ")
    if not core:
        return False
    remaining = iter(rewritten)
    return all(char in remaining for char in core)


def history_recall_plan(query: str, history: list[ChatTurn]) -> QueryPlan | None:
    """Recognize high-confidence questions about the conversation itself.

    ``history`` is intentionally accepted to make the full-history dependency
    explicit at the call site. Matching does not inspect it because missing
    history is handled by the deterministic executor's fixed response.
    """

    del history
    text = query.strip()
    if "最开始" in text and "那个" in text:
        return None
    match = _HISTORY_RECALL_RE.search(text)
    recent_user_recall = bool(_RECENT_USER_RECALL_RE.search(text))
    if not match and not recent_user_recall:
        return None
    if _ASSISTANT_RECALL_RE.search(text):
        target = MemoryTarget(role="assistant", selector="previous")
        rule_hit = "history_recall_previous_assistant"
    elif recent_user_recall:
        target = MemoryTarget(role="user", selector="previous")
        rule_hit = "history_recall_previous_user"
    elif match and match.group("ordinal"):
        target = MemoryTarget(role="user", selector="ordinal", ordinal=int(match.group("ordinal")))
        rule_hit = "history_recall_ordinal_user"
    elif "第一个" in text or "第1个" in text or "最开始" in text:
        target = MemoryTarget(role="user", selector="first")
        rule_hit = "history_recall_first_user"
    elif "我都问过" in text:
        # The current executor deliberately does not summarize a list. Treat a
        # broad recall as the latest user message while preserving a raw quote.
        target = MemoryTarget(role="user", selector="previous")
        rule_hit = "history_recall_previous_user"
    else:
        target = MemoryTarget(role="user", selector="previous")
        rule_hit = "history_recall_previous_user"
    return QueryPlan(
        raw_query=text,
        action="memory_read",
        relation_type="history_recall",
        history_scope="full",
        router_required=False,
        execution_mode="conversation_history",
        memory_target=target,
        rule_hit=rule_hit,
        reason_tags=["CHAT_HISTORY_RECALL"],
    )
