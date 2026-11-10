import copy
import json

import pytest
from pydantic import ValidationError
from langchain_core.messages import HumanMessage
from langchain_core.messages.utils import convert_to_openai_messages

from app.domain.model_access.tool_turn import (
    ToolTurnRequestV1,
    ToolArgumentSyntaxDiagnosticV1,
    DuplicateToolArgumentKeyError,
    tool_arguments,
)
from app.infrastructure.llm.model_access_generator import (
    InvalidToolArgumentsError,
    SerialToolCallRequired,
)
from app.infrastructure.llm.bounded_agent_model import BoundedAgentModel
from app.infrastructure.llm.generator import LLMGenerationError
from app.tests.test_office_model_broker import model, request, reply, continued_request


def malformed(arguments='{"path":"out.txt",}'):
    response = reply()
    response["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = arguments
    return response


def test_well_formed_batch_receives_serial_retry_signal_without_executing_a_call():
    response = reply()
    calls = response["choices"][0]["message"]["tool_calls"]
    calls.append(copy.deepcopy(calls[0]) | {"id": "call-2"})
    generator, client = model(response=response)
    with pytest.raises(SerialToolCallRequired, match="MODEL_PROVIDER_REJECTED"):
        generator.complete_tool_turn(request(), timeout=1)
    assert len(client.calls) == 1


@pytest.mark.parametrize("arguments", ['{"path":"out.txt",}', '{"path":', "", '{"a":{"b":1}}}'])
def test_only_syntax_failure_returns_bounded_diagnostic_after_one_provider_attempt(arguments):
    generator, client = model(response=malformed(arguments))
    usage = {}
    with pytest.raises(InvalidToolArgumentsError) as caught:
        generator.complete_tool_turn(request(), timeout=1, usage_sink=usage)
    assert str(caught.value) == "MODEL_PROVIDER_REJECTED"  # Ordinary Office failure unchanged.
    assert caught.value.diagnostic.arguments == arguments
    assert caught.value.diagnostic.name == "write_file"
    assert caught.value.diagnostic.id == "call-1"
    assert "line " in caught.value.diagnostic.error and "column " in caught.value.diagnostic.error
    assert len(client.calls) == 1
    assert usage["prompt_tokens"] == 50 and usage["completion_tokens"] == 30


@pytest.mark.parametrize(
    "arguments",
    ["[]", "null", '{"x":NaN}', '{"x":1e999}', '{"x":' + "[" * 34 + "1" + "]" * 34 + "}"],
)
def test_non_syntax_argument_policy_errors_remain_terminal(arguments):
    generator, _ = model(response=malformed(arguments))
    with pytest.raises(LLMGenerationError) as caught:
        generator.complete_tool_turn(request(), timeout=1)
    assert type(caught.value) is LLMGenerationError


@pytest.mark.parametrize("arguments", ['{"path":"out.txt",}', '{"arbitrary":1,"arbitrary":2}'])
@pytest.mark.parametrize(
    "case",
    [
        "unknown_tool",
        "bad_id",
        "reused_id",
        "parallel",
        "allowed_parallel",
        "wrong_model",
        "wrong_finish",
        "length",
        "usage_over_budget",
        "output_over_budget",
        "bad_usage",
        "argument_too_large",
        "argument_wrong_type",
        "refusal",
    ],
)
def test_response_policy_and_budget_failures_are_not_hidden_by_argument_syntax_error(
    case, arguments
):
    response = malformed(arguments)
    turn = request()
    call = response["choices"][0]["message"]["tool_calls"][0]
    if case == "unknown_tool":
        call["function"]["name"] = "unknown_tool"
    elif case == "bad_id":
        call["id"] = "invalid id"
    elif case == "reused_id":
        turn = continued_request()
    elif case in {"parallel", "allowed_parallel"}:
        if case == "allowed_parallel":
            turn["parallel_tool_calls"] = True
        second = copy.deepcopy(call)
        second["id"] = "call-2"
        response["choices"][0]["message"]["tool_calls"].append(second)
    elif case == "wrong_model":
        response["model"] = "another-model"
    elif case == "wrong_finish":
        response["choices"][0]["finish_reason"] = "stop"
    elif case == "length":
        response["choices"][0]["finish_reason"] = "length"
    elif case == "usage_over_budget":
        response["usage"].update(completion_tokens=10000, total_tokens=10050)
    elif case == "output_over_budget":
        call["function"]["arguments"] = '{"value":"' + "word " * 1000
    elif case == "bad_usage":
        response["usage"]["total_tokens"] = 2
    elif case == "argument_too_large":
        call["function"]["arguments"] = "{" + "x" * 262144
    elif case == "argument_wrong_type":
        call["function"]["arguments"] = {"value": 1}
    elif case == "refusal":
        response["choices"][0]["message"]["refusal"] = "refused"
    generator, _ = model(response=response)
    with pytest.raises(LLMGenerationError) as caught:
        generator.complete_tool_turn(turn, timeout=1)
    assert type(caught.value) is LLMGenerationError


@pytest.mark.parametrize(
    "raw",
    [
        '{"path":"out.txt","text":"untrusted attempt"}}',
        '{"path":"out.txt","text":"untrusted attempt","text":null}',
    ],
)
def test_bounded_model_exposes_no_executable_call_and_keeps_raw_error_in_strict_history(raw):
    generator, client = model(response=malformed(raw))
    measurements, reservations = [], []

    def before():
        reservations.append(1)
        return 1

    bounded = BoundedAgentModel(
        adapter_factory=lambda: generator, before_call=before, record_call=measurements.append
    )
    initial = [HumanMessage(content="Create approved document.")]
    result = bounded._generate(initial, tools=request()["tools"])
    message = result.generations[0].message
    assert message.additional_kwargs == {"bounded_tool_arguments_invalid": True}
    assert message.tool_calls == []
    assert message.invalid_tool_calls[0]["args"] == raw
    content = json.loads(message.content)
    assert content["executed"] is False and content["untrusted"] is True
    assert content["arguments"] == raw
    assert len(client.calls) == len(reservations) == 1
    assert measurements[0]["status"] == "failed"
    assert measurements[0]["invalid_tool_arguments"] is True
    followup = [
        *initial,
        message,
        HumanMessage(
            content="Previous attempt was not executed. Correct JSON within the same scope."
        ),
    ]
    wire = convert_to_openai_messages(followup)
    assert "tool_calls" not in wire[1] and "invalid_tool_calls" not in wire[1]
    assert "additional_kwargs" not in wire[1] and "bounded_tool_arguments_invalid" not in wire[1]
    assert json.loads(wire[1]["content"])["arguments"] == raw
    ToolTurnRequestV1.model_validate(request() | {"messages": wire})
    client.responses = reply()
    corrected = bounded._generate(followup, tools=request()["tools"]).generations[0].message
    assert len(client.calls) == len(reservations) == 2  # Only explicit host invocation retries.
    assert corrected.tool_calls[0]["args"] == {"path": "out.txt", "text": "test"}
    assert "invalid_tool_arguments" not in measurements[1]


@pytest.mark.parametrize("arguments", ['{"path":"out.txt",}', '{"arbitrary":1,"arbitrary":2}'])
def test_malformed_native_tool_history_is_still_forbidden(arguments):
    value = request()
    value["messages"].extend(
        [
            malformed(arguments)["choices"][0]["message"],
            {"role": "tool", "tool_call_id": "call-1", "content": "never executed"},
        ]
    )
    with pytest.raises(ValidationError):
        ToolTurnRequestV1.model_validate(value)


@pytest.mark.parametrize(
    "failure", [RuntimeError("MODEL_PROVIDER_TIMEOUT"), RuntimeError("POLICY_DENIED")]
)
def test_non_syntax_adapter_exceptions_do_not_turn_into_retry_messages(failure):
    class Adapter:
        def office_binding_metadata(self):
            return {"model": "test", "max_output_tokens": 128}

        def complete_tool_turn(self, *args, **kwargs):
            raise failure

    records = []
    bounded = BoundedAgentModel(
        adapter_factory=Adapter, before_call=lambda: 1, record_call=records.append
    )
    with pytest.raises(RuntimeError) as caught:
        bounded._generate([HumanMessage(content="request")])
    assert caught.value is failure
    assert "invalid_tool_arguments" not in records[0]


def test_diagnostic_contract_is_bounded_and_not_a_tool_request():
    with pytest.raises(ValidationError):
        ToolArgumentSyntaxDiagnosticV1(
            name="write_file", id="call-1", arguments="x" * 262145, error="bad syntax"
        )


@pytest.mark.parametrize(
    "arguments",
    [
        '{"any_key":1,"any_key":1}',
        '{"any_key":1,"any_key":2}',
        '{"outer":{"other":"first","other":null}}',
        '{"items":[{"choice":false,"choice":true}]}',
        '{"k":1,"\\u006b":2}',
    ],
)
def test_duplicate_keys_are_rejected_without_selecting_values_and_only_reported_to_host(arguments):
    with pytest.raises(DuplicateToolArgumentKeyError):
        tool_arguments(arguments)
    generator, client = model(response=malformed(arguments))
    with pytest.raises(InvalidToolArgumentsError) as caught:
        generator.complete_tool_turn(request(), timeout=1)
    assert isinstance(caught.value, LLMGenerationError)
    assert str(caught.value) == "MODEL_PROVIDER_REJECTED"
    assert caught.value.diagnostic.arguments == arguments
    assert "unique keys" in caught.value.diagnostic.error
    assert len(client.calls) == 1


@pytest.mark.parametrize("bad_value", ["NaN", "1e999", "[" * 34 + "1" + "]" * 34])
@pytest.mark.parametrize("policy_first", [True, False])
def test_duplicate_keys_never_hide_other_value_policies_in_either_order(bad_value, policy_first):
    duplicate = '"repeated":{"k":1,"k":2}'
    policy = '"unsafe":' + bad_value
    raw = "{" + ",".join([policy, duplicate] if policy_first else [duplicate, policy]) + "}"
    generator, _ = model(response=malformed(raw))
    with pytest.raises(LLMGenerationError) as caught:
        generator.complete_tool_turn(request(), timeout=1)
    assert type(caught.value) is LLMGenerationError


@pytest.mark.parametrize(
    "raw",
    [
        '[{"k":1,"k":2}]',
        '{"k":1e999,"k":0}',
        '{"k":0,"k":1e999}',
        '{"k":NaN,"k":0}',
        '{"k":0,"k":NaN}',
        '{"k":' + "[" * 34 + "1" + "]" * 34 + ',"k":0}',
        '{"k":0,"k":' + "[" * 34 + "1" + "]" * 34 + "}",
    ],
)
def test_duplicate_policy_scan_retains_all_values_and_requires_top_level_object(raw):
    generator, _ = model(response=malformed(raw))
    with pytest.raises(LLMGenerationError) as caught:
        generator.complete_tool_turn(request(), timeout=1)
    assert type(caught.value) is LLMGenerationError


@pytest.mark.parametrize("depth,correctable", [(32, True), (33, False)])
def test_duplicate_classification_uses_original_object_depth_not_pair_container_depth(
    depth, correctable
):
    raw = '{"k":1,"k":2}'
    for _ in range(depth - 1):
        raw = '{"nested":' + raw + "}"
    generator, _ = model(response=malformed(raw))
    with pytest.raises(LLMGenerationError) as caught:
        generator.complete_tool_turn(request(), timeout=1)
    assert isinstance(caught.value, InvalidToolArgumentsError) is correctable
