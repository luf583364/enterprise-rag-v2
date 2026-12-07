"""V5 stores per-subject identities without changing V4 continuation."""

from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.domain.query_routing.pending_state import (
    PendingGoalStateV1,
    PendingRouteStateConflict,
    PendingRouteStateUnavailable,
    PendingRouteStateV5,
)
from app.infrastructure.persistence.pending_original_goal_context_cipher import (
    OriginalGoalContextUnavailable,
)
from app.infrastructure.persistence.tables import (
    PendingOriginalGoalContextRow,
    PendingRouteStateRow,
)
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_document_authorization import _same_goal_subject_case
from app.tests.test_multi_goal_document_clarification import _followup
from app.tests.test_multi_goal_original_context_store import _fixture
from app.tests.test_multi_goal_document_state_v4 import _v4
from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _resolved


def _v5(tmp_path):
    old, _, store, sessions, db_path = _fixture(tmp_path)
    candidate, envelope, packet = _same_goal_subject_case()
    original = OriginalGoalRoutingContextV1.capture(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None,)),
        goal_ids={"g1": "goal:1"},
        requirement_ids={"g1": "req:1"},
    )
    goal = PendingGoalStateV1.model_validate(
        old.goal_states[0].model_dump(mode="json")
        | {
            "missing_requirements": ["document_identity"],
            "status": "needs_clarification",
        }
    )
    identity = old.confirmed_document_identities[0]
    payload = old.model_dump(mode="json", exclude={"confirmed_document_identities"}) | {
        "schema_version": "pending-route-state.v5",
        "query_envelope_hash": canonical_sha256(envelope),
        "goal_states": [goal.model_dump(mode="json")],
        "missing_requirements": ["document_identity"],
        "clarification_target_goal_id": "goal:1",
        "clarification_target_requirement_id": "req:1",
        "clarification_target_subject_id": "subject-2",
        "max_attempts": 16,
        "document_subject_states": [
            {
                "goal_id": "goal:1",
                "requirement_id": "req:1",
                "candidate_id": "g1",
                "subject_id": "subject-1",
                "subject_ordinal": 1,
                "confirmed_identity": identity.model_dump(mode="json"),
            },
            {
                "goal_id": "goal:1",
                "requirement_id": "req:1",
                "candidate_id": "g1",
                "subject_id": "subject-2",
                "subject_ordinal": 2,
            },
        ],
    }
    return PendingRouteStateV5.model_validate(payload), original, store, sessions, db_path, envelope


def test_v5_subject_state_is_distinct_from_v4_and_requires_first_missing(tmp_path) -> None:
    state, _, _, _, _, _ = _v5(tmp_path)
    assert len(state.document_subject_states) == 2
    assert state.document_subject_states[0].confirmed_identity is not None
    assert state.clarification_target_subject_id == "subject-2"
    assert "差旅制度.pdf" not in state.model_dump_json()
    with pytest.raises(ValidationError, match="first missing subject"):
        PendingRouteStateV5.model_validate(
            state.model_dump(mode="json")
            | {
                "clarification_target_subject_id": "subject-1",
            }
        )
    with pytest.raises(ValidationError, match="duplicated"):
        bad = state.model_dump(mode="json")
        bad["document_subject_states"][1]["subject_id"] = "subject-1"
        PendingRouteStateV5.model_validate(bad)
    with pytest.raises(ValidationError, match="remaining clarification attempts"):
        bad = state.model_dump(mode="json")
        bad["attempt"] = 16
        bad["document_subject_states"][0]["confirmed_identity"] = None
        bad["clarification_target_subject_id"] = "subject-1"
        PendingRouteStateV5.model_validate(bad)


def test_v5_requires_atomic_encrypted_context_and_exact_version_read(tmp_path) -> None:
    state, original, store, sessions, db_path, envelope = _v5(tmp_path)
    with pytest.raises(PendingRouteStateUnavailable, match="requires encrypted"):
        store.create(state)
    with sessions() as session:
        assert session.scalar(select(PendingRouteStateRow)) is None
    store.create_with_original_context(state, original)
    assert original.packet.effective_query.encode("utf-8") not in db_path.read_bytes()
    assert (
        type(
            store.get_for_resume(
                pending_state_id=state.pending_state_id,
                actor_id=state.actor_id,
                session_id=state.conversation_session_id,
                now=NOW + timedelta(seconds=1),
            )
        )
        is PendingRouteStateV5
    )
    assert store.read_original_context_for_resume(state, now=NOW + timedelta(seconds=1)) == original
    with pytest.raises(PendingRouteStateUnavailable):
        RouteClarificationService(store).resume_document_identity_v4_with_token(
            pending_state_id=state.pending_state_id,
            resume_token="resume-token-value-with-at-least-24-chars",
            envelope=_followup(envelope),
            goal_registry=_GOAL_REGISTRY,
            now=NOW + timedelta(seconds=1),
        )
    with sessions() as session:
        assert session.scalar(select(PendingOriginalGoalContextRow)) is not None


def test_v5_subject_source_mismatch_cannot_create_pending_state(tmp_path) -> None:
    state, original, store, sessions, _, _ = _v5(tmp_path)
    subjects = list(state.document_subject_states)
    subjects[1] = subjects[1].model_copy(update={"subject_id": "forged-subject"})
    forged = PendingRouteStateV5.model_validate(
        state.model_dump(mode="json")
        | {
            "document_subject_states": [item.model_dump(mode="json") for item in subjects],
            "clarification_target_subject_id": "forged-subject",
        }
    )
    with pytest.raises(OriginalGoalContextUnavailable, match="does not match state"):
        store.create_with_original_context(forged, original)
    with sessions() as session:
        assert session.scalar(select(PendingRouteStateRow)) is None
        assert session.scalar(select(PendingOriginalGoalContextRow)) is None


def test_v5_cannot_migrate_into_legacy_v4_state(tmp_path) -> None:
    state, original, store, _, _, _ = _v5(tmp_path)
    store.create_with_original_context(state, original)
    legacy_dir = tmp_path / "legacy"
    legacy_dir.mkdir()
    legacy, _, _ = _v4(legacy_dir)
    with pytest.raises(PendingRouteStateConflict, match="version migration unavailable"):
        store.supersede(state, legacy, expected_state_hash=state.state_hash)
