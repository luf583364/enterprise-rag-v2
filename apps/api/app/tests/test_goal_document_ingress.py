"""Goal-only pre-admission boundary, with old Evidence consumers unchanged."""

from datetime import timedelta

import pytest

from app.application.evidence.evidence_assembler import EvidenceAssembler, EvidenceIngressError
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.conversation.goal_continuation_service import (
    goal_semantics_hash,
    restore_completed_goals,
)
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_result import DocumentExcerpt, DocumentExcerptsPayload
from app.domain.agent_run.goal_execution_result import (
    GoalExecutionBatchV1,
    GoalToolResponseV1,
    GoalToolResultV1,
)
from app.domain.agent_run.goal_execution_plan import GoalNodeScopeBindingV1
from app.domain.agent_run.goal_continuation import (
    CompletedGoalRecordV1,
    GoalContinuationCheckpointV1,
    GoalExecutionBatchV2,
    continuation_authority_hash,
)
from app.domain.evidence.normalizers import default_normalizer_registry, document_support_contents
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1, KnowledgeSkillSourceV1
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_multi_goal_document_authorization import _record_with_documents
from app.tests.test_multi_goal_result_binding import (
    _ten_goal_context,
    _FakeGoalTool,
    _independent_context,
)
from app.tests.test_multi_goal_runtime_handoff import _handoff_runtime
from app.tests.test_goal_continuation import _checkpoint, _resume


def _assembler():
    return EvidenceAssembler(default_normalizer_registry())


async def _real_inputs(tmp_path):
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    return (
        outcome.batch,
        dict(
            compilation=outcome.compilation,
            grant=handoff.grant,
            scopes=outcome.knowledge_scopes,
            assessed_at=NOW + timedelta(seconds=2),
        ),
        retrieval,
    )


def _rebuild_batch(batch, results):
    return GoalExecutionBatchV1.build(
        **{
            **batch.model_dump(exclude={"content_hash", "disposition", "results"}),
            "results": tuple(results),
        }
    )


def _change_result(result, **updates):
    return GoalToolResultV1.build(**{**result.model_dump(exclude={"content_hash"}), **updates})


@pytest.mark.anyio
async def test_real_adapter_proof_reaches_goal_normalization_without_old_grant_cast(tmp_path):
    batch, inputs, retrieval = await _real_inputs(tmp_path)
    output = _assembler().ingest_goal_documents(batch, **inputs)
    assert {c.goal_id for c in output.candidates} == {r.goal_id for r in batch.results}
    assert {c.content.file_id for c in output.candidates} == {"doc-a", "doc-b"}
    assert output.batch_hash == batch.content_hash
    assert output.compilation_hash == inputs["compilation"].content_hash
    assert not hasattr(output, "sufficiency_decision") and not hasattr(output, "citation_catalog")
    assert len(retrieval.calls) == 2  # Evidence does no extra retrieval.
    assert (
        output.candidates[0].content == document_support_contents(batch.results[0].typed_payload)[0]
    )
    with pytest.raises(EvidenceIngressError, match="MALFORMED_EXECUTION_BATCH"):
        _assembler().ingest(batch, None)
    with pytest.raises(ValueError):
        inputs["grant"].to_execution_ref()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "swapped",
        "forged_hash",
        "source_missing",
        "source_version",
        "release",
        "document",
        "denied",
        "expired",
        "request",
    ],
)
async def test_goal_ingress_refuses_mismatched_or_revoked_inputs(tmp_path, case):
    batch, inputs, _ = await _real_inputs(tmp_path)
    first, second = batch.results
    if case == "missing":
        batch = _rebuild_batch(batch, [first])
    elif case == "swapped":
        batch = _rebuild_batch(batch, [_change_result(first, goal_id=second.goal_id), second])
    elif case == "forged_hash":
        batch = batch.model_copy(update={"content_hash": "0" * 64})
    elif case == "source_missing":
        inputs["scopes"] = inputs["scopes"][:1]
    elif case == "source_version":
        batch = _rebuild_batch(
            batch, [_change_result(first, source_versions={"kb:kb-a": "wrong"}), second]
        )
    elif case in {"release", "document"}:
        excerpt = first.typed_payload.excerpts[0]
        changes = (
            {"kb_release_id": "other-release"}
            if case == "release"
            else {"document_id": "other-document"}
        )
        excerpt = excerpt.model_copy(
            update={
                "knowledge_base_lineage": excerpt.knowledge_base_lineage.model_copy(update=changes),
                **({"file_id": "other-document"} if case == "document" else {}),
            }
        )
        payload = first.typed_payload.model_copy(update={"excerpts": (excerpt,)})
        batch = _rebuild_batch(batch, [_change_result(first, typed_payload=payload), second])
    elif case == "denied":
        denied = _change_result(
            first, status="denied", typed_payload=None, error_code="ACCESS_DENIED"
        )
        # A node-level refusal must not contaminate its independent sibling (P5).
        partial = _rebuild_batch(batch, [denied, second])
        assert partial.disposition == "partial"
        result = _assembler().ingest_goal_documents(partial, **inputs)
        assert result.normalized_node_ids == (second.node_id,)
        assert result.non_candidate_node_ids == (first.node_id,)
        assert {c.goal_id for c in result.candidates} == {second.goal_id}
        assert {c.content.file_id for c in result.candidates} == {"doc-b"}
        refused = _rebuild_batch(
            batch,
            [
                denied,
                _change_result(
                    second, status="denied", typed_payload=None, error_code="ACCESS_DENIED"
                ),
            ],
        )
        assert refused.disposition == "denied"
        with pytest.raises(ValueError, match="GOAL_EVIDENCE_PERMISSION_DENIED"):
            _assembler().ingest_goal_documents(refused, **inputs)
        return
    elif case == "expired":
        inputs["assessed_at"] = inputs["grant"].expires_at
    elif case == "request":
        batch = batch.model_copy(update={"request_id": "other-request"})
    # Snapshot mismatches use the existing RuntimeError subclass; other boundary errors are ValueError.
    with pytest.raises((ValueError, RuntimeError)):
        _assembler().ingest_goal_documents(batch, **inputs)


@pytest.mark.anyio
@pytest.mark.parametrize("status", ["failed", "empty", "blocked", "denied"])
async def test_goal_without_facts_never_borrows_sibling_candidates(tmp_path, status):
    batch, inputs, _ = await _real_inputs(tmp_path)
    first, second = batch.results
    first = _change_result(
        first,
        status=status,
        typed_payload=None,
        error_code=None if status == "empty" else "DEPENDENCY_UNAVAILABLE",
    )
    batch = _rebuild_batch(batch, [first, second])
    output = _assembler().ingest_goal_documents(batch, **inputs)
    assert {c.goal_id for c in output.candidates} == {second.goal_id}
    assert output.normalized_node_ids == (second.node_id,)
    assert (output.empty_node_ids if status == "empty" else output.non_candidate_node_ids) == (
        first.node_id,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("count", [8, 10])
async def test_many_same_type_goals_keep_document_and_requirement_identity(count):
    context, _ = _ten_goal_context(count)
    grant = context.grant
    docs = tuple((f"doc-{i:02d}", f"制度{i:02d}.pdf", True) for i in range(count))
    snapshots = AuthorizedKnowledgeBaseSnapshotService(
        FakeSnapshotSource((_record_with_documents("kb-a", docs),)),
        clock=lambda: NOW,
    ).capture(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        grant=grant,
        retrieval_target_ids=("kb-a",),
        include_document_identities=True,
    )
    scopes = tuple(
        GoalKnowledgeScopeV1(
            grant=grant,
            node_scope=node,
            snapshot=snapshots.snapshot,
            sources=(
                KnowledgeSkillSourceV1(
                    source_id=node.goal_grant.authorized_source_ids[0],
                    kb_id="kb-a",
                    document_ids=node.goal_grant.document_ids,
                ),
            ),
            auth_session_id="session-test",
            identity_version="identity-test",
        )
        for node in context.compilation.node_scopes
    )
    pin = snapshots.snapshot.knowledge_bases[0]

    class _Documents(_FakeGoalTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            doc = invocation.scope.goal_grant.document_ids[0]
            lineage = KnowledgeBaseEvidenceLineageV1(
                source_kind="chunk",
                kb_id="kb-a",
                kb_release_id=pin.release_id,
                content_version_id=pin.content_version_id,
                document_index_version_id=pin.document_index_version_id,
                document_id=doc,
                document_revision_id=f"revision-{doc}",
                chunk_id=f"chunk-{doc}",
                content_hash="a" * 64,
            )
            return GoalToolResponseV1(
                status="ok",
                source_versions={"kb:kb-a": pin.ref_hash},
                typed_payload=DocumentExcerptsPayload(
                    excerpts=(
                        DocumentExcerpt(
                            excerpt_id=f"excerpt-{doc}",
                            source_type="chunk",
                            text="synthetic text",
                            knowledge_base_id="kb-a",
                            file_id=doc,
                            knowledge_base_lineage=lineage,
                        ),
                    )
                ),
            )

    batch = await PlanExecutor(
        (), goal_tools=(_Documents(),), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    output = _assembler().ingest_goal_documents(
        batch, compilation=context.compilation, grant=grant, scopes=scopes, assessed_at=NOW
    )
    assert len(output.candidates) == count
    assert len({c.candidate_id for c in output.candidates}) == count
    assert [(c.goal_id, c.requirement_id, c.content.file_id) for c in output.candidates] == [
        (s.goal_id, s.requirement_id, s.goal_grant.document_ids[0])
        for s in context.compilation.node_scopes
    ]


@pytest.mark.anyio
async def test_continuation_is_not_silently_downgraded_to_v1_candidates():
    context, tool = _independent_context()
    checkpoint = await _checkpoint(context, tool)
    batch = await _resume(context, tool, checkpoint)
    with pytest.raises(ValueError, match="GOAL_EVIDENCE_CONTINUATION_PROOF_REQUIRED"):
        _assembler().ingest_goal_documents(
            batch, compilation=context.compilation, grant=context.grant, scopes=(), assessed_at=NOW
        )


async def _continued_inputs(tmp_path, *, unavailable=False, limitation_codes=()):
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    context = GoalToolExecutionContext(outcome.compilation, handoff.route, handoff.grant)
    first = outcome.batch.results[0]
    old_scope = GoalNodeScopeBindingV1.build(
        **{
            **context.scope_for(first.node_id).model_dump(exclude={"content_hash"}),
            "goal_grant": context.scope_for(first.node_id).goal_grant,
            "request_id": "previous-request",
            "parent_grant_hash": "a" * 64,
        }
    )
    old_result = _change_result(
        first,
        request_id="previous-request",
        parent_grant_hash="a" * 64,
        node_scope_hash=old_scope.content_hash,
        limitation_codes=limitation_codes,
        **({"source_versions": {"kb:kb-a": "old-release"}} if unavailable else {}),
    )
    checkpoint = GoalContinuationCheckpointV1.build(
        checkpoint_id="checkpoint:document-test",
        original_request_id="previous-request",
        route_plan_id=context.route.route_plan_id,
        actor_id=context.grant.actor_id,
        conversation_session_id="conversation-test",
        authority_hash=continuation_authority_hash(context.grant),
        records=(
            CompletedGoalRecordV1(
                scope=old_scope,
                result=old_result,
                goal_semantics_hash=goal_semantics_hash(context, first.goal_id),
            ),
        ),
        created_at=NOW + timedelta(seconds=1),
        expires_at=NOW + timedelta(minutes=1),
    )
    kwargs = dict(
        original_request_id="previous-request", conversation_session_id="conversation-test"
    )
    seeds, refs = restore_completed_goals(
        checkpoint,
        context,
        **kwargs,
        current_source_versions={r.goal_id: r.source_versions for r in outcome.batch.results},
        now=NOW + timedelta(seconds=2),
    )
    batch = GoalExecutionBatchV2.build(
        **{
            **outcome.batch.model_dump(
                exclude={"schema_version", "content_hash", "disposition", "results"}
            ),
            "results": (seeds[first.node_id], outcome.batch.results[1]),
            "continuation_refs": refs,
            "used_calls": 1,
        }
    )
    return (
        batch,
        dict(
            compilation=context.compilation,
            grant=context.grant,
            scopes=outcome.knowledge_scopes,
            assessed_at=NOW + timedelta(seconds=3),
            continuation_checkpoint=checkpoint,
            continuation_context=context,
            **kwargs,
        ),
        retrieval,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("unavailable", [False, True])
async def test_continuation_keeps_original_proof_and_does_not_borrow_facts(tmp_path, unavailable):
    batch, inputs, retrieval = await _continued_inputs(tmp_path, unavailable=unavailable)
    checkpoint = inputs["continuation_checkpoint"]
    original = checkpoint.model_dump_json()
    output = _assembler().ingest_goal_documents(batch, **inputs)
    reused = [c for c in output.candidates if c.continuation_ref is not None]
    assert len(output.candidates) == (1 if unavailable else 2)
    assert len(reused) == (0 if unavailable else 1)
    if reused:
        assert (
            reused[0].continuation_ref.original_result_hash
            == checkpoint.records[0].result.content_hash
        )
        assert reused[0].result_hash == batch.results[0].content_hash
        assert reused[0].continuation_ref.original_request_id == "previous-request"
    assert checkpoint.model_dump_json() == original
    assert len(retrieval.calls) == 2  # Proof assessment never calls retrieval/store/model.


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case",
    [
        "session",
        "origin",
        "checkpoint_hash",
        "payload",
        "receipt_origin",
        "expired",
        "future",
        "missing_record",
        "semantics",
        "source_missing",
    ],
)
async def test_continuation_refuses_forged_missing_or_expired_proof(tmp_path, case):
    batch, inputs, _ = await _continued_inputs(tmp_path)
    checkpoint = inputs["continuation_checkpoint"]
    if case == "session":
        inputs["conversation_session_id"] = "another-session"
    elif case == "origin":
        inputs["original_request_id"] = "another-request"
    elif case == "checkpoint_hash":
        inputs["continuation_checkpoint"] = checkpoint.model_copy(update={"content_hash": "0" * 64})
    elif case == "expired":
        inputs["assessed_at"] = checkpoint.expires_at
    elif case == "future":
        inputs["assessed_at"] = NOW + timedelta(seconds=1)
    elif case == "source_missing":
        inputs["scopes"] = inputs["scopes"][1:]
    elif case == "missing_record":
        inputs["continuation_checkpoint"] = checkpoint.model_copy(update={"records": ()})
    elif case == "semantics":
        changed = GoalContinuationCheckpointV1.build(
            **{
                **checkpoint.model_dump(exclude={"content_hash", "records"}),
                "records": (
                    checkpoint.records[0].model_copy(update={"goal_semantics_hash": "b" * 64}),
                ),
            }
        )
        inputs["continuation_checkpoint"] = changed
        batch = GoalExecutionBatchV2.build(
            **{
                **batch.model_dump(
                    exclude={"content_hash", "disposition", "results", "continuation_refs"}
                ),
                "results": batch.results,
                "continuation_refs": (
                    batch.continuation_refs[0].model_copy(
                        update={"checkpoint_hash": changed.content_hash}
                    ),
                ),
            }
        )
    else:
        first, second = batch.results
        ref = batch.continuation_refs[0]
        if case == "payload":
            payload = first.typed_payload.model_copy(
                update={
                    "excerpts": (
                        first.typed_payload.excerpts[0].model_copy(
                            update={"text": "forged content"}
                        ),
                    )
                }
            )
            first = _change_result(first, typed_payload=payload)
            ref = ref.model_copy(update={"current_result_hash": first.content_hash})
        else:
            ref = ref.model_copy(update={"original_result_hash": "b" * 64})
        batch = GoalExecutionBatchV2.build(
            **{
                **batch.model_dump(
                    exclude={"content_hash", "disposition", "results", "continuation_refs"}
                ),
                "results": (first, second),
                "continuation_refs": (ref,),
            }
        )
    with pytest.raises((ValueError, PermissionError)):
        _assembler().ingest_goal_documents(batch, **inputs)


@pytest.mark.anyio
@pytest.mark.parametrize("continued", [False, True])
async def test_document_limitations_survive_normalization_without_leaking_to_other_goals(
    tmp_path, continued
):
    codes = ("SOURCE_FRESHNESS_NOT_EXPOSED", "SOURCE_SCOPE_LIMITED")
    if continued:
        batch, inputs, _ = await _continued_inputs(tmp_path, limitation_codes=codes)
    else:
        batch, inputs, _ = await _real_inputs(tmp_path)
        batch = _rebuild_batch(
            batch, [_change_result(batch.results[0], limitation_codes=codes), batch.results[1]]
        )
    output = _assembler().ingest_goal_documents(batch, **inputs)
    first, second = output.candidates
    assert first.limitation_codes == codes and second.limitation_codes == ()
    assert (first.continuation_ref is not None) == continued
    stripped = output.model_copy(
        update={"candidates": (first.model_copy(update={"limitation_codes": ()}), second)}
    )
    assert stripped.result_hash != output.result_hash
