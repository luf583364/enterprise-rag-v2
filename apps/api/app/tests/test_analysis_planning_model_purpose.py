"""Planning uses the existing published model boundary without answer inheritance."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import get_args

import pytest
from pydantic import TypeAdapter, ValidationError

from app.application.model_access.model_access_runtime import (
    PublishedModelSnapshot,
    PurposeModelUnavailable,
)
from app.application.model_access.model_purpose_requirements import (
    required_model_publication_purposes,
    required_model_purposes,
)
from app.core.app_config import AppConfig
from app.domain.model_access.contracts import (
    ModelAccessDraftV1,
    ModelAccessDraftWriteV1,
    ModelAccessReleaseV1,
    PurposeBindingV1,
    PurposeId,
)

NOW = datetime(2026, 10, 21, tzinfo=UTC)


def snapshot(*, planning=False, structured=True):
    connection = {
        "connection_id": "connection",
        "revision": 1,
        "display_name": "Synthetic provider",
        "provider_key": "glm",
        "adapter_id": "glm",
        "service_kind": "model",
        "base_url": "https://provider.example.test/v1",
        "destination_id": "destination",
        "destination_revision": 1,
        "credential_configured": False,
        "credential_source": "none",
        "state": "ready",
        "updated_at": NOW,
    }
    model = {
        "model_entry_id": "default",
        "revision": 1,
        "connection_id": "connection",
        "model_id": "synthetic-model",
        "display_name": "Synthetic model",
        "model_kind": "chat",
        "capabilities": {
            "context_tokens": 4096,
            "max_output_tokens": 512,
            "structured_output": structured,
        },
        "metadata_provenance": {"source": "admin_confirmed", "confirmed_at": NOW},
        "catalog_presence": "manual",
        "validation_state": "ready",
    }
    bindings = [
        PurposeBindingV1(
            purpose_id="answer",
            network_mode="connected",
            model_entry_id="default",
            model_revision=1,
            timeout_seconds=15,
        )
    ]
    if planning:
        bindings.append(
            PurposeBindingV1.model_validate(
                {
                    **bindings[0].model_dump(),
                    "purpose_id": "analysis_planning",
                }
            )
        )
    release = ModelAccessReleaseV1(
        release_id="published",
        created_at=NOW,
        created_by="owner",
        source_draft_revision=1,
        connections=(connection,),
        models=(model, {**model, "model_entry_id": "alternate"}),
        purpose_bindings=tuple(bindings),
        change_reason="Synthetic release",
    )
    return PublishedModelSnapshot(release, 1, ())


def test_planning_is_a_distinct_published_purpose():
    assert TypeAdapter(PurposeId).validate_python("analysis_planning") == "analysis_planning"
    bound = snapshot(planning=True)
    assert bound.model_binding("analysis_planning", "cloud")[2].purpose_id == "analysis_planning"


@pytest.mark.parametrize(
    "contract", [ModelAccessDraftWriteV1, ModelAccessDraftV1, ModelAccessReleaseV1]
)
def test_every_purpose_can_have_two_modes_without_relaxing_the_capacity(contract):
    assert "analysis_planning" in get_args(PurposeId)
    base = snapshot().release.model_dump()
    bindings = [
        {**base["purpose_bindings"][0], "purpose_id": purpose, "network_mode": mode}
        for purpose in get_args(PurposeId)
        for mode in ("connected", "intranet")
    ]
    assert len(bindings) == 30
    if contract is ModelAccessDraftWriteV1:
        value = {
            "schema_version": "model-access.v1",
            "expected_revision": 0,
            "connections": [],
            "purpose_bindings": [
                {
                    key: val
                    for key, val in binding.items()
                    if key not in {"model_revision", "required_capabilities"}
                }
                for binding in bindings
            ],
        }
    elif contract is ModelAccessDraftV1:
        value = {
            "draft_id": "draft",
            "revision": 1,
            "connections": base["connections"],
            "models": base["models"],
            "purpose_bindings": bindings,
            "validation_state": "ready",
            "updated_at": NOW,
        }
    else:
        value = {**base, "purpose_bindings": bindings}
    result = contract.model_validate(value)
    assert len(result.purpose_bindings) == len(bindings)
    with pytest.raises(ValidationError):
        contract.model_validate(
            {
                **value,
                "purpose_bindings": [*value["purpose_bindings"], value["purpose_bindings"][0]],
            }
        )


def test_old_release_without_planning_keeps_answer_and_does_not_fallback():
    old = snapshot()
    assert ModelAccessReleaseV1.model_validate_json(old.release.model_dump_json()) == old.release
    assert old.model_binding("answer", "cloud")[1].model_entry_id == "default"
    assert tuple(item.purpose for item in old.policy_bindings("cloud")) == ("answer",)
    with pytest.raises(PurposeModelUnavailable):
        old.model_binding("analysis_planning", "cloud", "alternate")
    with pytest.raises(PurposeModelUnavailable):
        old.model_binding("document_topics", "cloud")


def test_document_topics_has_separate_binding_and_no_chat_recipient():
    old = snapshot(planning=True)
    payload = old.release.model_dump()
    topic = dict(
        payload["purpose_bindings"][-1], purpose_id="document_topics", model_entry_id="alternate"
    )
    payload["purpose_bindings"] = (*payload["purpose_bindings"], topic)
    bound = PublishedModelSnapshot(ModelAccessReleaseV1.model_validate(payload), 1, ())
    assert bound.model_binding("document_topics", "cloud")[1].model_entry_id == "alternate"
    assert "document_topics" not in {b.purpose for b in bound.policy_bindings("cloud")}
    assert "document_topics" in {
        b.purpose for b in bound.policy_bindings("cloud", include_document_topics=True)
    }


def test_answer_selection_and_other_mode_cannot_change_the_planning_binding():
    bound = snapshot(planning=True)
    before = bound.release.model_dump_json()
    assert bound.model_binding("answer", "cloud", "alternate")[1].model_entry_id == "alternate"
    assert (
        bound.model_binding("analysis_planning", "cloud", "alternate")[1].model_entry_id
        == "default"
    )
    assert {
        item.purpose: item.model_entry_id for item in bound.policy_bindings("cloud", "alternate")
    } == {
        "answer": "alternate",
        "analysis_planning": "default",
    }
    with pytest.raises(PurposeModelUnavailable):
        bound.model_binding("analysis_planning", "intranet")
    assert bound.release.model_dump_json() == before


@pytest.mark.parametrize("structured", [False, None])
def test_planning_requires_structured_output_even_if_answer_accepts_the_model(structured):
    bound = snapshot(planning=True, structured=structured)
    assert bound.model_binding("answer", "cloud")[1].model_entry_id == "default"
    with pytest.raises(PurposeModelUnavailable):
        bound.model_binding("analysis_planning", "cloud")


@pytest.mark.parametrize("change", ["missing_model", "wrong_revision", "wrong_kind"])
def test_planning_keeps_exact_published_model_validation(change):
    bound = snapshot(planning=True)
    release = bound.release
    if change == "wrong_kind":
        release = release.model_copy(
            update={
                "models": tuple(
                    item.model_copy(update={"model_kind": "embedding"}) for item in release.models
                )
            }
        )
    else:
        field, value = (
            ("model_entry_id", "missing") if change == "missing_model" else ("model_revision", 2)
        )
        release = release.model_copy(
            update={
                "purpose_bindings": (
                    release.purpose_bindings[0],
                    release.purpose_bindings[1].model_copy(update={field: value}),
                )
            }
        )
    with pytest.raises(PurposeModelUnavailable):
        replace(bound, release=release).model_binding("analysis_planning", "cloud")


def test_planning_remains_optional_for_existing_chat_and_publication_requirements():
    flags = SimpleNamespace(
        **dict.fromkeys(
            (
                "query_understanding_brain_v1",
                "knowledge_semantic_analysis_v1",
                "chat_attachment_full_text_analysis_v1",
                "conversation_title_generation_v1",
                "knowledge_base_release_pipeline",
                "knowledge_base_profile_autodraft",
                "table_facts",
                "chat_attachments_v1",
                "knowledge_base_semantic_routing_v1",
            ),
            False,
        ),
        dynamic_analysis_execution_v1=True,
    )
    settings = SimpleNamespace(flags=flags)
    for operation in ("chat", "publication"):
        assert "analysis_planning" not in required_model_purposes(
            settings, AppConfig(), operation=operation
        )
    assert "analysis_planning" not in required_model_publication_purposes(settings, AppConfig())
