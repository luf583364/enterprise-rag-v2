"""Deterministic, fail-safe selection of transient chat working memory."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.domain.context.query_plan import has_explicit_referent

from app.domain.context.resolver import (
    _ENTITY_PREFIX_RE,
    _GREETING_RE,
    has_independent_subject_predicate,
    _is_subjectless_followup,
    _condition_edit,
    _replacement_query,
)
from app.domain.context.assembly import (
    AtomicContextBlockV1,
    ContextAssemblyPlanV1,
    assemble_atomic_context,
)
from app.domain.tokens.estimator import estimate_tokens
from app.domain.query_routing.lf_metric_intent import is_metric_only_reply
from app.schemas.chat import ChatTurn

_TOPIC_SWITCH_RE = re.compile(r"^(换个话题|换个问题|另外问|不聊这个|重新问)")
_PRONOUNS = ("他", "她", "它", "这些", "那些", "上面", "上述", "前面")
_COMPANY_MARKERS = ("能源", "新材", "材料", "石化", "碳谷", "集团", "公司", "东丽")
_ENTITY_TRAILING_MODIFIERS = ("主要", "目前", "现在", "已经", "现有", "相关", "具体")
_IDENTIFIER_RE = re.compile(r"(?:RD|EP)\d{8,16}|[A-Z]{2,4}\d[A-Za-z0-9_-]*")
_LABELED_IDENTIFIER_RE = re.compile(r"(?:型号|牌号)[：:=\s]*([A-Za-z0-9][A-Za-z0-9_-]*)")
_SENTENCE_END_RE = re.compile(r"[。！？!?\n]")

_DEFAULT_SUMMARY_THRESHOLD = 800
_DEFAULT_LONG_SUMMARY_THRESHOLD = 2000
_DEFAULT_MAX_MEMORY_TOKENS = 4000
_SUMMARY_HEAD_CHARS = 320


@dataclass(frozen=True)
class WorkingMemorySelection:
    selected_turns: list[ChatTurn]
    total_turns: int
    selected_count: int
    selection_mode: str
    relevance_reason: str
    memory_summary: str
    memory_tokens: int


@dataclass(frozen=True)
class _MemoryRound:
    turns: tuple[ChatTurn, ...]
    entities: frozenset[str]


def enforce_working_memory_budget(
    selection: WorkingMemorySelection,
    *,
    max_memory_tokens: int,
) -> tuple[WorkingMemorySelection, ContextAssemblyPlanV1]:
    """Keep complete recent rounds; never truncate a user/assistant pair."""

    rounds = _build_rounds(selection.selected_turns)
    blocks = [
        AtomicContextBlockV1(
            block_id=f"memory-round:{index}",
            token_count=_memory_tokens(list(memory_round.turns)),
            priority=index,
            ordinal=index,
            required=index == len(rounds) - 1,
        )
        for index, memory_round in enumerate(rounds)
    ]
    plan = assemble_atomic_context(
        stage="routing_memory",
        budget_tokens=max(max_memory_tokens, 0),
        blocks=blocks,
    )
    selected_ids = set(plan.selected_block_ids)
    selected_rounds = [
        memory_round
        for index, memory_round in enumerate(rounds)
        if f"memory-round:{index}" in selected_ids
    ]
    selected_turns = [turn for memory_round in selected_rounds for turn in memory_round.turns]
    mode = selection.selection_mode
    if plan.dropped_count or plan.overflow:
        mode = f"{mode}+budget"
    reason = selection.relevance_reason
    if plan.dropped_count:
        reason = f"{reason}+context_budget_enforced"
    if plan.overflow:
        reason = f"{reason}+required_round_overflow"
    return (
        WorkingMemorySelection(
            selected_turns=selected_turns,
            total_turns=selection.total_turns,
            selected_count=len(selected_rounds),
            selection_mode=mode,
            relevance_reason=reason,
            memory_summary=_memory_summary(selected_turns),
            memory_tokens=_memory_tokens(selected_turns),
        ),
        plan,
    )


def select_working_memory(
    current_query: str,
    window: list[ChatTurn],
    *,
    config: Mapping[str, Any] | None = None,
) -> WorkingMemorySelection:
    """Select relevant recent rounds; any failure restores today's full window."""

    try:
        settings = config or {}
        rounds = _build_rounds(window)
        if not rounds:
            return WorkingMemorySelection([], 0, 0, "none", "no_substantive_history", "", 0)

        selected, mode, reason = _select_relevant_rounds(
            str(current_query or "").strip(), rounds, settings
        )
        compressed = _compress_rounds(selected, settings)
        selected_turns = [turn for memory_round in compressed for turn in memory_round.turns]
        memory_tokens = _memory_tokens(selected_turns)
        memory_summary = _memory_summary(selected_turns)
        return WorkingMemorySelection(
            selected_turns=selected_turns,
            total_turns=len(rounds),
            selected_count=len(compressed),
            selection_mode=mode,
            relevance_reason=reason,
            memory_summary=memory_summary,
            memory_tokens=memory_tokens,
        )
    except Exception:
        return _all_fallback(window)


def _select_relevant_rounds(
    current_query: str,
    rounds: list[_MemoryRound],
    config: Mapping[str, Any],
) -> tuple[list[_MemoryRound], str, str]:
    if not _enabled(config.get("adaptive_selection"), default=True):
        return list(rounds), "all", "adaptive_disabled"
    if current_query and not _contains_cjk(current_query):
        return list(rounds), "all", "unsupported_language"
    if _TOPIC_SWITCH_RE.match(current_query):
        return [], "topic_switch", "explicit_topic_switch"

    if _condition_edit(current_query, None)[0] or _replacement_query(current_query, None)[0]:
        return _latest_user_edit_chain(rounds), "continuation", "explicit_condition_edit_chain"

    history_entities = set().union(*(memory_round.entities for memory_round in rounds))
    overlapping = {entity for entity in history_entities if entity in current_query}
    if not overlapping and has_independent_subject_predicate(current_query):
        return [], "topic_switch", "new_subject_without_overlap"
    if overlapping:
        matched = [
            memory_round
            for memory_round in rounds
            if memory_round.entities.intersection(overlapping)
        ]
        if matched:
            return matched, "entity", "entity_overlap"
    if has_explicit_referent(current_query) or any(
        pronoun in current_query for pronoun in _PRONOUNS
    ):
        return _latest_user_edit_chain(rounds), "pronoun", "pronoun_uses_latest_round"
    if _is_subjectless_followup(current_query):
        return _latest_user_edit_chain(rounds), "continuation", "subjectless_followup"
    return _latest_user_edit_chain(rounds), "recent", "conservative_latest_round"


def _latest_user_edit_chain(rounds: list[_MemoryRound]) -> list[_MemoryRound]:
    start = len(rounds) - 1
    while start > 0:
        previous = rounds[start].turns[0].content
        if not (
            _condition_edit(previous, None)[0]
            or _replacement_query(previous, None)[0]
            or is_metric_only_reply(previous)
        ):
            break
        start -= 1
    # A selected edit depends on its user-authored base, within the existing window/budget.
    return rounds[start:]


def _build_rounds(window: list[ChatTurn]) -> list[_MemoryRound]:
    rounds: list[_MemoryRound] = []
    index = 0
    while index < len(window):
        turn = window[index]
        if turn.role != "user":
            index += 1
            continue
        content = turn.content.strip()
        paired = [turn]
        if index + 1 < len(window) and window[index + 1].role == "assistant":
            paired.append(window[index + 1])
            index += 1
        index += 1
        if not content or _GREETING_RE.match(content):
            continue
        entities: set[str] = set()
        for paired_turn in paired:
            entities.update(_extract_entities(paired_turn.content))
        rounds.append(_MemoryRound(tuple(paired), frozenset(entities)))
    return rounds


def _extract_entities(text: str) -> set[str]:
    normalized = str(text or "").strip()
    entities: set[str] = set()
    prefix = _ENTITY_PREFIX_RE.match(normalized)
    if prefix and not normalized.startswith(_PRONOUNS):
        # Repeated follow-up wording (e.g. "他还有") is not a named historical entity.
        entity = _clean_entity(prefix.group("entity"))
        if len(entity) >= 2:
            entities.add(entity)
    for marker in _COMPANY_MARKERS:
        search_from = 0
        while True:
            marker_index = normalized.find(marker, search_from)
            if marker_index < 0:
                break
            marker_end = marker_index + len(marker)
            for width in range(4, 13):
                start = marker_end - width
                if start < 0:
                    continue
                candidate = normalized[start:marker_end]
                if all(char.isalnum() for char in candidate):
                    entities.add(_clean_entity(candidate))
            search_from = marker_end
    return {entity for entity in entities if len(entity) >= 2}


def _clean_entity(entity: str) -> str:
    cleaned = str(entity or "").strip()
    changed = True
    while changed:
        changed = False
        for modifier in _ENTITY_TRAILING_MODIFIERS:
            if cleaned.endswith(modifier) and len(cleaned) > len(modifier) + 1:
                cleaned = cleaned[: -len(modifier)]
                changed = True
    return cleaned


def _compress_rounds(rounds: list[_MemoryRound], config: Mapping[str, Any]) -> list[_MemoryRound]:
    summary_threshold = _positive(
        config.get("summary_threshold_tokens"), _DEFAULT_SUMMARY_THRESHOLD
    )
    long_threshold = _positive(
        config.get("long_answer_summary_threshold_tokens"),
        _DEFAULT_LONG_SUMMARY_THRESHOLD,
    )
    max_memory_tokens = _positive(config.get("max_memory_tokens"), _DEFAULT_MAX_MEMORY_TOKENS)
    compressed = [
        _compress_round(
            memory_round,
            summary_threshold=summary_threshold,
            long_threshold=long_threshold,
        )
        for memory_round in rounds
    ]
    if _memory_tokens([turn for item in compressed for turn in item.turns]) <= max_memory_tokens:
        return compressed

    # The aggregate budget is a second safety layer: compact every selected turn,
    # including individually short turns, while preserving exact identifiers.
    compacted = [
        _compress_round(item, summary_threshold=0, long_threshold=long_threshold)
        for item in compressed
    ]
    if _memory_tokens([turn for item in compacted for turn in item.turns]) <= max_memory_tokens:
        return compacted

    tighter = [
        _compress_round(
            item,
            summary_threshold=0,
            long_threshold=long_threshold,
            head_chars=96,
        )
        for item in compacted
    ]
    return tighter


def _compress_round(
    memory_round: _MemoryRound,
    *,
    summary_threshold: int,
    long_threshold: int,
    head_chars: int = _SUMMARY_HEAD_CHARS,
) -> _MemoryRound:
    turns: list[ChatTurn] = []
    for turn in memory_round.turns:
        content = str(turn.content or "")
        token_count = estimate_tokens(content)
        # User constraints are authoritative input; identifier-only summaries
        # cannot retain negation, units or scope. Downstream atomic budgets apply.
        if turn.role == "user" or (summary_threshold > 0 and token_count <= summary_threshold):
            compressed = content
        elif token_count <= long_threshold:
            compressed = _rule_compress(content, head_chars=head_chars)
        else:
            # Optional model summarization is deliberately not invoked by this
            # pure selector; deterministic compression is its mandatory fallback.
            compressed = _rule_compress(content, head_chars=head_chars)
        turns.append(ChatTurn(role=turn.role, content=compressed))
    return _MemoryRound(tuple(turns), memory_round.entities)


def _rule_compress(content: str, *, head_chars: int) -> str:
    text = str(content or "").strip()
    if not text:
        return ""
    first_sentence = _SENTENCE_END_RE.split(text, maxsplit=1)[0].strip()
    head = (first_sentence or text)[:head_chars].strip()
    identifiers = list(_IDENTIFIER_RE.findall(text))
    identifiers.extend(_LABELED_IDENTIFIER_RE.findall(text))
    identifiers.extend(sorted(_extract_entities(text), key=lambda item: (-len(item), item)))
    extras = [item for item in _dedupe(identifiers) if item and item not in head]
    if not extras:
        return head
    return f"{head}；关键标识：{'、'.join(extras)}"


def _memory_summary(turns: list[ChatTurn]) -> str:
    contents = [
        turn.content.strip()
        for turn in turns
        if turn.content.strip() and not _GREETING_RE.match(turn.content.strip())
    ]
    return " | ".join(contents)


def _memory_tokens(turns: list[ChatTurn]) -> int:
    return sum(estimate_tokens(turn.content) for turn in turns)


def _all_fallback(window: list[ChatTurn]) -> WorkingMemorySelection:
    selected = list(window)
    try:
        selected_count = sum(
            1
            for turn in selected
            if turn.role == "user"
            and turn.content.strip()
            and not _GREETING_RE.match(turn.content.strip())
        )
        tokens = _memory_tokens(selected)
    except Exception:
        selected_count = 0
        tokens = 0
    return WorkingMemorySelection(
        selected_turns=selected,
        total_turns=selected_count,
        selected_count=selected_count,
        selection_mode="all",
        relevance_reason="selector_error_fallback",
        memory_summary="",
        memory_tokens=tokens,
    )


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _contains_cjk(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in text)


def _enabled(value: Any, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    return default


def _positive(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return parsed if parsed > 0 else default
