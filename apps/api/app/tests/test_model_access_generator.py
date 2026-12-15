"""The published adapter preserves prompts, budgets, streaming and authority."""

import json
from datetime import UTC, datetime
from threading import Event

import pytest

from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionRequest,
)
from app.domain.model_access.contracts import ConnectionDraftV1, ModelEntryV1, PurposeBindingV1
from app.domain.network_policy.targets import DestinationDenied, DestinationPolicy
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.retrieval.evidence import EvidencePack
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed
from app.infrastructure.llm.generator import LLMGenerationError
from app.infrastructure.llm.model_access_generator import PublishedModelGenerator
from app.tests.test_governed_http import synthetic_server

NOW = datetime(2026, 9, 14, tzinfo=UTC)
EVIDENCE = EvidencePack(query="synthetic")


@pytest.mark.parametrize("method", ["generate", "stream_generate", "complete"])
@pytest.mark.parametrize("deny_at", [1, 2])
def test_policy_denial_preserves_identity_before_secret_and_at_transport(method, deny_at):
    calls, secrets = [], []
    refusal = EgressPolicyDenied("source_revoked")

    def authorize(prompt):
        calls.append(prompt)
        if len(calls) == deny_at:
            raise refusal

    client = FakeClient({})
    model = adapter(client=client, authorize=authorize, secret=lambda: secrets.append(1) or "test")
    with pytest.raises(EgressPolicyDenied) as result:
        if method == "complete":
            model.complete(AttachmentSemanticCompletionRequest("proposal_map", "Prompt", 64, 1000))
        elif method == "stream_generate":
            list(model.stream_generate("Prompt", EVIDENCE))
        else:
            model.generate("Prompt", EVIDENCE)
    assert result.value is refusal
    assert len(calls) == deny_at
    assert len(secrets) == deny_at - 1
    assert client.calls == []


class FakeClient:
    def __init__(self, responses):
        self.responses, self.calls, self.closed = responses, [], False

    def request_json(self, policy, url, **kwargs):
        kwargs["authorize"]()
        self.calls.append((url, kwargs))
        if isinstance(self.responses, Exception):
            raise self.responses
        return self.responses

    def stream_json(self, policy, url, **kwargs):
        kwargs["authorize"]()
        self.calls.append((url, kwargs))
        try:
            for response in self.responses:
                if isinstance(response, Exception):
                    raise response
                yield response
        finally:
            self.closed = True


@pytest.mark.parametrize(
    "operation,binding_cap",
    [
        ("verification_reduce", 2048),
        ("verification_repair", 2048),
        ("verification_reduce", 8192),
        ("proposal_map", 2048),
        ("verification_reduce", 300),
    ],
)
def test_pro_attachment_verification_keeps_published_limits_without_forced_thinking(
    operation, binding_cap
):
    client = FakeClient(
        {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": "{}",
                        "reasoning_content": "must not be returned",
                    },
                }
            ]
        }
    )
    model = adapter(
        "openai_compatible",
        client=client,
        purpose="attachment_analysis",
        model_id="deepseek-v4-pro",
        provider_key="deepseek",
        model_output_cap=8000,
        binding_output_cap=binding_cap,
    )
    _, published_output, published_timeout_ms = model.verification_limits()
    assert published_timeout_ms == 60_000
    request_output = 512 if operation == "proposal_map" else published_output
    assert (
        model.complete(AttachmentSemanticCompletionRequest(operation, "JSON", request_output, 1000))
        == "{}"
    )
    wire = client.calls[0][1]["payload"]
    assert wire["thinking"] == {"type": "disabled"}
    assert wire["max_tokens"] == min(request_output, binding_cap)
    assert "reasoning_content" not in wire["messages"][0]


def test_attachment_batch_cap_reaches_transport_with_same_published_binding():
    from app.application.analysis.attachment_semantic_entailment_verifier import (
        AttachmentSemanticEntailmentVerifier,
    )
    from app.application.analysis.attachment_verification_alignment import minimum_response
    from app.tests.test_attachment_semantic_entailment_verifier import _claim

    class AlignmentClient(FakeClient):
        def request_json(self, policy, url, **kwargs):
            prompt = kwargs["payload"]["messages"][0]["content"]
            data = json.loads(
                prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
            )
            self.responses = {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": minimum_response(data["review_units"], "fact")},
                    }
                ]
            }
            return super().request_json(policy, url, **kwargs)

    client = AlignmentClient({})
    model = adapter(
        "openai_compatible",
        client=client,
        purpose="attachment_analysis",
        model_id="deepseek-flash",
        provider_key="deepseek",
        model_output_cap=8000,
        binding_output_cap=6000,
    )
    verifier = AttachmentSemanticEntailmentVerifier(
        model, max_input_tokens=None, max_output_tokens=None, max_duration_ms=None
    )
    source, claim = _claim()
    assert verifier.verify(claim, source.evidence).outcome == "supported"
    wire = client.calls[0][1]["payload"]
    assert 0 < wire["max_tokens"] < 6000
    assert wire["thinking"] == {"type": "disabled"}


def adapter(
    adapter_id="glm",
    *,
    client=None,
    streaming=True,
    purpose="answer",
    destination=None,
    authorize=lambda _: None,
    secret=lambda: "synthetic-secret",
    model_id="configured-model",
    provider_key=None,
    model_output_cap=1000,
    binding_output_cap=300,
):
    destination = destination or DestinationPolicy(
        destination_id="destination-1",
        destination_revision=1,
        display_name="Synthetic",
        network_mode="connected",
        base_url="https://provider.example.test/v1",
    )
    connection = ConnectionDraftV1(
        connection_id="connection-1",
        revision=1,
        display_name="Synthetic",
        provider_key=provider_key
        or ("openai" if adapter_id == "openai_compatible" else adapter_id),
        adapter_id=adapter_id,
        service_kind="model",
        base_url=destination.base_url,
        destination_id=destination.destination_id,
        destination_revision=destination.destination_revision,
        credential_configured=True,
        credential_source="encrypted",
        state="ready",
        updated_at=NOW,
    )
    model = ModelEntryV1(
        model_entry_id="model-1",
        revision=2,
        connection_id=connection.connection_id,
        model_id=model_id,
        display_name="Published model",
        model_kind="chat",
        capabilities={
            "context_tokens": 16000,
            "max_output_tokens": model_output_cap,
            "streaming": streaming,
            "structured_output": True,
        },
        metadata_provenance={"source": "admin_confirmed", "confirmed_at": NOW},
        catalog_presence="manual",
        validation_state="ready",
    )
    binding = PurposeBindingV1(
        purpose_id=purpose,
        network_mode="connected",
        model_entry_id=model.model_entry_id,
        model_revision=model.revision,
        timeout_seconds=60,
        max_output_tokens=binding_output_cap,
    )
    return PublishedModelGenerator(
        connection, model, binding, destination, secret=secret, authorize=authorize, client=client
    )


def full_reply(adapter_id="glm", text="Synthetic answer", reason="stop"):
    if adapter_id == "ollama":
        return {
            "message": {"content": text},
            "done": True,
            "done_reason": reason,
            "prompt_eval_count": 20,
            "eval_count": 10,
        }
    return {
        "choices": [{"message": {"content": text}, "finish_reason": reason}],
        "usage": {"prompt_tokens": 20, "completion_tokens": 10},
    }


@pytest.mark.parametrize("model_id", ["deepseek-flash", "deepseek-v4-pro"])
@pytest.mark.parametrize("method", ["complete", "generate"])
def test_deepseek_structured_calls_reserve_small_budget_for_json(model_id, method):
    client = FakeClient(full_reply(text='{"ok":true}'))
    model = adapter(
        "openai_compatible",
        client=client,
        provider_key="deepseek",
        model_id=model_id,
        purpose="attachment_analysis",
    )
    if method == "complete":
        model.complete(AttachmentSemanticCompletionRequest("proposal_map", "Return JSON", 64, 1000))
    else:
        model.generate("Return JSON", EVIDENCE, max_tokens=64)
    payload = client.calls[0][1]["payload"]
    assert payload["thinking"] == {"type": "disabled"}
    assert payload["max_tokens"] == 64
    assert payload["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize(
    "provider,model_id,purpose",
    [
        ("deepseek", "deepseek-flash", "answer"),
        ("deepseek", "unknown", "attachment_analysis"),
        ("openai", "deepseek-flash", "attachment_analysis"),
    ],
)
def test_deepseek_structured_protocol_does_not_change_other_calls(provider, model_id, purpose):
    client = FakeClient(full_reply(text='{"ok":true}'))
    model = adapter(
        "openai_compatible",
        client=client,
        provider_key=provider,
        model_id=model_id,
        purpose=purpose,
    )
    model.generate("Return JSON", EVIDENCE, max_tokens=64)
    assert "thinking" not in client.calls[0][1]["payload"]


@pytest.mark.parametrize(
    "text,reason,code",
    [
        ("", "length", "MODEL_OUTPUT_TRUNCATED"),
        ("   ", "length", "MODEL_OUTPUT_TRUNCATED"),
        ("   ", "stop", "MODEL_STREAM_INCOMPLETE"),
    ],
)
def test_empty_structured_response_preserves_provider_finish_reason(text, reason, code):
    model = adapter(
        client=FakeClient(full_reply(text=text, reason=reason)), purpose="attachment_analysis"
    )
    with pytest.raises(LLMGenerationError, match=code):
        model.complete(AttachmentSemanticCompletionRequest("proposal_map", "Return JSON", 64, 1000))


@pytest.mark.parametrize("model_id", ["glm-5.4", "glm-5.3", "glm-5.2", "glm-5.1", "future-model"])
@pytest.mark.parametrize("method", ["generate", "stream_generate", "complete"])
def test_model_protocol_is_shared_across_calls_without_changing_budget(model_id, method):
    response = full_reply(text='{"ok":true}')
    if method == "stream_generate":
        response = [
            {"choices": [{"delta": {"reasoning_content": "private reasoning"}}]},
            {"choices": [{"delta": {"content": '{"ok":true}'}, "finish_reason": "stop"}]},
        ]
    client = FakeClient(response)
    model = adapter(client=client, model_id=model_id)
    if method == "complete":
        result = model.complete(
            AttachmentSemanticCompletionRequest("proposal_map", "Prompt", 64, 1000)
        )
    elif method == "stream_generate":
        result = "".join(model.stream_generate("Prompt", EVIDENCE, max_tokens=64))
    else:
        result = model.generate("Prompt", EVIDENCE, max_tokens=64)
    assert result == '{"ok":true}'
    payload = client.calls[0][1]["payload"]
    assert payload["max_tokens"] == 64
    thinking_only = model_id in {"glm-5.3", "glm-5.4"}
    if model_id == "future-model":
        assert "thinking" not in payload
    else:
        assert payload["thinking"] == {"type": "enabled" if thinking_only else "disabled"}
    assert payload.get("reasoning_effort") == ("low" if thinking_only else None)
    assert len(client.calls) == 1


@pytest.mark.parametrize("provider", ["glm", "ollama", "openai_compatible"])
def test_full_prompt_and_minimum_published_and_call_budget_reach_provider(provider):
    client = FakeClient(full_reply(provider))
    seen, secrets = [], []
    model = adapter(
        provider,
        client=client,
        authorize=seen.append,
        secret=lambda: secrets.append(True) or "synthetic-secret",
    )
    prompt = "Important beginning\n" + "interior evidence " * 500 + "\nImportant ending"
    usage = {}
    assert model.generate(prompt, EVIDENCE, max_tokens=128, usage_sink=usage) == "Synthetic answer"
    payload = client.calls[0][1]["payload"]
    assert payload["messages"][0]["content"] == prompt
    assert seen == [prompt, prompt]
    assert secrets == [True]
    assert payload["model"] == "configured-model"
    assert (
        payload["options"]["num_predict"] == 128
        if provider == "ollama"
        else payload["max_tokens"] == 128
    )
    assert usage["prompt_tokens"] == 20 and usage["completion_tokens"] == 10
    assert usage["model"] == "configured-model" and usage["streaming"] is False


@pytest.mark.parametrize("method", ["generate", "stream_generate", "complete"])
def test_kimi_answer_and_structured_paths_share_compatible_parameters(method):
    response = full_reply(text='{"ok":true}')
    if method == "stream_generate":
        response = [{"choices": [{"delta": {"content": '{"ok":true}'}, "finish_reason": "stop"}]}]
    client = FakeClient(response)
    model = adapter(
        "openai_compatible", client=client, model_id="kimi-k2.6", provider_key="moonshot"
    )
    if method == "complete":
        result = model.complete(
            AttachmentSemanticCompletionRequest("proposal_map", "Prompt", 64, 1000)
        )
    elif method == "stream_generate":
        result = "".join(model.stream_generate("Prompt", EVIDENCE, max_tokens=64))
    else:
        result = model.generate("Prompt", EVIDENCE, max_tokens=64)
    assert result == '{"ok":true}'
    payload = client.calls[0][1]["payload"]
    assert payload["thinking"] == {"type": "disabled"}
    assert "temperature" not in payload
    assert payload["max_tokens"] == 64
    assert len(client.calls) == 1


def test_kimi_tool_turn_keeps_full_scope_and_budget_after_worker_sampling_options():
    from app.tests.test_office_model_broker import model, reply, request

    seen = []
    response = reply(tool=False)
    response["model"] = "kimi-k2.6"
    generator, client = model(
        adapter_id="openai_compatible",
        provider_key="moonshot",
        model_id="kimi-k2.6",
        response=response,
        authorize=seen.append,
    )
    value = {**request(), "model": "kimi-k2.6", "temperature": 0.0}
    generator.complete_tool_turn(value, timeout=1)
    payload = client.calls[0][1]["payload"]
    assert payload["thinking"] == {"type": "disabled"} and "temperature" not in payload
    assert payload["max_tokens"] == value["max_tokens"] == 128
    assert payload["messages"] == value["messages"] and payload["tools"] == value["tools"]
    assert len(seen) == 2 and seen[0] == seen[1]
    assert len(client.calls) == 1


@pytest.mark.parametrize("provider", ["glm", "ollama", "openai_compatible"])
@pytest.mark.parametrize(
    "purpose", ["knowledge_analysis", "attachment_analysis", "query_understanding"]
)
def test_structured_calls_do_not_inherit_provider_sampling_defaults(provider, purpose):
    client = FakeClient(full_reply(provider, text='{"claims":[]}'))
    model = adapter(provider, client=client, purpose=purpose)
    model.complete(AttachmentSemanticCompletionRequest("proposal_map", "Prompt", 64, 1000))
    payload = client.calls[0][1]["payload"]
    sampling = payload["options"] if provider == "ollama" else payload
    assert sampling["temperature"] == 0
    assert payload["messages"][0]["content"] == "Prompt"


@pytest.mark.parametrize("limit,expected", [(None, 300), (5000, 300), (1, 1)])
def test_output_budget_never_uses_the_legacy_256_token_floor(limit, expected):
    client = FakeClient(full_reply())
    adapter(client=client).generate("Synthetic", EVIDENCE, max_tokens=limit)
    assert client.calls[0][1]["payload"]["max_tokens"] == expected


def test_context_overflow_rejects_whole_prompt_before_secret_or_http():
    client, secrets = FakeClient(full_reply()), []
    model = adapter(client=client, secret=lambda: secrets.append(True) or "secret")
    with pytest.raises(LLMGenerationError, match="MODEL_INPUT_TOO_LARGE"):
        model.generate("x" * 100000, EVIDENCE)
    assert client.calls == [] and secrets == []


def test_missing_capability_and_invalid_bound_cannot_make_a_call():
    client = FakeClient(full_reply())
    model = adapter(client=client)
    model._model = model._model.model_copy(
        update={
            "capabilities": model._model.capabilities.model_copy(update={"context_tokens": None})
        }
    )
    with pytest.raises(LLMGenerationError, match="MODEL_CAPABILITY_MISSING"):
        model.generate("Prompt", EVIDENCE)
    for invalid in [0, -1, True]:
        with pytest.raises(LLMGenerationError, match="MODEL_CONFIG_INVALID"):
            adapter(client=client).generate("Prompt", EVIDENCE, max_tokens=invalid)
    assert client.calls == []


def test_revoked_authority_never_reads_a_credential_or_falls_back():
    client, secrets = FakeClient(full_reply()), []

    def deny(_):
        raise DestinationDenied()

    with pytest.raises(DestinationDenied):
        adapter(client=client, authorize=deny, secret=lambda: secrets.append(True)).generate(
            "Prompt", EVIDENCE
        )
    assert secrets == [] and client.calls == []


def test_analysis_completion_uses_same_full_prompt_json_and_tighter_deadline():
    client = FakeClient(full_reply(text='{"verified":true}'))
    model = adapter(client=client, purpose="attachment_analysis")
    request = AttachmentSemanticCompletionRequest(
        "proposal_map", "Read all this evidence", 64, 1500
    )
    assert model.complete(request) == '{"verified":true}'
    payload = client.calls[0][1]["payload"]
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["messages"][0]["content"] == request.prompt
    assert payload["max_tokens"] == 64 and 0 < client.calls[0][1]["timeout"] <= 1.5


@pytest.mark.parametrize("text", ["not JSON", "[]"])
def test_analysis_completion_returns_raw_text_for_strategy_owned_validation_and_repair(text):
    model = adapter(client=FakeClient(full_reply(text=text)), purpose="attachment_analysis")

    assert (
        model.complete(AttachmentSemanticCompletionRequest("proposal_map", "Prompt", 64, 1000))
        == text
    )


def test_analysis_completion_still_rejects_provider_truncation():
    model = adapter(
        client=FakeClient(full_reply(text='{"partial":true}', reason="length")),
        purpose="attachment_analysis",
    )

    with pytest.raises(LLMGenerationError, match="MODEL_OUTPUT_TRUNCATED"):
        model.complete(AttachmentSemanticCompletionRequest("proposal_map", "Prompt", 64, 1000))


def test_ordinary_structured_generation_still_rejects_malformed_json():
    model = adapter(client=FakeClient(full_reply(text="not JSON")), purpose="attachment_analysis")

    with pytest.raises(LLMGenerationError, match="MODEL_PROVIDER_REJECTED"):
        model.generate("Prompt", EVIDENCE)


def test_no_stream_capability_is_an_explicit_single_full_text_fallback():
    client, usage = FakeClient(full_reply()), {}
    result = list(
        adapter(client=client, streaming=False).stream_generate(
            "Prompt", EVIDENCE, usage_sink=usage
        )
    )
    assert result == ["Synthetic answer"]
    assert usage["stream_degradation"] == "provider_streaming_unavailable"
    assert client.calls[0][1]["payload"]["stream"] is False


@pytest.mark.parametrize("provider", ["glm", "ollama", "openai_compatible"])
def test_stream_deltas_usage_and_completion_are_validated(provider):
    if provider == "ollama":
        responses = [
            {"message": {"content": "A"}, "done": False},
            {"message": {"content": "B"}, "done": True, "done_reason": "stop", "eval_count": 2},
        ]
    else:
        responses = [
            {"choices": [{"delta": {"content": "A"}, "finish_reason": None}]},
            {"choices": [{"delta": {"content": "B"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"completion_tokens": 2}},
        ]
    client, usage = FakeClient(responses), {}
    assert list(
        adapter(provider, client=client).stream_generate("Prompt", EVIDENCE, usage_sink=usage)
    ) == ["A", "B"]
    assert usage["streaming"] is True and usage["completion_tokens"] == 2
    assert client.closed


def test_partial_stream_failure_never_retries_or_duplicates_already_emitted_text():
    client = FakeClient(
        [
            {"choices": [{"delta": {"content": "partial"}, "finish_reason": None}]},
            ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT"),
        ]
    )
    stream = adapter(client=client).stream_generate("Prompt", EVIDENCE)
    assert next(stream) == "partial"
    with pytest.raises(LLMGenerationError, match="MODEL_PROVIDER_TIMEOUT"):
        next(stream)
    assert len(client.calls) == 1 and client.closed


def test_stream_without_terminal_frame_is_incomplete_and_consumer_close_releases_transport():
    client = FakeClient([{"choices": [{"delta": {"content": "partial"}, "finish_reason": None}]}])
    stream = adapter(client=client).stream_generate("Prompt", EVIDENCE)
    assert next(stream) == "partial"
    with pytest.raises(LLMGenerationError, match="MODEL_STREAM_INCOMPLETE"):
        next(stream)
    client = FakeClient([{"choices": [{"delta": {"content": "partial"}, "finish_reason": None}]}])
    stream = adapter(client=client).stream_generate("Prompt", EVIDENCE)
    next(stream)
    stream.close()
    assert client.closed


def test_upstream_errors_and_usage_cannot_echo_untrusted_error_text():
    client = FakeClient({"error": {"message": "secret-body"}})
    with pytest.raises(LLMGenerationError) as error:
        adapter(client=client).generate("Prompt", EVIDENCE)
    assert str(error.value) == "MODEL_PROVIDER_REJECTED"
    usage = {}
    adapter(client=FakeClient(full_reply(reason={"secret": "value"}))).generate(
        "Prompt", EVIDENCE, usage_sink=usage
    )
    assert usage["finish_reason"] == "unknown" and "secret" not in str(usage)


def test_real_sse_socket_yields_first_delta_before_provider_finishes():
    continue_stream = Event()

    def respond(sock, stopped):
        first = {"choices": [{"delta": {"content": "first"}, "finish_reason": None}]}
        sock.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
        )
        sock.sendall(b"data: " + json.dumps(first).encode() + b"\n\n")
        if continue_stream.wait(1):
            final = {"choices": [{"delta": {"content": "last"}, "finish_reason": "stop"}]}
            sock.sendall(b"data: " + json.dumps(final).encode() + b"\n\ndata: [DONE]\n\n")

    with synthetic_server(respond) as (destination, _):
        stream = adapter(destination=destination, client=GovernedHttpClient()).stream_generate(
            "Synthetic prompt", EVIDENCE
        )
        try:
            assert next(stream) == "first"
            assert not continue_stream.is_set()
            continue_stream.set()
            assert list(stream) == ["last"]
        finally:
            continue_stream.set()
            stream.close()
