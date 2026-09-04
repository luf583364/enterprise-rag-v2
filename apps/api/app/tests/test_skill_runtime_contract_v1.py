from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.skill_runtime.catalog import (
    AuthorizedSkillSnapshotV1,
    SkillCatalogEntryV1,
    SkillCatalogReleaseV1,
)
from app.domain.skill_runtime.manifest import (
    SkillBudgetCeilingV1,
    SkillManifestV1,
    validate_skill_manifest_payload,
)
from app.domain.skill_runtime.selection import (
    GoalSkillSelectionV1,
    SkillSelectionCandidateV1,
    SkillSelectionValidationError,
    validate_skill_selection_candidate,
)


def _ref(artifact_id: str, schema: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash="a" * 64,
    )


def _manifest(*, skill_id: str = "knowledge.answer-policy", **overrides: object) -> SkillManifestV1:
    values: dict[str, object] = {
        "skill_id": skill_id,
        "revision": 1,
        "skill_version": "1.0.0",
        "origin": "builtin",
        "display_name": "知识问答",
        "safe_description": "在已授权知识库中检索并回答问题。",
        "owning_layer": "execution",
        "effect_class": "E0_READ_ONLY",
        "supported_goal_types": ("knowledge_answer",),
        "required_functional_permission_ids": ("knowledge.query.execute",),
        "required_execution_capability_ids": ("knowledge_search",),
        "required_source_capability_ids": ("knowledge_text_search",),
        "tool_contract_refs": (_ref("tool-contract-knowledge", "tool-contract.v1"),),
        "input_schema_ref": _ref("skill-input-knowledge", "skill-input.v1"),
        "output_schema_ref": _ref("skill-output-knowledge", "skill-output.v1"),
        "plan_template_ref": _ref("skill-plan-knowledge", "skill-plan-template.v1"),
        "budget_ceiling": SkillBudgetCeilingV1(max_calls=1, max_elapsed_ms=10_000),
        "created_at": datetime(2026, 9, 1, 9, 0, tzinfo=UTC),
    }
    values.update(overrides)
    return SkillManifestV1.build(**values)


def _catalog(*, manifest: SkillManifestV1 | None = None) -> SkillCatalogReleaseV1:
    manifest = manifest or _manifest()
    entry = SkillCatalogEntryV1.from_manifest(
        manifest,
        required_input_names=("question",),
    )
    return SkillCatalogReleaseV1.build(
        catalog_release_id="skill-catalog-1",
        revision=1,
        application_release_id="app-release-1",
        policy_snapshot_version="policy-1",
        entries=(entry,),
        created_at=datetime(2026, 9, 1, 9, 1, tzinfo=UTC),
    )


def _snapshot(*, catalog: SkillCatalogReleaseV1 | None = None) -> AuthorizedSkillSnapshotV1:
    catalog = catalog or _catalog()
    return AuthorizedSkillSnapshotV1.build(
        snapshot_id="skill-snapshot-1",
        request_id="request-1",
        trace_id="request-1",
        route_plan_id="route-plan-1",
        route_plan_revision=1,
        route_plan_hash="b" * 64,
        scope_grant_id="scope-grant-1",
        scope_grant_hash="c" * 64,
        catalog=catalog,
        capability_registry_version="capability-registry-1",
        summaries=(catalog.entries[0].to_authorized_summary(),),
        captured_at=datetime(2026, 9, 1, 9, 2, tzinfo=UTC),
        expires_at=datetime(2026, 9, 1, 9, 7, tzinfo=UTC),
    )


def _candidate(*, snapshot: AuthorizedSkillSnapshotV1 | None = None) -> SkillSelectionCandidateV1:
    snapshot = snapshot or _snapshot()
    return SkillSelectionCandidateV1.build(
        candidate_id="skill-candidate-1",
        request_id=snapshot.request_id,
        trace_id=snapshot.trace_id,
        authorized_skill_snapshot_id=snapshot.snapshot_id,
        authorized_skill_snapshot_hash=snapshot.content_hash,
        disposition="selected",
        goal_skill_selections=(
            GoalSkillSelectionV1(
                goal_id="knowledge_answer",
                skill_pin=snapshot.skills[0].skill_pin,
            ),
        ),
        unresolved_input_names=(),
        confidence=0.9,
    )


def test_skill_manifest_is_frozen_strict_and_e0_execution_only() -> None:
    manifest = _manifest()

    with pytest.raises(ValidationError):
        manifest.skill_id = "knowledge.changed"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        manifest.supported_goal_types.append("other")  # type: ignore[attr-defined]
    with pytest.raises(ValidationError):
        _manifest(effect_class="E1_REVERSIBLE_USER_WRITE")
    with pytest.raises(ValidationError):
        _manifest(owning_layer="delivery")
    with pytest.raises(ValidationError):
        _manifest(skill_id="knowledge")
    with pytest.raises(ValidationError):
        _manifest(skill_version="latest")

    payload = manifest.model_dump(mode="json")
    payload["tool_name"] = "knowledge_search"
    with pytest.raises(ValidationError):
        SkillManifestV1.model_validate(payload)


def test_skill_manifest_revalidates_raw_payload_and_rejects_forbidden_fields() -> None:
    payload = _manifest().model_dump(mode="json")
    payload["proposed_bindings"] = {"tool-name": "knowledge_search"}

    with pytest.raises(ValueError, match="FORBIDDEN_SKILL_DEFINITION_FIELD"):
        validate_skill_manifest_payload(payload)


@pytest.mark.parametrize(
    "field_name",
    ("sql", "tool_name", "scope-grant-id", "resource_id", "retry", "parallelism"),
)
def test_manifest_forbidden_field_scan_is_deep_and_normalizes_field_names(field_name: str) -> None:
    payload = _manifest().model_dump(mode="json")
    payload["nested"] = {field_name: "untrusted"}

    with pytest.raises(ValueError, match="FORBIDDEN_SKILL_DEFINITION_FIELD"):
        validate_skill_manifest_payload(payload)


def test_catalog_is_exact_ordered_and_hash_protected() -> None:
    catalog = _catalog()
    assert catalog.entries[0].skill_pin == _manifest().to_pin()

    with pytest.raises(ValidationError, match="unique skill ids"):
        SkillCatalogReleaseV1.build(
            catalog_release_id="skill-catalog-1",
            revision=1,
            application_release_id="app-release-1",
            policy_snapshot_version="policy-1",
            entries=(catalog.entries[0], catalog.entries[0]),
            created_at=datetime(2026, 9, 1, 9, 1, tzinfo=UTC),
        )

    tampered = catalog.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        SkillCatalogReleaseV1.model_validate(tampered)


def test_snapshot_is_safe_and_candidate_must_stay_inside_it() -> None:
    snapshot = _snapshot()
    model_view_payload = snapshot.to_model_view().model_dump(mode="json")
    assert "route_plan_id" not in model_view_payload
    assert "scope_grant_id" not in model_view_payload
    assert "required_functional_permission_ids" not in model_view_payload["skills"][0]
    assert "required_execution_capability_ids" not in model_view_payload["skills"][0]

    validation_now = snapshot.captured_at + timedelta(seconds=1)
    accepted = validate_skill_selection_candidate(
        _candidate(snapshot=snapshot), snapshot, now=validation_now
    )
    assert accepted.decision == "accepted"
    assert accepted.validation_stage == "catalog_snapshot_closure"
    assert accepted.validated_at == validation_now
    assert accepted.accepted_goal_skill_selections[0].skill_pin == snapshot.skills[0].skill_pin

    raw = _candidate(snapshot=snapshot).model_dump(mode="json")
    raw["max_calls"] = 99
    with pytest.raises(SkillSelectionValidationError, match="FORBIDDEN_SKILL_SELECTION_FIELD"):
        validate_skill_selection_candidate(raw, snapshot, now=snapshot.captured_at)

    other_pin = snapshot.skills[0].skill_pin.model_copy(update={"skill_id": "business.lookup"})
    escaped = SkillSelectionCandidateV1.build(
        candidate_id="skill-candidate-escaped",
        request_id=snapshot.request_id,
        trace_id=snapshot.trace_id,
        authorized_skill_snapshot_id=snapshot.snapshot_id,
        authorized_skill_snapshot_hash=snapshot.content_hash,
        disposition="selected",
        goal_skill_selections=(
            GoalSkillSelectionV1(goal_id="knowledge_answer", skill_pin=other_pin),
        ),
        unresolved_input_names=(),
        confidence=0.9,
    )
    with pytest.raises(SkillSelectionValidationError, match="SKILL_NOT_IN_AUTHORIZED_SNAPSHOT"):
        validate_skill_selection_candidate(escaped, snapshot, now=snapshot.captured_at)


def test_candidate_disposition_is_closed_and_snapshot_is_time_bounded() -> None:
    snapshot = _snapshot()
    with pytest.raises(ValidationError, match="clarify candidate"):
        SkillSelectionCandidateV1.build(
            candidate_id="candidate-clarify",
            request_id=snapshot.request_id,
            trace_id=snapshot.trace_id,
            authorized_skill_snapshot_id=snapshot.snapshot_id,
            authorized_skill_snapshot_hash=snapshot.content_hash,
            disposition="clarify",
            goal_skill_selections=(
                GoalSkillSelectionV1(
                    goal_id="knowledge_answer",
                    skill_pin=snapshot.skills[0].skill_pin,
                ),
            ),
            unresolved_input_names=(),
            confidence=None,
        )

    with pytest.raises(SkillSelectionValidationError, match="AUTHORIZED_SKILL_SNAPSHOT_EXPIRED"):
        validate_skill_selection_candidate(
            _candidate(snapshot=snapshot),
            snapshot,
            now=snapshot.expires_at,
        )

    with pytest.raises(ValidationError, match="expires_at"):
        AuthorizedSkillSnapshotV1.build(
            snapshot_id="expired-snapshot",
            request_id="request-1",
            trace_id="request-1",
            route_plan_id="route-plan-1",
            route_plan_revision=1,
            route_plan_hash="b" * 64,
            scope_grant_id="scope-grant-1",
            scope_grant_hash="c" * 64,
            catalog=_catalog(),
            capability_registry_version="capability-registry-1",
            summaries=(_catalog().entries[0].to_authorized_summary(),),
            captured_at=datetime(2026, 9, 1, 9, 2, tzinfo=UTC),
            expires_at=datetime(2026, 9, 1, 9, 2, tzinfo=UTC),
        )


def test_skill_runtime_domain_contracts_do_not_import_runtime_or_infrastructure() -> None:
    domain_root = Path(__file__).parents[1] / "domain" / "skill_runtime"
    forbidden_imports = ("app.application", "app.infrastructure", "PlanExecutor", "AgentTool")
    for path in domain_root.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert not any(forbidden in source for forbidden in forbidden_imports), path
