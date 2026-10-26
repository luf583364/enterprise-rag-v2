"""Bounded OpenAI tool turns; execution/tool allowlists remain the host's policy.

This contract accepts text and function calls only. It never accepts credentials,
recipient overrides, remote content, arbitrary provider options or streaming.
Tool argument semantics belong to the registered tool, not this transport DTO.
"""

from __future__ import annotations

import json
import math
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)

MAX_TOOL_TURN_BYTES = 2_097_152
ToolName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
CallId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
Text = Annotated[str, StringConstraints(max_length=1_048_576)]


def canonical_tool_json(value: object) -> str:
    """Exact full input projection shared by source authorization and budgeting."""
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(encoded.encode("utf-8")) > MAX_TOOL_TURN_BYTES:
        raise ValueError("tool turn exceeds byte limit")
    return encoded


def _json_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(_: str) -> None:
    raise ValueError("nonfinite JSON number")


def tool_arguments(value: str) -> dict:
    """No coercion, duplicate keys, NaN, lists or excessive nesting."""
    result = json.loads(value, object_pairs_hook=_json_object, parse_constant=_invalid_constant)
    if not isinstance(result, dict):
        raise ValueError("tool arguments must be a JSON object")
    _bounded_json(result)
    return result


def _bounded_json(value: object, depth: int = 0) -> None:
    if depth > 32:
        raise ValueError("tool JSON nesting exceeds limit")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("nonfinite JSON number")
    if isinstance(value, dict):
        for child in value.values():
            _bounded_json(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _bounded_json(child, depth + 1)


class ToolTurnDTO(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
    )


class ToolFunctionV1(ToolTurnDTO):
    name: ToolName
    arguments: Annotated[str, StringConstraints(min_length=2, max_length=262_144)]

    @model_validator(mode="after")
    def valid_arguments(self) -> Self:
        tool_arguments(self.arguments)
        return self


class ToolCallV1(ToolTurnDTO):
    id: CallId
    type: Literal["function"]
    function: ToolFunctionV1


class ToolMessageV1(ToolTurnDTO):
    role: Literal["system", "user", "assistant", "tool"]
    content: Text | None = None
    tool_calls: Annotated[list[ToolCallV1], Field(min_length=1, max_length=32)] | None = None
    tool_call_id: CallId | None = None

    @model_validator(mode="after")
    def role_fields(self) -> Self:
        if self.role != "assistant" and self.tool_calls is not None:
            raise ValueError("only assistant messages may call tools")
        if (self.role == "tool") != (self.tool_call_id is not None):
            raise ValueError("tool results require a call identity")
        if self.role != "assistant" and self.content is None:
            raise ValueError("message content is required")
        if self.role == "assistant" and not (self.content or "").strip() and not self.tool_calls:
            raise ValueError("assistant message is empty")
        return self


class ToolDefinitionFunctionV1(ToolTurnDTO):
    name: ToolName
    description: Annotated[str, StringConstraints(max_length=65_536)] | None = None
    parameters: dict[str, JsonValue]
    strict: bool | None = None

    @model_validator(mode="after")
    def object_schema(self) -> Self:
        if self.parameters.get("type") != "object":
            raise ValueError("tool parameters must describe an object")
        _bounded_json(self.parameters)
        canonical_tool_json(self.parameters)
        return self


class ToolDefinitionV1(ToolTurnDTO):
    type: Literal["function"]
    function: ToolDefinitionFunctionV1


class ToolChoiceFunctionV1(ToolTurnDTO):
    name: ToolName


class ToolChoiceV1(ToolTurnDTO):
    type: Literal["function"]
    function: ToolChoiceFunctionV1


class ToolTurnRequestV1(ToolTurnDTO):
    model: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    messages: Annotated[list[ToolMessageV1], Field(min_length=1, max_length=256)]
    tools: Annotated[list[ToolDefinitionV1], Field(max_length=64)] = Field(default_factory=list)
    tool_choice: Literal["auto", "none", "required"] | ToolChoiceV1 | None = None
    max_tokens: Annotated[int, Field(gt=0)] | None = None
    temperature: Annotated[float, Field(ge=0, le=2, allow_inf_nan=False)] | None = None
    parallel_tool_calls: bool | None = None
    stream: Literal[False] = False

    @field_validator("stream", mode="before")
    @classmethod
    def nonstream_boolean(cls, value: object) -> object:
        if value is not False:
            raise ValueError("only nonstreaming tool turns are supported")
        return value

    @model_validator(mode="after")
    def coherent_history(self) -> Self:
        names = {tool.function.name for tool in self.tools}
        if len(names) != len(self.tools):
            raise ValueError("duplicate tool name")
        if isinstance(self.tool_choice, ToolChoiceV1):
            if self.tool_choice.function.name not in names:
                raise ValueError("selected tool is not declared")
        elif self.tool_choice == "required" and not names:
            raise ValueError("required tool is not declared")
        pending: set[str] = set()
        seen: set[str] = set()
        for message in self.messages:
            if message.role == "tool":
                if message.tool_call_id not in pending:
                    raise ValueError("tool result is not bound to a pending call")
                pending.remove(message.tool_call_id)
            else:
                if pending:
                    raise ValueError("tool call results are incomplete")
                for call in message.tool_calls or ():
                    if call.id in seen or call.function.name not in names:
                        raise ValueError("duplicate or undeclared tool call")
                    seen.add(call.id)
                    pending.add(call.id)
        if pending:
            raise ValueError("tool call results are incomplete")
        canonical_tool_json(self.model_dump(mode="json", exclude_none=True))
        return self


class ToolTurnChoiceV1(ToolTurnDTO):
    index: Literal[0]
    message: ToolMessageV1
    finish_reason: Literal["stop", "tool_calls", "length", "content_filter"]

    @field_validator("index", mode="before")
    @classmethod
    def single_index(cls, value: object) -> object:
        if type(value) is not int or value != 0:
            raise ValueError("only the first completion is supported")
        return value


class ToolTurnUsageV1(ToolTurnDTO):
    prompt_tokens: Annotated[int, Field(ge=0)]
    completion_tokens: Annotated[int, Field(ge=0)]
    total_tokens: Annotated[int, Field(ge=0)]


class ToolTurnResponseV1(ToolTurnDTO):
    id: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    object: Literal["chat.completion"]
    created: Annotated[int, Field(ge=0)]
    model: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    choices: Annotated[list[ToolTurnChoiceV1], Field(min_length=1, max_length=1)]
    usage: ToolTurnUsageV1 | None = None

    @model_validator(mode="after")
    def assistant_response(self) -> Self:
        if self.choices[0].message.role != "assistant":
            raise ValueError("response must be an assistant message")
        if self.usage and self.usage.total_tokens != (
            self.usage.prompt_tokens + self.usage.completion_tokens
        ):
            raise ValueError("inconsistent token usage")
        return self
