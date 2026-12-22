"""Public configuration rejects forged authority and never exposes write secrets."""

import pytest
from pydantic import TypeAdapter, ValidationError

from app.domain.model_access.catalog import PROVIDERS, builtin_catalog, provider_for
from app.domain.model_access.contracts import (
    CatalogRefreshRequestV1,
    ConnectionInputV1,
    ConnectionTestRequestV1,
    ConnectionWriteV1,
    CredentialInputV1,
    MetadataProvenanceWriteV1,
    ModelAccessDraftWriteV1,
    ModelCapabilitiesV1,
    PurposeBindingWriteV1,
    ReleaseRequestV1,
    SearchServiceWriteV1,
)

CONNECTION = {
    "display_name": "Test model",
    "provider_key": "openai",
    "adapter_id": "openai_compatible",
    "service_kind": "model",
    "base_url": "https://models.example.test/v1",
    "destination_id": "destination-1",
    "destination_revision": 1,
}


@pytest.mark.parametrize(
    "provider_key",
    ["deepseek", "qwen", "doubao", "moonshot", "minimax", "siliconflow", "gemini", "openrouter"],
)
def test_compatible_provider_directory_preserves_candidates_without_account_entitlements(
    provider_key,
):
    provider = provider_for(provider_key)
    assert provider in PROVIDERS
    assert provider.adapter_ids == ("openai_compatible",)
    assert provider.catalog_discovery == (
        "unsupported" if provider_key in {"qwen", "minimax"} else "authenticated"
    )
    entries = builtin_catalog(provider_key)["entries"]
    if provider_key == "deepseek":
        assert {entry["model_id"] for entry in entries} == {"deepseek-flash", "deepseek-v4-pro"}
        assert all(
            entry["source"] == "builtin" and entry["needs_review"] and not entry["account_listed"]
            for entry in entries
        )
    elif provider_key == "moonshot":
        assert [entry["model_id"] for entry in entries] == ["kimi-k2.6"]
        assert entries[0]["metadata"]["context_tokens"] == 262144
        assert "max_output_tokens" not in entries[0]["metadata"]
        assert (
            entries[0]["source"] == "builtin"
            and entries[0]["needs_review"]
            and not entries[0]["account_listed"]
        )
    else:
        assert entries == []


def test_glm_candidates_are_not_account_permissions_or_verified_capabilities():
    entries = builtin_catalog("glm")["entries"]
    assert {"glm-5.1", "glm-4.7", "glm-4.5-flash"} <= {entry["model_id"] for entry in entries}
    assert provider_for("glm").catalog_discovery == "authenticated"
    assert all(entry["source"] == "builtin" and entry["needs_review"] for entry in entries)
    assert all(not entry["account_listed"] for entry in entries)
    glm51 = next(entry for entry in entries if entry["model_id"] == "glm-5.1")
    assert glm51["metadata"] == {"context_tokens": 200_000, "max_output_tokens": 128_000}
    glm54 = next(entry for entry in entries if entry["model_id"] == "glm-5.4")
    assert glm54["model_kind"] == "chat"
    assert glm54["metadata"] == {
        "context_tokens": 1_000_000,
        "max_output_tokens": 128_000,
        "vision": True,
        "streaming": True,
        "structured_output": True,
        "tool_calls": True,
    }
    assert all(
        "streaming" not in (entry.get("metadata") or {}) for entry in entries if entry != glm54
    )


def test_public_provider_catalog_hides_the_retired_search_prototype():
    assert all("brave_search" not in provider.adapter_ids for provider in PROVIDERS)
    assert provider_for("brave").adapter_ids == ("brave_search",)
    assert provider_for("bing").adapter_ids == ("bing_browser",)
    assert provider_for("so").adapter_ids == ("so_browser",)


def test_credentials_are_discriminated_write_only_and_not_in_representations():
    adapter = TypeAdapter(CredentialInputV1)
    secret = "synthetic-contract-secret"
    credential = adapter.validate_python({"action": "replace", "value": secret})
    assert credential.value.get_secret_value() == secret
    assert secret not in repr(credential)
    assert secret not in adapter.dump_json(credential).decode()
    for invalid in [
        {"action": "retain", "value": secret},
        {"action": "remove", "value": secret},
        {"action": "replace", "value": ""},
        {"action": "replace", "value": "  "},
        {"action": "replace", "value": "**********"},
        {"action": "replace", "value": "[redacted]"},
        {"action": "replace", "value": "value\r\ninjected:header"},
    ]:
        with pytest.raises(ValidationError):
            adapter.validate_python(invalid)


@pytest.mark.parametrize("request_type", [ConnectionTestRequestV1, CatalogRefreshRequestV1])
def test_saved_unsaved_and_edited_credential_inputs_are_exclusive(request_type):
    base = {"schema_version": "model-access.v1"}
    valid = [
        {"connection_id": "connection-1", "connection_revision": 1},
        {"connection_input": CONNECTION, "credential": {"action": "remove"}},
        {
            "connection_input": CONNECTION,
            "credential": {"action": "retain"},
            "credential_connection_id": "connection-1",
        },
    ]
    for value in valid:
        request = request_type.model_validate({**base, **value})
        assert request_type.model_validate_json(request.model_dump_json()) == request
    invalid = [
        {},
        {"connection_id": "connection-1"},
        {"connection_input": CONNECTION, "credential": {"action": "retain"}},
        {**valid[0], "connection_input": CONNECTION},
        {**valid[0], "credential_connection_id": "connection-1"},
        {**valid[1], "credential_connection_id": "connection-1"},
        {**valid[1], "connection_revision": 1},
        {**valid[0], "prompt": "arbitrary business input"},
    ]
    for value in invalid:
        with pytest.raises(ValidationError):
            request_type.model_validate({**base, **value})


@pytest.mark.parametrize(
    "url",
    [
        "ftp://models.example.test",
        "https://key@models.example.test/v1",
        "https://models.example.test/?key=secret",
        "https://models.example.test/#secret",
        "https://models.example.test:99999",
        "https://models.example.test\n",
    ],
)
def test_base_url_cannot_carry_hidden_credentials_or_non_http_protocol(url):
    with pytest.raises(ValidationError):
        ConnectionInputV1.model_validate({**CONNECTION, "base_url": url})


def test_write_contract_cannot_claim_server_identity_metadata_or_revision():
    with pytest.raises(ValidationError):
        ConnectionInputV1.model_validate({**CONNECTION, "workspace_id": "other-workspace"})
    with pytest.raises(ValidationError):
        MetadataProvenanceWriteV1.model_validate({"source": "official", "confirmed_by": "admin"})
    with pytest.raises(ValidationError):
        PurposeBindingWriteV1.model_validate(
            {
                "purpose_id": "answer",
                "network_mode": "connected",
                "model_entry_id": "model-1",
                "timeout_seconds": 30,
                "model_revision": 1,
            }
        )
    with pytest.raises(ValidationError):
        ConnectionWriteV1.model_validate({"input": CONNECTION, "credential": {"action": "retain"}})


def test_configuration_is_immutable_bounded_and_requires_version_and_revision():
    draft = ModelAccessDraftWriteV1.model_validate(
        {
            "schema_version": "model-access.v1",
            "expected_revision": 0,
            "connections": [{"input": CONNECTION, "credential": {"action": "remove"}}],
            "purpose_bindings": [],
        }
    )
    assert isinstance(draft.connections, tuple)
    with pytest.raises(ValidationError):
        draft.connections[0].input.display_name = "overwrite"
    with pytest.raises(ValidationError):
        ModelAccessDraftWriteV1.model_validate(
            {
                **draft.model_dump(),
                "connections": list(draft.connections) * 101,
            }
        )
    for patch in [{"schema_version": "model-access.v2"}, {"expected_revision": True}]:
        with pytest.raises(ValidationError):
            ModelAccessDraftWriteV1.model_validate({**draft.model_dump(), **patch})
    with pytest.raises(ValidationError):
        ReleaseRequestV1.model_validate(
            {
                "schema_version": "model-access.v1",
                "expected_draft_revision": 0,
                "expected_activation_revision": 0,
                "change_reason": "initial release",
            }
        )


@pytest.mark.parametrize(
    "capability",
    [
        {"context_tokens": 0},
        {"embedding_dimensions": -1},
        {"max_output_tokens": True},
        {"streaming": "true"},
        {"vision": 1},
    ],
)
def test_unknown_capability_remains_unknown_and_declared_values_are_typed(capability):
    assert ModelCapabilitiesV1().streaming is None
    with pytest.raises(ValidationError):
        ModelCapabilitiesV1.model_validate(capability)


def test_search_has_separate_connection_and_hard_download_limits():
    search = SearchServiceWriteV1(connection_id="search-1", adapter_id="brave_search")
    assert search.max_results == 5
    assert search.max_total_bytes == 5 * 1024 * 1024
    with pytest.raises(ValidationError):
        SearchServiceWriteV1.model_validate({**search.model_dump(), "max_page_bytes": 1048577})
    with pytest.raises(ValidationError):
        PurposeBindingWriteV1.model_validate(
            {
                "purpose_id": "web_search",
                "network_mode": "connected",
                "model_entry_id": "search-1",
                "timeout_seconds": 10,
            }
        )
