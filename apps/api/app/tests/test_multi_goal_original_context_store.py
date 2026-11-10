"""Pending V4 and encrypted original source form one bounded transaction."""

from __future__ import annotations

import base64
from datetime import timedelta, timezone

import pytest
from sqlalchemy import select

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    GoalDocumentAuthorizationDecisionV1,
    GoalDocumentReplyPreflightV1,
)
from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.tests.test_multi_goal_route_plan_composition import _service as _route_service
from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.domain.query_routing.continuation_context import (
    GoalContinuationContextV1,
    current_continuation_packet,
)
from app.domain.query_routing.continuation_route_plan import RoutePlanV4
from app.domain.query_routing.pending_state import PendingRouteStateUnavailable
from app.domain.query_routing.route_plan import ScopeIntent
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.pending_original_goal_context_cipher import (
    OriginalGoalContextUnavailable,
)
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.infrastructure.persistence.tables import (
    PendingOriginalGoalContextAuditRow,
    PendingOriginalGoalContextRow,
    PendingRouteStateRow,
)
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_multi_goal_clarification import TOKEN
from app.tests.test_multi_goal_document_authorization import (
    _case,
    _registry_for_documents,
    _source,
)
from app.tests.test_multi_goal_document_clarification import _followup
from app.tests.test_multi_goal_document_identity import _record_with_documents
from app.tests.test_multi_goal_document_state_v4 import _v4
from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _resolved


class _Secrets:
    def __init__(self, key: bytes | None = b"q" * 32) -> None:
        self.key = key

    def get(self, name: str) -> str | None:
        assert name == "ROUTE_CONTINUATION_ENCRYPTION_KEY"
        return base64.b64encode(self.key).decode("ascii") if self.key else None


def _fixture(tmp_path, *, key: bytes | None = b"q" * 32):
    state, _, _ = _v4(tmp_path)
    candidate, envelope, packet = _case()
    context = OriginalGoalRoutingContextV1.capture(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
    )
    db_path = tmp_path / "encrypted-goals.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets(key))
    return state, context, store, sessions, db_path


def test_original_context_atomic_encrypted_roundtrip_and_audit(tmp_path) -> None:
    state, context, store, sessions, db_path = _fixture(tmp_path)
    store.create_with_original_context(state, context)
    assert context.packet.effective_query.encode("utf-8") not in db_path.read_bytes()
    restored = store.read_original_context_for_resume(state, now=NOW + timedelta(seconds=1))
    assert restored == context
    with sessions() as session:
        assert session.scalar(select(PendingRouteStateRow)).state_hash == state.state_hash
        assert session.scalar(select(PendingOriginalGoalContextAuditRow)).outcome == "allowed"


def test_missing_key_cannot_create_partial_pending_state(tmp_path) -> None:
    state, context, store, sessions, _ = _fixture(tmp_path, key=None)
    with pytest.raises(OriginalGoalContextUnavailable, match="key unavailable"):
        store.create_with_original_context(state, context)
    with sessions() as session:
        assert session.scalar(select(PendingRouteStateRow)) is None
        assert session.scalar(select(PendingOriginalGoalContextRow)) is None


def test_original_context_tamper_and_old_v4_fail_closed(tmp_path) -> None:
    state, context, store, sessions, _ = _fixture(tmp_path)
    store.create_with_original_context(state, context)
    with sessions.begin() as session:
        row = session.scalar(select(PendingOriginalGoalContextRow))
        row.ciphertext = bytes(row.ciphertext[:-1]) + bytes([row.ciphertext[-1] ^ 1])
    with pytest.raises(PendingRouteStateUnavailable, match="original context unavailable"):
        store.read_original_context_for_resume(state, now=NOW + timedelta(seconds=1))
    with sessions() as session:
        assert session.scalar(select(PendingOriginalGoalContextAuditRow)).outcome == "denied"


def test_original_context_wrong_key_and_binding_change_fail_closed(tmp_path) -> None:
    state, context, store, sessions, _ = _fixture(tmp_path)
    store.create_with_original_context(state, context)
    store._original_context_secrets = _Secrets(b"z" * 32)
    with pytest.raises(PendingRouteStateUnavailable, match="original context unavailable"):
        store.read_original_context_for_resume(state, now=NOW + timedelta(seconds=1))
    store._original_context_secrets = _Secrets()
    with sessions.begin() as session:
        row = session.scalar(select(PendingOriginalGoalContextRow))
        row.query_envelope_hash = "0" * 64
    with pytest.raises(PendingRouteStateUnavailable, match="original context unavailable"):
        store.read_original_context_for_resume(state, now=NOW + timedelta(seconds=1))
    with sessions() as session:
        assert [
            row.outcome for row in session.scalars(select(PendingOriginalGoalContextAuditRow))
        ] == ["denied", "denied"]


def test_old_v4_without_sidecar_cannot_use_new_read_path(tmp_path) -> None:
    state, _, store, _, _ = _fixture(tmp_path)
    store.create(state)
    with pytest.raises(PendingRouteStateUnavailable, match="original context unavailable"):
        store.read_original_context_for_resume(state, now=NOW + timedelta(seconds=1))


def test_original_context_expiry_and_terminal_cleanup(tmp_path) -> None:
    state, context, store, sessions, _ = _fixture(tmp_path)
    store.create_with_original_context(state, context)
    with pytest.raises(PendingRouteStateUnavailable):
        store.read_original_context_for_resume(state, now=state.expires_at)
    store.mark_terminal(
        state,
        status="closed",
        expected_state_hash=state.state_hash,
        closed_at=NOW + timedelta(seconds=1),
    )
    with sessions() as session:
        assert session.scalar(select(PendingOriginalGoalContextRow)) is None


def test_expired_original_context_is_physically_purged_without_a_resume(tmp_path) -> None:
    state, context, store, sessions, _ = _fixture(tmp_path)
    store.create_with_original_context(state, context)
    assert (
        store.purge_expired_original_contexts(
            now=(state.expires_at - timedelta(seconds=1)).astimezone(timezone.utc),
        )
        == 0
    )
    assert (
        store.purge_expired_original_contexts(
            now=state.expires_at.astimezone(timezone.utc),
        )
        == 1
    )
    assert store.purge_expired_original_contexts(now=state.expires_at) == 0
    with sessions() as session:
        assert session.scalar(select(PendingOriginalGoalContextRow)) is None
    with pytest.raises(PendingRouteStateUnavailable):
        store.read_original_context_for_resume(state, now=state.expires_at)


def test_v4_service_reads_trusted_context_after_token_and_revalidates(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'runtime.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets())
    service = RouteClarificationService(
        store,
        token_factory=lambda: TOKEN,
        state_id_factory=lambda: "pending:trusted",
    )
    candidate, envelope, packet = _case()
    registry = _registry_for_documents()
    issued = service.open_document_identity_goals_v4(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            _source(second_name="another-manual.pdf"),
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
        route_plan_id="route:docs",
        grant_id="grant:docs",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="explicit_user_selection",
        ),
        now=NOW,
        capture_original_context=True,
    )
    source = _source(second_name="another-manual.pdf")
    kwargs = dict(
        pending_state_id=issued.state.pending_state_id,
        current_envelope=_followup(envelope),
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=2),
        ),
        document_available=lambda _kb, _doc: True,
        grant_id="grant:fresh",
        now=NOW + timedelta(seconds=1),
    )
    with pytest.raises(PendingRouteStateUnavailable):
        service.preflight_document_identity_v4_from_store(
            **kwargs,
            resume_token="wrong-token-long-enough-for-check",
        )
    with sessions() as session:
        assert session.scalar(select(PendingOriginalGoalContextAuditRow)) is None
    result = service.preflight_document_identity_v4_from_store(
        **kwargs,
        resume_token=issued.resume_token,
    )
    assert result.pending_state_hash == issued.state.state_hash
    assert result.confirmed_goal_ids == ("goal:1",)
    assert source.calls == [("kb-a", "kb-b")]


def test_v4_reply_rechecks_confirmed_goal_and_only_returns_nonexecuting_match(tmp_path) -> None:
    state, context, _, _, _ = _fixture(tmp_path)
    source = _source(second_name="another-manual.pdf")
    authorization = AuthorizedScopeService(_registry_for_documents())
    result = authorization.preflight_goal_document_reply_v4(
        state=state,
        envelope=context.query_envelope,
        packet=context.packet,
        resolved=context.resolved_goals,
        goal_ids=context.goal_ids,
        requirement_ids=context.requirement_ids,
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:reply",
        issued_at=NOW + timedelta(seconds=1),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=2),
        ),
        document_available=lambda _kb, _doc: True,
        target_candidate_id="g2",
        reply_text="another-manual.pdf",
    )
    assert isinstance(result, GoalDocumentReplyPreflightV1)
    assert result.match.binding is not None
    assert result.target_goal_id == "goal:2"
    assert result.request_upper_grant_ref.grant_version != "authorized-scope-grant.v3"
    assert source.calls == [("kb-a", "kb-b")]


def test_v4_reply_from_store_uses_current_text_only_for_pinned_goal(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'reply.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    service = RouteClarificationService(
        SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets()),
        token_factory=lambda: TOKEN,
        state_id_factory=lambda: "pending:reply",
    )
    candidate, envelope, packet = _case()
    registry = _registry_for_documents()
    source = _source(second_name="another-manual.pdf")
    issued = service.open_document_identity_goals_v4(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
        route_plan_id="route:docs",
        grant_id="grant:docs",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="explicit_user_selection",
        ),
        now=NOW,
        capture_original_context=True,
    )
    followup = _followup(envelope)
    followup = followup.model_copy(
        update={
            "query_input": followup.query_input.model_copy(
                update={
                    "raw_query": "another-manual.pdf",
                }
            ),
        }
    )
    kwargs = dict(
        pending_state_id=issued.state.pending_state_id,
        current_envelope=followup,
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=2),
        ),
        document_available=lambda _kb, _doc: True,
        grant_id="grant:reply",
        now=NOW + timedelta(seconds=1),
    )
    with pytest.raises(PendingRouteStateUnavailable):
        service.preflight_document_identity_reply_v4_from_store(
            **kwargs,
            resume_token="invalid-token",
        )
    with sessions() as session:
        assert session.scalar(select(PendingOriginalGoalContextAuditRow)) is None
    result = service.preflight_document_identity_reply_v4_from_store(
        **kwargs,
        resume_token=issued.resume_token,
    )
    assert result.target_goal_id == "goal:2"
    assert result.match.binding is not None
    assert result.request_upper_grant_ref.grant_version != "authorized-scope-grant.v3"
    with sessions() as session:
        assert session.scalar(select(PendingRouteStateRow)).status == "open"


def test_v4_continuation_grant_binds_new_request_not_original(tmp_path) -> None:
    state, context, _, _, _ = _fixture(tmp_path)
    original = context.query_envelope
    current = _followup(original)
    current = current.model_copy(
        update={
            "query_input": current.query_input.model_copy(
                update={
                    "raw_query": "another-manual.pdf",
                }
            ),
        }
    )
    source = _source(second_name="another-manual.pdf")
    result = AuthorizedScopeService(
        _registry_for_documents()
    ).authorize_goal_document_continuation_v1(
        state=state,
        current_envelope=current,
        original_envelope=original,
        original_packet=context.packet,
        original_resolved=context.resolved_goals,
        goal_ids=context.goal_ids,
        requirement_ids=context.requirement_ids,
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:current",
        issued_at=NOW + timedelta(seconds=1),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=2),
        ),
        document_available=lambda _kb, _doc: True,
        target_candidate_id="g2",
    )
    assert isinstance(result, GoalDocumentAuthorizationDecisionV1)
    assert result.grant.request_id == current.request_context.request_id
    assert result.grant.request_id != original.request_context.request_id
    assert [item.goal_id for item in result.document_bindings] == ["goal:1", "goal:2"]
    assert result.reply_match is not None and result.reply_match.binding is not None
    assert source.calls == [("kb-a", "kb-b"), ("kb-a", "kb-b")]
    lineage = GoalContinuationContextV1.bind(
        state=state,
        original=context,
        current=current,
        current_grant_hash=result.grant.grant_hash,
    )
    packet = current_continuation_packet(lineage, original=context, current=current)
    assert packet.envelope.request_id == current.request_context.request_id
    assert packet.envelope.raw_query == "another-manual.pdf"
    assert packet.effective_query == context.packet.effective_query
    assert packet.selected_turns == []
    assert lineage.original_request_id == original.request_context.request_id
    route = _route_service().compose_continuation_v4(
        state=state,
        original=context,
        current_envelope=current,
        document_decision=result,
        goal_registry=_GOAL_REGISTRY,
    )
    assert route.schema_version == "route-plan.v4"
    assert route.request_ref.request_id == current.request_context.request_id
    assert route.continuation_context.original_request_id == original.request_context.request_id
    assert [item.requirement_id for item in route.goals] == ["req:1", "req:2"]
    from app.application.query_routing.multi_goal_route_plan_validator import (
        MultiGoalRoutePlanValidator,
    )
    from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
    from app.tests.test_multi_goal_execution_plan_compiler import _compiler

    assert (
        MultiGoalRoutePlanValidator(_GOAL_REGISTRY).validate_v4(
            route,
            grant=result.grant,
            envelope=current,
            original=context,
            previous_pending_state=state,
            document_decision=result,
        )
        == route
    )
    compiled = _compiler(now=NOW + timedelta(seconds=2)).compile(
        route=route,
        grant=result.grant,
        envelope=current,
        packet=packet,
        resolved=context.resolved_goals,
        goal_ids=context.goal_ids,
        previous_pending_state=state,
        document_decision=result,
        original_context=context,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    execution = GoalToolExecutionContext(compiled, route, result.grant)
    assert execution.route.schema_version == "route-plan.v4"
    for change in (
        {
            "request_ref": route.request_ref.model_copy(
                update={
                    "request_id": original.request_context.request_id,
                }
            ).model_dump(mode="json")
        },
        {"revision": route.revision + 1},
        {
            "scope": route.scope.model_copy(
                update={
                    "authorized_scope_grant_ref": None,
                }
            ).model_dump(mode="json")
        },
    ):
        with pytest.raises(ValueError):
            RoutePlanV4.model_validate(route.model_dump(mode="json") | change)


def test_v4_final_reply_cas_closes_state_only_after_valid_route(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'final.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets())
    service = RouteClarificationService(
        store,
        token_factory=lambda: TOKEN,
        state_id_factory=lambda: "pending:final",
    )
    candidate, envelope, packet = _case()
    registry = _registry_for_documents()
    source = _source(second_name="another-manual.pdf")
    issued = service.open_document_identity_goals_v4(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
        route_plan_id="route:docs",
        grant_id="grant:docs",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="explicit_user_selection",
        ),
        now=NOW,
        capture_original_context=True,
    )
    current = _followup(envelope)
    current = current.model_copy(
        update={
            "query_input": current.query_input.model_copy(
                update={
                    "raw_query": "another-manual.pdf",
                }
            ),
        }
    )
    kwargs = dict(
        pending_state_id=issued.state.pending_state_id,
        current_envelope=current,
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=2),
        ),
        document_available=lambda _kb, _doc: True,
        route_composer=_route_service(),
        grant_id="grant:current",
        now=NOW + timedelta(seconds=1),
    )
    with pytest.raises(PendingRouteStateUnavailable):
        service.advance_document_identity_v4_from_store(
            **kwargs,
            resume_token="wrong-token",
        )

    class _BrokenComposer:
        def compose_continuation_v4(self, **_unused):
            raise ValueError("route lineage rejected")

    with pytest.raises(ValueError, match="route lineage rejected"):
        service.advance_document_identity_v4_from_store(
            **(kwargs | {"route_composer": _BrokenComposer()}),
            resume_token=issued.resume_token,
        )
    with sessions() as session:
        assert session.scalar(select(PendingRouteStateRow)).status == "open"
        assert session.scalar(select(PendingOriginalGoalContextRow)) is not None
    transition = service.advance_document_identity_v4_from_store(
        **kwargs,
        resume_token=issued.resume_token,
    )
    assert transition.pending is None
    assert transition.route_plan is not None
    assert transition.route_plan.request_ref.request_id == current.request_context.request_id
    with sessions() as session:
        assert session.scalar(select(PendingRouteStateRow)).status == "closed"
        assert session.scalar(select(PendingOriginalGoalContextRow)) is None
    with pytest.raises(PendingRouteStateUnavailable):
        service.advance_document_identity_v4_from_store(
            **kwargs,
            resume_token=issued.resume_token,
        )


def test_v4_two_document_replies_preserve_first_digest_and_cas_each_round(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'two-rounds.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets())
    tokens = iter(("token:first", "token:second"))
    state_ids = iter(("pending:first", "pending:second"))
    service = RouteClarificationService(
        store,
        token_factory=lambda: next(tokens),
        state_id_factory=lambda: next(state_ids),
    )
    candidate, envelope, packet = _case()
    registry = _registry_for_documents()
    source = FakeSnapshotSource(
        (
            _record_with_documents("kb-a", (("doc-a", "new-first.pdf", True),)),
            _record_with_documents("kb-b", (("doc-b", "new-second.pdf", True),)),
        )
    )
    snapshot = AuthorizedKnowledgeBaseSnapshotService(
        source,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    issued = service.open_document_identity_goals_v4(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        route_plan_id="route:docs",
        grant_id="grant:initial",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="explicit_user_selection",
        ),
        now=NOW,
        capture_original_context=True,
    )
    first = _followup(envelope)
    first = first.model_copy(
        update={
            "query_input": first.query_input.model_copy(
                update={
                    "raw_query": "new-first.pdf",
                }
            ),
        }
    )
    kwargs = dict(
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        route_composer=_route_service(),
        grant_id="grant:current",
    )
    first_result = service.advance_document_identity_v4_from_store(
        **kwargs,
        pending_state_id=issued.state.pending_state_id,
        resume_token=issued.resume_token,
        current_envelope=first,
        now=NOW + timedelta(seconds=1),
    )
    assert first_result.route_plan is None
    assert first_result.pending is not None
    second_state = first_result.pending.state
    assert second_state.previous_pending_state_id == issued.state.pending_state_id
    assert second_state.clarification_target_goal_id == "goal:2"
    assert [item.goal_id for item in second_state.confirmed_document_identities] == ["goal:1"]
    with pytest.raises(PendingRouteStateUnavailable):
        service.advance_document_identity_v4_from_store(
            **kwargs,
            pending_state_id=issued.state.pending_state_id,
            resume_token=issued.resume_token,
            current_envelope=first,
            now=NOW + timedelta(seconds=1),
        )
    second = first.model_copy(
        update={
            "request_context": first.request_context.model_copy(
                update={
                    "request_id": "request-3",
                    "trace_id": "request-3",
                }
            ),
            "query_input": first.query_input.model_copy(
                update={
                    "raw_query": "new-second.pdf",
                }
            ),
        }
    )
    final = service.advance_document_identity_v4_from_store(
        **kwargs,
        pending_state_id=second_state.pending_state_id,
        resume_token=first_result.pending.resume_token,
        current_envelope=second,
        now=NOW + timedelta(seconds=2),
    )
    assert final.route_plan is not None
    assert final.route_plan.revision == 3
    assert final.route_plan.request_ref.request_id == "request-3"
    with sessions() as session:
        assert session.scalar(select(PendingOriginalGoalContextRow)) is None


def test_v4_unmatched_reply_keeps_same_goal_and_bounded_attempt(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'unmatched.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets())
    tokens = iter(("token:initial", "token:retry"))
    ids = iter(("pending:initial", "pending:retry"))
    service = RouteClarificationService(
        store,
        token_factory=lambda: next(tokens),
        state_id_factory=lambda: next(ids),
    )
    candidate, envelope, packet = _case()
    registry = _registry_for_documents()
    source = _source(second_name="another-manual.pdf")
    snapshot = AuthorizedKnowledgeBaseSnapshotService(
        source,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    issued = service.open_document_identity_goals_v4(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        route_plan_id="route:docs",
        grant_id="grant:initial",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="explicit_user_selection",
        ),
        now=NOW,
        capture_original_context=True,
    )
    current = _followup(envelope)
    current = current.model_copy(
        update={
            "query_input": current.query_input.model_copy(
                update={
                    "raw_query": "not-in-scope.pdf",
                }
            ),
        }
    )
    result = service.advance_document_identity_v4_from_store(
        pending_state_id=issued.state.pending_state_id,
        resume_token=issued.resume_token,
        current_envelope=current,
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        route_composer=_route_service(),
        grant_id="grant:current",
        now=NOW + timedelta(seconds=1),
    )
    assert result.route_plan is None and result.pending is not None
    assert result.pending.state.attempt == 2
    assert result.pending.state.clarification_target_goal_id == "goal:2"
    assert [item.goal_id for item in result.pending.state.confirmed_document_identities] == [
        "goal:1"
    ]
    assert result.pending.state.expires_at == issued.state.expires_at
