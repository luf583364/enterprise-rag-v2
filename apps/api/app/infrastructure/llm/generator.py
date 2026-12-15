"""GLM primary + Ollama fallback implementation of the Generator protocol."""

from __future__ import annotations

from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure.llm.model_runtime_scope import require_legacy_model_access

import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from app.domain.generation.generator import Generator
from app.domain.model_access.catalog import BUILTIN_MODELS
from app.domain.model_access.reasoning import (
    GLM_THINKING_ONLY_MODELS,
    ReasoningEffort,
    apply_reasoning,
)
from app.domain.retrieval.evidence import EvidencePack

logger = logging.getLogger(__name__)


class LLMGenerationError(RuntimeError):
    """Raised when a concrete LLM provider cannot produce a response."""


@dataclass(frozen=True)
class GLMConfig:
    api_key: str
    model: str = "glm-4-flash"
    base_url: str = "https://open.bigmodel.cn/api/paas/v4"
    timeout_seconds: float = 60
    retry_times: int = 2
    retry_delay_seconds: float = 1.0
    temperature: float = 0.05
    max_tokens: int = 512
    max_chars: int = 8000
    # GLM-4.5+/GLM-5.x are thinking models: left on, reasoning_content is streamed
    # (and ignored by our delta parser) while still consuming max_tokens, which
    # truncated grounded answers mid-sentence. "" = don't send the param;
    # "disabled"/"enabled" = send {"thinking": {"type": ...}}.
    thinking_type: str = ""
    # Empty keeps the provider default. "json_object" is used only by
    # schema-bound, non-narrative calls such as Query Understanding.
    response_format: str = ""


@dataclass(frozen=True)
class OllamaConfig:
    model: str = "qwen:7b-chat"
    base_url: str = "http://127.0.0.1:11434"
    timeout_seconds: int = 60
    retry_times: int = 2
    retry_delay_seconds: float = 1.0
    temperature: float = 0.05
    num_ctx: int = 4096
    num_predict: int = 512
    max_chars: int = 8000


class GLMGenerator:
    def __init__(self, config: GLMConfig) -> None:
        if not config.api_key.strip():
            raise ValueError("GLM api key is required")
        self._config = config

    def generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str:
        del evidence
        last_error: Exception | None = None
        attempts = max(1, self._config.retry_times + 1)
        for attempt in range(attempts):
            attempt_usage: dict | None = {} if isinstance(usage_sink, dict) else None
            try:
                text = self._request(
                    prompt,
                    max_tokens=max_tokens,
                    usage_sink=attempt_usage,
                )
                _merge_usage(usage_sink, attempt_usage)
                return text
            except EgressPolicyDenied:
                raise
            except Exception as exc:
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(self._config.retry_delay_seconds)
        raise LLMGenerationError(f"glm generation failed: {last_error}") from last_error

    def stream_generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> Iterator[str]:
        del evidence
        last_error: Exception | None = None
        attempts = max(1, self._config.retry_times + 1)
        for attempt in range(attempts):
            attempt_usage: dict | None = {} if isinstance(usage_sink, dict) else None
            try:
                yield from self._stream_request(
                    prompt,
                    max_tokens=max_tokens,
                    usage_sink=attempt_usage,
                )
                _merge_usage(usage_sink, attempt_usage)
                return
            except EgressPolicyDenied:
                raise
            except Exception as exc:
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(self._config.retry_delay_seconds)
        raise LLMGenerationError(f"glm stream generation failed: {last_error}") from last_error

    def _request(
        self,
        prompt: str,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str:
        url = f"{self._config.base_url.rstrip('/')}/chat/completions"
        body = {
            "model": self._config.model,
            "messages": [{"role": "user", "content": _shrink(prompt, self._config.max_chars)}],
            "temperature": self._config.temperature,
            "max_tokens": max_tokens if max_tokens is not None else self._config.max_tokens,
            "stream": False,
        }
        _apply_thinking(body, self._config.thinking_type)
        _apply_response_format(body, self._config.response_format)
        request = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        require_legacy_model_access()
        try:
            with urllib.request.urlopen(request, timeout=self._config.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (OSError, urllib.error.HTTPError, json.JSONDecodeError) as exc:
            raise LLMGenerationError(str(exc)) from exc
        _observe_glm_payload(payload, usage_sink, model=self._config.model)
        return _extract_glm_text(payload)

    def _stream_request(
        self,
        prompt: str,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> Iterator[str]:
        url = f"{self._config.base_url.rstrip('/')}/chat/completions"
        body = {
            "model": self._config.model,
            "messages": [{"role": "user", "content": _shrink(prompt, self._config.max_chars)}],
            "temperature": self._config.temperature,
            "max_tokens": max_tokens if max_tokens is not None else self._config.max_tokens,
            "stream": True,
        }
        _apply_thinking(body, self._config.thinking_type)
        _apply_response_format(body, self._config.response_format)
        request = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._config.api_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            method="POST",
        )
        require_legacy_model_access()
        try:
            with urllib.request.urlopen(request, timeout=self._config.timeout_seconds) as response:
                for payload in _iter_sse_json_payloads(response):
                    _observe_glm_payload(payload, usage_sink, model=self._config.model)
                    text = _extract_glm_delta_text(payload)
                    if text:
                        yield text
        except (OSError, urllib.error.HTTPError, json.JSONDecodeError) as exc:
            raise LLMGenerationError(str(exc)) from exc


class OllamaGenerator:
    def __init__(self, config: OllamaConfig) -> None:
        self._config = config

    def generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str:
        del evidence
        last_error: Exception | None = None
        attempts = max(1, self._config.retry_times + 1)
        for attempt in range(attempts):
            attempt_usage: dict | None = {} if isinstance(usage_sink, dict) else None
            try:
                text = self._request(
                    prompt,
                    max_tokens=max_tokens,
                    usage_sink=attempt_usage,
                )
                _merge_usage(usage_sink, attempt_usage)
                return text
            except EgressPolicyDenied:
                raise
            except Exception as exc:
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(self._config.retry_delay_seconds)
        raise LLMGenerationError(f"ollama generation failed: {last_error}") from last_error

    def _request(
        self,
        prompt: str,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str:
        url = f"{self._config.base_url.rstrip('/')}/api/generate"
        body = {
            "model": self._config.model,
            "prompt": _shrink(prompt, self._config.max_chars),
            "stream": False,
            "options": {
                "temperature": self._config.temperature,
                "num_ctx": self._config.num_ctx,
                "num_predict": (max_tokens if max_tokens is not None else self._config.num_predict),
            },
        }
        request = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        require_legacy_model_access()
        try:
            with urllib.request.urlopen(request, timeout=self._config.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (OSError, urllib.error.HTTPError, json.JSONDecodeError) as exc:
            raise LLMGenerationError(str(exc)) from exc
        _observe_ollama_payload(payload, usage_sink, model=self._config.model)
        text = payload.get("response") if isinstance(payload, dict) else ""
        if not isinstance(text, str):
            raise LLMGenerationError("ollama response missing text")
        return text

    def stream_generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> Iterator[str]:
        del evidence
        last_error: Exception | None = None
        attempts = max(1, self._config.retry_times + 1)
        for attempt in range(attempts):
            attempt_usage: dict | None = {} if isinstance(usage_sink, dict) else None
            try:
                yield from self._stream_request(
                    prompt,
                    max_tokens=max_tokens,
                    usage_sink=attempt_usage,
                )
                _merge_usage(usage_sink, attempt_usage)
                return
            except EgressPolicyDenied:
                raise
            except Exception as exc:
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(self._config.retry_delay_seconds)
        raise LLMGenerationError(f"ollama stream generation failed: {last_error}") from last_error

    def _stream_request(
        self,
        prompt: str,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> Iterator[str]:
        url = f"{self._config.base_url.rstrip('/')}/api/generate"
        body = {
            "model": self._config.model,
            "prompt": _shrink(prompt, self._config.max_chars),
            "stream": True,
            "options": {
                "temperature": self._config.temperature,
                "num_ctx": self._config.num_ctx,
                "num_predict": (max_tokens if max_tokens is not None else self._config.num_predict),
            },
        }
        request = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        require_legacy_model_access()
        try:
            with urllib.request.urlopen(request, timeout=self._config.timeout_seconds) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8").strip()
                    if not line:
                        continue
                    payload = json.loads(line)
                    _observe_ollama_payload(payload, usage_sink, model=self._config.model)
                    text = payload.get("response") if isinstance(payload, dict) else ""
                    if isinstance(text, str) and text:
                        yield text
                    if isinstance(payload, dict) and payload.get("done"):
                        return
        except (OSError, urllib.error.HTTPError, json.JSONDecodeError) as exc:
            raise LLMGenerationError(str(exc)) from exc


class FallbackGenerator:
    def __init__(self, primary: Generator, fallback: Generator) -> None:
        self._primary = primary
        self._fallback = fallback

    def generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str:
        try:
            if max_tokens is None and usage_sink is None:
                return self._primary.generate(prompt, evidence)
            return self._primary.generate(
                prompt,
                evidence,
                max_tokens=max_tokens,
                usage_sink=usage_sink,
            )
        except EgressPolicyDenied:
            raise
        except Exception as exc:
            logger.warning("LLM primary failed; falling back to secondary provider: %s", exc)
            if max_tokens is None and usage_sink is None:
                return self._fallback.generate(prompt, evidence)
            return self._fallback.generate(
                prompt,
                evidence,
                max_tokens=max_tokens,
                usage_sink=usage_sink,
            )

    def stream_generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> Iterator[str]:
        try:
            if max_tokens is None and usage_sink is None:
                yield from self._primary.stream_generate(prompt, evidence)
                return
            yield from self._primary.stream_generate(
                prompt,
                evidence,
                max_tokens=max_tokens,
                usage_sink=usage_sink,
            )
        except EgressPolicyDenied:
            raise
        except Exception as exc:
            logger.warning("LLM primary stream failed; falling back to secondary provider: %s", exc)
            if max_tokens is None and usage_sink is None:
                yield from self._fallback.stream_generate(prompt, evidence)
                return
            yield from self._fallback.stream_generate(
                prompt,
                evidence,
                max_tokens=max_tokens,
                usage_sink=usage_sink,
            )


def _observe_glm_payload(
    payload: Any,
    usage_sink: dict | None,
    *,
    model: str,
) -> None:
    if not isinstance(usage_sink, dict) or not isinstance(payload, dict):
        return
    try:
        update: dict[str, Any] = {}
        choices = payload.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            finish_reason = choices[0].get("finish_reason")
            if isinstance(finish_reason, str) and finish_reason:
                update["finish_reason"] = finish_reason
        usage = payload.get("usage")
        if isinstance(usage, dict):
            _copy_nonnegative_int(usage, "prompt_tokens", update)
            _copy_nonnegative_int(usage, "completion_tokens", update)
            details = usage.get("completion_tokens_details")
            reasoning_tokens = 0
            if isinstance(details, dict):
                candidate = _nonnegative_int(details.get("reasoning_tokens"))
                if candidate is not None:
                    reasoning_tokens = candidate
            update["reasoning_tokens"] = reasoning_tokens
        if update:
            update["model"] = model
            usage_sink.update(update)
    except Exception:
        return


def _observe_ollama_payload(
    payload: Any,
    usage_sink: dict | None,
    *,
    model: str,
) -> None:
    if not isinstance(usage_sink, dict) or not isinstance(payload, dict):
        return
    try:
        update: dict[str, Any] = {}
        prompt_tokens = _nonnegative_int(payload.get("prompt_eval_count"))
        completion_tokens = _nonnegative_int(payload.get("eval_count"))
        finish_reason = payload.get("done_reason")
        if prompt_tokens is not None:
            update["prompt_tokens"] = prompt_tokens
        if completion_tokens is not None:
            update["completion_tokens"] = completion_tokens
        if isinstance(finish_reason, str) and finish_reason:
            update["finish_reason"] = finish_reason
        if update:
            update["model"] = model
            usage_sink.update(update)
    except Exception:
        return


def _copy_nonnegative_int(source: dict[str, Any], key: str, target: dict[str, Any]) -> None:
    value = _nonnegative_int(source.get(key))
    if value is not None:
        target[key] = value


def _nonnegative_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if parsed >= 0 else None


def _merge_usage(usage_sink: dict | None, attempt_usage: dict | None) -> None:
    if not isinstance(usage_sink, dict) or not isinstance(attempt_usage, dict):
        return
    try:
        usage_sink.update(attempt_usage)
    except Exception:
        return


def _extract_glm_text(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not choices or not isinstance(choices, list):
        raise LLMGenerationError("glm response missing choices")
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first, dict) else {}
    content = message.get("content") if isinstance(message, dict) else ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(item.get("text") or item.get("content") or "") for item in content)
    raise LLMGenerationError("glm response missing text")


def _extract_glm_delta_text(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not choices or not isinstance(choices, list):
        return ""
    first = choices[0] if isinstance(choices[0], dict) else {}
    delta = first.get("delta") if isinstance(first, dict) else {}
    content = delta.get("content") if isinstance(delta, dict) else ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(item.get("text") or item.get("content") or "") for item in content)
    return ""


def _iter_sse_json_payloads(response: Any) -> Iterator[dict[str, Any]]:
    for raw_line in response:
        line = raw_line.decode("utf-8").strip()
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        payload = json.loads(data)
        if isinstance(payload, dict):
            yield payload


def _apply_chat_protocol(
    body: dict[str, Any], provider_key: str, *, reasoning_effort: ReasoningEffort | None = None
) -> None:
    # Explicit governed settings own precedence; legacy callers keep their defaults.
    if reasoning_effort is not None:
        apply_reasoning(body, provider_key, reasoning_effort)
        return
    if provider_key == "glm":
        # Leave thinking at the provider default on unrecognized model IDs.
        if body.get("model") in BUILTIN_MODELS["glm"]:
            _apply_thinking(body, "disabled")
    elif (
        provider_key == "deepseek"
        and body.get("model") in {"deepseek-flash", "deepseek-v4-pro"}
        and (body.get("response_format") == {"type": "json_object"} or body.get("tools"))
    ):
        # JSON reserves the output budget; our public tool history omits the
        # reasoning_content required by DeepSeek thinking-mode continuation.
        body["thinking"] = {"type": "disabled"}
    elif provider_key == "moonshot" and body.get("model") == "kimi-k2.6":
        # K2.6 reasoning shares the output budget; fixed sampling rejects temperature=0.
        body["thinking"] = {"type": "disabled"}
        body.pop("temperature", None)


def _apply_thinking(body: dict[str, Any], thinking_type: str) -> None:
    """Toggle GLM thinking mode. Grounded answers set "disabled" so reasoning
    tokens don't silently consume max_tokens and truncate the visible answer."""

    normalized = (thinking_type or "").strip().lower()
    # Use the lowest supported effort without changing the requested output budget.
    if normalized == "disabled" and body.get("model") in GLM_THINKING_ONLY_MODELS:
        normalized = "enabled"
        body["reasoning_effort"] = "low"
    if normalized in {"disabled", "enabled"}:
        body["thinking"] = {"type": normalized}


def _apply_response_format(body: dict[str, Any], response_format: str) -> None:
    normalized = (response_format or "").strip().lower()
    if normalized in {"text", "json_object"}:
        body["response_format"] = {"type": normalized}


def _shrink(prompt: str, max_chars: int) -> str:
    text = str(prompt or "")
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    head_len = int(max_chars * 0.3)
    return f"{text[:head_len]}\n...\n{text[-(max_chars - head_len) :]}"
