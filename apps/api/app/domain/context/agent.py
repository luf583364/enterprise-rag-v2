"""Bounded planner for conversation queries; it never executes RAG or DB work."""

from __future__ import annotations

import re
from typing import Any, Callable

from app.domain.context.query_plan import (
    CONTEXT_DEPENDENT_FALLBACK,
    EXPLICIT_CONDITION_EDIT,
    QueryPlan,
    has_explicit_referent,
    history_recall_plan,
    preserves_rewrite_query,
)
from app.domain.context.resolver import (
    _referenced_export_query,
    _last_substantive_user_message,
    _replacement_query,
    _condition_edit,
    has_independent_subject_after_cue,
    is_presentation_followup,
    resolve_context,
)
from app.domain.db.slots import extract_slots
from app.domain.network_policy.errors import EgressPolicyDenied
from app.schemas.chat import ChatTurn

_AMBIGUOUS_PRONOUN_RE = re.compile(r"(?:它们?|那个|这个)呢?")
_CONTEXT_DEPENDENT_RE = re.compile(
    r"(?:[他她它]们?|那个|这个|该(?:订单|产品|记录|对象)|此(?:订单|产品|记录|对象)|"
    r"上述|上面|前面|继续|刚才|上个)"
)
_DISTANT_FOLLOWUP_RE = re.compile(r"(?:最开始|第一个).*(?:那个|产品|公司|问题)")
_META_PHRASES = ("我最开始问的", "我第一个问的", "那个", "哪些", "什么", "请问")


_SHORT_SLOT_FOLLOWUP_RE = re.compile(
    r"^\s*(?:\u90a3|\u90a3\u4e48|\u518d\u67e5|\u6362\u6210|\u6539\u6210|\u5173\u4e8e)?\s*"
    r"(?P<slot>[A-Za-z]{1,6}[-\u2010-\u2015\uff0d]?\d{1,6}[A-Za-z]?)\s*"
    r"(?:\u5462|\u7684\u5462|\u5417|\u600e\u4e48\u6837|\u5982\u4f55)?[\uff1f?。\.\s]*$",
    re.IGNORECASE,
)
_OUTPUT_FORMAT_HINT_RE = re.compile(
    r"(?:\u8f93\u51fa|\u5217\u51fa|\u5c55\u793a|\u8fd4\u56de|\u7ed9\u51fa).{0,160}"
)
_TABLE_QUERY_HINT_RE = re.compile(
    r"(?:\u8ba2\u5355|\u9500\u552e|\u8bb0\u5f55|\u6210\u4ea4|\u91c7\u8d2d|\u4ea4\u671f|\u6570\u91cf|\u5355\u4ef7|\u603b\u989d)"
)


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

    @staticmethod
    def explicit_context_plan(query: str, history: list[ChatTurn]) -> QueryPlan | None:
        """Resolve user-authored edits from the bound snapshot before prompt selection."""
        query = query.strip()
        if extract_slots(query).has_valid_slot:
            return None
        recall = history_recall_plan(query, history)
        if recall is not None:
            return recall
        if _AMBIGUOUS_PRONOUN_RE.fullmatch(query.rstrip("。！？!?… ")):
            return ConversationQueryAgent._clarify(query, rule_hit="ambiguous_pronoun")
        if not history and re.fullmatch(
            r"(?:请)?(?:帮我|给我)?(?:把|将)(?:这个|那个|它|这些|那些|它们)(?:处理|操作)(?:一下|下)?[。！？!? ]*",
            query,
        ):
            return ConversationQueryAgent._clarify(query, rule_hit="ambiguous_pronoun")
        if (
            is_presentation_followup(query)
            or _condition_edit(query, None)[0]
            or _replacement_query(query, None)[0]
        ):
            resolved = resolve_context(query, history)
            if resolved.inherited_context is None:
                return ConversationQueryAgent._clarify(
                    query, rule_hit="unresolved_context_replacement"
                )
            effective = resolved.standalone_query
        else:
            effective = _referenced_export_query(query, _last_substantive_user_message(history))
            if effective is None:
                return None
        return QueryPlan(
            raw_query=query,
            action="rewrite",
            relation_type="recent_context_followup",
            effective_query=effective,
            history_scope="full",
            rule_hit=EXPLICIT_CONDITION_EDIT,
            reason_tags=["follow_up"],
        )

    def plan(
        self,
        query: str,
        full_history: list[ChatTurn],
        recent_memory: list[ChatTurn],
        resolver_memory: list[ChatTurn] | None = None,
    ) -> QueryPlan:
        raw_query = query.strip()
        followup_plan = _deterministic_slot_followup_plan(
            raw_query,
            recent_memory if recent_memory else full_history,
        )
        if followup_plan is not None:
            return followup_plan

        slots = extract_slots(raw_query)
        if slots.has_valid_slot:
            return self._pass_through(raw_query, rule_hit="valid_db_slot")

        explicit = self.explicit_context_plan(raw_query, full_history)
        if explicit is not None:
            return explicit

        selected_memory = recent_memory if resolver_memory is None else resolver_memory
        resolution = self._resolver(raw_query, selected_memory)
        if resolution.dialogue_act == "clarify":
            if not selected_memory and has_explicit_referent(raw_query):
                return self._clarify(raw_query, rule_hit="ambiguous_pronoun")
            if slots.query_type != "unknown":
                return self._pass_through(raw_query, rule_hit="db_intent")
            # A short feedback turn (for example, "答案不正确") is not a
            # malformed request. Give the constrained JSON planner one chance
            # to classify it against the recent transcript before clarifying.
            llm_plan = self._plan_with_llm(raw_query, selected_memory)
            if llm_plan is not None:
                return self._normalize_feedback_plan(llm_plan, recent_memory)
            return self._clarify(raw_query, rule_hit="resolver_clarify")
        if resolution.dialogue_act in {"verify_previous_answer", "correction"}:
            previous_query = str(
                (resolution.inherited_context or {}).get("previous_query") or ""
            ).strip()
            if not previous_query:
                return self._clarify(
                    raw_query,
                    rule_hit="feedback_without_previous_question",
                    reason_tags=[
                        resolution.dialogue_act,
                        "feedback_without_previous_question",
                    ],
                )
            return QueryPlan(
                raw_query=raw_query,
                action="rewrite",
                relation_type="recent_context_followup",
                effective_query=previous_query,
                history_scope="recent",
                conversation_action=(
                    "verify_previous_answer"
                    if resolution.dialogue_act == "verify_previous_answer"
                    else "correct_previous_answer"
                ),
                rule_hit="resolver_answer_feedback",
                reason_tags=[resolution.dialogue_act],
            )
        if resolution.inherited_context is not None:
            return QueryPlan(
                raw_query=raw_query,
                action="rewrite",
                relation_type="recent_context_followup",
                effective_query=resolution.standalone_query,
                history_scope="recent",
                conversation_action="continue_topic",
                rule_hit="resolver_context",
                reason_tags=[resolution.dialogue_act],
            )
        if resolution.dialogue_act == "new_question" and has_independent_subject_after_cue(
            raw_query
        ):
            return self._pass_through(raw_query, rule_hit="explicit_new_subject")
        context_dependent = has_explicit_referent(raw_query) or bool(
            _CONTEXT_DEPENDENT_RE.search(raw_query)
        )
        if (
            resolution.dialogue_act == "new_question"
            and slots.query_type != "unknown"
            and not context_dependent
        ):
            return self._pass_through(raw_query, rule_hit="db_intent")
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
            # Reintroducing discarded rounds makes resolved local references ambiguous again.
            else (selected_memory, [])
        )
        llm_plan = self._plan_with_llm(raw_query, llm_history)
        if llm_plan is not None:
            if distant:
                tags = [
                    *llm_plan.reason_tags,
                    "selected_turn_indices=" + ",".join(map(str, selected_indices)),
                ]
                llm_plan = llm_plan.model_copy(update={"reason_tags": tags})
            return self._normalize_feedback_plan(llm_plan, recent_memory)
        fallback_tags = ["llm_called", "llm_failed"] if self._rewriter is not None else []
        if context_dependent:
            return self._clarify(
                raw_query,
                rule_hit=CONTEXT_DEPENDENT_FALLBACK,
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
                    # model_copy does not validate. Recheck against the actual
                    # request, including providers/fakes returning typed plans.
                    plan = QueryPlan.model_validate({**plan.model_dump(), "raw_query": query})
                    if plan.rule_hit == EXPLICIT_CONDITION_EDIT:
                        return None
                    if (
                        plan.action == "rewrite"
                        and plan.conversation_action == "continue_topic"
                        and not preserves_rewrite_query(
                            query, plan.effective_query or "", history=history
                        )
                    ):
                        return None
                    tags = list(dict.fromkeys([*plan.reason_tags, "llm_called"]))
                    return plan.model_copy(update={"raw_query": query, "reason_tags": tags})
                return None
            rewrite = getattr(self._rewriter, "rewrite", None)
            rewritten = rewrite(query, history) if callable(rewrite) else None
        except EgressPolicyDenied:
            raise
        except Exception:
            return None
        if not rewritten or not str(rewritten).strip():
            return None
        if not preserves_rewrite_query(query, str(rewritten), history=history):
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
    def _normalize_feedback_plan(plan: QueryPlan, history: list[ChatTurn]) -> QueryPlan:
        """Bind LLM-classified feedback to transcript text, never LLM text.

        The model may classify a turn as verification/correction, but the
        previous question used for retrieval is always read from this session's
        transcript. This preserves the existing planner/executor boundary.
        """

        if plan.conversation_action not in {
            "verify_previous_answer",
            "correct_previous_answer",
        }:
            return plan
        previous_query = ConversationQueryAgent._latest_user_question(history)
        if not previous_query:
            return ConversationQueryAgent._clarify(
                plan.raw_query,
                rule_hit="feedback_without_previous_question",
                reason_tags=[*plan.reason_tags, "feedback_without_history"],
            )
        tags = list(dict.fromkeys([*plan.reason_tags, plan.conversation_action]))
        return plan.model_copy(
            update={
                "action": "rewrite",
                "relation_type": "recent_context_followup",
                "effective_query": previous_query,
                "history_scope": "recent",
                "router_required": True,
                "execution_mode": "normal",
                "memory_target": None,
                "reason_tags": tags,
            }
        )

    @staticmethod
    def _latest_user_question(history: list[ChatTurn]) -> str | None:
        return _last_substantive_user_message(history)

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


def _deterministic_slot_followup_plan(
    raw_query: str,
    history: list[ChatTurn],
) -> QueryPlan | None:
    match = _SHORT_SLOT_FOLLOWUP_RE.match(raw_query)
    if not match:
        return None

    new_slot = _normalize_followup_slot(match.group("slot"))
    if not new_slot:
        return None

    for turn in reversed(history):
        if turn.role != "user":
            continue
        previous = turn.content.strip()
        if not previous or previous == raw_query:
            continue
        if not _looks_like_reusable_table_query(previous):
            continue
        old_slot = _previous_brand_slot(previous)
        if not old_slot:
            continue
        rewritten = _replace_first_slot(previous, old_slot, new_slot)
        if rewritten and rewritten != previous:
            return QueryPlan(
                raw_query=raw_query,
                action="rewrite",
                relation_type="recent_context_followup",
                effective_query=rewritten,
                history_scope="recent",
                conversation_action="continue_topic",
                rule_hit="deterministic_short_slot_followup",
                reason_tags=["short_slot_followup", "inherited_output_format"],
            )
    return None


def _normalize_followup_slot(slot: str) -> str:
    return slot.strip().replace("\uff0d", "-").upper()


def _looks_like_reusable_table_query(query: str) -> bool:
    return bool(_OUTPUT_FORMAT_HINT_RE.search(query) and _TABLE_QUERY_HINT_RE.search(query))


def _previous_brand_slot(query: str) -> str | None:
    slots = extract_slots(query)
    if slots.brand_number:
        return slots.brand_number.strip()
    return None


def _replace_first_slot(text: str, old_slot: str, new_slot: str) -> str:
    return re.compile(re.escape(old_slot), re.IGNORECASE).sub(new_slot, text, count=1)


def _semantic_bigrams(text: str) -> set[str]:
    normalized = text.lower()
    for phrase in _META_PHRASES:
        normalized = normalized.replace(phrase, "")
    compact = "".join(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", normalized))
    return {compact[index : index + 2] for index in range(max(len(compact) - 1, 0))}
