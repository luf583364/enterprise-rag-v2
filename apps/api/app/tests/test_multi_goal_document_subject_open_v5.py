"""V5 initial gap uses one fresh ACL/Release proof and encrypted pending state."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    GoalDocumentSubjectFinalAuthorizationV1,
    MultiGoalAuthorizationUnavailable,
    MultiGoalDocumentSubjectClarificationRequiredV1,
)
from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.application.query_routing.route_plan_service import RoutePlanService
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV2
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.domain.query_routing.continuation_context import (
    GoalContinuationContextV1,
    current_continuation_packet,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidationError
from app.domain.query_routing.pending_state import (
    PendingRouteResume,
    PendingRouteStateUnavailable,
    PendingRouteStateV5,
    hash_authorized_document_id,
)
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import ScopeIntent
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.infrastructure.persistence.tables import (
    PendingOriginalGoalContextRow,
    PendingRouteStateRow,
)
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_multi_goal_clarification import TOKEN
from app.tests.test_multi_goal_document_authorization import (
    _registry_for_documents,
    _same_goal_subject_case,
    _source,
)
from app.tests.test_multi_goal_original_context_store import _Secrets
from app.tests.test_multi_goal_document_identity import _record_with_documents
from app.tests.test_multi_goal_document_clarification import _followup
from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _resolved
from app.tests.test_multi_goal_route_plan_composition import _service as _route_service
from app.tests.test_multi_goal_execution_plan_compiler import _compiler
from app.tests.test_goal_routing_service import _Model


def _inputs(
    *, denied: bool = False, first_name: str = "差旅制度.pdf", second_name: str = "另一本手册.pdf"
):
    candidate, envelope, packet = _same_goal_subject_case()
    source = (
        _source(second_name=second_name)
        if first_name == "差旅制度.pdf"
        else (
            FakeSnapshotSource(
                (
                    _record_with_documents("kb-a", (("doc-a", first_name, True),)),
                    _record_with_documents("kb-b", (("doc-b", second_name, True),)),
                )
            )
        )
    )
    auth = AuthorizedScopeService(_registry_for_documents(include_second=not denied))
    snapshot = AuthorizedKnowledgeBaseSnapshotService(
        source,
        clock=lambda: NOW + timedelta(seconds=1),
    )
    return candidate, envelope, packet, source, auth, snapshot


def _kwargs(candidate, envelope, packet, snapshot):
    return dict(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None,)),
        goal_ids={"g1": "goal:1"},
        requirement_ids={"g1": "req:1"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:v5",
        issued_at=NOW,
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
    )


def test_v5_proof_keeps_only_authorized_exact_subject_identity() -> None:
    candidate, envelope, packet, source, auth, snapshot = _inputs()
    with pytest.raises(MultiGoalDocumentSubjectClarificationRequiredV1) as caught:
        auth.authorize_goal_document_subject_clarification_v1(
            **_kwargs(candidate, envelope, packet, snapshot),
        )
    proof = caught.value.proof
    assert source.calls == [("kb-a", "kb-b")]
    assert proof.unresolved_candidate_ids == ("g1",)
    assert [item.subject_id for item in proof.document_subject_states] == [
        "subject-1",
        "subject-2",
    ]
    assert proof.document_subject_states[0].confirmed_identity is not None
    assert proof.document_subject_states[1].confirmed_identity is None
    assert proof.request_upper_grant_ref.grant_version != "authorized-scope-grant.v3"
    assert "差旅制度.pdf" not in proof.model_dump_json()


def test_v5_proof_can_confirm_later_subject_without_guessing_earlier_one() -> None:
    candidate, envelope, packet, _, auth, snapshot = _inputs(
        first_name="其他制度.pdf",
        second_name="产品手册.pdf",
    )
    with pytest.raises(MultiGoalDocumentSubjectClarificationRequiredV1) as caught:
        auth.authorize_goal_document_subject_clarification_v1(
            **_kwargs(candidate, envelope, packet, snapshot),
        )
    first, second = caught.value.proof.document_subject_states
    assert first.confirmed_identity is None
    assert second.confirmed_identity is not None
    assert second.confirmed_identity.document_id_sha256 == hash_authorized_document_id(
        "document_id",
        "doc-b",
    )


def test_v5_proof_entry_keeps_complete_request_on_existing_v2_decision() -> None:
    candidate, envelope, packet, _, auth, snapshot = _inputs(second_name="产品手册.pdf")
    decision = auth.authorize_goal_document_subject_clarification_v1(
        **_kwargs(candidate, envelope, packet, snapshot),
    )
    assert decision.grant.scope_outcome == "full"
    assert [item.subject_binding.subject_id for item in decision.subject_bindings] == [
        "subject-1",
        "subject-2",
    ]


def test_v5_open_is_atomic_encrypted(tmp_path) -> None:
    candidate, envelope, packet, source, auth, snapshot = _inputs()
    db_path = tmp_path / "v5-open.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets())
    service = RouteClarificationService(
        store,
        token_factory=lambda: TOKEN,
        state_id_factory=lambda: "pending:v5",
    )
    kwargs = _kwargs(candidate, envelope, packet, snapshot)
    issued = service.open_document_subjects_v5(
        **{key: value for key, value in kwargs.items() if key != "issued_at"},
        authorization=auth,
        route_plan_id="route:v5",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="explicit_user_selection",
        ),
        now=NOW,
    )
    assert type(issued.state) is PendingRouteStateV5
    assert issued.state.clarification_target_subject_id == "subject-2"
    assert issued.state.authorization_grant_hash is None
    assert issued.resume_token == TOKEN
    followup = _followup(envelope)
    assert (
        service.resume_document_subjects_v5_with_token(
            pending_state_id=issued.state.pending_state_id,
            resume_token=TOKEN,
            envelope=followup,
            goal_registry=_GOAL_REGISTRY,
            now=NOW + timedelta(seconds=1),
        )
        == issued.state
    )
    checked = service.preflight_document_subjects_v5_from_store(
        pending_state_id=issued.state.pending_state_id,
        resume_token=TOKEN,
        current_envelope=followup,
        goal_registry=_GOAL_REGISTRY,
        authorization=auth,
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        grant_id="grant:v5-fresh",
        now=NOW + timedelta(seconds=1),
    )
    assert checked.pending_state_hash == issued.state.state_hash
    assert checked.confirmed_subject_ids == ("subject-1",)
    assert checked.current_upper_grant_ref.grant_id == "grant:v5-fresh"
    reply = followup.model_copy(
        update={
            "query_input": followup.query_input.model_copy(
                update={
                    "raw_query": "另一本手册.pdf",
                }
            ),
        }
    )
    matched = service.preflight_document_subject_reply_v5_from_store(
        pending_state_id=issued.state.pending_state_id,
        resume_token=TOKEN,
        current_envelope=reply,
        goal_registry=_GOAL_REGISTRY,
        authorization=auth,
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        grant_id="grant:v5-reply",
        now=NOW + timedelta(seconds=1),
    )
    assert matched.target_subject_id == "subject-2"
    assert matched.match.binding is not None
    assert matched.match.binding.document_id == "doc-b"
    assert matched.current_request_id == reply.request_context.request_id
    assert matched.current_query_envelope_hash == canonical_sha256(reply)
    assert matched.current_upper_grant_ref.grant_id == "grant:v5-reply"
    missing = service.preflight_document_subject_reply_v5_from_store(
        pending_state_id=issued.state.pending_state_id,
        resume_token=TOKEN,
        current_envelope=followup,
        goal_registry=_GOAL_REGISTRY,
        authorization=auth,
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        grant_id="grant:v5-missing",
        now=NOW + timedelta(seconds=1),
    )
    assert missing.match.binding is None
    duplicate_reply = followup.model_copy(
        update={
            "query_input": followup.query_input.model_copy(
                update={
                    "raw_query": "差旅制度.pdf",
                }
            ),
        }
    )
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
    ):
        service.preflight_document_subject_reply_v5_from_store(
            pending_state_id=issued.state.pending_state_id,
            resume_token=TOKEN,
            current_envelope=duplicate_reply,
            goal_registry=_GOAL_REGISTRY,
            authorization=auth,
            snapshot_service=snapshot,
            document_available=lambda _kb, _doc: True,
            grant_id="grant:v5-duplicate",
            now=NOW + timedelta(seconds=1),
        )
    calls_before_bad_token = len(source.calls)
    with pytest.raises(PendingRouteStateUnavailable):
        service.preflight_document_subject_reply_v5_from_store(
            pending_state_id=issued.state.pending_state_id,
            resume_token="wrong-token-value-with-at-least-24-chars",
            current_envelope=followup,
            goal_registry=_GOAL_REGISTRY,
            authorization=auth,
            snapshot_service=snapshot,
            document_available=lambda _kb, _doc: True,
            grant_id="grant:v5-bad-token",
            now=NOW + timedelta(seconds=1),
        )
    assert len(source.calls) == calls_before_bad_token
    assert packet.effective_query.encode("utf-8") not in db_path.read_bytes()
    with sessions() as session:
        assert session.scalar(select(PendingRouteStateRow)) is not None
        assert session.scalar(select(PendingOriginalGoalContextRow)) is not None
    assert (
        store.read_original_context_for_resume(
            issued.state,
            now=NOW + timedelta(seconds=1),
        ).query_envelope
        == envelope
    )
    _, _, _, _, _, changed_snapshot = _inputs(first_name="其他制度.pdf")
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PENDING_DOCUMENT_IDENTITY_CHANGED"
    ):
        service.preflight_document_subjects_v5_from_store(
            pending_state_id=issued.state.pending_state_id,
            resume_token=TOKEN,
            current_envelope=followup,
            goal_registry=_GOAL_REGISTRY,
            authorization=auth,
            snapshot_service=changed_snapshot,
            document_available=lambda _kb, _doc: True,
            grant_id="grant:v5-changed",
            now=NOW + timedelta(seconds=1),
        )


def test_v5_denial_reads_no_catalog_and_writes_no_state(tmp_path) -> None:
    candidate, envelope, packet, source, auth, snapshot = _inputs(denied=True)
    db_path = tmp_path / "v5-denied.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    service = RouteClarificationService(
        SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets()),
    )
    kwargs = _kwargs(candidate, envelope, packet, snapshot)
    with pytest.raises(PendingRouteStateUnavailable, match="authorization unavailable"):
        service.open_document_subjects_v5(
            **{key: value for key, value in kwargs.items() if key != "issued_at"},
            authorization=auth,
            route_plan_id="route:v5",
            scope_intent=ScopeIntent(
                requested_resource_refs=envelope.requested_resources,
                derivation="explicit_user_selection",
            ),
            now=NOW,
        )
    assert source.calls == []
    with sessions() as session:
        assert session.scalar(select(PendingRouteStateRow)) is None


def test_v5_verified_reply_rotates_token_and_preserves_subject_source(tmp_path) -> None:
    candidate, envelope, packet, _, auth, snapshot = _inputs(
        first_name="其他制度.pdf",
        second_name="另一本手册.pdf",
    )
    engine = make_engine(f"sqlite:///{(tmp_path / 'v5-advance.db').as_posix()}")
    init_db(engine)
    store = SqlitePendingRouteStore(
        make_session_factory(engine),
        original_context_secrets=_Secrets(),
    )
    tokens = iter((TOKEN, TOKEN + "-next"))
    ids = iter(("pending:v5-initial", "pending:v5-next"))
    service = RouteClarificationService(
        store,
        token_factory=lambda: next(tokens),
        state_id_factory=lambda: next(ids),
    )
    kwargs = _kwargs(candidate, envelope, packet, snapshot)
    issued = service.open_document_subjects_v5(
        **{key: value for key, value in kwargs.items() if key != "issued_at"},
        authorization=auth,
        route_plan_id="route:v5-advance",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="explicit_user_selection",
        ),
        now=NOW,
    )
    assert issued.state.clarification_target_subject_id == "subject-1"
    reply = _followup(envelope).model_copy(
        update={
            "query_input": envelope.query_input.model_copy(
                update={
                    "raw_query": "其他制度.pdf",
                }
            ),
        }
    )
    unresolved = reply.model_copy(
        update={
            "query_input": reply.query_input.model_copy(
                update={
                    "raw_query": "不存在的文档.pdf",
                }
            ),
        }
    )
    with pytest.raises(PendingRouteStateUnavailable, match="pending subject reply unresolved"):
        service.advance_document_subjects_v5_from_store(
            pending_state_id=issued.state.pending_state_id,
            resume_token=issued.resume_token,
            current_envelope=unresolved,
            goal_registry=_GOAL_REGISTRY,
            authorization=auth,
            snapshot_service=snapshot,
            document_available=lambda _kb, _doc: True,
            grant_id="grant:v5-unresolved",
            now=NOW + timedelta(seconds=1),
        )
    assert (
        service.resume_document_subjects_v5_with_token(
            pending_state_id=issued.state.pending_state_id,
            resume_token=issued.resume_token,
            envelope=reply,
            goal_registry=_GOAL_REGISTRY,
            now=NOW + timedelta(seconds=1),
        )
        == issued.state
    )
    initial_original = store.read_original_context_for_resume(
        issued.state,
        now=NOW + timedelta(seconds=1),
    )
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PENDING_DOCUMENT_FINAL_UNAVAILABLE"
    ):
        auth.authorize_goal_document_subject_continuation_v1(
            state=issued.state,
            current_envelope=reply,
            original_envelope=initial_original.query_envelope,
            original_packet=initial_original.packet,
            original_resolved=initial_original.resolved_goals,
            goal_ids=initial_original.goal_ids,
            requirement_ids=initial_original.requirement_ids,
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:v5-too-early",
            issued_at=NOW + timedelta(seconds=1),
            snapshot_service=snapshot,
            document_available=lambda _kb, _doc: True,
            finalize=True,
        )
    successor = service.advance_document_subjects_v5_from_store(
        pending_state_id=issued.state.pending_state_id,
        resume_token=issued.resume_token,
        current_envelope=reply,
        goal_registry=_GOAL_REGISTRY,
        authorization=auth,
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        grant_id="grant:v5-current",
        now=NOW + timedelta(seconds=1),
    )
    assert successor.resume_token != issued.resume_token
    assert successor.state.clarification_target_subject_id == "subject-2"
    first, second = successor.state.document_subject_states
    assert first.confirmed_identity is not None and second.confirmed_identity is None
    assert first.reply_source_request_id == reply.request_context.request_id
    assert first.reply_source_envelope_hash == canonical_sha256(reply)
    assert first.reply_source_query_hash == canonical_sha256(reply.query_input.raw_query)
    assert (
        store.read_original_context_for_resume(
            successor.state,
            now=NOW + timedelta(seconds=1),
        ).query_envelope
        == envelope
    )
    later = reply.model_copy(
        update={
            "request_context": reply.request_context.model_copy(
                update={
                    "request_id": "request-3",
                    "trace_id": "request-3",
                }
            ),
            "query_input": reply.query_input.model_copy(
                update={
                    "raw_query": "另一本手册.pdf",
                }
            ),
        }
    )
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_document_subjects_v5_with_token(
            pending_state_id=successor.state.pending_state_id,
            resume_token=issued.resume_token,
            envelope=later,
            goal_registry=_GOAL_REGISTRY,
            now=NOW + timedelta(seconds=1),
        )
    final_preflight = service.preflight_document_subject_reply_v5_from_store(
        pending_state_id=successor.state.pending_state_id,
        resume_token=successor.resume_token,
        current_envelope=later,
        goal_registry=_GOAL_REGISTRY,
        authorization=auth,
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        grant_id="grant:v5-final",
        now=NOW + timedelta(seconds=1),
    )
    assert final_preflight.match.binding is not None
    original = store.read_original_context_for_resume(
        successor.state,
        now=NOW + timedelta(seconds=1),
    )
    final = auth.authorize_goal_document_subject_continuation_v1(
        state=successor.state,
        current_envelope=later,
        original_envelope=original.query_envelope,
        original_packet=original.packet,
        original_resolved=original.resolved_goals,
        goal_ids=original.goal_ids,
        requirement_ids=original.requirement_ids,
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:v5-instance",
        issued_at=NOW + timedelta(seconds=1),
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        finalize=True,
    )
    assert isinstance(final, GoalDocumentSubjectFinalAuthorizationV1)
    assert final.decision.grant.request_id == later.request_context.request_id
    assert [item.subject_binding.subject_id for item in final.decision.subject_bindings] == [
        "subject-1",
        "subject-2",
    ]
    assert [item.display_name for item in final.verified_names] == [
        "其他制度.pdf",
        "另一本手册.pdf",
    ]
    route = _route_service().compose_continuation_v5(
        state=successor.state,
        original=original,
        current_envelope=later,
        final_authorization=final,
        goal_registry=_GOAL_REGISTRY,
    )
    assert route.schema_version == "route-plan.v5"
    assert route.request_ref.request_id == later.request_context.request_id
    assert [item.display_label for item in route.goals[0].subjects] == [
        item.display_name for item in final.verified_names
    ]
    validator = MultiGoalRoutePlanValidator(_GOAL_REGISTRY)
    assert (
        validator.validate_v5(
            route,
            grant=final.decision.grant,
            envelope=later,
            original=original,
            previous_pending_state=successor.state,
            final_authorization=final,
        )
        == route
    )
    packet = current_continuation_packet(
        GoalContinuationContextV1.bind(
            state=successor.state,
            original=original,
            current=later,
            current_grant_hash=final.decision.grant.grant_hash,
        ),
        original=original,
        current=later,
    )
    handoff = MultiGoalRouteHandoffV2(
        route=route,
        grant=final.decision.grant,
        envelope=later,
        packet=packet,
        resolved=original.resolved_goals,
        goal_ids=dict(original.goal_ids),
        previous_pending_state=successor.state,
        document_decision=final.decision,
        original_context=original,
        final_authorization=final,
    )
    compiled = _compiler(now=NOW + timedelta(seconds=2)).compile(
        route=handoff.route,
        grant=handoff.grant,
        envelope=handoff.envelope,
        packet=handoff.packet,
        resolved=handoff.resolved,
        goal_ids=handoff.goal_ids,
        previous_pending_state=handoff.previous_pending_state,
        document_decision=handoff.document_decision,
        original_context=handoff.original_context,
        final_authorization=handoff.final_authorization,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    assert compiled.plan is not None
    assert GoalToolExecutionContext(compiled, handoff.route, handoff.grant).request_id == (
        later.request_context.request_id
    )
    with pytest.raises(RoutePlanValidationError, match="DOCUMENT_LINEAGE_MISMATCH"):
        validator.validate_v5(
            route.model_copy(update={"document_subject_source_hash": "0" * 64}),
            grant=final.decision.grant,
            envelope=later,
            original=original,
            previous_pending_state=successor.state,
            final_authorization=final,
        )
    _, _, _, _, _, changed_snapshot = _inputs(
        first_name="已变更制度.pdf",
        second_name="另一本手册.pdf",
    )
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PENDING_DOCUMENT_IDENTITY_CHANGED"
    ):
        auth.authorize_goal_document_subject_continuation_v1(
            state=successor.state,
            current_envelope=later,
            original_envelope=original.query_envelope,
            original_packet=original.packet,
            original_resolved=original.resolved_goals,
            goal_ids=original.goal_ids,
            requirement_ids=original.requirement_ids,
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:v5-revoked",
            issued_at=NOW + timedelta(seconds=1),
            snapshot_service=changed_snapshot,
            document_available=lambda _kb, _doc: True,
            finalize=True,
        )
    with pytest.raises(
        PendingRouteStateUnavailable, match="final document continuation unavailable"
    ):
        service.advance_document_subjects_v5_from_store(
            pending_state_id=successor.state.pending_state_id,
            resume_token=successor.resume_token,
            current_envelope=later,
            goal_registry=_GOAL_REGISTRY,
            authorization=auth,
            snapshot_service=snapshot,
            document_available=lambda _kb, _doc: True,
            grant_id="grant:v5-final-again",
            now=NOW + timedelta(seconds=1),
        )
    final_kwargs = dict(
        pending_state_id=successor.state.pending_state_id,
        resume_token=successor.resume_token,
        current_envelope=later,
        goal_registry=_GOAL_REGISTRY,
        authorization=auth,
        snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        grant_id="grant:v5-complete",
        now=NOW + timedelta(seconds=1),
    )

    class _BrokenComposer:
        def compose_continuation_v5(self, **_kwargs):
            raise ValueError("route refused")

    with pytest.raises(ValueError, match="route refused"):
        service.complete_document_subjects_v5_from_store(
            **final_kwargs,
            route_composer=_BrokenComposer(),
        )
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=NOW + timedelta(seconds=1),
        )
        == successor.state
    )
    completed = service.complete_document_subjects_v5_from_store(
        **final_kwargs,
        route_composer=_route_service(),
    )
    assert completed.route_plan.schema_version == "route-plan.v5"
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=NOW + timedelta(seconds=1),
        )
        is None
    )


def test_v5_chat_entry_clarifies_then_hands_off_current_request(tmp_path) -> None:
    candidate, envelope, packet, _, _, snapshot = _inputs()
    model = _Model(candidate.model_dump(mode="json"))
    routing = GoalRoutingService(
        goal_registry=_GOAL_REGISTRY,
        agent_registry=_registry_for_documents(),
        semantic_understanding=SemanticUnderstanding(model, contract_version="v2"),
        reference_date=NOW.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        multi_goal_route_entry_enabled=True,
        clock=lambda: NOW,
        grant_id_factory=lambda: "grant:chat-v5",
    )
    engine = make_engine(f"sqlite:///{(tmp_path / 'v5-chat.db').as_posix()}")
    init_db(engine)
    store = SqlitePendingRouteStore(
        make_session_factory(engine),
        original_context_secrets=_Secrets(),
    )
    service = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(_GOAL_REGISTRY),
        clarification=RouteClarificationService(store),
        pending_enabled=True,
        clock=lambda: NOW + timedelta(seconds=1),
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
        knowledge_snapshot_service=snapshot,
        document_available=lambda _kb, _doc: True,
        goal_continuation_references=type(
            "_NoCheckpoint",
            (),
            {
                "reference_for_pending": lambda self, _state, *, now: None,
            },
        )(),
    )
    initial = service.plan(packet=packet, envelope=envelope)
    assert initial.status == "clarify"
    assert initial.clarification is not None
    assert initial.multi_goal_handoff is None
    assert len(model.calls) == 1
    reply = _followup(envelope).model_copy(
        update={
            "query_input": envelope.query_input.model_copy(
                update={
                    "raw_query": "另一本手册.pdf",
                }
            ),
        }
    )
    continued = service.plan(
        packet=packet,
        envelope=reply,
        continuation=PendingRouteResume(
            pending_route_state_id=initial.clarification.pending_route_state_ref,
            resume_token=initial.clarification.resume_token,
        ),
    )
    assert continued.status == "planned"
    assert type(continued.multi_goal_handoff) is MultiGoalRouteHandoffV2
    assert continued.multi_goal_handoff.route.schema_version == "route-plan.v5"
    assert continued.multi_goal_handoff.grant.request_id == reply.request_context.request_id
    assert len(model.calls) == 1
