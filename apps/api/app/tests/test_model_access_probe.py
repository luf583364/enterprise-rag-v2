"""Synthetic protocol replies must prove the capability the probe requested."""

import math
import base64
import sys
from io import BytesIO

import pytest
from PIL import Image

from app.domain.network_policy.targets import DestinationPolicy
from app.infrastructure.governed_http import ProviderRequestFailed
from app.infrastructure.llm.model_access_probe import ModelAccessProbe


class SyntheticTransport:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def request_json(self, policy, url, *, authorize, **kwargs):
        authorize()
        self.calls.append((url, kwargs))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def setup_probe(adapter, reply):
    provider = {"openai_compatible": "openai", "brave_search": "brave"}.get(adapter, adapter)
    connection = {
        "provider_key": provider,
        "adapter_id": adapter,
        "base_url": "https://provider.example.test/v1",
    }
    policy = DestinationPolicy(
        destination_id="synthetic",
        destination_revision=1,
        display_name="Synthetic",
        network_mode="connected",
        base_url=connection["base_url"],
    )
    transport = SyntheticTransport(reply)
    return ModelAccessProbe(transport), connection, policy, transport


def reply_with_content(adapter, content):
    return (
        {"message": {"content": content}}
        if adapter == "ollama"
        else {
            "choices": [{"message": {"content": content}}],
        }
    )


@pytest.mark.parametrize("adapter", ["glm", "ollama", "openai_compatible"])
def test_chat_probe_uses_fixed_synthetic_input_and_adapter_protocol(adapter):
    probe, connection, policy, transport = setup_probe(adapter, reply_with_content(adapter, "OK"))
    auth_calls = []
    probe.test(
        connection,
        policy,
        "synthetic-secret",
        "model-id",
        "answer",
        lambda: auth_calls.append(True),
    )
    url, request = transport.calls[0]
    assert url.endswith("/api/chat" if adapter == "ollama" else "/chat/completions")
    assert request["payload"]["messages"] == [{"role": "user", "content": "Reply OK."}]
    assert request["payload"]["model"] == "model-id"
    assert request["payload"]["stream"] is False
    assert request["headers"]["Authorization"] == "Bearer synthetic-secret"
    assert auth_calls == [True]
    if adapter == "ollama":
        assert request["payload"]["options"]["num_predict"] == 64
        assert request["payload"]["think"] is False
    else:
        assert request["payload"]["max_tokens"] == 64


@pytest.mark.parametrize("adapter", ["glm", "ollama", "openai_compatible"])
def test_structured_probe_requests_and_checks_fixed_json(adapter):
    probe, connection, policy, transport = setup_probe(
        adapter, reply_with_content(adapter, '{"ok":true}')
    )
    probe.test(connection, policy, None, "model-id", "query_understanding", lambda: None)
    payload = transport.calls[0][1]["payload"]
    assert payload["messages"][0]["content"] == 'Return JSON {"ok":true}.'
    assert (
        payload.get("format") == "json"
        if adapter == "ollama"
        else payload["response_format"] == {"type": "json_object"}
    )


@pytest.mark.parametrize(
    "content", [None, "", " ", [], "not json", "[]", '{"ok":false}', '{"other":"value"}']
)
def test_structured_probe_rejects_malformed_or_noncompliant_result(content):
    probe, connection, policy, _ = setup_probe("glm", reply_with_content("glm", content))
    with pytest.raises(ProviderRequestFailed):
        probe.test(connection, policy, None, "model-id", "query_understanding", lambda: None)


@pytest.mark.parametrize("adapter", ["ollama", "openai_compatible"])
def test_embedding_probe_checks_actual_numeric_vector_reply(adapter):
    reply = (
        {"embeddings": [[0.125, -0.5, 1]]}
        if adapter == "ollama"
        else {
            "data": [{"embedding": [0.125, -0.5, 1], "index": 0}],
        }
    )
    probe, connection, policy, transport = setup_probe(adapter, reply)
    probe.test(connection, policy, None, "embedding-model", "embedding", lambda: None)
    url, request = transport.calls[0]
    assert url.endswith("/api/embed" if adapter == "ollama" else "/embeddings")
    assert request["payload"] == {
        "model": "embedding-model",
        "input": ["Synthetic connection test."],
    }


@pytest.mark.parametrize("vector", [["not a number"], [True], [math.nan], [math.inf], [{}]])
def test_embedding_probe_rejects_non_numeric_or_non_finite_elements(vector):
    probe, connection, policy, _ = setup_probe(
        "openai_compatible", {"data": [{"embedding": vector}]}
    )
    with pytest.raises(ProviderRequestFailed):
        probe.test(connection, policy, None, "embedding-model", "embedding", lambda: None)


@pytest.mark.parametrize(
    "reply",
    [
        {"data": None},
        {"data": ["bad", {"embedding": [1]}]},
        {"data": [{"embedding": [1]}, {"embedding": [2]}]},
    ],
)
def test_embedding_probe_requires_exactly_one_valid_result_for_one_input(reply):
    probe, connection, policy, _ = setup_probe("openai_compatible", reply)
    with pytest.raises(ProviderRequestFailed):
        probe.test(connection, policy, None, "embedding-model", "embedding", lambda: None)


@pytest.mark.parametrize("purpose", ["document_rerank"])
def test_unimplemented_model_capability_never_calls_provider(purpose):
    probe, connection, policy, transport = setup_probe("glm", {})
    with pytest.raises(ProviderRequestFailed, match="MODEL_CAPABILITY_MISSING"):
        probe.test(connection, policy, None, "model-id", purpose, lambda: None)
    assert transport.calls == []


def test_search_probe_has_separate_token_fixed_query_and_no_model_payload():
    probe, connection, policy, transport = setup_probe(
        "brave_search",
        {
            "web": {
                "results": [
                    {"title": "Example", "url": "https://example.com", "description": "Synthetic"}
                ]
            },
        },
    )
    probe.test(connection, policy, "search-secret", None, None, lambda: None)
    url, request = transport.calls[0]
    assert url.endswith("/res/v1/web/search?q=example+domain&count=1")
    assert request["method"] == "GET"
    assert request["headers"] == {"X-Subscription-Token": "search-secret"}
    assert "payload" not in request


@pytest.mark.parametrize(
    "reply",
    [
        {"web": None},
        {"web": {"results": ["not a result"]}},
        {"web": {"results": [{"title": "Missing URL"}]}},
    ],
)
def test_search_probe_requires_valid_result_structure_and_sanitized_errors(reply):
    probe, connection, policy, _ = setup_probe("brave_search", reply)
    with pytest.raises(ProviderRequestFailed) as error:
        probe.test(connection, policy, "search-secret", None, None, lambda: None)
    assert str(error.value) == "MODEL_PROVIDER_REJECTED"


@pytest.mark.parametrize(
    "adapter,reply",
    [
        ("ollama", {"models": [{"name": "qwen3:8b"}, {"name": "qwen3:8b"}]}),
        ("openai_compatible", {"data": [{"id": "gpt-4.1"}, {"id": "gpt-4.1"}]}),
    ],
)
def test_discovery_uses_declared_protocol_and_deduplicates(adapter, reply):
    probe, connection, policy, transport = setup_probe(adapter, reply)
    names = probe.discover(connection, policy, "secret", lambda: None)
    assert len(names) == 1
    assert transport.calls[0][0].endswith("/api/tags" if adapter == "ollama" else "/models")
    assert transport.calls[0][1]["method"] == "GET"


@pytest.mark.parametrize(
    "rows",
    [None, [{}], [{"id": " "}], [{"id": "x\nheader"}], [{"id": "x" * 257}], [{"id": "x"}] * 1001],
)
def test_discovery_rejects_unbounded_or_malformed_catalog(rows):
    probe, connection, policy, _ = setup_probe("openai_compatible", {"data": rows})
    with pytest.raises(ProviderRequestFailed):
        probe.discover(connection, policy, "secret", lambda: None)


def test_unsupported_discovery_does_not_guess_endpoint():
    probe, connection, policy, transport = setup_probe("glm", {})
    assert probe.discover(connection, policy, "secret", lambda: None) is None
    assert transport.calls == []


def test_deepseek_discovery_reuses_the_governed_authenticated_models_endpoint():
    probe, connection, policy, transport = setup_probe("openai_compatible", {"data": [{"id": "deepseek-chat"}]})
    connection["provider_key"] = "deepseek"
    authorized = []
    assert probe.discover(connection, policy, "synthetic-key", lambda: authorized.append(True)) == ["deepseek-chat"]
    assert authorized == [True]
    url, request = transport.calls[0]
    assert url == connection["base_url"] + "/models"
    assert request["method"] == "GET"
    assert request["headers"] == {"Authorization": "Bearer synthetic-key"}


def test_transport_failure_remains_sanitized_and_is_not_success():
    probe, connection, policy, _ = setup_probe(
        "glm", ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
    )
    with pytest.raises(ProviderRequestFailed, match="MODEL_PROVIDER_TIMEOUT"):
        probe.test(connection, policy, "secret", "model-id", "answer", lambda: None)


def test_glm_ocr_probe_sends_only_fixed_public_png_and_checks_recognized_text():
    probe, connection, policy, transport = setup_probe("glm", {"md_results": "OCR TEST 123"})
    checked = []
    probe.test(
        connection, policy, "synthetic-secret", "configured-ocr", "ocr", lambda: checked.append(1)
    )
    url, request = transport.calls[0]
    assert url.endswith("/layout_parsing")
    assert request["payload"]["model"] == "configured-ocr"
    assert 30 < request["timeout"] <= 60
    assert request["payload"]["file"].startswith("data:image/png;base64,")
    with Image.open(BytesIO(base64.b64decode(request["payload"]["file"].split(",")[1]))) as image:
        assert image.size == (512, 128) and image.info == {}
    assert checked == [1, 1] and "messages" not in request["payload"]
    assert "synthetic-secret" not in str(request["payload"])


@pytest.mark.parametrize("adapter", ["ollama", "openai_compatible"])
def test_ocr_probe_does_not_infer_layout_protocol_from_chat_compatibility(adapter):
    probe, connection, policy, transport = setup_probe(adapter, {})
    with pytest.raises(ProviderRequestFailed, match="MODEL_CAPABILITY_MISSING"):
        probe.test(connection, policy, "synthetic-secret", "ocr", "ocr", lambda: None)
    assert transport.calls == []


@pytest.mark.parametrize(
    "reply", [{}, {"md_results": ""}, {"md_results": "unrelated"}, {"md_results": 42}]
)
def test_ocr_probe_requires_fixed_image_text_not_merely_http_success(reply):
    probe, connection, policy, _ = setup_probe("glm", reply)
    with pytest.raises(ProviderRequestFailed):
        probe.test(connection, policy, "synthetic-secret", "ocr", "ocr", lambda: None)


def test_ocr_probe_timeout_still_fails_without_retry():
    probe, connection, policy, transport = setup_probe("glm", ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT"))
    with pytest.raises(ProviderRequestFailed, match="MODEL_PROVIDER_TIMEOUT"):
        probe.test(connection, policy, "synthetic-secret", "ocr", "ocr", lambda: None)
    assert len(transport.calls) == 1


def test_ocr_probe_authority_denial_never_calls_provider():
    from app.domain.network_policy.errors import EgressPolicyDenied

    probe, connection, policy, transport = setup_probe("glm", {"md_results": "OCR TEST 123"})

    def denied():
        raise EgressPolicyDenied("network_permission_denied")

    with pytest.raises(EgressPolicyDenied):
        probe.test(connection, policy, "synthetic-secret", "ocr", "ocr", denied)
    assert not transport.calls


def test_missing_optional_ocr_dependency_does_not_break_chat_probe(monkeypatch):
    monkeypatch.setitem(sys.modules, "PIL", None)
    probe, connection, policy, transport = setup_probe("glm", reply_with_content("glm", "OK"))
    probe.test(connection, policy, "synthetic-secret", "chat", "answer", lambda: None)
    assert len(transport.calls) == 1
    with pytest.raises(ProviderRequestFailed, match="MODEL_CAPABILITY_MISSING"):
        probe.test(connection, policy, "synthetic-secret", "ocr", "ocr", lambda: None)
    assert len(transport.calls) == 1
