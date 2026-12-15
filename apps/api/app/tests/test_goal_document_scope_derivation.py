"""KB QUERY authority derives exact request-only documents, never a registry rewrite."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    MultiGoalAuthorizationUnavailable,
    MultiGoalDocumentSubjectsUnresolved,
)
from app.application.evidence.goal_revision_full_text_evidence import (
    build_goal_revision_full_text_evidence,
)
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidationError
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.understanding import parse_understanding_candidate_v2
from app.domain.agent_run.resolver import resolve_goal_document_subjects
import json
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_knowledge_revision_full_text import GOALS, _case as _fulltext
from app.tests.test_multi_goal_document_authorization import (
    _registry_for_documents,
    _same_goal_subject_case,
    _source,
)
from app.tests.test_multi_goal_document_identity import _record_with_documents
from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _resolved


def _authorize(
    *,
    cross_kb=True,
    one_source=False,
    enabled=True,
    query_permission=True,
    available=True,
    filtered=False,
    ambiguous=False,
):
    candidate, envelope, packet = _same_goal_subject_case()
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="all_authorized")}
    )
    payload = _registry_for_documents(include_second=cross_kb).model_dump(mode="json")
    for source in payload["sources"]:
        source["document_ids"] = []
    if one_source:
        payload["sources"][0]["knowledge_base_ids"] = ["kb-a", "kb-b"]
        payload["sources"] = [payload["sources"][0]]
    if filtered:
        payload["sources"][0]["document_ids"] = ["doc-a"]
        payload["sources"] = [payload["sources"][0]]
    registry = type(_registry_for_documents()).model_validate(payload)
    source = (
        _source(second_name="差旅制度.pdf" if ambiguous else "产品手册.pdf")
        if cross_kb
        else FakeSnapshotSource(
            (
                _record_with_documents(
                    "kb-a", (("doc-a", "差旅制度.pdf", True), ("doc-b", "产品手册.pdf", True))
                ),
            )
        )
    )
    auth = AuthorizedScopeService(
        registry,
        document_full_text_goal_enabled=enabled,
        upper_grant_decorator=lambda _env, grant, _at: grant.model_copy(
            update={"knowledge_query_capability_granted": query_permission}
        ),
    )
    kwargs = dict(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None,)),
        goal_ids={"g1": "goal:1"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:derived",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source, clock=lambda: NOW + timedelta(seconds=1)
        ),
        document_available=lambda _kb, _doc: available,
    )
    return auth, kwargs, registry, source


@pytest.mark.parametrize("cross_kb,one_source", ((False, False), (True, False), (True, True)))
def test_exact_pair_derivation_leaves_parent_and_global_registry_unchanged(cross_kb, one_source):
    auth, kwargs, registry, source = _authorize(cross_kb=cross_kb, one_source=one_source)
    before = canonical_sha256(registry)
    decision = auth.authorize_goal_document_subjects_v2(**kwargs)
    grant = decision.grant
    proof = grant.document_scope_derivation
    assert proof is not None and not proof.parent_grant.document_ids
    assert (
        grant.parent_grant_hash
        == proof.parent_grant.grant_hash
        == decision.request_upper_grant_hash
    )
    assert proof.catalog_snapshot.snapshot_hash == decision.knowledge_snapshot_hash
    assert grant.document_ids == grant.goal_grants[0].document_ids == ("doc-a", "doc-b")
    assert {(p.source_id, p.identity.kb_id, p.identity.document_id) for p in proof.pairs} == (
        {
            ("kb_default", "kb-a", "doc-a"),
            ("kb_default" if one_source else "kb_second", "kb-b", "doc-b"),
        }
        if cross_kb
        else {("kb_default", "kb-a", "doc-a"), ("kb_default", "kb-a", "doc-b")}
    )
    assert canonical_sha256(registry) == before
    assert all(not item.document_ids for item in registry.sources)
    assert source.calls == [("kb-a", "kb-b") if cross_kb else ("kb-a",)]
    assert AuthorizedScopeGrantV3.model_validate(grant.model_dump()) == grant


@pytest.mark.parametrize("enabled,query_permission", ((False, True), (True, False)))
def test_no_flag_or_query_authority_stops_before_catalog(enabled, query_permission):
    auth, kwargs, _, source = _authorize(enabled=enabled, query_permission=query_permission)
    with pytest.raises(MultiGoalAuthorizationUnavailable):
        auth.authorize_goal_document_subjects_v2(**kwargs)
    assert source.calls == []


@pytest.mark.parametrize(
    "options", ({"available": False}, {"ambiguous": True}, {"cross_kb": False, "filtered": True})
)
def test_disabled_ambiguous_or_filtered_document_never_becomes_a_grant(options):
    auth, kwargs, _, _ = _authorize(**options)
    with pytest.raises(MultiGoalDocumentSubjectsUnresolved):
        auth.authorize_goal_document_subjects_v2(**kwargs)


@pytest.mark.anyio
@pytest.mark.parametrize("intent", ("summary", "comparison"))
async def test_kb_wide_scope_runs_exact_fulltext_then_original_evidence_date_gate(intent):
    extras = (
        (("doc-b", "second.md", b"second complete document"),) if intent == "comparison" else ()
    )
    handoff, runtime, blobs, source, _, access = _fulltext(
        derive_scope=True,
        output_intent=intent,
        extra_documents=extras,
        synthesis_enabled=intent == "comparison",
    )
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    result = outcome.batch.results[0]
    assert result.status == "ok", result.error
    assert blobs.calls == len(extras) + 1 and access.calls == []
    assert len(result.typed_payload.documents) == len(extras) + 1
    proof = handoff.grant.document_scope_derivation
    assert {doc.identity for doc in result.typed_payload.documents} == {
        pair.identity for pair in proof.pairs
    }
    snapshots = AuthorizedKnowledgeBaseSnapshotService(
        source, clock=lambda: NOW + timedelta(seconds=3)
    )
    evidence = build_goal_revision_full_text_evidence(
        handoff,
        outcome,
        snapshots,
        SimpleNamespace(active_date_review_for_identity=lambda _identity, _ref: None),
        NOW + timedelta(seconds=4),
    )
    assert evidence.entries[0].reason_codes == ("DOCUMENT_BUSINESS_DATE_UNKNOWN",)
    assert not evidence.items  # Derived authority cannot bypass the existing review policy.


@pytest.mark.anyio
async def test_stripped_proof_or_changed_source_stops_before_document_io():
    handoff, runtime, blobs, _, _, _ = _fulltext(derive_scope=True)
    grant = handoff.grant.model_copy(update={"document_scope_derivation": None})
    forged = replace(handoff.document_decision, grant=grant)
    with pytest.raises(RoutePlanValidationError):
        MultiGoalRoutePlanValidator(GOALS).validate_v3(
            handoff.route,
            grant=grant,
            envelope=handoff.envelope,
            packet=handoff.packet,
            resolved=handoff.resolved,
            goal_ids=handoff.goal_ids,
            document_decision=forged,
        )
    assert blobs.calls == 0
    proof = handoff.grant.document_scope_derivation
    pair = proof.pairs[0]
    changed = proof.model_copy(
        update={"pairs": (pair.model_copy(update={"source_id": "not-authorized"}),)}
    )
    with pytest.raises(ValueError):
        AuthorizedScopeGrantV3.model_validate(
            handoff.grant.model_dump() | {"document_scope_derivation": changed.model_dump()}
        )
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    assert outcome.batch.results[0].status == "ok"  # Original proof is still usable.


@pytest.mark.anyio
async def test_current_release_change_and_expiry_fail_evidence_independently():
    handoff, runtime, _, source, _, _ = _fulltext(derive_scope=True)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    record = source.records[0]
    source.records = (
        replace(record, knowledge_base=record.knowledge_base.model_copy(update={"row_version": 2})),
    )
    with pytest.raises(ValueError, match="DOCUMENT_DERIVATION_INVALID"):
        build_goal_revision_full_text_evidence(
            handoff,
            outcome,
            AuthorizedKnowledgeBaseSnapshotService(
                source, clock=lambda: NOW + timedelta(seconds=3)
            ),
            SimpleNamespace(active_date_review_for_identity=lambda _identity, _ref: None),
            NOW + timedelta(seconds=4),
        )
    proof = handoff.grant.document_scope_derivation
    with pytest.raises(ValueError):
        proof.require_current(
            handoff.grant,
            outcome.knowledge_scopes[0].snapshot,
            tuple(pair.identity for pair in proof.pairs),
            at=handoff.grant.expires_at,
        )


def test_explicit_document_grant_retains_legacy_serialization_hash():
    handoff, *_ = _fulltext()
    grant = handoff.grant
    assert grant.document_scope_derivation is None
    assert "document_scope_derivation" not in grant.model_dump()
    assert grant.grant_hash == canonical_sha256(
        grant.model_dump(mode="json", exclude={"document_scope_derivation"})
    )


@pytest.mark.anyio
async def test_cancelled_derived_request_cannot_read_or_replay_body():
    handoff, runtime, blobs, _, _, _ = _fulltext(derive_scope=True)
    token = ExecutionCancellation()
    token.cancel("USER_CANCELLED")
    with pytest.raises(ExecutionScopeViolation, match="GOAL_EXECUTION_CANCELLED"):
        await runtime.execute_goal_handoff(
            handoff, max_calls=1, max_elapsed_ms=20_000, cancellation=token
        )
    assert blobs.calls == 0 and not runtime._goal_replay


@pytest.mark.parametrize("intent", ("summary", "comparison"))
@pytest.mark.parametrize("wrong_position", (False, True))
def test_missing_model_span_uses_unique_literal_not_a_title_guess(intent, wrong_position):
    auth, kwargs, _, _ = _authorize()
    candidate = kwargs["resolved"].candidate.model_dump(mode="json")
    goal = candidate["goal_candidates"][0]
    goal["output_intent"] = intent
    for subject in goal["subject_mentions"]:
        subject["span"] = {"start": 1, "end": 2} if wrong_position else None
    normalized = parse_understanding_candidate_v2(
        json.dumps(candidate, ensure_ascii=False), effective_query=kwargs["packet"].effective_query
    )
    assert all(
        subject.span is not None for subject in normalized.goal_candidates[0].subject_mentions
    )
    decision = auth.authorize_goal_document_subjects_v2(
        **(kwargs | {"resolved": _resolved(normalized, (None,))})
    )
    assert decision.grant.document_ids == ("doc-a", "doc-b")
    # A shortened or absent label remains unbound, even when it resembles a real title.
    candidate["goal_candidates"][0]["subject_mentions"][0]["label"] = "差旅制度"
    plain = kwargs["packet"].effective_query.replace("《", "").replace("》", "")
    candidate["goal_candidates"][0]["requirement_span"] = {"start": 0, "end": len(plain)}
    for subject in candidate["goal_candidates"][0]["subject_mentions"]:
        subject["span"] = None
    shortened = parse_understanding_candidate_v2(
        json.dumps(candidate, ensure_ascii=False), effective_query=plain
    )
    assert not resolve_goal_document_subjects(
        shortened,
        plain,
        tuple(pair.identity for pair in decision.grant.document_scope_derivation.pairs),
        document_available=lambda _kb, _doc: True,
    )[0].subject_bindings


@pytest.mark.parametrize("label", ("missing title", "归纳比较"))
def test_absent_or_ambiguous_subject_span_is_not_invented(label):
    from app.tests.test_multi_goal_scope_issuance import _query_context

    candidate, _, packet = _query_context(((f"{label} / {label}", "knowledge.question_answer"),))
    payload = candidate.model_dump(mode="json")
    payload["goal_candidates"][0]["subject_mentions"] = [
        {"subject_id": "s1", "label": label if label != "missing title" else "not in input"}
    ]
    normalized = parse_understanding_candidate_v2(
        json.dumps(payload), effective_query=packet.effective_query
    )
    assert normalized.goal_candidates[0].subject_mentions[0].span is None


@pytest.mark.parametrize("intent", ("summary", "comparison"))
def test_explicit_filenames_outrank_content_topics_without_granting_access(intent):
    auth, kwargs, _, _ = _authorize()
    payload = kwargs["resolved"].candidate.model_dump(mode="json")
    goal = payload["goal_candidates"][0]
    goal["output_intent"] = intent
    original_objective = goal["objective"]
    goal["subject_mentions"] = [{"subject_id": "topic", "label": "content focus"}]
    candidate = parse_understanding_candidate_v2(
        json.dumps(payload), effective_query=kwargs["packet"].effective_query
    )
    normalized = candidate.goal_candidates[0]
    assert normalized.objective == original_objective and normalized.output_intent == intent
    assert [item.label for item in normalized.subject_mentions] == ["差旅制度.pdf", "产品手册.pdf"]
    assert all(item.span is not None for item in normalized.subject_mentions)
    decision = auth.authorize_goal_document_subjects_v2(
        **(kwargs | {"resolved": _resolved(candidate, (None,))})
    )
    assert decision.grant.document_ids == ("doc-a", "doc-b")
    denied_auth, denied_kwargs, _, source = _authorize(query_permission=False)
    with pytest.raises(MultiGoalAuthorizationUnavailable):
        denied_auth.authorize_goal_document_subjects_v2(
            **(denied_kwargs | {"resolved": _resolved(candidate, (None,))})
        )
    assert source.calls == []


def test_quoted_document_slots_do_not_reclassify_ordinary_conversation():
    from app.tests.test_multi_goal_scope_issuance import _query_context

    candidate, _, packet = _query_context(
        (("介绍《fiction.pdf》的书名翻译", "conversation.social_reply"),)
    )
    payload = candidate.model_dump(mode="json")
    payload["goal_candidates"][0]["subject_mentions"] = []
    result = parse_understanding_candidate_v2(
        json.dumps(payload), effective_query=packet.effective_query
    )
    assert not result.goal_candidates[0].subject_mentions
    assert result.goal_candidates[0].goal_type == "conversation.social_reply"
