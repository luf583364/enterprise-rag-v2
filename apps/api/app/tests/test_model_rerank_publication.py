"""Publication requires the dedicated rerank protocol, metadata and probe."""

import pytest

from app.tests.test_model_access_api import (
    PREFIX,
    SCHEMA,
    _new_draft,
    _ok,
    _publish,
    _saved_test,
    _write_back,
    harness as shared_harness,
)

harness = shared_harness


def draft_with_rerank(h, *, adapter="jina_rerank", context_tokens=8192):
    payload = _new_draft()
    connection = payload["connections"][0]
    connection["input"].update(provider_key="custom", adapter_id=adapter)
    connection["models"][0].update(
        model_kind="rerank",
        capabilities={
            "context_tokens": context_tokens,
        },
    )
    draft = _ok(h.client.put(PREFIX + "/draft", json=payload))
    update = _write_back(draft)
    update["connections"][0]["input"] = connection["input"]
    update["purpose_bindings"][0].update(purpose_id="document_rerank")
    update["purpose_bindings"][0].pop("max_output_tokens")
    return _ok(h.client.put(PREFIX + "/draft", json=update))


@pytest.mark.parametrize(
    "condition", ["ready", "untested", "wrong_probe", "wrong_adapter", "no_budget"]
)
def test_rerank_publication_gate(harness, condition):
    h = harness
    # This isolated release tests the optional rerank binding independently of answer.
    h.service.required_purposes = ("document_rerank",)
    draft = draft_with_rerank(
        h,
        adapter="openai_compatible" if condition == "wrong_adapter" else "jina_rerank",
        context_tokens=None if condition == "no_budget" else 8192,
    )
    if condition != "untested":
        probe = _saved_test(draft)
        probe["purpose_id"] = "answer" if condition == "wrong_probe" else "document_rerank"
        assert _ok(h.client.post(PREFIX + "/connection-tests", json=probe))["status"] == "passed"
    validation = _ok(
        h.client.post(
            PREFIX + "/draft/validate",
            json={
                **SCHEMA,
                "expected_revision": draft["revision"],
            },
        )
    )
    publication = _publish(h, draft)
    if condition == "ready":
        assert validation["status"] == "ready"
        _ok(publication)
        assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"]
    else:
        assert validation["status"] == "validation_failed"
        assert publication.status_code == 422
        assert _ok(h.client.get(PREFIX + "/state"))["active_release_id"] is None
