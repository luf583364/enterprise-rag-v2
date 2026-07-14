"""Bounded planner for conversation queries; it never executes RAG or DB work."""

from __future__ import annotations

import re
from typing import Any, Callable

from app.domain.context.query_plan import QueryPlan, history_recall_plan
from app.domain.context.resolver import resolve_context
from app.domain.db.slots import extract_slots
from app.schemas.chat import ChatTurn

_AMBIGUOUS_PRONOUN_RE = re.compile(r"^(?:它|它们|那个|这个)呢?[？?]?$|^(?:它|它们|那个|这个)[？?]$")
_CONTEXT_DEPENDENT_RE = re.compile(r"(?:它|它们|那个|这个|上述|上面|前面|继续|刚才|上个)")
_DISTANT_FOLLOWUP_RE = re.compile(r"(?:最开始|第一个).*(?:那个|产品|公司|问题)")
_META_PHRASES = ("我最开始问的", "我第一个问的", "那个", "哪些", "什么", "请问")


class ConversationQueryAgent:
    """Map rules and one optional structured LLM verdict into a QueryPlan."""

    def __init__(
        self,
        rewriter: Any | None = None,
        *,
        resolver: Callable[[str, list[ChatTurn]], Any] = resolve_context,
    ) -> None:
        self._rewriter = rewriter
        self._resolver = resolver

    def plan(
        self,
        query: str,
        full_history: list[ChatTurn],
        recent_memory: list[ChatTurn],
        resolver_memory: list[ChatTurn] | None = None,
    ) -> QueryPlan:
        raw_query = query.strip()
        slots = extract_slots(raw_query)
        if slots.has_valid_slot:
            return self._pass_through(raw_query, rule_hit="valid_db_slot")

        recall = history_recall_plan(raw_query, full_history)
        if recall is not None:
            return recall

        if _AMBIGUOUS_PRONOUN_RE.match(raw_query):
            return self._clarify(raw_query, rule_hit="ambiguous_pronoun")

        resolution = self._resolver(
            raw_query,
            recent_memory if resolver_memory is None else resolver_memory,
        )
        if resolution.dialogue_act == "clarify":
            if slots.query_type != "unknown":
                return self._pass_through(raw_query, rule_hit="db_intent")
            return self._clarify(raw_query, rule_hit="resolver_clarify")
        if resolution.inherited_context is not None:
            return QueryPlan(
                raw_query=raw_query,
                action="rewrite",
                relation_type="recent_context_followup",
                effective_query=resolution.standalone_query,
                history_scope="recent",
                rule_hit="resolver_context",
                reason_tags=[resolution.dialogue_act],
            )
        if not resolution.must_retrieve or not recent_memory:
            return self._pass_through(
                raw_query,
                rule_hit="resolver_standalone",
                reason_tags=["no_retrieval"] if not resolution.must_retrieve else [],
            )

        distant = bool(_DISTANT_FOLLOWUP_RE.search(raw_query))
        llm_history, selected_indices = (
            _select_distant_history(raw_query, full_history, recent_memory)
            if distant
            else (recent_memory, [])
        )
        llm_plan = self._plan_with_llm(raw_query, llm_history)
        if llm_plan is not None:
            if distant:
                tags = [
                    *llm_plan.reason_tags,
                    "selected_turn_indices=" + ",".join(map(str, selected_indices)),
                ]
                llm_plan = llm_plan.model_copy(update={"reason_tags": tags})
            return llm_plan
        fallback_tags = ["llm_called", "llm_failed"] if self._rewriter is not None else []
        if _CONTEXT_DEPENDENT_RE.search(raw_query):
            return self._clarify(
                raw_query,
                rule_hit="llm_fallback_context_dependent",
                reason_tags=fallback_tags,
            )
        return self._pass_through(
            raw_query,
            rule_hit="llm_fallback_standalone",
            reason_tags=fallback_tags,
        )

    def _plan_with_llm(self, query: str, history: list[ChatTurn]) -> QueryPlan | None:
        if self._rewriter is None:
            return None
        try:
            planner = getattr(self._rewriter, "plan", None)
            if callable(planner):
                plan = planner(query, history)
                if isinstance(plan, QueryPlan) and plan.confidence >= 0.6:
                    tags = list(dict.fromkeys([*plan.reason_tags, "llm_called"]))
                    return plan.model_copy(update={"raw_query": query, "reason_tags": tags})
                return None
            rewrite = getattr(self._rewriter, "rewrite", None)
            rewritten = rewrite(query, history) if callable(rewrite) else None
        except Exception:
            return None
        if not rewritten or not str(rewritten).strip():
            return None
        return QueryPlan(
            raw_query=query,
            action="rewrite",
            relation_type="recent_context_followup",
            effective_query=str(rewritten).strip(),
            history_scope="recent",
            rule_hit=None,
            reason_tags=["llm_called", "legacy_rewrite_output"],
        )

    @staticmethod
    def _pass_through(
        raw_query: str, *, rule_hit: str, reason_tags: list[str] | None = None
    ) -> QueryPlan:
        return QueryPlan(
            raw_query=raw_query,
            action="pass_through",
            relation_type="standalone",
            effective_query=raw_query,
            history_scope="none",
            rule_hit=rule_hit,
            reason_tags=reason_tags or [],
        )

    @staticmethod
    def _clarify(
        raw_query: str, *, rule_hit: str, reason_tags: list[str] | None = None
    ) -> QueryPlan:
        return QueryPlan(
            raw_query=raw_query,
            action="clarify",
            relation_type="ambiguous",
            history_scope="none",
            router_required=False,
            execution_mode="clarification",
            rule_hit=rule_hit,
            reason_tags=reason_tags or [],
        )


def _select_distant_history(
    query: str,
    full_history: list[ChatTurn],
    recent_memory: list[ChatTurn],
) -> tuple[list[ChatTurn], list[int]]:
    """Select at most six relevant turns, preserving conversation order."""

    query_tokens = _semantic_bigrams(query)
    scored = [
        (len(query_tokens & _semantic_bigrams(turn.content)), index)
        for index, turn in enumerate(full_history)
    ]
    selected_indices = sorted(index for score, index in sorted(scored, reverse=True)[:6] if score)
    if not selected_indices:
        recent_ids = {id(turn) for turn in recent_memory}
        selected_indices = [
            index for index, turn in enumerate(full_history) if id(turn) in recent_ids
        ][-6:]
    return [full_history[index] for index in selected_indices], selected_indices


def _semantic_bigrams(text: str) -> set[str]:
    normalized = text.lower()
    for phrase in _META_PHRASES:
        normalized = normalized.replace(phrase, "")
    compact = "".join(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", normalized))
    return {compact[index : index + 2] for index in range(max(len(compact) - 1, 0))}
