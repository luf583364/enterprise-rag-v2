"""Context Resolution (fix package 二): a pure function, not a free-text
rewriter. Rules carried over from the V1 incident history (risk B):

- A complete, self-contained question is NEVER rewritten, even with history.
- Only short follow-ups / pronoun questions / verification / correction
  questions enter rewriting, and only the last user turn is read — no
  scanning of full history text.
- When a follow-up swaps in a new entity, the original sentence's slot/category
  words (e.g. 型号/价格/规格) must survive the rewrite untouched; only the
  entity prefix is substituted.

The classification patterns below are a deterministic first pass, not a model.
They are intentionally conservative: anything that does not clearly match one
of the four rewrite cases or "looks like a complete question" falls through to
`clarify`. TODO(human, P1 dispatch step 1): calibrate against the 12 prepared
follow-up/verification examples once available; this module has no business
judgment baked in beyond what fix package 二 / the B-row mapping already specify.
"""
from __future__ import annotations

import re

from app.domain.context.models import ContextResolution
from app.schemas.chat import ChatTurn

_VERIFY_RE = re.compile(
    r"(你确定|确定吗|确定么|真的吗|真的么|是这样吗|是这样么|没错吧|对吗[？?]?$)"
)
_CORRECTION_PREFIX_RE = re.compile(
    r"^(不是[，,]?|我说的是|我是说|纠正一下[，,]?|你说错了[，,]?|搞错了[，,]?)"
)
_FOLLOWUP_SHORT_RE = re.compile(r"^那?(?P<entity>[一-龥A-Za-z0-9]{1,20})呢[？?]?$")
_ENTITY_PREFIX_RE = re.compile(
    r"^(?P<entity>[一-龥A-Za-z0-9]{2,12}?)(生产|制造|有|是|的|提供|经营|销售)"
)

_MIN_COMPLETE_QUESTION_LEN = 6


def resolve_context(query: str, history: list[ChatTurn]) -> ContextResolution:
    query = query.strip()
    last_user_turn = _last_user_message(history)

    if _VERIFY_RE.search(query):
        return ContextResolution(
            dialogue_act="verify_previous_answer",
            standalone_query=last_user_turn or query,
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_user_turn} if last_user_turn else None,
        )

    if _CORRECTION_PREFIX_RE.match(query):
        cleaned = _CORRECTION_PREFIX_RE.sub("", query, count=1).strip("，, ")
        return ContextResolution(
            dialogue_act="correction",
            standalone_query=cleaned or query,
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_user_turn} if last_user_turn else None,
        )

    followup_match = _FOLLOWUP_SHORT_RE.match(query)
    if followup_match:
        # The "X呢？" ellipsis shape signals an incomplete question regardless
        # of raw character count — it must be judged by history, never by length.
        if not last_user_turn:
            return ContextResolution(
                dialogue_act="clarify",
                standalone_query=query,
                must_retrieve=False,
                must_cite=False,
                inherited_context=None,
            )
        entity = followup_match.group("entity")
        return ContextResolution(
            dialogue_act="follow_up",
            standalone_query=_substitute_entity(last_user_turn, entity),
            entities={"company": entity},
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_user_turn},
        )

    if len(query) >= _MIN_COMPLETE_QUESTION_LEN:
        return ContextResolution(
            dialogue_act="new_question",
            standalone_query=query,
            must_retrieve=True,
            must_cite=True,
            inherited_context=None,
        )

    return ContextResolution(
        dialogue_act="clarify",
        standalone_query=query,
        must_retrieve=False,
        must_cite=False,
        inherited_context=None,
    )


def _last_user_message(history: list[ChatTurn]) -> str | None:
    for turn in reversed(history):
        if turn.role == "user":
            return turn.content
    return None


def _substitute_entity(previous_query: str, new_entity: str) -> str:
    """Replace only the leading entity in `previous_query`, keeping every slot
    / category word after it untouched. Falls back to prepending the new
    entity when no anchor verb is found (best-effort, not a guess at meaning)."""

    match = _ENTITY_PREFIX_RE.match(previous_query)
    if not match:
        return f"{new_entity}{previous_query}"
    return new_entity + previous_query[match.end("entity") :]
