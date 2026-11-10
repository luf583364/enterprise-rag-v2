"""Opt-in per-Goal document authorization binds one ACL and active Release."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    GoalDocumentClarificationProofV1,
    GoalDocumentClarificationProofV2,
    GoalDocumentReplyPreflightV1,
    MultiGoalAuthorizationUnavailable,
    MultiGoalDocumentClarificationRequired,
    MultiGoalDocumentClarificationRequiredV2,
    MultiGoalDocumentSubjectsUnresolved,
)
from app.domain.agent_run.resolver import ResolvedGoalV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.pending_state import hash_authorized_document_id
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.tests.test_authorized_knowledge_base_snapshot import (
    NOW,
    FakeSnapshotSource,
    _record,
)
from app.tests.test_authorized_scope_grant import _registry
from app.tests.test_multi_goal_document_identity import (
    _record_with_documents,
    _with_document_subjects,
)
from app.tests.test_multi_goal_scope_issuance import (
    _CountingProvider,
    _GOAL_REGISTRY,
    _query_context,
    _resolved,
)


def _registry_for_documents(*, include_second: bool = True) -> AgentRunRegistry:
    payload = _registry().model_dump(mode="json")
    payload["sources"][0]["knowledge_base_ids"] = ["kb-a"]
    payload["sources"][0]["document_ids"] = ["doc-a"]
    if include_second:
        payload["sources"].append(
            {
                "source_id": "kb_second",
                "source_type": "knowledge",
                "status": "enabled",
                "knowledge_base_ids": ["kb-b"],
                "document_ids": ["doc-b"],
                "attachment_refs": [],
            }
        )
    return AgentRunRegistry.model_validate(payload)


def _case():
    candidate, envelope, packet = _query_context(
        (
            ("总结《差旅制度.pdf》", "knowledge.question_answer"),
            ("总结《产品手册.pdf》", "knowledge.question_answer"),
        )
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a", "kb-b"),
                document_ids=("doc-a", "doc-b"),
            )
        }
    )
    return candidate, envelope, packet


def _source(*, second_name: str = "产品手册.pdf") -> FakeSnapshotSource:
    return FakeSnapshotSource(
        (
            _record_with_documents("kb-a", (("doc-a", "差旅制度.pdf", True),)),
            _record_with_documents("kb-b", (("doc-b", second_name, True),)),
        )
    )


def _same_goal_subject_case():
    candidate, envelope, packet = _query_context(
        (
            (
                "列出《差旅制度.pdf》和《产品手册.pdf》的资料",
                "knowledge.question_answer",
            ),
        )
    )
    candidate = _with_document_subjects(
        candidate,
        packet.effective_query,
        ("差旅制度.pdf", "产品手册.pdf"),
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a", "kb-b"),
                document_ids=("doc-a", "doc-b"),
            ),
        }
    )
    return candidate, envelope, packet


def test_same_goal_document_subjects_get_pair_bound_initial_grant() -> None:
    candidate, envelope, packet = _same_goal_subject_case()
    source = _source()
    provider = _CountingProvider(_registry_for_documents())
    decision = AuthorizedScopeService(
        provider.registry,
        registry_provider=provider,
    ).authorize_goal_document_subjects_v2(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None,)),
        goal_ids={"g1": "goal:1"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:subjects",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )

    assert provider.calls == 1
    assert source.calls == [("kb-a", "kb-b")]
    assert decision.grant.scope_outcome == "full"
    assert decision.grant.goal_grants[0].knowledge_base_ids == ("kb-a", "kb-b")
    assert decision.grant.goal_grants[0].document_ids == ("doc-a", "doc-b")
    assert [
        (
            item.goal_id,
            item.subject_binding.subject_id,
            item.subject_binding.binding.kb_id,
            item.subject_binding.binding.document_id,
        )
        for item in decision.subject_bindings
    ] == [
        ("goal:1", "subject-1", "kb-a", "doc-a"),
        ("goal:1", "subject-2", "kb-b", "doc-b"),
    ]
    assert decision.request_upper_grant_hash
    assert decision.knowledge_snapshot_hash
    assert len(decision.decision_hash) == 64
    with pytest.raises(ValueError, match="authorized Goal subset"):
        replace(decision, subject_bindings=decision.subject_bindings[:1])
    with pytest.raises(ValueError, match="unavailable"):
        decision.grant.to_execution_ref()


def test_same_goal_document_subject_denial_precedes_catalog_and_missing_is_non_executable() -> None:
    candidate, envelope, packet = _same_goal_subject_case()
    denied_source = _source()
    denied = AuthorizedScopeService(
        _registry_for_documents(include_second=False),
    ).authorize_goal_document_subjects_v2(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None,)),
        goal_ids={"g1": "goal:1"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:denied",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            denied_source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    assert denied.grant.scope_outcome == "denied"
    assert denied.subject_bindings == ()
    assert denied_source.calls == []

    missing_source = _source(second_name="另一本手册.pdf")
    with pytest.raises(MultiGoalDocumentSubjectsUnresolved) as caught:
        AuthorizedScopeService(_registry_for_documents()).authorize_goal_document_subjects_v2(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None,)),
            goal_ids={"g1": "goal:1"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:missing",
            issued_at=NOW,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                missing_source,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
            document_available=lambda _kb, _doc: True,
        )
    assert caught.value.candidate_ids == ("g1",)
    assert "另一本手册" not in str(caught.value)


def _issue(*, registry=None, source=None, document_available=None, snapshot_service=None):
    candidate, envelope, packet = _case()
    registry = registry or _registry_for_documents()
    source = source or _source()
    provider = _CountingProvider(registry)
    decision = AuthorizedScopeService(
        registry,
        registry_provider=provider,
    ).authorize_goal_document_instances(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:multi",
        issued_at=NOW,
        snapshot_service=snapshot_service
        or AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=document_available or (lambda _kb, _doc: True),
    )
    return decision, provider, source


def test_two_goals_receive_distinct_document_and_source_subsets() -> None:
    decision, provider, source = _issue()
    grant = decision.grant

    assert provider.calls == 1
    assert source.calls == [("kb-a", "kb-b")]
    assert grant.scope_outcome == "full"
    assert grant.knowledge_base_ids == ("kb-a", "kb-b")
    assert grant.document_ids == ("doc-a", "doc-b")
    assert [item.knowledge_base_ids for item in grant.goal_grants] == [
        ("kb-a",),
        ("kb-b",),
    ]
    assert [item.document_ids for item in grant.goal_grants] == [
        ("doc-a",),
        ("doc-b",),
    ]
    assert [item.authorized_source_ids for item in grant.goal_grants] == [
        ("kb_default",),
        ("kb_second",),
    ]
    assert [item.goal_id for item in decision.document_bindings] == [
        "goal:1",
        "goal:2",
    ]
    assert [item.binding.revision_id for item in decision.document_bindings] == [
        "revision-doc-a",
        "revision-doc-b",
    ]
    assert decision.request_upper_grant_hash
    assert decision.knowledge_snapshot_hash
    with pytest.raises(ValueError, match="unavailable"):
        grant.to_ref()


def test_missing_exact_document_only_returns_safe_clarification_ids() -> None:
    source = _source(second_name="另一本手册.pdf")
    candidate, envelope, packet = _case()
    registry = _registry_for_documents()
    with pytest.raises(MultiGoalDocumentClarificationRequired) as caught:
        AuthorizedScopeService(registry).authorize_goal_document_instances(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None, None)),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:multi",
            issued_at=NOW,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                source,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
            document_available=lambda _kb, _doc: True,
        )
    assert caught.value.candidate_ids == ("g2",)
    assert "另一本" not in str(caught.value)
    proof = caught.value.proof
    assert isinstance(proof, GoalDocumentClarificationProofV1)
    assert proof.schema_version == "goal-document-clarification-proof.v1"
    assert proof.query_envelope_hash == canonical_sha256(envelope)
    assert proof.unresolved_candidate_ids == ("g2",)
    assert proof.unresolved_goal_ids == ("goal:2",)
    assert proof.request_upper_grant_ref.grant_version != "authorized-scope-grant.v3"
    assert "另一本" not in proof.model_dump_json()
    assert "doc-a" not in proof.model_dump_json()
    assert "doc-b" not in proof.model_dump_json()
    assert len(proof.proof_hash) == 64
    forged = proof.model_dump(mode="json")
    forged["request_upper_grant_ref"]["grant_version"] = "authorized-scope-grant.v3"
    with pytest.raises(ValidationError, match="non-executable"):
        GoalDocumentClarificationProofV1.model_validate(forged)


def test_v2_proof_seals_upper_scope_and_initial_confirmed_document() -> None:
    candidate, envelope, packet = _case()
    source = _source(second_name="另一本手册.pdf")
    with pytest.raises(MultiGoalDocumentClarificationRequiredV2) as caught:
        AuthorizedScopeService(_registry_for_documents()).authorize_goal_document_clarification_v2(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None, None)),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            requirement_ids={"g1": "req:1", "g2": "req:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:multi",
            issued_at=NOW,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                source,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
            document_available=lambda _kb, _doc: True,
        )
    proof = caught.value.proof
    assert isinstance(proof, GoalDocumentClarificationProofV2)
    assert proof.unresolved_goal_ids == ("goal:2",)
    assert proof.authorization_scope_seal.original_grant_ref == proof.request_upper_grant_ref
    assert [
        (item.goal_id, item.requirement_id, item.candidate_id)
        for item in proof.confirmed_document_identities
    ] == [("goal:1", "req:1", "g1")]
    assert proof.confirmed_document_identities[0].release_id_sha256 == (
        hash_authorized_document_id("release_id", "release-kb-a-12")
    )
    assert "差旅制度.pdf" not in proof.model_dump_json()
    assert "doc-a" not in proof.model_dump_json()
    assert "kb-a" not in proof.model_dump_json()
    forged = proof.model_dump(mode="json")
    forged["authorization_scope_seal"]["original_grant_ref"]["grant_hash"] = "f" * 64
    with pytest.raises(ValidationError, match="seal"):
        GoalDocumentClarificationProofV2.model_validate(forged)


def test_v2_proof_does_not_read_catalog_after_permission_denial() -> None:
    candidate, envelope, packet = _case()
    source = _source(second_name="另一本手册.pdf")
    decision = AuthorizedScopeService(
        _registry_for_documents(include_second=False)
    ).authorize_goal_document_clarification_v2(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:multi",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    assert decision.grant.scope_outcome == "denied"
    assert source.calls == []


def test_reply_preflight_reuses_all_goal_acl_and_current_release_projection() -> None:
    candidate, envelope, packet = _case()
    source = _source(second_name="另一本手册.pdf")
    provider = _CountingProvider(_registry_for_documents())
    preflight = AuthorizedScopeService(
        _registry_for_documents(),
        registry_provider=provider,
    ).preflight_goal_document_reply(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:reply",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
        target_candidate_id="g2",
        reply_text="另一本手册.pdf",
    )
    assert isinstance(preflight, GoalDocumentReplyPreflightV1)
    assert preflight.target_goal_id == "goal:2"
    assert preflight.match.binding is not None
    assert preflight.match.binding.document_id == "doc-b"
    assert preflight.match.binding.release_id == "release-kb-b-12"
    assert preflight.request_upper_grant_ref.grant_version != "authorized-scope-grant.v3"
    assert provider.calls == 1
    assert source.calls == [("kb-a", "kb-b")]
    assert "另一本手册.pdf" not in repr(preflight)


def test_reply_preflight_does_not_resolve_other_goal_or_guess_a_name() -> None:
    candidate, envelope, packet = _case()
    source = _source(second_name="另一本手册.pdf")
    service = AuthorizedScopeService(_registry_for_documents())
    kwargs = dict(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:reply",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PER_GOAL_DOCUMENT_TARGET_UNAVAILABLE"
    ):
        service.preflight_goal_document_reply(
            **kwargs,
            target_candidate_id="g1",
            reply_text="另一本手册.pdf",
        )
    missing = service.preflight_goal_document_reply(
        **kwargs,
        target_candidate_id="g2",
        reply_text="请找另一本手册.pdf",
    )
    assert missing.match.binding is None
    assert missing.match.missing_requirements == ("document_identity",)


def test_reply_preflight_denied_acl_never_reads_document_snapshot() -> None:
    candidate, envelope, packet = _case()
    source = _source(second_name="另一本手册.pdf")
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="SCOPE_NOT_AVAILABLE"):
        AuthorizedScopeService(
            _registry_for_documents(include_second=False)
        ).preflight_goal_document_reply(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None, None)),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:reply",
            issued_at=NOW,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                source,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
            document_available=lambda _kb, _doc: True,
            target_candidate_id="g2",
            reply_text="另一本手册.pdf",
        )
    assert source.calls == []


def test_reply_preflight_local_acl_denial_precedes_snapshot_read() -> None:
    candidate, envelope, packet = _case()
    source = _source(second_name="另一本手册.pdf")

    class DenySecondGoal(AuthorizedScopeService):
        def authorize(self, *, resolved, **kwargs):
            issued = super().authorize(resolved=resolved, **kwargs)
            if isinstance(resolved, ResolvedGoalV1) and resolved.candidate_id == "g2":
                return issued.model_copy(update={"scope_outcome": "denied"})
            return issued

    with pytest.raises(MultiGoalAuthorizationUnavailable, match="SCOPE_NOT_AVAILABLE"):
        DenySecondGoal(_registry_for_documents()).preflight_goal_document_reply(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None, None)),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:reply",
            issued_at=NOW,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                source,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
            document_available=lambda _kb, _doc: True,
            target_candidate_id="g2",
            reply_text="另一本手册.pdf",
        )
    assert source.calls == []


def test_reply_preflight_duplicate_name_and_wrong_release_fail_closed() -> None:
    candidate, envelope, packet = _case()
    kwargs = dict(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:reply",
        issued_at=NOW,
        document_available=lambda _kb, _doc: True,
        target_candidate_id="g2",
        reply_text="差旅制度.pdf",
    )
    duplicate = _source(second_name="差旅制度.pdf")
    preflight = AuthorizedScopeService(_registry_for_documents()).preflight_goal_document_reply(
        **kwargs,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            duplicate,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
    )
    assert preflight.match.binding is None
    assert preflight.match.missing_requirements == ("document_identity",)

    wrong_release = FakeSnapshotSource(
        (
            _record_with_documents("kb-a", (("doc-a", "差旅制度.pdf", True),)),
            _record("kb-b", 1, active_release_id="release-other"),
        )
    )
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
    ):
        AuthorizedScopeService(_registry_for_documents()).preflight_goal_document_reply(
            **kwargs,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                wrong_release,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
        )


def test_local_permission_denial_precedes_document_missing_signal() -> None:
    source = _source(second_name="另一本手册.pdf")
    candidate, envelope, packet = _case()
    registry = _registry_for_documents()

    class DenySecondGoal(AuthorizedScopeService):
        def authorize(self, *, resolved, **kwargs):
            issued = super().authorize(resolved=resolved, **kwargs)
            if isinstance(resolved, ResolvedGoalV1) and resolved.candidate_id == "g2":
                return issued.model_copy(update={"scope_outcome": "denied"})
            return issued

    decision = DenySecondGoal(registry).authorize_goal_document_instances(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:multi",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    assert decision.grant.scope_outcome == "denied"
    assert source.calls == []


def test_forged_snapshot_cannot_issue_clarification_proof() -> None:
    source = _source(second_name="另一本手册.pdf")
    genuine = AuthorizedKnowledgeBaseSnapshotService(
        source,
        clock=lambda: NOW + timedelta(seconds=1),
    )

    class WrongGrantSnapshot:
        def capture(self, **kwargs):
            captured = genuine.capture(**kwargs)
            return replace(
                captured,
                snapshot=captured.snapshot.model_copy(
                    update={
                        "scope_grant_hash": "f" * 64,
                    }
                ),
            )

    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
    ):
        _issue(source=source, snapshot_service=WrongGrantSnapshot())


def test_permission_denial_terminates_before_document_snapshot_read() -> None:
    source = _source()
    decision, _, source = _issue(
        registry=_registry_for_documents(include_second=False), source=source
    )
    assert decision.grant.scope_outcome == "denied"
    assert all(item.outcome == "denied" for item in decision.grant.goal_grants)
    assert decision.document_bindings == ()
    assert source.calls == []


def test_release_mismatch_and_live_disable_fail_without_a_success_grant() -> None:
    source = FakeSnapshotSource(
        (
            _record_with_documents("kb-a", (("doc-a", "差旅制度.pdf", True),)),
            _record("kb-b", 1, active_release_id="release-other"),
        )
    )
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
    ):
        _issue(source=source)

    with pytest.raises(MultiGoalDocumentClarificationRequired) as caught:
        _issue(document_available=lambda kb, _doc: kb != "kb-b")
    assert caught.value.candidate_ids == ("g2",)


@pytest.mark.parametrize("tamper", ["document_id", "release_id", "grant_hash"])
def test_forged_snapshot_projection_cannot_broaden_goal_grant(tamper: str) -> None:
    source = _source()
    genuine = AuthorizedKnowledgeBaseSnapshotService(
        source,
        clock=lambda: NOW + timedelta(seconds=1),
    )

    class TamperedSnapshotService:
        def capture(self, **kwargs):
            captured = genuine.capture(**kwargs)
            if tamper == "grant_hash":
                return replace(
                    captured,
                    snapshot=captured.snapshot.model_copy(
                        update={
                            "scope_grant_hash": "f" * 64,
                        }
                    ),
                )
            first, second = captured.document_identities
            altered = second.model_copy(
                update={
                    tamper: "doc-outside" if tamper == "document_id" else "release-other",
                }
            )
            return replace(captured, document_identities=(first, altered))

    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
    ):
        _issue(source=source, snapshot_service=TamperedSnapshotService())


def test_attachment_selection_cannot_enter_document_only_binding() -> None:
    candidate, envelope, packet = _case()
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                attachment_refs=("att-a", "att-b"),
            )
        }
    )
    registry = _registry_for_documents()
    source = _source()
    provider = _CountingProvider(registry)
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
    ):
        AuthorizedScopeService(
            registry, registry_provider=provider
        ).authorize_goal_document_instances(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None, None)),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:multi",
            issued_at=NOW,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                source,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
            document_available=lambda _kb, _doc: True,
        )
    assert provider.calls == 0
    assert source.calls == []


def test_ten_document_goals_keep_ten_independent_authorized_subsets() -> None:
    document_ids = tuple(f"doc-{i:02d}" for i in range(10))
    candidate, envelope, packet = _query_context(
        tuple((f"总结《制度{i:02d}.pdf》", "knowledge.question_answer") for i in range(10))
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a",),
                document_ids=document_ids,
            )
        }
    )
    payload = _registry_for_documents(include_second=False).model_dump(mode="json")
    payload["sources"][0]["document_ids"] = document_ids
    registry = AgentRunRegistry.model_validate(payload)
    provider = _CountingProvider(registry)
    source = FakeSnapshotSource(
        (
            _record_with_documents(
                "kb-a",
                tuple(
                    (document_id, f"制度{i:02d}.pdf", True)
                    for i, document_id in enumerate(document_ids)
                ),
            ),
        )
    )
    decision = AuthorizedScopeService(
        registry,
        registry_provider=provider,
    ).authorize_goal_document_instances(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None,) * 10),
        goal_ids={f"g{i + 1}": f"goal:{i + 1}" for i in range(10)},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:ten",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )

    assert provider.calls == 1
    assert source.calls == [("kb-a",)]
    assert [item.document_ids for item in decision.grant.goal_grants] == [
        (document_id,) for document_id in document_ids
    ]
    assert len(decision.document_bindings) == 10
