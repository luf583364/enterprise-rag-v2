from __future__ import annotations

from app.domain.generation.map_reduce import (
    MapReduceConfig,
    run_map_reduce,
)
from app.domain.retrieval.evidence import EvidenceItem


def _items(*texts: str) -> list[EvidenceItem]:
    return [
        EvidenceItem(
            text=text,
            source_type="chunk",
            kb_id="kb1",
            file_id=f"file-{index}",
        )
        for index, text in enumerate(texts, start=1)
    ]


class _RecordingGenerate:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.calls.append(prompt)
        prefix = "局部摘要" if prompt.startswith("[MAP]") else "最终回答"
        return f"{prefix}{len(self.calls)}"


def test_multiple_map_groups_are_reduced_in_order() -> None:
    generate = _RecordingGenerate()
    result = run_map_reduce(
        "总结资料",
        _items("甲证据内容", "乙证据内容", "丙证据内容"),
        generate,
        config=MapReduceConfig(
            map_token_budget=4,
            reduce_token_budget=100,
            map_max_output_tokens=128,
            reduce_max_output_tokens=512,
        ),
    )

    map_calls = [call for call in generate.calls if call.startswith("[MAP]")]
    reduce_calls = [call for call in generate.calls if call.startswith("[REDUCE]")]
    assert result.degraded is False
    assert result.map_groups == 3
    assert result.partials == 3
    assert len(map_calls) == 3
    assert len(reduce_calls) == 1


def test_single_oversized_evidence_is_kept_as_its_own_group() -> None:
    prompts: list[str] = []

    def generate(prompt: str) -> str:
        prompts.append(prompt)
        return "保留的摘要" if prompt.startswith("[MAP]") else "最终回答"

    marker = "ORDER-RD1731801090025-" + ("超长证据" * 50)
    result = run_map_reduce(
        "总结订单",
        _items(marker),
        generate,
        config=MapReduceConfig(map_token_budget=2),
    )

    assert result.degraded is False
    assert result.map_groups == 1
    assert marker in prompts[0]


def test_generate_exception_returns_degraded_result() -> None:
    def generate(prompt: str) -> str:
        del prompt
        raise RuntimeError("provider unavailable")

    result = run_map_reduce(
        "总结资料",
        _items("证据"),
        generate,
        config=MapReduceConfig(),
    )

    assert result.degraded is True
    assert result.text == ""
    assert result.map_groups == 1
    assert result.partials == 0


def test_empty_map_output_returns_degraded_result() -> None:
    result = run_map_reduce(
        "总结资料",
        _items("证据"),
        lambda _prompt: "",
        config=MapReduceConfig(),
    )

    assert result.degraded is True
    assert result.partials == 0


def test_empty_evidence_returns_degraded_result_without_generate_call() -> None:
    calls = 0

    def generate(prompt: str) -> str:
        nonlocal calls
        del prompt
        calls += 1
        return "unexpected"

    result = run_map_reduce(
        "总结资料",
        [],
        generate,
        config=MapReduceConfig(),
    )

    assert result.degraded is True
    assert result.map_groups == 0
    assert calls == 0


def test_reduce_exception_returns_degraded_after_all_map_partials() -> None:
    def generate(prompt: str) -> str:
        if prompt.startswith("[REDUCE]"):
            raise RuntimeError("reduce failed")
        return "局部摘要"

    result = run_map_reduce(
        "总结资料",
        _items("甲证据", "乙证据"),
        generate,
        config=MapReduceConfig(map_token_budget=2),
    )

    assert result.degraded is True
    assert result.map_groups == 2
    assert result.partials == 2


def test_many_partials_trigger_layered_reduce() -> None:
    reduce_calls = 0

    def generate(prompt: str) -> str:
        nonlocal reduce_calls
        if prompt.startswith("[MAP]"):
            return "局部摘要内容"
        reduce_calls += 1
        return "R"

    result = run_map_reduce(
        "总结资料",
        _items(*(f"第{index}条证据" for index in range(8))),
        generate,
        config=MapReduceConfig(map_token_budget=2, reduce_token_budget=10),
    )

    assert result.degraded is False
    assert result.map_groups == 8
    assert result.partials == 8
    assert reduce_calls > 1
