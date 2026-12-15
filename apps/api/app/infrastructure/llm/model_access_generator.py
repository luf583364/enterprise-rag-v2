"""A published model binding implements existing generation and Analysis ports.

Protocols: https://docs.ollama.com/api/chat and
https://developers.openai.com/api/reference/resources/chat ; GLM retains its
documented chat/completions protocol and model-compatible thinking parameters.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Iterator
from contextlib import closing

from pydantic import Field, ValidationError

from app.domain.model_access.catalog import STRUCTURED_PURPOSES, provider_for
from app.domain.model_access.contracts import ConnectionDraftV1, ModelEntryV1, PurposeBindingV1
from app.domain.model_access.tool_turn import (
    ToolChoiceV1,
    ToolTurnRequestV1,
    ToolTurnResponseV1,
    ToolTurnDTO,
    ToolCallV1,
    ToolMessageV1,
    ToolTurnChoiceV1,
    ToolName,
    ToolArgumentSyntaxDiagnosticV1,
    DuplicateToolArgumentKeyError,
    tool_arguments,
    canonical_tool_json,
)
from app.domain.network_policy.targets import DestinationPolicy
from app.domain.observability.model_calls import (
    model_call_measurement,
    remaining_model_request_seconds,
)
from app.domain.retrieval.evidence import EvidencePack
from app.domain.tokens.budget import resolve_generation_budget_limits
from app.domain.tokens.estimator import estimate_messages_tokens, estimate_tokens
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed
from app.infrastructure.llm.attachment_semantic_completion import BoundedAnalysisCompletionRequest
from app.infrastructure.llm.generator import LLMGenerationError, _apply_chat_protocol


class _UnparsedToolFunction(ToolTurnDTO):
    name: ToolName
    arguments: str = Field(max_length=262_144)


class _UnparsedToolCall(ToolCallV1):
    function: _UnparsedToolFunction


class _UnparsedToolMessage(ToolMessageV1):
    tool_calls: list[_UnparsedToolCall] | None = Field(default=None, min_length=1, max_length=32)


class _UnparsedToolChoice(ToolTurnChoiceV1):
    message: _UnparsedToolMessage


class _UnparsedToolResponse(ToolTurnResponseV1):
    choices: list[_UnparsedToolChoice] = Field(min_length=1, max_length=1)


class SerialToolCallRequired(LLMGenerationError):
    """A valid batch cannot be executed by a serial tool caller."""

    def __init__(self):
        super().__init__("MODEL_PROVIDER_REJECTED")


class InvalidToolArgumentsError(LLMGenerationError):
    """Bounded opt-in diagnostic; ordinary tool clients retain the same failure."""

    def __init__(
        self, diagnostic: ToolArgumentSyntaxDiagnosticV1, reasoning_content: str | None = None
    ):
        self.reasoning_content = reasoning_content
        self.diagnostic = diagnostic
        super().__init__("MODEL_PROVIDER_REJECTED")


class PublishedModelGenerator:
    """No retries, provider fallback, prompt truncation or mutable defaults.

    ``authorize`` receives the exact full prompt, before reading its credential
    and again at each actual HTTP boundary. The resolver closes over immutable
    release/source identity and reloads current revocation/access facts there.
    """

    def __init__(
        self,
        connection: ConnectionDraftV1,
        model: ModelEntryV1,
        binding: PurposeBindingV1,
        destination: DestinationPolicy,
        *,
        secret: Callable[[], str | None],
        authorize: Callable[[str], None],
        client: GovernedHttpClient | None = None,
    ) -> None:
        if (
            connection.service_kind != "model"
            or model.model_kind != "chat"
            or connection.adapter_id not in {"glm", "ollama", "openai_compatible"}
            or connection.adapter_id not in provider_for(connection.provider_key).adapter_ids
            or model.connection_id != connection.connection_id
            or binding.model_entry_id != model.model_entry_id
            or binding.model_revision != model.revision
            or destination.destination_id != connection.destination_id
            or destination.destination_revision != connection.destination_revision
            or (binding.network_mode == "intranet" and destination.network_mode != "intranet")
            or connection.state == "disabled"
            or any(
                getattr(model.capabilities, name) is not True
                for name in binding.required_capabilities
            )
        ):
            raise LLMGenerationError("MODEL_CONFIG_INVALID")
        destination.check_url(connection.base_url)
        self._connection, self._model, self._binding, self._destination = (
            connection,
            model,
            binding,
            destination,
        )
        self._secret, self._authorize = secret, authorize
        self._client = client or GovernedHttpClient()
        self.provider_id = connection.adapter_id
        self.provider_version = model.model_id
        self.streaming_supported = model.capabilities.streaming is True

    @property
    def _uses_structured_output(self) -> bool:
        # Query rewriting already requests JSON. Use its published capability
        # without imposing a new requirement on legacy text-only bindings.
        return self._binding.purpose_id in STRUCTURED_PURPOSES or (
            self._binding.purpose_id == "query_rewrite"
            and self._model.capabilities.structured_output is True
        )

    def check_prompt_budget(
        self, prompt: str, max_tokens: int | None, *, structured: bool
    ) -> tuple[int, int]:
        caps = self._model.capabilities
        if not caps.context_tokens or not caps.max_output_tokens:
            raise LLMGenerationError("MODEL_CAPABILITY_MISSING")
        if structured and caps.structured_output is not True:
            raise LLMGenerationError("MODEL_CAPABILITY_MISSING")
        if max_tokens is not None and (type(max_tokens) is not int or max_tokens <= 0):
            raise LLMGenerationError("MODEL_CONFIG_INVALID")
        output = min(
            caps.max_output_tokens,
            self._binding.max_output_tokens or caps.max_output_tokens,
            max_tokens if max_tokens is not None else caps.max_output_tokens,
        )
        limits = resolve_generation_budget_limits(
            query_type=self._binding.purpose_id,
            query_policy={},
            generation={"default_max_tokens": output, "hard_max_tokens": output},
            context={"model_context_limit": caps.context_tokens},
        )
        estimated = estimate_messages_tokens([prompt])
        if estimated + output + limits.safety_margin_tokens > caps.context_tokens:
            raise LLMGenerationError("MODEL_INPUT_TOO_LARGE")
        return output, estimated

    def _prepare(
        self,
        prompt: str,
        max_tokens: int | None,
        *,
        stream: bool,
        structured: bool,
        timeout: float | None = None,
    ) -> tuple[str, dict, dict, float, int]:
        started = time.monotonic()
        remaining = remaining_model_request_seconds()
        self._authorize(prompt)
        output, estimated = self.check_prompt_budget(prompt, max_tokens, structured=structured)
        call_timeout = float(self._binding.timeout_seconds)
        if remaining is not None:
            call_timeout = min(call_timeout, remaining)
        if timeout is not None:
            if not 0 < timeout <= float("inf"):
                raise LLMGenerationError("MODEL_CONFIG_INVALID")
            call_timeout = min(call_timeout, timeout)
        secret = self._secret()
        if self.provider_id != "ollama" and (not secret or not secret.strip()):
            raise LLMGenerationError("MODEL_SECRET_UNAVAILABLE")
        payload: dict = {
            "model": self._model.model_id,
            "messages": [{"role": "user", "content": prompt}],
            "stream": stream,
        }
        headers = {"Authorization": f"Bearer {secret}"} if secret else {}
        if self.provider_id == "ollama":
            path = "/api/chat"
            payload["options"] = {
                "num_ctx": self._model.capabilities.context_tokens,
                "num_predict": output,
            }
            payload["think"] = False
            if structured:
                payload["format"] = "json"
                payload["options"]["temperature"] = 0
        else:
            path = "/chat/completions"
            payload["max_tokens"] = output
            if stream and self._connection.provider_key == "openai":
                payload["stream_options"] = {"include_usage": True}
            if structured:
                payload["response_format"] = {"type": "json_object"}
                payload["temperature"] = 0
            _apply_chat_protocol(
                payload,
                self._connection.provider_key,
                reasoning_effort=self._model.reasoning_effort,
            )
        if stream:
            headers["Accept"] = (
                "application/x-ndjson" if self.provider_id == "ollama" else "text/event-stream"
            )
        call_timeout -= time.monotonic() - started
        if call_timeout <= 0:
            raise LLMGenerationError("MODEL_PROVIDER_TIMEOUT")
        return (
            self._connection.base_url.rstrip("/") + path,
            payload,
            headers,
            call_timeout,
            estimated,
        )

    def _observe(self, response: dict, usage_sink: dict | None) -> str | None:
        if self.provider_id == "ollama":
            usage = {
                "prompt_tokens": response.get("prompt_eval_count"),
                "completion_tokens": response.get("eval_count"),
            }
            reason = response.get("done_reason")
        else:
            usage = response.get("usage") or {}
            choices = response.get("choices")
            reason = (
                choices[0].get("finish_reason")
                if isinstance(choices, list) and choices and isinstance(choices[0], dict)
                else None
            )
        if reason is not None and (
            not isinstance(reason, str)
            or reason not in {"stop", "length", "tool_calls", "function_call", "content_filter"}
        ):
            reason = "unknown"
        if usage_sink is not None:
            usage_sink["model"] = self._model.model_id
            if reason is not None:
                usage_sink["finish_reason"] = reason
            if isinstance(usage, dict):
                for key in ("prompt_tokens", "completion_tokens"):
                    value = usage.get(key)
                    if type(value) is int and value >= 0:
                        usage_sink[key] = value
                details = usage.get("completion_tokens_details")
                value = details.get("reasoning_tokens") if isinstance(details, dict) else None
                if type(value) is int and value >= 0:
                    usage_sink["reasoning_tokens"] = value
        return reason

    def _authorize_transport(self, prompt: str) -> None:
        remaining_model_request_seconds()
        self._authorize(prompt)

    def _content(self, response: dict, *, stream: bool) -> str:
        try:
            if "error" in response:
                raise ValueError()
            if self.provider_id == "ollama":
                message = response["message"]
            else:
                choices = response["choices"]
                if stream and choices == [] and isinstance(response.get("usage"), dict):
                    return ""
                message = choices[0]["delta" if stream else "message"]
            if not isinstance(message, dict) or message.get("tool_calls") or message.get("refusal"):
                raise ValueError()
            content = message.get("content")
            if stream and content is None:
                return ""
            if not isinstance(content, str):
                raise ValueError()
            return content
        except (KeyError, IndexError, TypeError, ValueError):
            raise LLMGenerationError("MODEL_PROVIDER_REJECTED") from None

    def _full_text(
        self,
        prompt: str,
        *,
        max_tokens: int | None,
        usage_sink: dict | None,
        structured: bool,
        validate_structured_content: bool = True,
        timeout: float | None = None,
        operation: str = "generate",
    ) -> str:
        url, payload, headers, timeout, estimated = self._prepare(
            prompt,
            max_tokens,
            stream=False,
            structured=structured,
            timeout=timeout,
        )
        usage = usage_sink if usage_sink is not None else {}
        usage.update(prompt_tokens_estimate=estimated, streaming=False)
        with model_call_measurement(
            purpose=self._binding.purpose_id,
            operation=operation,
            model=self._model.model_id,
            streaming=False,
            usage=usage,
        ):
            try:
                response = self._client.request_json(
                    self._destination,
                    url,
                    authorize=lambda: self._authorize_transport(prompt),
                    payload=payload,
                    headers=headers,
                    timeout=timeout,
                    max_bytes=5_242_880,
                )
            except ProviderRequestFailed as exc:
                raise LLMGenerationError(exc.code) from None
            reason = self._observe(response, usage)
            text = self._content(response, stream=False)
            if structured and reason == "length":
                raise LLMGenerationError("MODEL_OUTPUT_TRUNCATED")
            if not text.strip() or (
                self.provider_id == "ollama" and response.get("done") is not True
            ):
                raise LLMGenerationError("MODEL_STREAM_INCOMPLETE")
            if structured and validate_structured_content:
                try:
                    if not isinstance(json.loads(text), dict):
                        raise ValueError()
                except ValueError:
                    raise LLMGenerationError("MODEL_PROVIDER_REJECTED") from None
            return text

    def generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str:
        del evidence
        return self._full_text(
            prompt,
            max_tokens=max_tokens,
            usage_sink=usage_sink,
            structured=self._uses_structured_output,
        )

    def stream_generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> Iterator[str]:
        if not self.streaming_supported or self._uses_structured_output:
            if usage_sink is not None:
                usage_sink["stream_degradation"] = (
                    "structured_completion"
                    if self._uses_structured_output
                    else "provider_streaming_unavailable"
                )
            yield self.generate(prompt, evidence, max_tokens=max_tokens, usage_sink=usage_sink)
            return
        url, payload, headers, timeout, estimated = self._prepare(
            prompt, max_tokens, stream=True, structured=False
        )
        usage = usage_sink if usage_sink is not None else {}
        usage.update(prompt_tokens_estimate=estimated, streaming=True)
        completed, emitted = False, False
        with model_call_measurement(
            purpose=self._binding.purpose_id,
            operation="stream_generate",
            model=self._model.model_id,
            streaming=True,
            usage=usage,
        ):
            try:
                with closing(
                    self._client.stream_json(
                        self._destination,
                        url,
                        protocol="ndjson" if self.provider_id == "ollama" else "sse",
                        authorize=lambda: self._authorize_transport(prompt),
                        payload=payload,
                        headers=headers,
                        timeout=timeout,
                        max_bytes=5_242_880,
                    )
                ) as frames:
                    for response in frames:
                        reason = self._observe(response, usage)
                        remaining_model_request_seconds()
                        text = self._content(response, stream=True)
                        if text:
                            if completed:
                                raise LLMGenerationError("MODEL_PROVIDER_REJECTED")
                            emitted = True
                            yield text
                        completed = completed or (
                            response.get("done") is True
                            if self.provider_id == "ollama"
                            else reason is not None
                        )
                if not completed or not emitted:
                    raise LLMGenerationError("MODEL_STREAM_INCOMPLETE")
            except ProviderRequestFailed as exc:
                raise LLMGenerationError(exc.code) from None

    def complete(self, request: BoundedAnalysisCompletionRequest) -> str:
        # Analysis strategies own their typed JSON schema and bounded repair.
        # Keep provider JSON mode and truncation checks here, but return the raw
        # complete text so the owning strategy can validate or repair it once.
        return self._full_text(
            request.prompt,
            max_tokens=request.max_output_tokens,
            usage_sink=None,
            structured=True,
            validate_structured_content=False,
            timeout=request.timeout_ms / 1000,
            operation=request.operation,
        )

    def verification_limits(self) -> tuple[int, int, int]:
        """Combined prompt/output room, published output ceiling and call timeout."""
        caps = self._model.capabilities
        if (
            self._binding.purpose_id != "attachment_analysis"
            or not caps.context_tokens
            or not caps.max_output_tokens
        ):
            raise LLMGenerationError("MODEL_CAPABILITY_MISSING")
        output = min(
            caps.max_output_tokens, self._binding.max_output_tokens or caps.max_output_tokens
        )
        limits = resolve_generation_budget_limits(
            query_type=self._binding.purpose_id,
            query_policy={},
            generation={"default_max_tokens": output, "hard_max_tokens": output},
            context={"model_context_limit": caps.context_tokens},
        )
        available = (
            caps.context_tokens - limits.safety_margin_tokens - estimate_messages_tokens([""])
        )
        return available, output, self._binding.timeout_seconds * 1000

    def verification_uses_shared_reasoning(self) -> bool:
        if self.provider_id == "ollama":
            return False  # _prepare sends think=False.
        payload = {"model": self._model.model_id, "response_format": {"type": "json_object"}}
        _apply_chat_protocol(
            payload, self._connection.provider_key, reasoning_effort=self._model.reasoning_effort
        )
        # Unknown provider defaults may consume the same output window as JSON.
        return payload.get("thinking") != {"type": "disabled"}

    def office_binding_metadata(self) -> dict:
        """Worker-visible immutable binding metadata, without recipient or secret."""
        caps = self._model.capabilities
        if (
            self.provider_id not in {"glm", "openai_compatible"}
            or caps.tool_calls is not True
            or not caps.context_tokens
            or not caps.max_output_tokens
        ):
            raise LLMGenerationError("MODEL_CAPABILITY_MISSING")
        return {
            "model": self._model.model_id,
            **(
                {"reasoning_effort": self._model.reasoning_effort}
                if self._model.reasoning_effort is not None
                else {}
            ),
            "context_tokens": caps.context_tokens,
            "max_output_tokens": min(
                32768,
                caps.context_tokens,
                caps.max_output_tokens,
                self._binding.max_output_tokens or caps.max_output_tokens,
            ),
        }

    def complete_tool_turn(
        self,
        request: ToolTurnRequestV1 | dict,
        *,
        timeout: float | None,
        usage_sink: dict | None = None,
    ) -> dict:
        """One governed tool turn; the caller owns the bounded Agent loop.

        Tool definitions and all prior messages are checked as the actual full
        input on both authorization boundaries, including later tool results.
        The execution host separately pins the permitted tool registry/profile.
        """
        metadata = self.office_binding_metadata()
        try:
            turn = ToolTurnRequestV1.model_validate(request)
            if turn.model != metadata["model"] or (
                timeout is not None
                and (
                    type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0
                )
            ):
                raise ValueError()
            worker_payload = turn.model_dump(mode="json", exclude_none=True)
            # A fresh projection prevents a mutable worker dict from changing
            # after source authorization or introducing provider options.
            prompt = canonical_tool_json(worker_payload)
        except (ValidationError, ValueError, TypeError, RecursionError):
            raise LLMGenerationError("MODEL_CONFIG_INVALID") from None
        url, payload, headers, call_timeout, estimated = self._prepare(
            prompt,
            min(turn.max_tokens or metadata["max_output_tokens"], metadata["max_output_tokens"]),
            stream=False,
            structured=False,
            timeout=timeout,
        )
        output_limit = payload["max_tokens"]
        payload["messages"] = worker_payload["messages"]
        for key in ("tools", "tool_choice", "temperature", "parallel_tool_calls"):
            if key in worker_payload and worker_payload[key] != []:
                payload[key] = worker_payload[key]
        _apply_chat_protocol(
            payload, self._connection.provider_key, reasoning_effort=self._model.reasoning_effort
        )
        usage = usage_sink if usage_sink is not None else {}
        usage.update(prompt_tokens_estimate=estimated, streaming=False)
        with model_call_measurement(
            purpose=self._binding.purpose_id,
            operation="tool_turn",
            model=self._model.model_id,
            streaming=False,
            usage=usage,
        ):
            try:
                response = self._client.request_json(
                    self._destination,
                    url,
                    authorize=lambda: self._authorize_transport(prompt),
                    payload=payload,
                    headers=headers,
                    timeout=call_timeout,
                    max_bytes=5_242_880,
                )
            except ProviderRequestFailed as exc:
                raise LLMGenerationError(exc.code) from None
            self._observe(response, usage)
            return self._tool_turn_response(response, turn, output_limit, usage)

    def _tool_turn_response(
        self, response: dict, turn: ToolTurnRequestV1, output_limit: int, usage_sink: dict | None
    ) -> dict:
        # Explicit reasoning preserves bounded private continuity for the worker;
        # ordinary answers, provider diagnostics and headers remain separate.
        try:
            if "error" in response:
                raise ValueError()
            choices = response["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError()
            choice = choices[0]
            message = choice["message"]
            if message.get("refusal") or message.get("function_call"):
                raise ValueError()
            message = dict(message)
            if message.get("tool_calls"):
                calls = []
                for index, call in enumerate(message["tool_calls"]):
                    call = dict(call)
                    # GLM also includes stream-style positions in nonstream tool calls.
                    if "index" in call:
                        position = call.pop("index")
                        if type(position) is not int or position != index:
                            raise ValueError()
                    calls.append(call)
                message["tool_calls"] = calls
            projection = {key: response[key] for key in ("id", "object", "created", "model")}
            projection["choices"] = [
                {
                    "index": choice["index"],
                    "finish_reason": choice["finish_reason"],
                    "message": {
                        key: message[key]
                        for key in (
                            "role",
                            "content",
                            "tool_calls",
                            "tool_call_id",
                            "reasoning_content",
                        )
                        if key in message
                        and (
                            key != "reasoning_content"
                            or self._model.reasoning_effort not in (None, "none")
                        )
                    },
                }
            ]
            if response.get("usage") is not None:
                projection["usage"] = {
                    key: response["usage"][key]
                    for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                }
            # Validate the complete response envelope and policy before deciding
            # whether an argument format error is eligible for host feedback.
            result = _UnparsedToolResponse.model_validate(projection)
            if result.model != self._model.model_id:
                raise ValueError()
            final = result.choices[0]
            calls = final.message.tool_calls or []
            declared = {tool.function.name for tool in turn.tools}
            previous_ids = {call.id for item in turn.messages for call in item.tool_calls or ()}
            if usage_sink is not None:
                usage_sink["tool_response_shape"] = {
                    "call_count": len(calls),
                    "duplicate_call_ids": len({call.id for call in calls}) != len(calls),
                    "unknown_tool": any(call.function.name not in declared for call in calls),
                    "reused_call_id": any(call.id in previous_ids for call in calls),
                }
            if (
                len({call.id for call in calls}) != len(calls)
                or any(
                    call.id in previous_ids or call.function.name not in declared for call in calls
                )
                or (calls and turn.tool_choice == "none")
                or (turn.tool_choice == "required" and not calls)
            ):
                raise ValueError()
            if isinstance(turn.tool_choice, ToolChoiceV1) and (
                not calls
                or any(call.function.name != turn.tool_choice.function.name for call in calls)
            ):
                raise ValueError()
            if final.finish_reason not in {"stop", "tool_calls", "length"}:
                raise ValueError()
            if final.finish_reason != "length" and (final.finish_reason == "tool_calls") != bool(
                calls
            ):
                raise ValueError()
            text = final.message.content or ""
            generated_estimate = (
                estimate_tokens(text)
                + estimate_tokens(final.message.reasoning_content or "")
                + sum(
                    estimate_tokens(call.function.name) + estimate_tokens(call.function.arguments)
                    for call in calls
                )
            )
        except (
            ValidationError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
        ) as exc:
            if usage_sink is not None:
                usage_sink["tool_response_validation"] = {
                    "type": type(exc).__name__,
                    "locations": [list(e["loc"]) for e in exc.errors(include_input=False)]
                    if isinstance(exc, ValidationError)
                    else [],
                    "line": exc.__traceback__.tb_lineno,
                }
            raise LLMGenerationError("MODEL_PROVIDER_REJECTED") from None
        if (
            final.finish_reason == "length"
            or generated_estimate > output_limit
            or (result.usage is not None and result.usage.completion_tokens > output_limit)
        ):
            raise LLMGenerationError("MODEL_OUTPUT_TRUNCATED")
        for call in calls:
            try:
                tool_arguments(call.function.arguments)
            except (json.JSONDecodeError, DuplicateToolArgumentKeyError) as exc:
                if len(calls) != 1:
                    raise LLMGenerationError("MODEL_PROVIDER_REJECTED") from None
                diagnostic = ToolArgumentSyntaxDiagnosticV1(
                    name=call.function.name,
                    id=call.id,
                    arguments=call.function.arguments,
                    error=(
                        f"{exc.msg}; line {exc.lineno}, column {exc.colno}, position {exc.pos}"
                        if isinstance(exc, json.JSONDecodeError)
                        else "Duplicate JSON object key; every object must have unique keys. No value was selected."
                    ),
                )
                raise InvalidToolArgumentsError(
                    diagnostic, final.message.reasoning_content
                ) from None
            except (ValueError, TypeError, RecursionError):
                # Nonfinite values and object/depth limits remain strict policy
                # failures, including when they coexist with duplicate keys.
                raise LLMGenerationError("MODEL_PROVIDER_REJECTED") from None
        if turn.parallel_tool_calls is False and len(calls) > 1:
            raise SerialToolCallRequired()
        safe_response = result.model_dump(mode="json", exclude_none=True)
        self._observe(safe_response, usage_sink)
        return safe_response
