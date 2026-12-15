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
from app.infrastructure.llm.generator import _apply_chat_protocol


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


@pytest.mark.parametrize("purpose", ["answer", "query_understanding", "attachment_analysis"])
@pytest.mark.parametrize("model_id", ["glm-5.3", "glm-5.4"])
def test_glm_probe_uses_supported_thinking_without_changing_call_budget(purpose, model_id):
    probe, connection, policy, transport = setup_probe(
        "glm", reply_with_content("glm", '{"ok":true}')
    )
    original_request = transport.request_json

    def require_supported_protocol(*args, **kwargs):
        payload = kwargs["payload"]
        if payload.get("thinking") != {"type": "enabled"}:
            raise ProviderRequestFailed(http_status=400)
        assert payload["reasoning_effort"] == "low"
        assert payload["max_tokens"] == 64
        return original_request(*args, **kwargs)

    transport.request_json = require_supported_protocol
    probe.test(connection, policy, "synthetic-secret", model_id, purpose, lambda: None)
    assert len(transport.calls) == 1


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


@pytest.mark.parametrize("purpose", ["answer", "query_understanding", "attachment_analysis"])
def test_kimi_probe_preserves_small_budget_for_answer_instead_of_reasoning(purpose):
    probe, connection, policy, transport = setup_probe("openai_compatible", {})
    connection["provider_key"] = "moonshot"
    original_request = transport.request_json

    def reply_for_protocol(*args, **kwargs):
        payload = kwargs["payload"]
        transport.reply = reply_with_content(
            "openai_compatible",
            '{"ok":true}' if payload.get("thinking") == {"type": "disabled"} else "",
        )
        assert "temperature" not in payload
        return original_request(*args, **kwargs)

    transport.request_json = reply_for_protocol
    probe.test(connection, policy, "synthetic-secret", "kimi-k2.6", purpose, lambda: None)
    assert len(transport.calls) == 1
    assert transport.calls[0][1]["payload"]["max_tokens"] == 64


@pytest.mark.parametrize(
    "provider,model",
    [
        ("openai", "kimi-k2.6"),
        ("moonshot", "unknown"),
        ("moonshot", "kimi-k2.7-code"),
        ("moonshot", "kimi-k3"),
    ],
)
def test_kimi_protocol_does_not_infer_options_for_other_models(provider, model):
    payload = {"model": model, "max_tokens": 64, "temperature": 0}
    original = dict(payload)
    _apply_chat_protocol(payload, provider)
    assert payload == original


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
    with pytest.raises(ProviderRequestFailed, match="MODEL_PROBE_INVALID_JSON_REPLY"):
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
        ("openai_compatible", {"models": [{"id": "new-compatible-id"}]}),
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
    probe, connection, policy, transport = setup_probe("openai_compatible", {})
    connection["provider_key"] = "custom"
    connection["adapter_id"] = "jina_rerank"
    assert probe.discover(connection, policy, "secret", lambda: None) is None
    assert transport.calls == []


@pytest.mark.parametrize(
    "provider,adapter,model_id",
    [
        ("deepseek", "openai_compatible", "deepseek-chat"),
        ("glm", "glm", "future-glm-model"),
    ],
)
def test_discovery_reuses_the_governed_authenticated_models_endpoint(provider, adapter, model_id):
    probe, connection, policy, transport = setup_probe(adapter, {"data": [{"id": model_id}]})
    connection["provider_key"] = provider
    authorized = []
    entries = probe.discover(connection, policy, "synthetic-key", lambda: authorized.append(True))
    assert [(entry.model_id, entry.display_name, entry.account_listed) for entry in entries] == [
        (model_id, model_id, True)
    ]
    assert authorized == [True]
    url, request = transport.calls[0]
    assert url == connection["base_url"] + "/models"
    assert request["method"] == "GET"
    assert request["headers"] == {"Authorization": "Bearer synthetic-key"}


@pytest.mark.parametrize("label", [None, "", "  ", "DeepSeek-V4.1-Flash-1103"])
def test_discovery_keeps_provider_name_separate_from_callable_id(label):
    probe, connection, policy, _ = setup_probe(
        "openai_compatible", {"data": [{"id": "deepseek-flash", "name": label}]}
    )
    connection["provider_key"] = "deepseek"
    entry = probe.discover(connection, policy, "synthetic-key", lambda: None)[0]
    assert entry.model_id == "deepseek-flash"
    assert entry.display_name == ((label.strip() if label else "") or "deepseek-flash")
    assert entry.metadata.context_tokens == 1048576


def test_deepseek_discovery_prefers_live_declared_capacity_and_keeps_unknown_models_unknown():
    rows = [
        {
            "id": "deepseek-flash",
            "context_window": 800000,
            "max_output_tokens": 32000,
            "input_modalities": ["text"],
        },
        {"id": "deepseek-v4-pro"},
        {"id": "future-model"},
    ]
    probe, connection, policy, _ = setup_probe("openai_compatible", {"data": rows})
    connection["provider_key"] = "deepseek"
    flash, pro, unknown = probe.discover(connection, policy, "synthetic-key", lambda: None)
    assert flash.model_kind == pro.model_kind == "chat"
    assert flash.metadata.context_tokens == 800000 and flash.metadata.max_output_tokens == 32000
    assert flash.metadata.vision is False and pro.metadata.vision is False
    assert (
        flash.metadata.streaming is True
        and flash.metadata.structured_output is True
        and flash.metadata.tool_calls is True
    )
    assert (
        "/models" in flash.metadata_source_ref and "checked 2026-10-25" in flash.metadata_source_ref
    )
    assert unknown.metadata is None and unknown.model_kind is None


@pytest.mark.parametrize(
    "fields",
    [
        {"context_window": True},
        {"max_output_tokens": 0},
        {"max_output_tokens": -1},
        {"context_window": "1000000"},
        {"context_window": 1.5},
        {"context_window": 2**53},
        {"context_window": 100, "max_output_tokens": 200},
        {"input_modalities": "image"},
        {"input_modalities": []},
        {"input_modalities": ["unknown"]},
    ],
)
def test_deepseek_discovery_rejects_invalid_capability_metadata(fields):
    probe, connection, policy, _ = setup_probe(
        "openai_compatible", {"data": [{"id": "deepseek-flash", **fields}]}
    )
    connection["provider_key"] = "deepseek"
    with pytest.raises(ProviderRequestFailed):
        probe.discover(connection, policy, "synthetic-key", lambda: None)


def test_official_release_table_maps_ids_without_guessing_or_sending_secrets():
    from app.infrastructure.llm.cloud_model_metadata import DEEPSEEK_URL, deepseek_versions

    document = """| 模型 | deepseek-next | deepseek-flash(1) | deepseek-v4-pro |
| --- | --- | --- | --- |
| BASE URL | x | x | x |
| 模型版本 | DeepSeek-Next | DeepSeek-V4.1-Flash-1214 | DeepSeek-V4-Pro-0813 |""".encode()
    assert (
        deepseek_versions(document.replace(b"1214", b"future"))["deepseek-flash"]
        == "DeepSeek-V4.1-Flash-future"
    )
    assert not deepseek_versions(document.replace(b"deepseek-next", b"deepseek-flash"))
    _, connection, policy, _ = setup_probe("openai_compatible", {})
    connection.update(provider_key="deepseek", base_url="https://api.deepseek.com")
    policy = policy.model_copy(update={"base_url": connection["base_url"]})

    class Transport:
        def request_json(self, target, url, *, authorize, headers, **kwargs):
            authorize()
            assert url == "https://api.deepseek.com/models" and headers == {
                "Authorization": "Bearer synthetic"
            }
            return {
                "data": [
                    {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash"},
                    {"id": "deepseek-v4-pro", "model_version": "account-revision"},
                ]
            }

        def request_bytes(self, target, url, *, authorize, headers, **kwargs):
            authorize()
            target.check_url(url)
            assert (
                url == DEEPSEEK_URL
                and headers == {"Accept": "text/markdown"}
                and "payload" not in kwargs
            )
            return document

    probe = ModelAccessProbe(Transport(), cloud_catalog_metadata=True)
    flash, pro, public = probe.discover(connection, policy, "synthetic", lambda: None)
    assert (flash.model_id, flash.model_version, flash.version_source) == (
        "deepseek-flash",
        "DeepSeek-V4.1-Flash-1214",
        "deepseek_official",
    )
    assert pro.model_version == "account-revision" and pro.version_source == "account"
    assert public.model_id == "deepseek-next" and not public.account_listed and public.needs_review
    assert public.source == "official"


def test_future_gateway_version_and_unversioned_models_stay_separate():
    probe, connection, policy, _ = setup_probe(
        "openai_compatible",
        {
            "data": [
                {"id": "future-id", "version": "v7", "name": "New name", "display_name": None},
                {"id": "other", "version": {"internal": "unknown"}},
            ]
        },
    )
    connection["provider_key"] = "custom"
    probe.cloud_catalog_metadata = True
    entry, other = probe.discover(connection, policy, "synthetic", lambda: None)
    assert (entry.display_name, entry.model_version, entry.version_source) == (
        "New name",
        "v7",
        "account",
    )
    assert other.model_version is None and other.version_source is None


def test_documented_defaults_are_typed_candidates_not_verified_account_entitlements():
    from app.domain.model_access.catalog import builtin_catalog
    from app.domain.model_access.contracts import CatalogSnapshotV1

    snapshot = CatalogSnapshotV1.model_validate(builtin_catalog("deepseek"))
    flash, pro = snapshot.entries
    assert flash.metadata.vision is True and pro.metadata.vision is False
    assert flash.metadata.context_tokens == 1048576 and flash.metadata.max_output_tokens == 393216
    assert all(
        not entry.account_listed and entry.needs_review and entry.model_kind == "chat"
        for entry in snapshot.entries
    )
    assert "quick_start/pricing" in flash.metadata_source_ref


@pytest.mark.parametrize(
    "provider,reply,endpoint",
    [
        (
            "custom",
            {
                "models": {
                    "future": {
                        "display_name": "Future",
                        "contextWindow": 64000,
                        "maxOutputTokens": 8000,
                    }
                }
            },
            "/models",
        ),
        (
            "openrouter",
            {
                "data": [
                    {
                        "id": "future",
                        "name": "Future",
                        "context_length": 64000,
                        "top_provider": {"max_completion_tokens": 8000},
                    }
                ]
            },
            "/models/user",
        ),
        (
            "doubao",
            {
                "data": [
                    {
                        "id": "future",
                        "name": "Future",
                        "domain": "VLM",
                        "max_output_tokens": 0,
                        "features": {
                            "tools": {"function_calling": False},
                            "structured_outputs": {"json_object": True},
                        },
                        "token_limits": {"context_window": 64000, "max_output_token_length": 8000},
                    }
                ]
            },
            "/models",
        ),
    ],
)
def test_discovery_uses_new_ids_and_capacity_from_the_connected_gateway(provider, reply, endpoint):
    probe, connection, policy, transport = setup_probe("openai_compatible", reply)
    connection["provider_key"] = provider
    probe.cloud_catalog_metadata = True
    (entry,) = probe.discover(connection, policy, "key", lambda: None)
    assert len(transport.calls) == 1
    assert (entry.model_id, entry.display_name, entry.needs_review) == ("future", "Future", False)
    assert entry.metadata.context_tokens == 64000 and entry.metadata.max_output_tokens == 8000
    assert entry.metadata_source_ref == transport.calls[0][0] == connection["base_url"] + endpoint
    if provider == "doubao":
        assert (
            entry.model_kind == "chat"
            and entry.metadata.tool_calls is False
            and entry.metadata.structured_output
        )


@pytest.mark.parametrize(
    "enabled,documentation_available", [(True, True), (True, False), (False, False)]
)
def test_glm_public_limits_prioritize_official_docs_and_keep_account_ids_on_failure(
    enabled, documentation_available
):
    from app.infrastructure.llm.glm_catalog_documentation import OVERVIEW_URL

    _, connection, policy, _ = setup_probe("glm", {})
    connection["base_url"] = "https://open.bigmodel.cn/api/paas/v4"
    policy = policy.model_copy(update={"base_url": connection["base_url"]})
    urls = []

    class Transport:
        def request_bytes(self, target, url, *, authorize, headers, **kwargs):
            authorize()
            target.check_url(url)
            urls.append(url)
            assert url == OVERVIEW_URL and headers == {"Accept": "text/markdown"}
            if not documentation_available:
                raise ProviderRequestFailed()
            return (
                "| 模型 | 特点 | 上下文 | 最大输出 |\n"
                "| [Future-X](/cn/guide/models/text/future-x.md) | text | 64K | 8K |\n"
                "| [GLM-Next](/cn/guide/models/text/glm-next.md) | text | 128K | 8K |"
            ).encode()

        def request_json(self, target, url, *, authorize, **kwargs):
            authorize()
            target.check_url(url)
            urls.append(url)
            if url == connection["base_url"] + "/models":
                assert kwargs["headers"] == {"Authorization": "Bearer synthetic-key"}
                return {"data": [{"id": "future-x"}, {"id": "no-metadata"}]}
            assert "headers" not in kwargs and "payload" not in kwargs
            if not documentation_available:
                raise ProviderRequestFailed()
            return {
                "id": "zhipuai",
                "models": {
                    "future-x": {
                        "id": "future-x",
                        "type": "chat",
                        "modalities": {"input": ["text"], "output": ["text"]},
                        "limit": {"context": 90000, "output": 12000},
                        "capabilities": {"tools": {"supported": False}},
                    }
                },
            }

    probe = ModelAccessProbe(Transport(), cloud_catalog_metadata=enabled)
    entry, missing, *public = probe.discover(connection, policy, "synthetic-key", lambda: None)
    assert len(urls) == (3 if enabled else 1)
    assert entry.account_listed and missing.account_listed and missing.needs_review
    if documentation_available:
        assert (
            len(public) == 1 and public[0].model_id == "glm-next" and not public[0].account_listed
        )
        assert entry.metadata.context_tokens == 64000 and entry.metadata.max_output_tokens == 8000
        assert entry.metadata.tool_calls is False and OVERVIEW_URL in entry.metadata_source_ref
    else:
        assert not public and entry.documentation_unavailable == enabled
        assert entry.metadata is None and entry.needs_review


@pytest.mark.parametrize("label", [42, ["name"], "x" * 121, "name\nsecret", "name\x7f"])
def test_discovery_rejects_invalid_provider_names(label):
    probe, connection, policy, _ = setup_probe(
        "openai_compatible", {"data": [{"id": "deepseek-flash", "name": label}]}
    )
    with pytest.raises(ProviderRequestFailed):
        probe.discover(connection, policy, "synthetic-key", lambda: None)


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
    probe, connection, policy, transport = setup_probe(
        "glm", ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
    )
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
