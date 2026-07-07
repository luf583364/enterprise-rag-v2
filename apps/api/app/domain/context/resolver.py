"""Deterministic Context Resolution for the P1/P3 chat pipeline."""

from __future__ import annotations

import re

from app.domain.context.models import ContextResolution
from app.schemas.chat import ChatTurn

_VERIFY_RE = re.compile(r"(你确定吗|确定吗|真的吗|是这样吗|没错吧|对吗)[？?]?$")
_CORRECTION_PREFIX_RE = re.compile(
    r"^(不是[，, ]?|我说的是|我是说|纠正一下[：:，, ]?|你说错了[，, ]?|搞错了[，, ]?)"
)
_CONTINUE_RE = re.compile(r"^(继续查|继续查啊|继续查询|继续看|接着查|接着看|继续)$")
_FOLLOWUP_SHORT_RE = re.compile(r"^(?P<entity>[\u4e00-\u9fa5A-Za-z0-9]{1,20})呢[？?]?$")
_ENTITY_PREFIX_RE = re.compile(
    r"^(?P<entity>[\u4e00-\u9fa5A-Za-z0-9]{2,12}?)(生产|制造|有|的|提供|经营|销售)"
)
# Single smalltalk predicate (iron law #2): drives the resolver greeting branch,
# the router's no-retrieval short-circuit AND the memory-window round skip
# (domain/context/window.py imports it). Group 1 tolerates one tone particle +
# one trailing punctuation mark ("你好啊", "hi!"); group 2 covers 在吗/在不在
# with optional 你 prefix ("你在吗?"). Anchored full-match so "你好厉害" and
# other substantive sentences never qualify.
_GREETING_RE = re.compile(
    r"^(你好|您好|哈喽|嗨|hello|hi|hey|hello there)[啊呀哟嘛吗]?[！!。.？?～~]?$"
    r"|^你?(在吗|在不在)[？?！!]?$",
    re.IGNORECASE,
)

_MIN_COMPLETE_QUESTION_LEN = 6


def resolve_context(query: str, history: list[ChatTurn]) -> ContextResolution:
    query = query.strip()
    last_user_turn = _last_user_message(history)
    last_substantive_user_turn = _last_substantive_user_message(history)

    if _VERIFY_RE.search(query):
        inherited_query = last_substantive_user_turn or last_user_turn
        return ContextResolution(
            dialogue_act="verify_previous_answer",
            standalone_query=inherited_query or query,
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": inherited_query} if inherited_query else None,
        )

    if _CORRECTION_PREFIX_RE.match(query):
        cleaned = _CORRECTION_PREFIX_RE.sub("", query, count=1).strip("：:，,?？ ")
        return ContextResolution(
            dialogue_act="correction",
            standalone_query=cleaned or query,
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_substantive_user_turn or last_user_turn}
            if (last_substantive_user_turn or last_user_turn)
            else None,
        )

    if _CONTINUE_RE.match(query):
        if not last_substantive_user_turn:
            return ContextResolution(
                dialogue_act="clarify",
                standalone_query=query,
                must_retrieve=False,
                must_cite=False,
                inherited_context=None,
            )
        return ContextResolution(
            dialogue_act="follow_up",
            standalone_query=last_substantive_user_turn,
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_substantive_user_turn},
        )

    if _GREETING_RE.match(query):
        return ContextResolution(
            dialogue_act="new_question",
            standalone_query=query,
            must_retrieve=False,
            must_cite=False,
            inherited_context=None,
        )

    followup_match = _FOLLOWUP_SHORT_RE.match(query)
    if followup_match:
        if not last_substantive_user_turn:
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
            standalone_query=_substitute_entity(last_substantive_user_turn, entity),
            entities={"company": entity},
            must_retrieve=True,
            must_cite=True,
            inherited_context={"previous_query": last_substantive_user_turn},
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
            return turn.content.strip()
    return None


def _last_substantive_user_message(history: list[ChatTurn]) -> str | None:
    for turn in reversed(history):
        if turn.role != "user":
            continue
        content = turn.content.strip()
        if not content:
            continue
        if _VERIFY_RE.search(content):
            continue
        if _CONTINUE_RE.match(content):
            continue
        return content
    return None


def _substitute_entity(previous_query: str, new_entity: str) -> str:
    match = _ENTITY_PREFIX_RE.match(previous_query)
    if not match:
        return f"{new_entity}{previous_query}"
    return new_entity + previous_query[match.end("entity") :]
