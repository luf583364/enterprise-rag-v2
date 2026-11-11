"""Publishing affects new requests; in-flight snapshots retain their own model."""

import pytest

from app.application.model_access.model_access_runtime import (
    ModelAccessRuntime,
    PurposeModelUnavailable,
)
from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessScope
from app.tests.test_model_access_api import (
    PREFIX,
    SCHEMA,
    SECRET,
    _ok,
    _publish,
    _ready,
    _saved_test,
    _write_back,
    harness as shared_harness,
)

harness = shared_harness


def test_new_publication_preserves_in_flight_model_and_secret(harness):
    h = harness
    first = _ready(h)
    _ok(_publish(h, first))
    runtime = ModelAccessRuntime(h.store, h.scope, tuple(h.service.destinations.values()))
    pinned = runtime.freeze()
    old_connection, old_model, _ = pinned.model_binding("answer", "cloud")
    update = _write_back(first)
    update["connections"][0]["models"][0]["model_id"] = "new-synthetic-model"
    update["connections"][0]["credential"] = {"action": "replace", "value": "replacement-test-key"}
    second = _ok(h.client.put(PREFIX + "/draft", json=update))
    _ok(
        h.client.post(
            PREFIX + "/connection-tests",
            json={
                **_saved_test(second),
                "model_id": second["models"][0]["model_id"],
            },
        )
    )
    _ok(
        h.client.post(
            PREFIX + "/releases",
            json={
                **SCHEMA,
                "expected_draft_revision": second["revision"],
                "expected_activation_revision": 1,
                "change_reason": "Synthetic replacement",
            },
        )
    )
    fresh = runtime.freeze()
    new_connection, new_model, _ = fresh.model_binding("answer", "cloud")
    assert pinned.release.release_id != fresh.release.release_id
    assert old_model.model_id == "synthetic-model"
    assert new_model.model_id == "new-synthetic-model"
    assert runtime.secret(pinned, old_connection) == SECRET
    assert runtime.secret(fresh, new_connection) == "replacement-test-key"
    # A model-only change does not move content to another recipient.
    assert runtime.recipients(pinned, "cloud")[1] == runtime.recipients(fresh, "cloud")[1]


def test_disabled_connection_denies_already_pinned_secret_and_recipients(harness):
    h = harness
    draft = _ready(h)
    _ok(_publish(h, draft))
    runtime = ModelAccessRuntime(h.store, h.scope, tuple(h.service.destinations.values()))
    snapshot = runtime.freeze()
    connection, _, _ = snapshot.model_binding("answer", "cloud")
    _ok(
        h.client.post(
            PREFIX + f"/connections/{connection.connection_id}/disable",
            json={
                **SCHEMA,
                "expected_activation_revision": 1,
                "reason": "Synthetic emergency disable",
            },
        )
    )
    with pytest.raises(PurposeModelUnavailable):
        runtime.secret(snapshot, connection)
    with pytest.raises(PurposeModelUnavailable):
        runtime.recipients(snapshot, "cloud")


def test_missing_scope_mode_or_purpose_never_uses_another_binding(harness):
    h = harness
    draft = _ready(h)
    _ok(_publish(h, draft))
    runtime = ModelAccessRuntime(h.store, h.scope, tuple(h.service.destinations.values()))
    snapshot = runtime.freeze()
    for purpose, method in (("answer", "intranet"), ("query_understanding", "cloud")):
        with pytest.raises(PurposeModelUnavailable):
            snapshot.model_binding(purpose, method)
    with pytest.raises(PurposeModelUnavailable):
        snapshot.policy_bindings("web_search")
    other = ModelAccessRuntime(h.store, ModelAccessScope(h.scope.workspace_id, "other-profile"), ())
    with pytest.raises(PurposeModelUnavailable):
        other.freeze()


def test_answer_model_selection_changes_only_the_answer_binding(harness):
    h = harness
    draft = _ready(h)
    _ok(_publish(h, draft))
    snapshot = ModelAccessRuntime(h.store, h.scope, tuple(h.service.destinations.values())).freeze()
    default = snapshot.release.models[0]
    default = default.model_copy(
        update={"capabilities": default.capabilities.model_copy(update={"structured_output": True})}
    )
    connection = snapshot.release.connections[0].model_copy(
        update={
            "connection_id": "alternate-connection",
            "destination_id": "alternate-destination",
            "provider_key": "deepseek",
        }
    )
    alternate = default.model_copy(
        update={
            "model_entry_id": "alternate-answer",
            "model_id": "alternate-model",
            "connection_id": connection.connection_id,
        }
    )
    other_purposes = ("attachment_analysis", "query_rewrite")
    bindings = snapshot.release.purpose_bindings
    snapshot = snapshot.__class__(
        release=snapshot.release.model_copy(
            update={
                "models": (default, *snapshot.release.models[1:], alternate),
                "connections": (*snapshot.release.connections, connection),
                "purpose_bindings": bindings
                + tuple(
                    bindings[0].model_copy(update={"purpose_id": purpose})
                    for purpose in other_purposes
                ),
            }
        ),
        activation_revision=snapshot.activation_revision,
        credential_refs=snapshot.credential_refs,
        credential_revisions=snapshot.credential_revisions,
    )

    _, selected, answer_binding = snapshot.model_binding(
        "answer", "cloud", alternate.model_entry_id
    )
    assert selected.model_id == "alternate-model"
    assert answer_binding.model_entry_id == alternate.model_entry_id
    assert snapshot.model_binding("answer", "cloud")[1].model_id == "synthetic-model"
    for purpose in other_purposes:
        assert snapshot.model_binding(purpose, "cloud", alternate.model_entry_id)[1] == default
    with pytest.raises(PurposeModelUnavailable):
        snapshot.model_binding("embedding", "cloud", alternate.model_entry_id)
    projected = {
        item.purpose: item.model_entry_id
        for item in snapshot.policy_bindings("cloud", alternate.model_entry_id)
    }
    assert projected == {
        "answer": alternate.model_entry_id,
        **dict.fromkeys(other_purposes, default.model_entry_id),
    }
