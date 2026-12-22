"""Pure map-reduce answer composition for oversized evidence contexts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.domain.generation.answer_presentation import CHAT_PRESENTATION_GUIDANCE
from app.domain.retrieval.evidence import EvidenceItem
from app.domain.tokens.estimator import estimate_tokens


@dataclass(frozen=True)
class MapReduceConfig:
    map_token_budget: int = 2048
    reduce_token_budget: int = 4096
    map_max_output_tokens: int = 512
    reduce_max_output_tokens: int = 8192


@dataclass(frozen=True)
class MapReduceResult:
    text: str
    map_groups: int
    partials: int
    degraded: bool


def run_map_reduce(
    query: str,
    items: list[EvidenceItem],
    generate: Callable[[str], str],
    *,
    config: MapReduceConfig,
    current_query: str | None = None,
) -> MapReduceResult:
    """Map evidence to partial summaries, then reduce them deterministically.

    The injected ``generate`` callable is the sole effect boundary. This module
    performs no IO or observability writes; any failure is represented by a
    degraded result so the caller can preserve the one-shot answer path.
    """

    map_groups: list[list[str]] = []
    partials: list[str] = []
    try:
        map_groups = _group_texts(
            [item.text for item in items if item.text.strip()],
            token_budget=_positive_budget(config.map_token_budget),
        )
        if not map_groups:
            return _degraded(map_groups=0, partials=0)

        for group in map_groups:
            partial = _generate_nonempty(
                generate,
                _map_prompt(query, group),
            )
            if not partial:
                return _degraded(map_groups=len(map_groups), partials=len(partials))
            partials.append(partial)

        reduced = _reduce_partials(
            query,
            partials,
            generate,
            config=config,
            current_query=current_query,
        )
        if not reduced:
            return _degraded(map_groups=len(map_groups), partials=len(partials))
        return MapReduceResult(
            text=reduced,
            map_groups=len(map_groups),
            partials=len(partials),
            degraded=False,
        )
    except Exception:
        return _degraded(map_groups=len(map_groups), partials=len(partials))


def _reduce_partials(
    query: str,
    partials: list[str],
    generate: Callable[[str], str],
    *,
    config: MapReduceConfig,
    current_query: str | None,
) -> str:
    current = list(partials)
    reduce_budget = _positive_budget(config.reduce_token_budget)
    while current:
        groups = _group_texts(current, token_budget=reduce_budget)
        next_level: list[str] = []
        for group in groups:
            reduced = _generate_nonempty(
                generate,
                _reduce_prompt(query, group, final=len(groups) == 1, current_query=current_query),
            )
            if not reduced:
                return ""
            next_level.append(reduced)
        if len(next_level) == 1:
            return next_level[0]
        if len(next_level) >= len(current):
            return ""
        current = next_level
    return ""


def _group_texts(texts: list[str], *, token_budget: int) -> list[list[str]]:
    groups: list[list[str]] = []
    current: list[str] = []
    current_tokens = 0
    for text in texts:
        tokens = estimate_tokens(text)
        if current and current_tokens + tokens > token_budget:
            groups.append(current)
            current = []
            current_tokens = 0
        current.append(text)
        current_tokens += tokens
    if current:
        groups.append(current)
    return groups


def _generate_nonempty(
    generate: Callable[[str], str],
    prompt: str,
) -> str:
    value = generate(prompt)
    return str(value).strip() if value is not None else ""


def _map_prompt(query: str, evidence: list[str]) -> str:
    numbered = "\n".join(f"[{index}] {text}" for index, text in enumerate(evidence, start=1))
    return (
        "[MAP]\n"
        "请就以下证据针对用户问题抽取关键要点。只依据证据，不虚构；保留精确标识符。\n"
        f"问题：{query}\n"
        f"证据：\n{numbered}"
    )


def _reduce_prompt(
    query: str,
    partials: list[str],
    *,
    final: bool,
    current_query: str | None,
) -> str:
    numbered = "\n".join(f"[{index}] {text}" for index, text in enumerate(partials, start=1))
    presentation = ""
    if final:
        presentation = CHAT_PRESENTATION_GUIDANCE + "\n"
        if current_query and current_query != query:
            presentation += f"本轮原话（仅用于落实表达要求）：{current_query}\n"
    return (
        "[REDUCE]\n"
        "请综合以下要点，保留与问题相关的事实、重要条件和不确定性。"
        "不得引入要点之外的信息。\n"
        f"{presentation}"
        f"问题：{query}\n"
        f"要点：\n{numbered}"
    )


def _positive_budget(value: int) -> int:
    if isinstance(value, bool):
        return 1
    return max(int(value), 1)


def _degraded(*, map_groups: int, partials: int) -> MapReduceResult:
    return MapReduceResult(
        text="",
        map_groups=map_groups,
        partials=partials,
        degraded=True,
    )
