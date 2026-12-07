"""Fresh ACL/Release checks for a sealed v4 state remain non-executable."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    MultiGoalAuthorizationUnavailable,
)
from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.query_routing.pending_state import PendingRouteStateV4
from app.domain.query_routing.pending_state import PendingRouteStateUnavailable
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import ScopeIntent
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_multi_goal_clarification import TOKEN, _store
from app.tests.test_multi_goal_document_authorization import (
    _case,
    _registry_for_documents,
    _source,
)
from app.tests.test_multi_goal_document_identity import _record_with_documents
from app.tests.test_multi_goal_document_state_v4 import _open_v4
from app.tests.test_multi_goal_document_clarification import _followup
from app.tests.test_multi_goal_scope_issuance import (
    _GOAL_REGISTRY,
    _query_context,
    _resolved,
)


def _revalidate(
    tmp_path,
    *,
    state=None,
    source=None,
    registry=None,
    available=None,
    grant_id="grant:revalidate",
):
    if state is None:
        _, _, _, issued = _open_v4(tmp_path)
        state = issued.state
    candidate, envelope, packet = _case()
    source = source or _source(second_name="another-manual.pdf")
    result = AuthorizedScopeService(
        registry or _registry_for_documents()
    ).revalidate_goal_document_state_v4(
        state=state,
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id=grant_id,
        issued_at=NOW + timedelta(seconds=1),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=2),
        ),
        document_available=available or (lambda _kb, _doc: True),
    )
    return result, source, state


def _bound_preflight(tmp_path, *, token=TOKEN, followup=None, original=None, registry=None):
    service, store, envelope, issued = _open_v4(tmp_path)
    candidate, _, packet = _case()
    source = _source(second_name="another-manual.pdf")
    result = service.preflight_document_identity_v4_with_token(
        pending_state_id=issued.state.pending_state_id,
        resume_token=token,
        current_envelope=followup or _followup(envelope),
        original_envelope=original or envelope,
        original_packet=packet,
        original_resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry or _registry_for_documents()),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=2),
        ),
        document_available=lambda _kb, _doc: True,
        grant_id="grant:revalidate",
        now=NOW + timedelta(seconds=1),
    )
    return result, source, store, issued


def test_v4_bound_preflight_checks_token_then_revalidates_without_writing(tmp_path) -> None:
    result, source, store, issued = _bound_preflight(tmp_path)
    assert result.pending_state_hash == issued.state.state_hash
    assert result.confirmed_goal_ids == ("goal:1",)
    assert source.calls == [("kb-a", "kb-b")]
    assert (
        store.find_open(
            actor_id=issued.state.actor_id,
            session_id=issued.state.conversation_session_id,
            now=NOW + timedelta(seconds=1),
        ).state_hash
        == issued.state.state_hash
    )


def test_v4_bound_preflight_rejects_wrong_token_before_catalog(tmp_path) -> None:
    with pytest.raises(PendingRouteStateUnavailable):
        _bound_preflight(tmp_path, token="wrong-token-value-long-enough")


def test_v4_bound_preflight_requires_a_new_followup_request(tmp_path) -> None:
    _, original, _ = _case()
    with pytest.raises(PendingRouteStateUnavailable, match="follow-up request"):
        _bound_preflight(tmp_path, followup=original)


def test_v4_bound_preflight_rejects_wrong_original_context_before_catalog(tmp_path) -> None:
    _, envelope, _ = _case()
    wrong = envelope.model_copy(
        update={
            "query_input": envelope.query_input.model_copy(update={"raw_query": "另一问题"}),
        }
    )
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="PENDING_DOCUMENT_CONTEXT_CHANGED"):
        _bound_preflight(tmp_path, original=wrong)


def test_v4_revalidation_uses_fresh_acl_release_and_all_confirmed_digests(tmp_path) -> None:
    result, source, state = _revalidate(tmp_path)
    assert result.pending_state_hash == state.state_hash
    assert result.current_upper_grant_ref.grant_id == "grant:revalidate"
    assert result.current_upper_grant_ref != state.authorization_ceiling_grant_ref
    assert result.confirmed_goal_ids == ("goal:1",)
    assert source.calls == [("kb-a", "kb-b")]
    assert "doc-a" not in repr(result)


@pytest.mark.parametrize(
    "change",
    [
        "name",
        "disabled",
        "unavailable",
        "revision",
        "content",
    ],
)
def test_v4_revalidation_fails_when_confirmed_identity_changes(tmp_path, change: str) -> None:
    first_name = "changed.pdf" if change == "name" else "差旅制度.pdf"
    first = _record_with_documents("kb-a", (("doc-a", first_name, change != "disabled"),))
    if change in {"revision", "content"}:
        original = first.content_version.manifest[0]
        changed = original.model_copy(
            update={
                "revision_id" if change == "revision" else "content_hash": (
                    "revision-changed" if change == "revision" else "b" * 64
                ),
            }
        )
        content = first.content_version.model_copy(update={"manifest": (changed,)})
        first = replace(
            first,
            content_version=content,
            document_index_version=first.document_index_version.model_copy(
                update={
                    "content_manifest_hash": content.manifest_hash,
                }
            ),
            table_fact_index_version=first.table_fact_index_version.model_copy(
                update={
                    "content_manifest_hash": content.manifest_hash,
                }
            ),
        )
    source = FakeSnapshotSource(
        (
            first,
            _record_with_documents("kb-b", (("doc-b", "another-manual.pdf", True),)),
        )
    )
    available = (lambda kb, _doc: kb != "kb-a") if change == "unavailable" else None
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PENDING_DOCUMENT_IDENTITY_CHANGED"
    ):
        _revalidate(tmp_path, source=source, available=available)


def test_v4_revalidation_denied_scope_does_not_read_catalog(tmp_path) -> None:
    source = _source(second_name="another-manual.pdf")
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="SCOPE_NOT_AVAILABLE"):
        _revalidate(
            tmp_path,
            source=source,
            registry=_registry_for_documents(include_second=False),
        )
    assert source.calls == []


def test_v4_revalidation_rejects_changed_seal_before_catalog(tmp_path) -> None:
    _, _, _, issued = _open_v4(tmp_path)
    payload = issued.state.model_dump(mode="json")
    payload["authorization_scope_seal"]["stable_scope_hash"] = "f" * 64
    state = PendingRouteStateV4.model_validate(payload)
    source = _source(second_name="another-manual.pdf")
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="AUTHORIZATION_SCOPE_CHANGED"):
        _revalidate(tmp_path, state=state, source=source)
    assert source.calls == []


def test_v4_revalidation_requires_new_grant_before_catalog(tmp_path) -> None:
    source = _source(second_name="another-manual.pdf")
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="AUTHORIZATION_SCOPE_CHANGED"):
        _revalidate(tmp_path, source=source, grant_id="grant:docs")
    assert source.calls == []


def test_v4_revalidation_rejects_wrong_original_context_before_acl(tmp_path) -> None:
    _, _, _, issued = _open_v4(tmp_path)
    state = issued.state.model_copy(update={"query_envelope_hash": "f" * 64})
    source = _source(second_name="another-manual.pdf")
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="PENDING_DOCUMENT_CONTEXT_CHANGED"):
        _revalidate(tmp_path, state=state, source=source)
    assert source.calls == []


def test_v4_revalidation_checks_every_confirmed_goal(tmp_path) -> None:
    candidate, envelope, packet = _query_context(
        (
            ("总结《差旅制度.pdf》", "knowledge.question_answer"),
            ("总结《产品手册.pdf》", "knowledge.question_answer"),
            ("总结《缺失文档.pdf》", "knowledge.question_answer"),
        )
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a", "kb-b", "kb-c"),
                document_ids=("doc-a", "doc-b", "doc-c"),
            ),
        }
    )
    payload = _registry_for_documents().model_dump(mode="json")
    payload["sources"].append(
        {
            "source_id": "kb_third",
            "source_type": "knowledge",
            "status": "enabled",
            "knowledge_base_ids": ["kb-c"],
            "document_ids": ["doc-c"],
            "attachment_refs": [],
        }
    )
    registry = AgentRunRegistry.model_validate(payload)
    source = FakeSnapshotSource(
        (
            _record_with_documents("kb-a", (("doc-a", "差旅制度.pdf", True),)),
            _record_with_documents("kb-b", (("doc-b", "产品手册.pdf", True),)),
            _record_with_documents("kb-c", (("doc-c", "其他文档.pdf", True),)),
        )
    )
    resolved = _resolved(candidate, (None, None, None))
    goal_ids = {f"g{n}": f"goal:{n}" for n in (1, 2, 3)}
    requirement_ids = {f"g{n}": f"req:{n}" for n in (1, 2, 3)}
    issued = RouteClarificationService(
        _store(tmp_path),
        token_factory=lambda: TOKEN,
    ).open_document_identity_goals_v4(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=goal_ids,
        requirement_ids=requirement_ids,
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
        route_plan_id="route:docs",
        grant_id="grant:docs3",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="explicit_user_selection",
        ),
        now=NOW,
    )
    state = issued.state
    assert [item.goal_id for item in state.confirmed_document_identities] == [
        "goal:1",
        "goal:2",
    ]
    authorization = AuthorizedScopeService(registry)
    kwargs = dict(
        state=state,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=goal_ids,
        requirement_ids=requirement_ids,
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:fresh",
        issued_at=NOW + timedelta(seconds=2),
        document_available=lambda _kb, _doc: True,
    )
    result = authorization.revalidate_goal_document_state_v4(
        **kwargs,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=3),
        ),
    )
    assert result.confirmed_goal_ids == ("goal:1", "goal:2")
    changed = FakeSnapshotSource(
        (
            _record_with_documents("kb-a", (("doc-a", "差旅制度.pdf", True),)),
            _record_with_documents("kb-b", (("doc-b", "换名手册.pdf", True),)),
            _record_with_documents("kb-c", (("doc-c", "其他文档.pdf", True),)),
        )
    )
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PENDING_DOCUMENT_IDENTITY_CHANGED"
    ):
        authorization.revalidate_goal_document_state_v4(
            **kwargs,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                changed,
                clock=lambda: NOW + timedelta(seconds=3),
            ),
        )
