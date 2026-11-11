"""Tool turns reuse the published binding, full-input policy and transport."""

import copy
import json

import pytest
from pydantic import ValidationError

from app.domain.model_access.tool_turn import ToolTurnRequestV1
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure.governed_http import ProviderRequestFailed
from app.infrastructure.llm.generator import LLMGenerationError
from app.tests.test_model_access_generator import FakeClient, adapter


def request():
    return {
        "model": "configured-model",
        "messages": [
            {"role": "system", "content": "Only synthetic inputs."},
            {"role": "user", "content": "Create the approved synthetic document."},
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "write_file",
                    "description": "Write a file in the isolated task directory.",
                    "parameters": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}, "text": {"type": "string"}},
                        "required": ["path", "text"],
                        "additionalProperties": False,
                    },
                },
            }
        ],
        "max_tokens": 128,
        "tool_choice": "auto",
        "parallel_tool_calls": False,
        "stream": False,
    }


def reply(*, tool=True):
    message = {"role": "assistant", "content": "" if tool else "Created synthetic document."}
    if tool:
        message["tool_calls"] = [
            {
                "id": "call-1",
                "type": "function",
                "function": {"name": "write_file", "arguments": '{"path":"out.txt","text":"test"}'},
            }
        ]
    return {
        "id": "response-1",
        "object": "chat.completion",
        "created": 1,
        "model": "configured-model",
        "choices": [
            {"index": 0, "message": message, "finish_reason": "tool_calls" if tool else "stop"}
        ],
        "usage": {"prompt_tokens": 50, "completion_tokens": 30, "total_tokens": 80},
    }


def model(*, response=None, **kwargs):
    client = kwargs.pop("client", None) or FakeClient(response or reply())
    generator = adapter(client=client, **kwargs)
    generator._model = generator._model.model_copy(
        update={
            "capabilities": generator._model.capabilities.model_copy(update={"tool_calls": True})
        }
    )
    return generator, client


def continued_request():
    value = request()
    value["messages"].extend(
        [
            reply()["choices"][0]["message"],
            {"role": "tool", "tool_call_id": "call-1", "content": "FILE_RESULT_SYNTHETIC_APPROVED"},
        ]
    )
    return value


@pytest.mark.parametrize("model_id", ["deepseek-flash", "deepseek-v4-pro"])
@pytest.mark.parametrize("phase", ["first", "continued", "no_more_tools"])
def test_deepseek_public_tool_protocol_disables_thinking_each_turn(model_id, phase):
    value = request() if phase == "first" else continued_request()
    value["model"] = model_id
    if phase == "no_more_tools":
        value["tool_choice"] = "none"
    response = reply(tool=phase == "first")
    response["model"] = model_id
    response["choices"][0]["message"]["reasoning_content"] = "private reasoning"
    seen = []
    generator, client = model(
        adapter_id="openai_compatible",
        provider_key="deepseek",
        model_id=model_id,
        response=response,
        authorize=seen.append,
    )
    result = generator.complete_tool_turn(value, timeout=1)
    payload = client.calls[0][1]["payload"]
    assert payload["thinking"] == {"type": "disabled"}
    assert payload["max_tokens"] == 128 and payload["model"] == model_id
    assert payload["messages"] == value["messages"]
    assert payload["tools"] == value["tools"]
    assert payload["tool_choice"] == value["tool_choice"]
    assert len(seen) == 2 and seen[0] == seen[1]
    assert json.loads(seen[0])["messages"] == value["messages"]
    assert "reasoning_content" not in result["choices"][0]["message"]


@pytest.mark.parametrize(
    "provider,model_id,has_tools",
    [
        ("deepseek", "deepseek-flash", False),
        ("deepseek", "deepseek-v4-pro", False),
        ("deepseek", "unknown", True),
        ("openai", "deepseek-flash", True),
    ],
)
def test_deepseek_tool_mode_does_not_change_other_protocols(provider, model_id, has_tools):
    value = request()
    value["model"] = model_id
    if not has_tools:
        value["tools"] = []
        value.pop("tool_choice")
    response = reply(tool=False)
    response["model"] = model_id
    generator, client = model(
        adapter_id="openai_compatible", provider_key=provider, model_id=model_id, response=response
    )
    generator.complete_tool_turn(value, timeout=1)
    assert "thinking" not in client.calls[0][1]["payload"]


@pytest.mark.parametrize("provider", ["glm", "openai_compatible"])
def test_full_tool_history_and_definitions_reach_both_policy_boundaries(provider):
    seen, secrets, usage = [], [], {}
    generator, client = model(
        adapter_id=provider,
        response=reply(tool=False),
        authorize=seen.append,
        secret=lambda: secrets.append(True) or "synthetic-secret",
    )
    value = continued_request()
    result = generator.complete_tool_turn(value, timeout=1.5, usage_sink=usage)
    assert result == reply(tool=False)
    assert len(seen) == 2 and seen[0] == seen[1]
    authorized = json.loads(seen[0])
    payload = client.calls[0][1]["payload"]
    assert authorized["messages"] == payload["messages"] == value["messages"]
    assert authorized["tools"] == payload["tools"] == value["tools"]
    assert "FILE_RESULT_SYNTHETIC_APPROVED" in seen[0]
    assert payload["model"] == "configured-model" and payload["max_tokens"] == 128
    assert payload["stream"] is False
    assert 0 < client.calls[0][1]["timeout"] <= 1.5
    assert secrets == [True]
    assert usage["model"] == "configured-model" and usage["streaming"] is False
    assert usage["completion_tokens"] == 30 and usage["prompt_tokens_estimate"] > 0
    if provider == "glm":
        assert payload["thinking"] == {"type": "disabled"}
    assert "synthetic-secret" not in json.dumps(result)
    assert "provider.example.test" not in json.dumps(result)


def test_glm_tool_call_is_returned_without_reasoning_or_provider_diagnostics():
    response = reply()
    response["provider_debug"] = "private diagnostics"
    response["choices"][0]["message"]["reasoning_content"] = "private reasoning"
    response["usage"]["provider_private"] = "private telemetry"
    generator, _ = model(response=response)
    assert generator.complete_tool_turn(request(), timeout=1) == reply()


def test_glm_53_tool_turn_uses_same_protocol_and_keeps_budget_and_reasoning_private():
    response = reply()
    response["model"] = "glm-5.3"
    response["choices"][0]["message"]["reasoning_content"] = "private reasoning"
    generator, client = model(response=response, model_id="glm-5.3")
    value = request()
    value["model"] = "glm-5.3"
    result = generator.complete_tool_turn(value, timeout=1)
    assert (
        result["choices"][0]["message"]["tool_calls"]
        == response["choices"][0]["message"]["tool_calls"]
    )
    assert "reasoning_content" not in result["choices"][0]["message"]
    payload = client.calls[0][1]["payload"]
    assert payload["thinking"] == {"type": "enabled"}
    assert payload["reasoning_effort"] == "low"
    assert payload["max_tokens"] == 128


@pytest.mark.parametrize("deny_at", [1, 2])
def test_revocation_checks_each_turn_before_secret_and_at_actual_http(deny_at):
    seen, secrets = [], []
    refusal = EgressPolicyDenied("source_revoked")

    def authorize(prompt):
        seen.append(prompt)
        if len(seen) == deny_at:
            raise refusal

    generator, client = model(authorize=authorize, secret=lambda: secrets.append(1) or "secret")
    with pytest.raises(EgressPolicyDenied) as error:
        generator.complete_tool_turn(continued_request(), timeout=1)
    assert error.value is refusal
    assert len(seen) == deny_at and len(secrets) == deny_at - 1
    assert client.calls == []


@pytest.mark.parametrize("overflow", ["tool_result", "tool_description", "tool_schema"])
def test_complete_actual_input_budget_rejects_before_secret_or_transport(overflow):
    secrets = []
    generator, client = model(secret=lambda: secrets.append(1) or "secret")
    value = continued_request()
    if overflow == "tool_result":
        value["messages"][-1]["content"] = "x" * 80_000
    elif overflow == "tool_description":
        value["tools"][0]["function"]["description"] = "证" * 25_000
    else:
        value["tools"][0]["function"]["parameters"]["description"] = "x" * 80_000
    with pytest.raises(LLMGenerationError, match="MODEL_INPUT_TOO_LARGE"):
        generator.complete_tool_turn(value, timeout=1)
    assert secrets == [] and client.calls == []


@pytest.mark.parametrize(
    "override",
    [
        {"model": "unapproved-model"},
        {"base_url": "https://unapproved.example"},
        {"recipient": "other"},
        {"api_key": "private"},
        {"stream": True},
        {"stream": 0},
        {"max_tokens": True},
        {"max_tokens": 0},
        {"temperature": float("nan")},
    ],
)
def test_worker_cannot_override_model_recipient_or_transport(override):
    secrets, seen = [], []
    generator, client = model(authorize=seen.append, secret=lambda: secrets.append(1) or "secret")
    value = request() | override
    with pytest.raises(LLMGenerationError, match="MODEL_CONFIG_INVALID"):
        generator.complete_tool_turn(value, timeout=1)
    assert client.calls == [] and secrets == [] and seen == []


@pytest.mark.parametrize(
    "bad_history",
    [
        [{"role": "user", "content": [{"type": "image_url", "image_url": "https://remote"}]}],
        [{"role": "tool", "tool_call_id": "unknown", "content": "unbound result"}],
        [reply()["choices"][0]["message"]],
        [{"role": "user", "content": "text", "tool_call_id": "wrong"}],
    ],
)
def test_text_only_message_contract_and_tool_result_identity(bad_history):
    value = request() | {"messages": bad_history}
    with pytest.raises(ValidationError):
        ToolTurnRequestV1.model_validate(value)


@pytest.mark.parametrize(
    "args", ["[]", '{"x":NaN}', '{"x":1e999}', '{"x":1,"x":2}', '{"x":', "null"]
)
def test_untrusted_tool_arguments_are_strict_json_objects(args):
    response = reply()
    response["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = args
    generator, _ = model(response=response)
    with pytest.raises(LLMGenerationError, match="MODEL_PROVIDER_REJECTED"):
        generator.complete_tool_turn(request(), timeout=1)


@pytest.mark.parametrize(
    "invalid",
    [
        "undeclared_tool",
        "duplicate_call",
        "reused_call_id",
        "wrong_model",
        "wrong_role",
        "wrong_reason",
        "extra_choice",
        "refusal",
        "provider_error",
        "invalid_usage",
        "tool_choice_none",
        "missing_required_call",
        "wrong_forced_tool",
        "parallel_disabled",
        "boolean_index",
    ],
)
def test_provider_response_is_bound_to_current_request(invalid):
    value, response = request(), reply()
    choice = response["choices"][0]
    calls = choice["message"]["tool_calls"]
    if invalid == "undeclared_tool":
        calls[0]["function"]["name"] = "network_exec"
    elif invalid == "duplicate_call":
        calls.append(copy.deepcopy(calls[0]))
    elif invalid == "reused_call_id":
        value = continued_request()
    elif invalid == "wrong_model":
        response["model"] = "unapproved-model"
    elif invalid == "wrong_role":
        choice["message"]["role"] = "user"
    elif invalid == "wrong_reason":
        choice["finish_reason"] = "stop"
    elif invalid == "extra_choice":
        response["choices"].append(copy.deepcopy(choice))
    elif invalid == "refusal":
        choice["message"]["refusal"] = "private refusal"
    elif invalid == "provider_error":
        response["error"] = {"message": "private diagnostics"}
    elif invalid == "invalid_usage":
        response["usage"]["completion_tokens"] = True
    elif invalid == "tool_choice_none":
        value["tool_choice"] = "none"
    elif invalid == "missing_required_call":
        value["tool_choice"], response = "required", reply(tool=False)
    elif invalid == "wrong_forced_tool":
        second = copy.deepcopy(value["tools"][0])
        second["function"]["name"] = "read_file"
        value["tools"].append(second)
        value["tool_choice"] = {"type": "function", "function": {"name": "read_file"}}
    elif invalid == "parallel_disabled":
        calls.append(copy.deepcopy(calls[0]) | {"id": "call-2"})
    elif invalid == "boolean_index":
        choice["index"] = False
    generator, _ = model(response=response)
    with pytest.raises(LLMGenerationError) as error:
        generator.complete_tool_turn(value, timeout=1)
    assert str(error.value) == "MODEL_PROVIDER_REJECTED"


@pytest.mark.parametrize("overflow", ["finish_reason", "usage", "content", "arguments"])
def test_truncated_or_oversized_output_is_not_exposed_as_a_complete_turn(overflow):
    response = reply()
    if overflow == "finish_reason":
        response["choices"][0]["finish_reason"] = "length"
    elif overflow == "usage":
        response["usage"] = {"prompt_tokens": 50, "completion_tokens": 129, "total_tokens": 179}
    elif overflow == "content":
        response = reply(tool=False)
        response["choices"][0]["message"]["content"] = "x" * 1000
    else:
        response["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = json.dumps(
            {"text": "x" * 1000}
        )
    generator, _ = model(response=response)
    with pytest.raises(LLMGenerationError, match="MODEL_OUTPUT_TRUNCATED"):
        generator.complete_tool_turn(request(), timeout=1)


def test_binding_metadata_has_no_secret_or_recipient_and_output_cap_is_effective():
    secrets = []
    generator, client = model(secret=lambda: secrets.append(1) or "secret")
    assert generator.office_binding_metadata() == {
        "model": "configured-model",
        "context_tokens": 16000,
        "max_output_tokens": 300,
    }
    assert secrets == [] and client.calls == []
    generator.complete_tool_turn(request() | {"max_tokens": 5000}, timeout=1)
    assert client.calls[0][1]["payload"]["max_tokens"] == 300


def test_large_published_model_stays_within_office_worker_output_budget():
    generator, client = model()
    generator._model = generator._model.model_copy(
        update={
            "capabilities": generator._model.capabilities.model_copy(
                update={
                    "context_tokens": 204800,
                    "max_output_tokens": 131072,
                }
            ),
        }
    )
    generator._binding = generator._binding.model_copy(update={"max_output_tokens": 131072})
    assert generator.office_binding_metadata()["max_output_tokens"] == 32768
    generator.complete_tool_turn(request() | {"max_tokens": 100000}, timeout=1)
    assert client.calls[0][1]["payload"]["max_tokens"] == 32768
    generator.complete_tool_turn(request() | {"max_tokens": None}, timeout=1)
    assert client.calls[1][1]["payload"]["max_tokens"] == 32768


@pytest.mark.parametrize("unsupported", ["no_tool_capability", "ollama"])
def test_unpublished_tool_capability_and_unsupported_adapter_fail_closed(unsupported):
    generator = adapter(adapter_id="ollama" if unsupported == "ollama" else "glm")
    with pytest.raises(LLMGenerationError, match="MODEL_CAPABILITY_MISSING"):
        generator.complete_tool_turn(request(), timeout=1)


@pytest.mark.parametrize("timeout", [0, -1, True, float("nan"), float("inf")])
def test_invalid_deadline_never_reads_secret(timeout):
    secrets = []
    generator, client = model(secret=lambda: secrets.append(1) or "secret")
    with pytest.raises(LLMGenerationError, match="MODEL_CONFIG_INVALID"):
        generator.complete_tool_turn(request(), timeout=timeout)
    assert secrets == [] and client.calls == []


def test_provider_failure_does_not_retry_or_echo_diagnostics():
    client = FakeClient(ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT"))
    generator, _ = model(client=client)
    with pytest.raises(LLMGenerationError) as error:
        generator.complete_tool_turn(request(), timeout=1)
    assert str(error.value) == "MODEL_PROVIDER_TIMEOUT"
    assert len(client.calls) == 1


def test_whitespace_only_completion_cannot_claim_a_finished_turn():
    response = reply(tool=False)
    response["choices"][0]["message"]["content"] = " \n "
    generator, _ = model(response=response)
    with pytest.raises(LLMGenerationError, match="MODEL_PROVIDER_REJECTED"):
        generator.complete_tool_turn(request(), timeout=1)


def test_nonstream_glm_tool_positions_are_validated_and_not_exposed_to_worker():
    response = reply()
    calls = response["choices"][0]["message"]["tool_calls"]
    calls[0]["index"] = 0
    calls.append(copy.deepcopy(calls[0]) | {"index": 1, "id": "call-2"})
    generator, _ = model(response=response)
    result = generator.complete_tool_turn(request() | {"parallel_tool_calls": True}, timeout=1)
    assert [call["id"] for call in result["choices"][0]["message"]["tool_calls"]] == [
        calls[0]["id"],
        "call-2",
    ]
    assert all("index" not in call for call in result["choices"][0]["message"]["tool_calls"])
    assert calls[0]["index"] == 0  # The provider response remains intact for its owner.


@pytest.mark.parametrize("position", [True, -1, 1, "0", None])
def test_invalid_nonstream_tool_positions_still_fail_closed(position):
    response = reply()
    response["choices"][0]["message"]["tool_calls"][0]["index"] = position
    generator, _ = model(response=response)
    with pytest.raises(LLMGenerationError, match="MODEL_PROVIDER_REJECTED"):
        generator.complete_tool_turn(request(), timeout=1)
