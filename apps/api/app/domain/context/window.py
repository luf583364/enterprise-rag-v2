"""Memory window selection for chat context."""

from __future__ import annotations

from app.domain.context.resolver import _GREETING_RE, _MIN_COMPLETE_QUESTION_LEN
from app.schemas.chat import ChatTurn


def select_memory_window(history: list[ChatTurn], *, max_rounds: int = 5) -> list[ChatTurn]:
    if max_rounds <= 0:
        return []

    selected_rounds: list[list[ChatTurn]] = []
    pending_assistant: list[ChatTurn] = []

    for turn in reversed(history):
        if turn.role == "assistant":
            pending_assistant.append(turn)
            continue
        if turn.role != "user":
            continue

        user_content = turn.content.strip()
        round_turns = [turn, *reversed(pending_assistant)]
        pending_assistant = []

        if _GREETING_RE.match(user_content) and len(user_content) < _MIN_COMPLETE_QUESTION_LEN:
            continue

        selected_rounds.append(round_turns)
        if len(selected_rounds) >= max_rounds:
            break

    selected: list[ChatTurn] = []
    for round_turns in reversed(selected_rounds):
        selected.extend(round_turns)
    return selected
