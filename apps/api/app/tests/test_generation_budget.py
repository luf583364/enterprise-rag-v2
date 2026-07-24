import random

from app.domain.tokens.budget import build_generation_budget


QUERY_POLICY = {
    "single_fact": {"max_output_tokens": 1024},
    "summary": {"max_output_tokens": 8192},
    "analysis": {"max_output_tokens": 8192},
}
GENERATION = {"default_max_tokens": 4096, "hard_max_tokens": 16384}
CONTEXT = {"model_context_limit": 128000, "safety_margin_tokens": 2000}


def _budget(query_type: str, prompt: str = "问题"):
    return build_generation_budget(
        query_type=query_type,
        prompt=prompt,
        query_policy=QUERY_POLICY,
        generation=GENERATION,
        context=CONTEXT,
    )


def test_generation_budget_uses_query_policy_and_default() -> None:
    assert _budget("single_fact").max_output_tokens == 1024
    assert _budget("summary").max_output_tokens == 8192
    assert _budget("analysis").max_output_tokens == 8192
    assert _budget("missing").max_output_tokens == 4096


def test_generation_budget_reserves_one_bounded_continuation_after_length() -> None:
    analysis = _budget("analysis")
    single_fact = _budget("single_fact")

    assert analysis.continuation_output_tokens == 8192
    assert single_fact.continuation_output_tokens == 1024
    assert (
        analysis.max_output_tokens + analysis.continuation_output_tokens
        <= GENERATION["hard_max_tokens"]
    )


def test_generation_budget_clamps_long_prompt_and_hard_max() -> None:
    long_prompt = "中" * 166000  # estimate=124500 tokens
    long_budget = _budget("summary", long_prompt)
    hard_budget = build_generation_budget(
        query_type="summary",
        prompt="短问题",
        query_policy={"summary": {"max_output_tokens": 20000}},
        generation=GENERATION,
        context=CONTEXT,
    )

    assert long_budget.prompt_tokens_estimate > 124000
    assert long_budget.max_output_tokens >= 256
    assert long_budget.clamped is True
    assert hard_budget.max_output_tokens == 16384


def test_generation_budget_window_invariant_for_randomized_configs() -> None:
    randomizer = random.Random(20260710)
    for _ in range(200):
        limit = randomizer.randint(4096, 128000)
        safety = randomizer.randint(256, min(4000, limit - 512))
        max_prompt_tokens = limit - safety - 256
        prompt_tokens = randomizer.randint(0, max_prompt_tokens)
        prompt = "中" * ((prompt_tokens * 4) // 3)
        budget = build_generation_budget(
            query_type="random",
            prompt=prompt,
            query_policy={"random": {"max_output_tokens": randomizer.randint(256, 32768)}},
            generation={
                "default_max_tokens": randomizer.randint(256, 8192),
                "hard_max_tokens": randomizer.randint(256, 16384),
            },
            context={
                "model_context_limit": limit,
                "safety_margin_tokens": safety,
            },
        )

        assert budget.prompt_tokens_estimate + budget.max_output_tokens + safety <= limit


def test_generation_budget_invalid_values_fall_back_to_defaults() -> None:
    budget = build_generation_budget(
        query_type="unknown",
        prompt="问题",
        query_policy={"unknown": {"max_output_tokens": "invalid"}},
        generation={"default_max_tokens": -1, "hard_max_tokens": "bad"},
        context={"model_context_limit": -1, "safety_margin_tokens": "bad"},
    )

    assert budget.max_output_tokens == 4096
    assert budget.clamped is False
