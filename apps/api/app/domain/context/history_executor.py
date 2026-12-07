"""Deterministic execution of conversation-history read plans."""

from __future__ import annotations

from app.domain.context.query_plan import QueryPlan
from app.schemas.chat import ChatTurn

_NOT_FOUND = "当前会话中没有找到对应的历史消息。"
_MISSING_TARGET = "当前请求缺少明确的历史定位目标。"
_MAX_ASSISTANT_CHARS = 800
_ASSISTANT_QUOTE_PREFIX = "我当时回答的是：“"


def is_assistant_history_quote(text: str) -> bool:
    return text.startswith(_ASSISTANT_QUOTE_PREFIX) and text.endswith("”")


class ConversationHistoryExecutor:
    """Locate and quote a historical turn without an LLM or retrieval call."""

    def execute(self, *, plan: QueryPlan, full_history: list[ChatTurn], current_query: str) -> str:
        selected = self._select(plan=plan, full_history=full_history, current_query=current_query)
        if selected is None:
            return _MISSING_TARGET if plan.memory_target is None else _NOT_FOUND
        return self._quote(selected[1])

    def selected_turn_indices(
        self, *, plan: QueryPlan, full_history: list[ChatTurn], current_query: str
    ) -> list[int]:
        selected = self._select(plan=plan, full_history=full_history, current_query=current_query)
        return [] if selected is None else [selected[0]]

    def _select(
        self, *, plan: QueryPlan, full_history: list[ChatTurn], current_query: str
    ) -> tuple[int, ChatTurn] | None:
        target = plan.memory_target
        if target is None:
            return None
        indexed_turns = list(enumerate(self._exclude_current_message(full_history, current_query)))
        candidates = [
            (index, turn)
            for index, turn in indexed_turns
            if target.role == "either" or turn.role == target.role
        ]
        selected: tuple[int, ChatTurn] | None = None
        if target.selector == "first":
            selected = candidates[0] if candidates else None
        elif target.selector == "previous":
            selected = candidates[-1] if candidates else None
        elif target.selector == "ordinal":
            index = (target.ordinal or 0) - 1
            selected = candidates[index] if 0 <= index < len(candidates) else None
        elif target.selector == "latest_matching":
            hint = (target.semantic_hint or "").strip().lower()
            selected = next(
                (item for item in reversed(candidates) if hint in item[1].content.lower()), None
            )
        return selected

    @staticmethod
    def _exclude_current_message(history: list[ChatTurn], current_query: str) -> list[ChatTurn]:
        turns = list(history)
        current = current_query.strip()
        if turns and turns[-1].role == "user" and turns[-1].content.strip() == current:
            return turns[:-1]
        return turns

    @staticmethod
    def _quote(turn: ChatTurn) -> str:
        content = turn.content.strip()
        if turn.role == "assistant":
            if len(content) > _MAX_ASSISTANT_CHARS:
                content = content[:_MAX_ASSISTANT_CHARS] + "（仅展示前 800 字）"
            return f"{_ASSISTANT_QUOTE_PREFIX}{content}”"
        return f"你当时问的是：“{content}”"
