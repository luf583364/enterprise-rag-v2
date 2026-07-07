from copy import deepcopy

from app.domain.context.window import select_memory_window
from app.schemas.chat import ChatTurn


def test_select_memory_window_pairs_rounds_and_preserves_original_order():
    history = [
        ChatTurn(role="assistant", content="welcome"),
        ChatTurn(role="user", content="effective-1 question"),
        ChatTurn(role="assistant", content="effective-1 answer-a"),
        ChatTurn(role="assistant", content="effective-1 answer-b"),
        ChatTurn(role="user", content="effective-2 question"),
    ]
    original = deepcopy(history)

    selected = select_memory_window(history, max_rounds=2)

    assert [turn.content for turn in selected] == [
        "effective-1 question",
        "effective-1 answer-a",
        "effective-1 answer-b",
        "effective-2 question",
    ]
    assert selected is not history
    assert history == original


def test_select_memory_window_skips_greetings_and_truncates_by_effective_rounds():
    history = [
        _round("old-0"),
        _round("old-1"),
        _round("valid-1"),
        ChatTurn(role="user", content="你好"),
        ChatTurn(role="assistant", content="hello"),
        _round("valid-2"),
        ChatTurn(role="user", content="在吗"),
        ChatTurn(role="assistant", content="yes"),
        _round("valid-3"),
        _round("valid-4"),
        _round("valid-5"),
        _round("valid-6"),
    ]
    flat = [turn for item in history for turn in (item if isinstance(item, list) else [item])]

    selected = select_memory_window(flat, max_rounds=5)

    contents = [turn.content for turn in selected]
    assert contents == [
        "valid-2 question",
        "valid-2 answer",
        "valid-3 question",
        "valid-3 answer",
        "valid-4 question",
        "valid-4 answer",
        "valid-5 question",
        "valid-5 answer",
        "valid-6 question",
        "valid-6 answer",
    ]
    assert "valid-1 question" not in contents
    assert "你好" not in contents
    assert "在吗" not in contents


def test_select_memory_window_keeps_long_user_even_when_greeting_prefix_matches():
    history = [
        ChatTurn(role="user", content="hello there"),
        ChatTurn(role="assistant", content="kept"),
        ChatTurn(role="user", content="你好呀请问系统状态"),
        ChatTurn(role="assistant", content="also kept"),
    ]

    selected = select_memory_window(history, max_rounds=5)

    assert [turn.content for turn in selected] == [
        "hello there",
        "kept",
        "你好呀请问系统状态",
        "also kept",
    ]


def test_select_memory_window_empty_or_all_greetings_returns_empty():
    assert select_memory_window([]) == []
    assert (
        select_memory_window(
            [
                ChatTurn(role="assistant", content="welcome"),
                ChatTurn(role="user", content="你好"),
                ChatTurn(role="assistant", content="hi"),
                ChatTurn(role="user", content="在吗"),
                ChatTurn(role="assistant", content="in"),
                # widened-predicate variants (2026-07-07) skip too
                ChatTurn(role="user", content="你好啊"),
                ChatTurn(role="assistant", content="hello"),
                ChatTurn(role="user", content="你在吗?"),
            ]
        )
        == []
    )


def _round(label: str) -> list[ChatTurn]:
    return [
        ChatTurn(role="user", content=f"{label} question"),
        ChatTurn(role="assistant", content=f"{label} answer"),
    ]
