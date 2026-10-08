from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.query_routing.goal_registry import GoalRegistry


REGISTRY_YAML = """
schema_version: goal-registry.v1
registry_version: 2026-07-20.1
goals:
  - goal_type: knowledge.question_answer
    domain: knowledge
    allowed_evidence_kinds: [governed_document]
    required_evidence_kinds: [governed_document]
    blocking_slot_types: []
  - goal_type: business.order.lookup
    domain: business
    allowed_evidence_kinds: [business_record]
    required_evidence_kinds: [business_record]
    blocking_slot_types: [business_identifier]
"""


def _write(tmp_path: Path, content: str = REGISTRY_YAML) -> Path:
    path = tmp_path / "goal_registry.yaml"
    path.write_text(content, encoding="utf-8")
    return path


def test_registry_has_stable_version_hash_and_lookup(tmp_path: Path) -> None:
    path = _write(tmp_path)

    first = GoalRegistry.from_yaml(path)
    second = GoalRegistry.from_yaml(path)

    assert first.schema_version == "goal-registry.v1"
    assert first.registry_version == "2026-07-20.1"
    assert first.registry_hash == second.registry_hash
    assert len(first.registry_hash) == 64
    assert first.require("business.order.lookup").domain == "business"


def test_registry_hash_changes_when_governed_semantics_change(tmp_path: Path) -> None:
    first = GoalRegistry.from_yaml(_write(tmp_path))
    payload = first.model_dump(mode="json")
    payload["goals"][1]["blocking_slot_types"] = ["order_number"]
    changed = GoalRegistry.model_validate(payload)

    assert changed.registry_hash != first.registry_hash


def test_registry_rejects_duplicate_goal_types(tmp_path: Path) -> None:
    duplicate = (
        REGISTRY_YAML
        + """
  - goal_type: business.order.lookup
    domain: business
    allowed_evidence_kinds: [business_record]
    required_evidence_kinds: [business_record]
    blocking_slot_types: []
"""
    )

    with pytest.raises(ValidationError, match="goal types must be unique"):
        GoalRegistry.from_yaml(_write(tmp_path, duplicate))


def test_registry_rejects_unknown_fields_and_invalid_evidence_kind(tmp_path: Path) -> None:
    unknown_field = REGISTRY_YAML.replace(
        "    blocking_slot_types: []",
        "    blocking_slot_types: []\n    tool_name: knowledge_search",
        1,
    )
    invalid_kind = REGISTRY_YAML.replace("governed_document", "raw_database_row")

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        GoalRegistry.from_yaml(_write(tmp_path, unknown_field))
    with pytest.raises(ValidationError):
        GoalRegistry.from_yaml(_write(tmp_path, invalid_kind))


def test_required_evidence_must_be_allowed_and_lists_must_be_unique(tmp_path: Path) -> None:
    not_allowed = REGISTRY_YAML.replace(
        "required_evidence_kinds: [governed_document]",
        "required_evidence_kinds: [business_record]",
        1,
    )
    duplicate_allowed = REGISTRY_YAML.replace(
        "allowed_evidence_kinds: [governed_document]",
        "allowed_evidence_kinds: [governed_document, governed_document]",
        1,
    )

    with pytest.raises(ValidationError, match="required evidence kinds must be allowed"):
        GoalRegistry.from_yaml(_write(tmp_path, not_allowed))
    with pytest.raises(ValidationError, match="allowed evidence kinds must be unique"):
        GoalRegistry.from_yaml(_write(tmp_path, duplicate_allowed))


def test_registry_fails_closed_for_missing_file_and_unknown_goal(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        GoalRegistry.from_yaml(tmp_path / "missing.yaml")

    registry = GoalRegistry.from_yaml(_write(tmp_path))
    with pytest.raises(KeyError, match="unregistered goal type"):
        registry.require("future.unimplemented.goal")


def test_committed_registry_contains_only_owner_approved_current_goals() -> None:
    registry_path = Path(__file__).resolve().parents[2] / "config" / "goal_registry.example.yaml"

    registry = GoalRegistry.from_yaml(registry_path)

    assert {definition.goal_type for definition in registry.goals} == {
        "knowledge.question_answer",
        "web.search",
        "knowledge.attachment_full_text_analysis",
        "knowledge.attachment_targeted_question",
        "business.order.lookup",
        "business.descriptive_analysis",
        "business.comparison",
        "conversation.social_reply",
        "conversation.history_recall",
        "delivery.report_request",
    }
    report_goal = registry.require("delivery.report_request")
    assert report_goal.domain == "business"
    assert report_goal.allowed_evidence_kinds == ()
    assert report_goal.required_evidence_kinds == ()
    web_goal = registry.require("web.search")
    assert web_goal.domain == "knowledge"
    assert web_goal.allowed_evidence_kinds == ("public_web",)
    assert web_goal.required_evidence_kinds == ("public_web",)


@pytest.mark.parametrize(
    "change",
    [
        {"goal_type": "knowledge.question_answer"},
        {"structured_file_evidence_kinds": ("business_record",)},
        {"required_evidence_kinds": ()},
        {"allowed_evidence_kinds": ("business_record",)},
    ],
)
def test_record_source_profile_cannot_define_unapproved_substitutions(change) -> None:
    from app.domain.query_routing.goal_registry import GoalDefinition

    payload = {
        "goal_type": "business.order.lookup",
        "domain": "business",
        "allowed_evidence_kinds": ("business_record", "governed_document"),
        "required_evidence_kinds": ("business_record",),
        "structured_file_evidence_kinds": ("governed_document",),
    }
    with pytest.raises(ValidationError, match="approved record source profile"):
        GoalDefinition.model_validate({**payload, **change})


def test_committed_attachment_goal_is_semantic_and_requires_temporary_attachment_evidence() -> None:
    registry_path = Path(__file__).resolve().parents[2] / "config" / "goal_registry.example.yaml"

    goal = GoalRegistry.from_yaml(registry_path).require("knowledge.attachment_full_text_analysis")

    assert goal.domain == "knowledge"
    assert goal.allowed_evidence_kinds == ("temporary_attachment",)
    assert goal.required_evidence_kinds == ("temporary_attachment",)
    assert goal.blocking_slot_types == ()


def test_committed_targeted_attachment_goal_is_semantic_and_requires_temporary_attachment_evidence() -> (
    None
):
    registry_path = Path(__file__).resolve().parents[2] / "config" / "goal_registry.example.yaml"

    goal = GoalRegistry.from_yaml(registry_path).require("knowledge.attachment_targeted_question")

    assert goal.domain == "knowledge"
    assert goal.allowed_evidence_kinds == ("temporary_attachment",)
    assert goal.required_evidence_kinds == ("temporary_attachment",)
    assert goal.blocking_slot_types == ()
    assert set(goal.model_dump()) == {
        "goal_type",
        "domain",
        "allowed_evidence_kinds",
        "required_evidence_kinds",
        "structured_file_evidence_kinds",
        "blocking_slot_types",
    }
