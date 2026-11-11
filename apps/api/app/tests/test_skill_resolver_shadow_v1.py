from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.application.skills.skill_catalog_provider import get_builtin_skill_catalog_provider
from app.application.skills.skill_resolver_shadow import (
    SkillResolverShadowV1,
    build_skill_resolver_shadow_v1,
)
from app.core.config import FeatureFlags
from app.domain.skill_runtime.catalog import AuthorizedSkillSnapshotV1
from app.domain.skill_runtime.resolver_shadow import SkillResolverShadowRecordV1
from app.domain.skill_runtime.selection import (
    GoalSkillSelectionV1,
    SkillSelectionCandidateV1,
)
from app.tests._configuration_surface_fixtures import configuration_surface_path

NOW = datetime(2026, 9, 2, 9, 0, tzinfo=UTC)


class _RecordingSink:
    def __init__(self) -> None:
        self.records: list[SkillResolverShadowRecordV1] = []

    def record(self, record: SkillResolverShadowRecordV1) -> None:
        self.records.append(record)


class _FailingSink:
    def record(self, record: SkillResolverShadowRecordV1) -> None:
        del record
        raise RuntimeError("audit unavailable")


def _snapshot() -> AuthorizedSkillSnapshotV1:
    catalog = get_builtin_skill_catalog_provider().get_release()
    return AuthorizedSkillSnapshotV1.build(
        snapshot_id="skill-shadow-snapshot-1",
        request_id="skill-shadow-request-1",
        trace_id="skill-shadow-request-1",
        route_plan_id="skill-shadow-route-1",
        route_plan_revision=1,
        route_plan_hash="b" * 64,
        scope_grant_id="skill-shadow-grant-1",
        scope_grant_hash="c" * 64,
        catalog=catalog,
        capability_registry_version="cap-v1",
        summaries=(catalog.entries[0].to_authorized_summary(),),
        captured_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )


def _candidate(snapshot: AuthorizedSkillSnapshotV1) -> SkillSelectionCandidateV1:
    return SkillSelectionCandidateV1.build(
        candidate_id="skill-shadow-candidate-1",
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
        confidence=0.91,
    )


def test_shadow_records_model_suggestion_and_server_validation_without_execution() -> None:
    snapshot = _snapshot()
    candidate = _candidate(snapshot)
    sink = _RecordingSink()

    record = SkillResolverShadowV1(audit_sink=sink, clock=lambda: NOW).observe(
        candidate=candidate,
        snapshot=snapshot,
    )

    assert record.server_decision == "accepted"
    assert record.candidate_hash == candidate.content_hash
    assert record.validation_ref is not None
    assert record.proposed_goal_skill_selections == candidate.goal_skill_selections
    assert record.accepted_goal_skill_selections == candidate.goal_skill_selections
    assert record.safe_reason_codes == ()
    assert sink.records == [record]
    payload = record.model_dump(mode="json")
    for forbidden in ("execution_plan", "tool_name", "sql", "scope_grant"):
        assert forbidden not in payload


def test_shadow_rejects_forbidden_candidate_fields_and_records_only_safe_reason_codes() -> None:
    snapshot = _snapshot()
    raw = _candidate(snapshot).model_dump(mode="json")
    raw["tool_name"] = "knowledge_search"
    sink = _RecordingSink()

    record = SkillResolverShadowV1(audit_sink=sink, clock=lambda: NOW).observe(
        candidate=raw,
        snapshot=snapshot,
    )

    assert record.server_decision == "rejected"
    assert record.validation_ref is None
    assert record.proposed_goal_skill_selections == ()
    assert record.accepted_goal_skill_selections == ()
    assert record.safe_reason_codes == ("FORBIDDEN_SKILL_SELECTION_FIELD",)
    assert sink.records == [record]


def test_shadow_expiry_is_a_stable_rejection_and_never_raises_into_primary() -> None:
    snapshot = _snapshot()
    record = SkillResolverShadowV1(clock=lambda: snapshot.expires_at).observe(
        candidate=_candidate(snapshot),
        snapshot=snapshot,
    )

    assert record.server_decision == "rejected"
    assert record.safe_reason_codes == ("AUTHORIZED_SKILL_SNAPSHOT_EXPIRED",)


def test_shadow_audit_sink_failure_is_isolated_from_the_primary_result() -> None:
    snapshot = _snapshot()
    record = SkillResolverShadowV1(audit_sink=_FailingSink(), clock=lambda: NOW).observe(
        candidate=_candidate(snapshot),
        snapshot=snapshot,
    )

    assert record.server_decision == "accepted"


def test_shadow_contract_is_frozen_hash_sealed_and_strict() -> None:
    snapshot = _snapshot()
    record = SkillResolverShadowV1(clock=lambda: NOW).observe(
        candidate=_candidate(snapshot),
        snapshot=snapshot,
    )
    with pytest.raises(Exception):
        record.server_decision = "rejected"  # type: ignore[misc]
    raw = record.model_dump(mode="json")
    raw["content_hash"] = "0" * 64
    with pytest.raises(ValueError, match="content hash mismatch"):
        SkillResolverShadowRecordV1.model_validate(raw)
    raw = record.model_dump(mode="json")
    raw["unknown"] = True
    with pytest.raises(ValueError):
        SkillResolverShadowRecordV1.model_validate(raw)


def test_shadow_feature_flag_is_the_only_construction_boundary() -> None:
    assert (
        build_skill_resolver_shadow_v1(flags=FeatureFlags(skill_resolver_shadow_v1=False)) is None
    )
    assert (
        build_skill_resolver_shadow_v1(
            flags=FeatureFlags(skill_resolver_shadow_v1=True), clock=lambda: NOW
        )
        is not None
    )


def test_shadow_flag_is_synchronized_and_safe_default_off() -> None:
    root = Path(__file__).parents[4]
    expectations = {
        configuration_surface_path(root, ".env"): "FF_V2_SKILL_RESOLVER_SHADOW_V1=false",
        root / ".env.example": "FF_V2_SKILL_RESOLVER_SHADOW_V1=false",
        configuration_surface_path(
            root, "apps/api/config/application.local.yaml"
        ): "skill_resolver_shadow_v1: false",
        root / "apps/api/config/application.example.yaml": "skill_resolver_shadow_v1: false",
    }
    for path, expected in expectations.items():
        assert expected in path.read_text(encoding="utf-8"), path


def test_shadow_module_has_no_tool_data_model_or_scheduler_access() -> None:
    source = (
        Path(__file__).parents[1] / "application" / "skills" / "skill_resolver_shadow.py"
    ).read_text(encoding="utf-8")
    forbidden = (
        "PlanExecutor",
        "CurrentOrchestrationRuntime",
        "AgentTool",
        "sqlalchemy",
        "app.infrastructure",
        "open(",
        "requests.",
        "httpx.",
        "chat_completion",
        "generate(",
    )
    assert not any(value in source for value in forbidden)
