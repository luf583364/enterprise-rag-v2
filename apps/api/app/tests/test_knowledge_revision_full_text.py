"""Full revision byte reads through the existing Goal compiler and executor."""

from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from types import SimpleNamespace

import pytest

from app.application.execution.agent_tools import KnowledgeSearchTool
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.goal_knowledge_full_text_tool import GoalKnowledgeFullTextTool
from app.application.execution.goal_knowledge_search_tool import (
    GoalKnowledgeCatalogTool,
    GoalKnowledgeSearchTool,
)
from app.application.knowledge_base.knowledge_revision_full_text import (
    KnowledgeRevisionFullTextReader,
)
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.knowledge_revision_full_text import KnowledgeRevisionFullTextV1
from app.domain.knowledge_base.documents import DocumentRevision, KnowledgeBaseDocument
from app.domain.knowledge_base.business_date_review import DocumentTopicReviewV1
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_multi_goal_document_authorization import _registry_for_documents
from app.tests.test_multi_goal_document_identity import (
    _record_with_documents,
    _with_document_subjects,
)
from app.tests.test_multi_goal_runtime_handoff import _PinnedRegistry, _Retrieval
from app.tests.test_multi_goal_scope_issuance import _query_context, _resolved

GOALS = GoalRegistry(
    registry_version="test-v1",
    goals=(
        GoalDefinition(
            goal_type="knowledge.question_answer",
            domain="knowledge",
            allowed_evidence_kinds=("governed_document",),
            required_evidence_kinds=("governed_document",),
        ),
    ),
)


def _case(
    raw=b"# policy\r\ncomplete source\n",
    *,
    name="policy.md",
    media_type="text/markdown",
    enabled=True,
    include_answer_goal=False,
    other_output_intent="answer",
    extra_documents=(),
    output_intent="summary",
    synthesis_enabled=False,
    binary_enabled=False,
    extra_media_types=None,
    derive_scope=False,
    document_answer_purpose=None,
    real_resolution=False,
):
    documents = (("doc-a", name, raw), *extra_documents)
    raws = {doc_id: data for doc_id, _, data in documents}
    record = _record_with_documents(
        "kb-a", tuple((doc_id, title, True) for doc_id, title, _ in documents)
    )
    content = record.content_version.model_copy(
        update={
            "manifest": tuple(
                item.model_copy(update={"content_hash": sha256(raws[item.document_id]).hexdigest()})
                for item in record.content_version.manifest
            )
        }
    )
    record = replace(
        record,
        content_version=content,
        document_index_version=record.document_index_version.model_copy(
            update={"content_manifest_hash": content.manifest_hash}
        ),
        table_fact_index_version=record.table_fact_index_version.model_copy(
            update={"content_manifest_hash": content.manifest_hash}
        ),
    )
    source = FakeSnapshotSource((record,))
    snapshots = AuthorizedKnowledgeBaseSnapshotService(
        source, clock=lambda: NOW + timedelta(seconds=1)
    )
    verb = "比较" if output_intent == "comparison" else "总结"
    queries = (
        (
            verb + "和".join(f"《{title}》" for _, title, _ in documents),
            "knowledge.question_answer",
        ),
    )
    if include_answer_goal:
        queries += ((f"解释《{name}》条款", "knowledge.question_answer"),)
    candidate, envelope, packet = _query_context(queries)
    candidate = _with_document_subjects(
        candidate, packet.effective_query, tuple(title for _, title, _ in documents)
    )
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                candidate.goal_candidates[0].model_copy(
                    update={
                        "output_intent": output_intent,
                        "document_answer_purpose": document_answer_purpose,
                    }
                ),
                *candidate.goal_candidates[1:],
            )
        }
    )
    if include_answer_goal:
        mention = candidate.goal_candidates[0].subject_mentions[0]
        start = packet.effective_query.rindex(name)
        second = candidate.goal_candidates[1].model_copy(
            update={
                "output_intent": other_output_intent,
                "subject_mentions": (
                    mention.model_copy(
                        update={
                            "span": mention.span.model_copy(
                                update={"start": start, "end": start + len(name)}
                            )
                        }
                    ),
                ),
            }
        )
        candidate = candidate.model_copy(
            update={"goal_candidates": (candidate.goal_candidates[0], second)}
        )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a",),
                document_ids=tuple(sorted(raws)),
            )
        }
    )
    ids = {
        goal.candidate_id: f"goal:{index}"
        for index, goal in enumerate(candidate.goal_candidates, 1)
    }
    resolved = _resolved(candidate, (None,) * len(candidate.goal_candidates))
    if real_resolution:
        from app.domain.agent_run.resolver import DeterministicResolver

        resolved = DeterministicResolver(reference_date=NOW.date()).resolve_goals(
            candidate,
            packet,
            goal_registry=GOALS,
        )
    registry = _registry_for_documents()
    if extra_documents:
        payload = registry.model_dump(mode="json")
        payload["sources"][0]["document_ids"] = sorted(raws)
        registry = type(registry).model_validate(payload)
    if derive_scope:
        envelope = envelope.model_copy(
            update={"requested_resources": RequestedResources(selection_mode="all_authorized")}
        )
        registry = type(registry).model_validate(
            registry.model_dump(mode="json")
            | {
                "sources": [
                    source.model_dump(mode="json") | {"document_ids": []}
                    for source in registry.sources
                    if "kb-a" in source.knowledge_base_ids
                ]
            }
        )
    decision = AuthorizedScopeService(
        registry,
        document_full_text_goal_enabled=enabled,
        document_catalog_goal_enabled=other_output_intent == "document_catalog",
        upper_grant_decorator=(
            lambda _envelope, grant, _now: grant.model_copy(
                update={"knowledge_query_capability_granted": True}
            )
        )
        if derive_scope
        else None,
    ).authorize_goal_document_subjects_v2(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        goal_registry=GOALS,
        grant_id="grant:fulltext",
        issued_at=NOW,
        snapshot_service=snapshots,
        document_available=lambda _kb, _doc: True,
    )
    route = RoutePlanService(
        goal_routing=None,
        validator=RoutePlanValidator(GOALS),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=decision.grant,
        goal_ids=ids,
        goal_registry=GOALS,
        document_decision=decision,
    )
    handoff = MultiGoalRouteHandoffV1(
        route=route,
        grant=decision.grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        document_decision=decision,
    )
    revision = DocumentRevision(
        revision_id="revision-doc-a",
        document_id="doc-a",
        kb_id="kb-a",
        revision_number=1,
        content_hash=sha256(raw).hexdigest(),
        byte_size=len(raw),
        media_type=media_type,
        storage_ref=f"sha256/{sha256(raw).hexdigest()[:2]}/{sha256(raw).hexdigest()}",
        created_at=NOW,
        retain_until=NOW + timedelta(days=360),
    )
    document = KnowledgeBaseDocument(document_id="doc-a", kb_id="kb-a", created_at=NOW)
    revisions = {revision.revision_id: revision}
    document_records = {document.document_id: document}
    for doc_id, _, data in extra_documents:
        digest = sha256(data).hexdigest()
        rev = revision.model_copy(
            update={
                "revision_id": f"revision-{doc_id}",
                "document_id": doc_id,
                "content_hash": digest,
                "byte_size": len(data),
                "storage_ref": f"sha256/{digest[:2]}/{digest}",
                "media_type": (extra_media_types or {}).get(doc_id, media_type),
            }
        )
        revisions[rev.revision_id] = rev
        document_records[doc_id] = document.model_copy(update={"document_id": doc_id})
    versions = SimpleNamespace(
        get_document=lambda kb, doc: document_records.get(doc) if kb == "kb-a" else None,
        get_revision=lambda kb, rev: revisions.get(rev) if kb == "kb-a" else None,
        get_content_version=lambda kb, cv: (
            content if (kb, cv) == ("kb-a", content.content_version_id) else None
        ),
    )

    class Blobs:
        calls = 0
        payload = raw
        after_read = None

        def read_revision_blob(self, kb, storage_ref, *, expected_content_hash):
            selected = next(r for r in revisions.values() if r.storage_ref == storage_ref)
            assert kb == "kb-a" and expected_content_hash == selected.content_hash
            self.calls += 1
            if self.after_read:
                self.after_read()
            return self.payload if selected.document_id == "doc-a" else raws[selected.document_id]

    blobs, access = Blobs(), _Retrieval()
    access_tool = KnowledgeSearchTool(access, clock=lambda: NOW + timedelta(seconds=2))
    binary_parser = None
    if binary_enabled:
        from app.domain.ingestion.parsers.full_revision import FullRevisionDocumentParser
        from app.domain.ingestion.parsers.advanced import AdvancedPdfParser
        from app.infrastructure.ocr.pymupdf_extractor import PymupdfTableExtractor

        binary_parser = FullRevisionDocumentParser(
            pdf_parser=AdvancedPdfParser(table_extractor=PymupdfTableExtractor())
        ).parse
    reader = KnowledgeRevisionFullTextReader(
        versions=versions,
        blobs=blobs,
        snapshots=snapshots,
        access_tool=access_tool,
        clock=lambda: NOW + timedelta(seconds=2),
        binary_parser=binary_parser,
    )
    pinned_registry = _PinnedRegistry(handoff.grant.source_binding_version)
    pinned_registry.snapshot = lambda context=None: registry
    tool = GoalKnowledgeFullTextTool(
        access_tool,
        snapshots=snapshots,
        registry=pinned_registry,
        revision_reader=reader,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    tools = (tool,)
    if include_answer_goal:
        tool_type = (
            GoalKnowledgeCatalogTool
            if other_output_intent == "document_catalog"
            else GoalKnowledgeSearchTool
        )
        topic_reader = SimpleNamespace(
            active_topic_review_for_identity=lambda identity, _ref: (
                DocumentTopicReviewV1(
                    document_id=identity.document_id,
                    revision_id=identity.revision_id,
                    content_hash=identity.content_hash,
                    topics=(name,),
                    reviewed_by="reviewer:test",
                    reviewed_at=NOW,
                ),
                "e" * 64,
            )
        )
        tools += (
            tool_type(
                access_tool,
                snapshots=snapshots,
                topic_review_reader=topic_reader,
                registry=_PinnedRegistry(handoff.grant.source_binding_version),
                clock=lambda: NOW + timedelta(seconds=2),
            ),
        )
    executor = PlanExecutor(
        (),
        goal_tools=tools if enabled else (),
        goal_execution_enabled=True,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    runtime = CurrentOrchestrationRuntime(
        executor,
        clock=lambda: NOW + timedelta(seconds=2),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(GOALS),
            clock=lambda: NOW + timedelta(seconds=2),
            document_full_text_goal_enabled=enabled,
            document_synthesis_enabled=synthesis_enabled,
        ),
        goal_validator=MultiGoalRoutePlanValidator(GOALS),
    )
    return handoff, runtime, blobs, source, reader, access


@pytest.mark.anyio
async def test_full_revision_preserves_every_character_and_receipt_without_retrieval():
    text = "# 制度\r\n" + "完整正文 " * 900 + "\n最后一条重要条件。\n"
    handoff, runtime, blobs, _, _, access = _case(b"\xef\xbb\xbf" + text.encode("utf-8"))
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    result = outcome.batch.results[0]
    assert result.status == "ok" and result.capability_id == "knowledge_document_full_text"
    doc = result.typed_payload.documents[0]
    assert "".join(part.text for part in doc.chunks) == text
    assert doc.decoded_char_count == len(text) and len(doc.chunks) > 1
    assert blobs.calls == 1 and access.calls == [] and len(access.checks) >= 3
    assert outcome.revision_read_receipts[0].result_hash == result.content_hash
    assert outcome.revision_read_receipts[0].document_manifest_hashes == (doc.manifest_hash,)
    assert outcome.admission_context is None  # Raw revision is never indexed membership.
    payload = doc.model_dump()
    payload["chunks"] = payload["chunks"][:-1]
    with pytest.raises(ValueError, match="complete character partition"):
        KnowledgeRevisionFullTextV1.model_validate(payload)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "raw,name,media,error",
    [
        (
            b"pdf source",
            "policy.pdf",
            "application/pdf",
            "KNOWLEDGE_FULLTEXT_PARSER_COMPLETENESS_UNAVAILABLE",
        ),
        (b"bad \xff source", "policy.txt", "text/plain", "KNOWLEDGE_FULLTEXT_ENCODING_UNSUPPORTED"),
        (b"x" * 200_001, "policy.txt", "text/plain", "KNOWLEDGE_FULLTEXT_CHAR_LIMIT"),
    ],
    ids=("pdf", "invalid-utf8", "char-limit"),
)
async def test_unprovable_format_encoding_or_size_is_explicit_per_goal_failure(
    raw, name, media, error
):
    handoff, runtime, _, _, _, _ = _case(raw, name=name, media_type=media)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    result = outcome.batch.results[0]
    assert result.status == "failed" and result.error_code == error
    assert result.typed_payload is None and outcome.revision_read_receipts == ()


@pytest.mark.anyio
async def test_fulltext_off_retains_explicit_unavailable_and_never_reads_blob():
    handoff, runtime, blobs, _, _, _ = _case(enabled=False)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    assert outcome.batch is None and outcome.compilation.decisions[0].disposition == "unavailable"
    assert blobs.calls == 0


@pytest.mark.anyio
async def test_changed_blob_or_active_release_fails_closed_without_source_leak():
    for kind in ("blob", "release"):
        handoff, runtime, blobs, source, _, _ = _case()
        if kind == "blob":
            blobs.payload = b"tampered source"
        else:
            blobs.after_read = lambda: setattr(
                source,
                "records",
                (
                    replace(
                        source.records[0],
                        knowledge_base=source.records[0].knowledge_base.model_copy(
                            update={"emergency_disabled": True}
                        ),
                    ),
                ),
            )
        with pytest.raises(ExecutionScopeViolation):
            await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)


@pytest.mark.anyio
async def test_live_acl_and_expiry_revalidated_before_any_subsequent_blob_read():
    handoff, runtime, blobs, _, reader, access = _case()
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    identity = outcome.batch.results[0].typed_payload.documents[0].identity
    access.denied = True
    with pytest.raises(ExecutionScopeViolation):
        reader.read(outcome.knowledge_scopes[0], identity)
    assert blobs.calls == 1
    access.denied = False
    reader._clock = lambda: handoff.grant.expires_at
    with pytest.raises(ExecutionScopeViolation, match="KNOWLEDGE_FULLTEXT_SCOPE_INVALID"):
        reader.read(outcome.knowledge_scopes[0], identity)
    assert blobs.calls == 1
