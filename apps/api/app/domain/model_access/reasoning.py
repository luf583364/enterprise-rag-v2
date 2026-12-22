"""Documented provider levels, shared by configuration and actual transport."""

from typing import Literal

ReasoningEffort = Literal["none", "low", "high", "max"]
GLM_THINKING_ONLY_MODELS = frozenset({"glm-5.3", "glm-5.4"})


def reasoning_levels(provider: str, model: str) -> tuple[ReasoningEffort, ...]:
    # Use only documented provider/model pairs.
    if provider == "deepseek" and model in {"deepseek-flash", "deepseek-v4-pro"}:
        return ("none", "low", "high", "max")
    if provider == "glm" and model in GLM_THINKING_ONLY_MODELS:
        return ("low", "high", "max")
    return ()


def validate_reasoning(provider: str, model: str, effort: str | None) -> None:
    if effort is not None and effort not in reasoning_levels(provider, model):
        raise ValueError("MODEL_REASONING_UNSUPPORTED")


def apply_reasoning(payload: dict, provider: str, effort: str | None) -> None:
    validate_reasoning(provider, payload["model"], effort)
    if effort is None:
        return
    payload["thinking"] = {"type": "disabled" if effort == "none" else "enabled"}
    payload["reasoning_effort"] = effort
    if effort != "none":
        payload.pop("temperature", None)
        if provider == "deepseek" and payload.get("tool_choice", "auto") not in ("auto", "none"):
            raise ValueError("MODEL_REASONING_TOOL_CHOICE_UNSUPPORTED")
