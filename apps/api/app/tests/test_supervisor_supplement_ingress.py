import json
import hashlib
import os
from datetime import timedelta
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.tests.retained_replay import retained_replay_text
from app.application.conversation import chat_service
from app.application.analysis.goal_document_analysis import analyze_goal_documents
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.application.analysis.goal_supplement_handoff import (
    build_goal_supplement_analysis_request,
    build_goal_supplement_delivery_request,
)
from app.application.delivery.goal_verified_section_delivery import (
    revalidate_goal_knowledge_scope,
)
from app.application.delivery.goal_delivery_projection import project_goal_delivery
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.orchestration.knowledge_agent_exchange import KnowledgeAgentExchange
from app.application.orchestration import knowledge_agent_exchange as exchange_module
from app.application.orchestration.supervisor_goal_execution import SupervisorGoalExecution
from app.application.orchestration.supervisor_knowledge_supplement import (
    SupervisorKnowledgeSupplement,
)
from app.domain.agent_run.knowledge_coverage_feedback import KnowledgeCoverageFeedbackV1
from app.domain.agent_run.knowledge_evidence_gap import KnowledgeEvidenceGapV1
from app.domain.agent_run.knowledge_supplement import (
    GoalKnowledgeSupplementBatchV1,
    KnowledgeSupplementRequestV1,
)
from app.domain.agent_run import knowledge_supplement as knowledge_supplement_module
from app.domain.agent_run.planning import MAX_EXECUTION_ELAPSED_MS
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.vector.sqlite_store import SqliteVectorStore
from app.schemas.chat import ChatRequest
from app.tests.test_goal_feedback_knowledge_runtime import (
    _setup,
    _chat,
    _Completion,
    NOW,
)
from app.tests.test_authorized_knowledge_base_snapshot import FakeSnapshotSource
from app.tests.test_multi_goal_document_identity import _record_with_documents
from app.tests import test_multi_goal_runtime_handoff as runtime_fixtures
from app.tests.test_knowledge_agent_materials import proposals
from app.tests.test_knowledge_evidence_gap import seal
from app.tests import test_multi_goal_route_entry_v1 as route_entry_fixtures


def _load_source_backed_pair() -> dict:
    receipt_path = (
        Path(__file__).resolve().parents[4]
        / ".tmp/verification/supervisor-mainline/real-source-supplement-paired/receipt.json"
    )
    return json.loads(retained_replay_text(receipt_path))


def _source_backed_record(pair: dict):
    scope = pair["scope"]
    source = pair["parent"]["source"]
    record = _record_with_documents(
        scope["kb_id"],
        (
            (
                scope["document_id"],
                scope["manifest_display_name"],
                True,
            ),
        ),
    )
    manifest_item = record.content_version.manifest[0].model_copy(
        update={
            "revision_id": scope["revision_id"],
            "content_hash": scope["content_hash"],
        }
    )
    content_version = record.content_version.model_copy(
        update={
            "content_version_id": scope["content_version_id"],
            "manifest": (manifest_item,),
        }
    )
    document_index = record.document_index_version.model_copy(
        update={
            "document_index_version_id": scope["document_index_version_id"],
            "content_version_id": scope["content_version_id"],
            "content_manifest_hash": content_version.manifest_hash,
            "artifact_hash": scope["index_artifact_hash"],
            "chunk_count": scope["index_chunk_count"],
        }
    )
    table_fact_index = record.table_fact_index_version.model_copy(
        update={
            "content_version_id": scope["content_version_id"],
            "content_manifest_hash": content_version.manifest_hash,
        }
    )
    release = record.release.model_copy(
        update={
            "release_id": scope["release_id"],
            "kb_id": scope["kb_id"],
            "content_version_id": scope["content_version_id"],
            "document_index_version_id": scope["document_index_version_id"],
        }
    )
    knowledge_base = record.knowledge_base.model_copy(
        update={
            "kb_id": scope["kb_id"],
            "active_release_id": scope["release_id"],
        }
    )
    assert source["document_id"] == scope["document_id"]
    assert source["revision_id"] == scope["revision_id"]
    assert source["revision_content_hash"] == scope["content_hash"]
    return replace(
        record,
        knowledge_base=knowledge_base,
        release=release,
        content_version=content_version,
        document_index_version=document_index,
        table_fact_index_version=table_fact_index,
    )


def test_revalidate_goal_knowledge_scope_preserves_current_access_boundary() -> None:
    calls = []
    source = SimpleNamespace(
        source_id="knowledge-main",
        kb_id="kb-main",
        document_ids=("doc-1",),
    )
    scope = SimpleNamespace(
        grant="grant",
        auth_session_id="session-1",
        identity_version="identity.v1",
        snapshot=SimpleNamespace(knowledge_bases=("snapshot-ref",)),
        sources=(source,),
    )
    source.model_dump = lambda: {
        "source_id": source.source_id,
        "kb_id": source.kb_id,
        "document_ids": source.document_ids,
    }

    revalidate_goal_knowledge_scope(
        scope,
        lambda **kwargs: calls.append(kwargs),
        stage="evidence_ingress",
    )

    assert calls[0]["stage"] == "evidence_ingress"
    assert calls[0]["scope_grant"] == "grant"
    assert calls[0]["auth_session_id"] == "session-1"
    assert calls[0]["identity_version"] == "identity.v1"
    assert calls[0]["snapshot_refs"] == ("snapshot-ref",)
    binding = calls[0]["source_bindings"][0]
    assert (binding.source_id, binding.kb_id, binding.document_ids) == (
        "knowledge-main",
        "kb-main",
        ("doc-1",),
    )


def test_finalization_binding_rejects_changed_delivery_projection() -> None:
    exchange = KnowledgeAgentExchange()
    with pytest.raises(ValueError, match="KNOWLEDGE_MATERIAL_FINALIZATION_MISSING"):
        exchange.finalized_delivery()


def test_finalization_binding_rejects_invalid_payload() -> None:
    with pytest.raises(ValueError, match="KNOWLEDGE_MATERIAL_FINALIZATION_INVALID"):
        KnowledgeAgentExchange._validate_finalization_payload(
            SimpleNamespace(content_hash="a" * 64),
            {"schema_version": "knowledge-agent-finalization.v1"},
        )


async def prepared(tmp_path, monkeypatch, *, source_backed_pair=None):
    question = (
        source_backed_pair["parent"]["query"]
        if source_backed_pair is not None
        else "介绍样本设备公司的业务和例外条件"
    )
    source_text = (
        source_backed_pair["parent"]["source"]["text"]
        if source_backed_pair is not None
        else "样本设备公司的业务是制造计量设备。"
    )
    if source_backed_pair is not None:
        source_scope = source_backed_pair["scope"]
        source = FakeSnapshotSource((_source_backed_record(source_backed_pair),))
        original_registry_factory = runtime_fixtures._registry_for_documents

        def source_registry():
            registry = original_registry_factory()
            knowledge_sources = tuple(
                item for item in registry.sources if item.source_type != "knowledge"
            )
            knowledge_source = registry.sources[0].model_copy(
                update={
                    "knowledge_base_ids": frozenset((source_scope["kb_id"],)),
                    "document_ids": frozenset(),
                }
            )
            return registry.model_copy(update={"sources": (knowledge_source, *knowledge_sources)})

        monkeypatch.setattr(runtime_fixtures, "_source", lambda **_: source)
        monkeypatch.setattr(route_entry_fixtures, "_source", lambda **_: source)
        monkeypatch.setattr(runtime_fixtures, "_registry_for_documents", source_registry)
        monkeypatch.setattr(
            knowledge_supplement_module,
            "_focused_query",
            lambda _question, _feedback: source_backed_pair["supplement"]["query"],
        )
    handoff, runtime, retrieval = _setup(
        tmp_path,
        monkeypatch,
        question,
        source_text,
    )
    if source_backed_pair is not None:
        source_scope = source_backed_pair["scope"]
        repository_root = Path(__file__).resolve().parents[4]
        database_path = Path(
            os.environ.get(
                "SUPERVISOR_ACTUAL_KB_DB",
                str(repository_root / "data" / "app.db"),
            )
        )
        assert database_path.exists(), database_path
        actual_engine = make_engine(f"sqlite:///{database_path.as_posix()}")
        actual_store = SqliteVectorStore(make_session_factory(actual_engine))
        actual_retrieval = RetrievalService(
            RetrievalPlanner(
                InMemoryTableFactRepository(),
                actual_store,
                collection=source_scope["active_collection"],
            ),
            default_top_k=1,
        )
        indexed_records = {
            record.id: record
            for record in actual_store.list_by_file(
                source_scope["active_collection"],
                source_scope["document_id"],
                kb_id=source_scope["kb_id"],
            )
        }
        actual_retrieval_trace = []
        retrieval.source_backed_trace = actual_retrieval_trace

        def source_retrieve(current_query, kb, **kwargs):
            assert kb == source_scope["kb_id"]
            retrieval.calls.append((current_query, kwargs))
            response = actual_retrieval.retrieve(
                current_query,
                kb,
                top_k=1,
                metadata_filter={"file_id": source_scope["document_id"]},
            )
            assert len(response.items) == 1
            item = response.items[0]
            indexed_record = next(
                record
                for record in indexed_records.values()
                if record.metadata.get("source_span") == item.source_span
                and record.text == item.text
            )
            metadata = indexed_record.metadata
            assert metadata["revision_id"] == source_scope["revision_id"]
            assert metadata["revision_content_hash"] == source_scope["content_hash"]
            expected_source = (
                source_backed_pair["parent"]["source"]
                if current_query == source_backed_pair["parent"]["query"]
                else source_backed_pair["supplement"]["source"]
            )
            assert indexed_record.id == expected_source["record_id"], (
                f"query={current_query!r} record={indexed_record.id!r} "
                f"expected={expected_source['record_id']!r}"
            )
            assert (
                hashlib.sha256(indexed_record.text.encode()).hexdigest()
                == expected_source["text_hash"]
            )
            actual_retrieval_trace.append(
                {
                    "query": current_query,
                    "record_id": indexed_record.id,
                    "source_span": metadata["source_span"],
                    "text_hash": hashlib.sha256(indexed_record.text.encode()).hexdigest(),
                    "backend": "SqliteVectorStore",
                    "collection": source_scope["active_collection"],
                }
            )
            lineage = KnowledgeBaseEvidenceLineageV1(
                source_kind="chunk",
                kb_id=source_scope["kb_id"],
                kb_release_id=source_scope["release_id"],
                content_version_id=source_scope["content_version_id"],
                document_index_version_id=source_scope["document_index_version_id"],
                document_id=source_scope["document_id"],
                document_revision_id=source_scope["revision_id"],
                chunk_id=indexed_record.id,
                content_hash=source_scope["content_hash"],
            )
            updated_item = item.model_copy(
                update={
                    "index_version": source_scope["document_index_version_id"],
                    "knowledge_base_lineage": lineage,
                }
            )
            return SimpleNamespace(
                kb_id=kb,
                pack=response.model_copy(
                    update={
                        "index_version": source_scope["document_index_version_id"],
                        "items": [updated_item],
                    }
                ),
            )

        retrieval.retrieve_raw = source_retrieve
    monkeypatch.setattr(chat_service, "LineageProjection", lambda **kwargs: None)
    monkeypatch.setattr(chat_service, "_record_lineage", lambda *args, **kwargs: None)
    request = ChatRequest(
        message=question,
        session_id=handoff.envelope.conversation_context.conversation_session_id,
        client_correlation_id="supplement-ingress",
        expected_session_revision=0,
    )
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind(handoff.grant.actor_id, request, 300, runner_id=SUPERVISOR_RUNNER)
    control = SupervisorGoalExecution(
        store=store,
        run_id=state["run_id"],
        check=lambda: store.require_live(store.read(state["run_id"])),
    )

    async def invoke():
        return await runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=MAX_EXECUTION_ELAPSED_MS,
            goal_control=control,
        )

    ready = await control.advance([], invoke)
    original = await control.advance([item["goal_id"] for item in ready["ready_goals"]], invoke)
    await control.close()
    capture = KnowledgeAgentExchange()
    events = [
        event
        async for event in _chat(
            handoff,
            runtime,
            _Completion("unused"),
            request=request,
            entry=chat_service.run_chat_stream,
            knowledge_agent_exchange=capture,
        )
    ]
    assert capture.snapshot is not None, [event.model_dump(mode="json") for event in events]
    entry = capture.analysis_request.entries[0]
    feedback = KnowledgeCoverageFeedbackV1(
        **seal(
            dict(
                schema_version="knowledge-coverage-feedback.v1",
                kind="answer_coverage",
                request_id=handoff.grant.request_id,
                actor_id=handoff.grant.actor_id,
                release_id=handoff.grant.release_id,
                route_hash=canonical_sha256(handoff.route),
                grant_hash=handoff.grant.grant_hash,
                analysis_request_hash=capture.analysis_request.content_hash,
                goal_id=entry.goal.goal_id,
                requirement_id=entry.goal.requirement_id,
                subject_id=None,
                directive_ref=entry.directive.to_ref().model_dump(mode="json"),
                missing_dimension_ids=(),
                missing_aspects=("落地验证案例" if source_backed_pair is not None else "例外条件",),
                evidence_ids=(capture.snapshot["material"]["evidence"][0]["evidence_id"],),
                verified_claims_hash=canonical_sha256([]),
                reason_code="KNOWLEDGE_ANSWER_INCOMPLETE",
            )
        )
    )
    feedback.require_request(capture.analysis_request)
    gap = KnowledgeEvidenceGapV1.build(
        feedback,
        capture.snapshot,
        assessment="missing_in_retained_material",
        checked_evidence_ids=tuple(
            item["evidence_id"] for item in capture.snapshot["material"]["evidence"]
        ),
    )
    action = KnowledgeSupplementRequestV1.from_material(
        feedback,
        gap,
        capture.snapshot,
        original.compilation,
    )
    original_retrieve = retrieval.retrieve_raw
    focused = []

    def retrieve(query, kb, **kwargs):
        focused.append((query, kwargs))
        assert query == action.query
        response = original_retrieve(
            query if source_backed_pair is not None else question,
            kb,
            **kwargs,
        )
        if source_backed_pair is not None:
            assert response.pack.items
            return SimpleNamespace(
                kb_id=kb,
                pack=response.pack.model_copy(update={"query": query}),
            )
        items = [
            item.model_copy(
                update={
                    "text": (
                        source_backed_pair["supplement"]["source"]["text"]
                        if source_backed_pair is not None
                        else "样本设备公司的例外条件是维护期间暂停服务。"
                    ),
                    "knowledge_base_lineage": item.knowledge_base_lineage.model_copy(
                        update={
                            "kb_id": (
                                source_backed_pair["scope"]["kb_id"]
                                if source_backed_pair is not None
                                else item.knowledge_base_lineage.kb_id
                            ),
                            "kb_release_id": (
                                source_backed_pair["scope"]["release_id"]
                                if source_backed_pair is not None
                                else item.knowledge_base_lineage.kb_release_id
                            ),
                            "content_version_id": (
                                source_backed_pair["scope"]["content_version_id"]
                                if source_backed_pair is not None
                                else item.knowledge_base_lineage.content_version_id
                            ),
                            "document_index_version_id": (
                                source_backed_pair["scope"]["document_index_version_id"]
                                if source_backed_pair is not None
                                else item.knowledge_base_lineage.document_index_version_id
                            ),
                            "document_id": (
                                source_backed_pair["scope"]["document_id"]
                                if source_backed_pair is not None
                                else item.knowledge_base_lineage.document_id
                            ),
                            "document_revision_id": (
                                source_backed_pair["scope"]["revision_id"]
                                if source_backed_pair is not None
                                else item.knowledge_base_lineage.document_revision_id
                            ),
                            "content_hash": (
                                source_backed_pair["scope"]["content_hash"]
                                if source_backed_pair is not None
                                else item.knowledge_base_lineage.content_hash
                            ),
                            "chunk_id": (
                                source_backed_pair["supplement"]["source"]["record_id"]
                                if source_backed_pair is not None
                                else item.knowledge_base_lineage.chunk_id + "-exception"
                            ),
                        }
                    ),
                    "file_id": (
                        source_backed_pair["scope"]["document_id"]
                        if source_backed_pair is not None
                        else item.file_id
                    ),
                }
            )
            for item in response.pack.items
        ]
        return SimpleNamespace(
            kb_id=kb, pack=response.pack.model_copy(update={"query": query, "items": items})
        )

    retrieval.retrieve_raw = retrieve
    return handoff, runtime, retrieval, store, control, original, action, focused, capture


@pytest.mark.anyio
@pytest.mark.parametrize(
    "source_backed_pair",
    [None, pytest.param("receipt", id="source-backed")],
)
async def test_registered_supplement_keeps_each_receipt_and_reenters_original_evidence_ingress(
    tmp_path,
    monkeypatch,
    source_backed_pair,
):
    source_pair = _load_source_backed_pair() if source_backed_pair else None
    (
        handoff,
        runtime,
        retrieval,
        store,
        control,
        original,
        action,
        focused,
        capture,
    ) = await prepared(
        tmp_path,
        monkeypatch,
        source_backed_pair=source_pair,
    )
    retained = store.read(control.run_id)["supervisor_goal_execution"]
    before = json.loads(json.dumps(retained))
    original_reads = len(retrieval.calls)

    async def invoke():
        return await runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=MAX_EXECUTION_ELAPSED_MS,
            goal_control=SupervisorKnowledgeSupplement(control, action),
            supplement=action,
        )

    outcome = await invoke()
    assert isinstance(outcome.batch, GoalKnowledgeSupplementBatchV1)
    assert outcome.batch.used_calls == 2 and len(focused) == original_reads
    assert len(retrieval.calls) == original_reads * 2
    if source_pair is not None:
        assert [item["source_span"] for item in retrieval.source_backed_trace] == ["b0", "b10"]
        assert [item["record_id"] for item in retrieval.source_backed_trace] == [
            source_pair["parent"]["source"]["record_id"],
            source_pair["supplement"]["source"]["record_id"],
        ]
        assert [item["text_hash"] for item in retrieval.source_backed_trace] == [
            source_pair["parent"]["source"]["text_hash"],
            source_pair["supplement"]["source"]["text_hash"],
        ]
    assert {
        kwargs["snapshot_ref"].kb_id: (kwargs["source_bindings"], kwargs["snapshot_ref"])
        for _, kwargs in focused
    } == {
        kwargs["snapshot_ref"].kb_id: (kwargs["source_bindings"], kwargs["snapshot_ref"])
        for _, kwargs in retrieval.calls[:original_reads]
    }
    saved = store.read(control.run_id)["supervisor_goal_execution"]
    assert saved["results"] == before["results"]
    assert saved["membership_receipts"] == before["membership_receipts"]
    receipt = saved["supplements"][action.feedback.goal_id]["membership_receipt"]
    assert receipt["result_hash"] == outcome.batch.results[0].content_hash
    assert (
        receipt["lineages_hash"] != before["membership_receipts"][action.node_id]["lineages_hash"]
    )
    assert outcome.admission_context is not None
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=4),
        admission_context=outcome.admission_context,
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=outcome.admission_context.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=outcome.admission_context,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=4),
    )
    assert processing.candidates and admission.decisions
    assert all(
        item.outcome in {"accepted", "accepted_with_limitation"} for item in admission.decisions
    )
    assert all(
        item.result_hash == outcome.batch.results[0].content_hash for item in processing.candidates
    )
    governance = assembler.assemble_goal_governance(
        processing,
        admission,
        outcome.admission_context,
        handoff.route,
    )
    supplement_view = assembler._build_goal_document_evidence_view(
        processing,
        admission,
        outcome.admission_context,
        handoff.route,
        governance,
        handoff.grant,
        built_at=NOW + timedelta(seconds=4),
        eligible_goal_ids=None,
    )
    parent_view = capture.analysis_request.evidence_view
    merged = assembler.merge_goal_document_supplement_view(
        parent_view,
        supplement_view,
        outcome.batch,
        built_at=NOW + timedelta(seconds=5),
    )
    assert merged.revision == 2
    assert merged.parent_ref.artifact_hash == parent_view.content_hash
    assert tuple(merged.parent_evidence_ids) == tuple(
        item.evidence_id for item in parent_view.items
    )
    assert set(merged.attempt_evidence_ids) == {item.evidence_id for item in supplement_view.items}
    assert set(merged.parent_evidence_ids) <= {item.evidence_id for item in merged.items}
    assert parent_view == capture.analysis_request.evidence_view
    with pytest.raises(ValueError, match="GOAL_SUPPLEMENT_EVIDENCE_NO_INCREMENT"):
        assembler.merge_goal_document_supplement_view(
            supplement_view,
            supplement_view,
            outcome.batch,
            built_at=NOW + timedelta(seconds=5),
        )
    resumed = KnowledgeAgentExchange(snapshot=json.loads(json.dumps(capture.snapshot)))
    request = ChatRequest(
        message=handoff.envelope.query_input.raw_query,
        session_id=handoff.envelope.conversation_context.conversation_session_id,
    )

    class FixtureDateTime(exchange_module.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=6)

    monkeypatch.setattr(exchange_module, "datetime", FixtureDateTime)
    resumed.restore(handoff.envelope, request)
    resumed.attach_supplement(
        outcome.batch,
        outcome.admission_context,
        outcome.knowledge_scopes,
    )
    assert capture.analysis_request.schema_version == "goal-analysis-request.v1"
    integrated = KnowledgeAgentExchange(
        snapshot=json.loads(json.dumps(capture.snapshot)),
        proposals=exchange_module.validate_proposals(
            capture.snapshot,
            proposals(capture.snapshot),
        ),
    )
    integrated.restore(handoff.envelope, request)
    integrated.attach_supplement(
        outcome.batch,
        outcome.admission_context,
        outcome.knowledge_scopes,
    )
    del retrieval.retrieve_raw
    integrated_events = [
        event
        async for event in _chat(
            handoff,
            runtime,
            _Completion("integrated supplemented answer"),
            request=request,
            entry=chat_service.run_chat_stream,
            knowledge_agent_exchange=integrated,
        )
    ]
    assert not any(event.type == "error" for event in integrated_events), [
        event.model_dump(mode="json") for event in integrated_events
    ]
    assert sum(event.type == "done" for event in integrated_events) == 1
    assert integrated_events[-1].type == "done"
    assert integrated.finalization is not None
    assert integrated.analysis_request.schema_version == "goal-analysis-request.v8"
    assert integrated.finalized_delivery().schema_version == "goal-delivery-projection.v2"
    assert integrated.finalization["delivery_request_hash"]
    revised_request = build_goal_supplement_analysis_request(
        capture.analysis_request,
        merged,
        route_plan=handoff.route,
        handoff_at=NOW + timedelta(seconds=6),
    )
    completion = _Completion("supplemented answer")
    analysis = analyze_goal_documents(
        revised_request,
        KnowledgeQuestionAnswerStrategy(completion),
        KnowledgeSemanticEntailmentVerifier(completion),
    )
    assert revised_request.schema_version == "goal-analysis-request.v8"
    assert revised_request.evidence_view.content_hash == merged.content_hash
    delivery_request = build_goal_supplement_delivery_request(
        revised_request,
        analysis,
        handoff.grant,
        requested_at=NOW + timedelta(seconds=7),
    )
    delivery = project_goal_delivery(delivery_request)
    assert delivery_request.schema_version == "goal-delivery-request.v7"
    assert delivery_request.analysis_request.content_hash == revised_request.content_hash
    assert delivery.delivery_request_hash == delivery_request.content_hash
    replay_path = tmp_path / "supervisor-supplement-replay.json"
    replay_path.parent.mkdir(parents=True, exist_ok=True)
    replay_path.write_text(
        json.dumps(
            {
                "name": "supervisor-supplement-backend-to-web",
                "expected": "success",
                "bindings": {
                    "parent_evidence_view_hash": parent_view.content_hash,
                    "cumulative_evidence_view_hash": merged.content_hash,
                    "analysis_request_hash": revised_request.content_hash,
                    "delivery_request_hash": delivery_request.content_hash,
                    "delivery_projection_hash": delivery.content_hash,
                    "finalization_hash": canonical_sha256(integrated.finalization),
                },
                "events": [event.model_dump(mode="json") for event in integrated_events],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    parent_texts = tuple(item.content.text for item in parent_view.items)
    supplement_texts = tuple(item.content.text for item in supplement_view.items)
    new_source_fact = (
        source_pair["supplement"]["source"]["text"]
        if source_pair is not None
        else "样本设备公司的例外条件是维护期间暂停服务。"
    )
    assert new_source_fact not in parent_texts
    assert new_source_fact in supplement_texts
    cumulative_evidence_ids = {item.evidence_id for item in merged.items}
    delivery_evidence_ids = {
        evidence_id
        for entry in delivery.entries
        for claim in entry.claims
        for evidence_id in claim.evidence_ids
    }
    assert delivery_evidence_ids <= cumulative_evidence_ids
    receipt = {
        "schema_version": "supervisor-rag-supplement-pair.v1",
        "execution_mode": (
            "offline_source_backed_contract" if source_pair is not None else "offline_synthetic"
        ),
        "source_backed_pair": source_pair is not None,
        "source_scope": source_pair["scope"] if source_pair is not None else None,
        "goal_id": action.feedback.goal_id,
        "requirement_id": action.feedback.requirement_id,
        "missing_aspects": list(action.feedback.missing_aspects),
        "new_source_fact": new_source_fact,
        "actual_retrieval_backend": ("SqliteVectorStore" if source_pair is not None else None),
        "retrieval_trace": (retrieval.source_backed_trace if source_pair is not None else None),
        "parent_evidence_view_hash": parent_view.content_hash,
        "supplement_evidence_view_hash": supplement_view.content_hash,
        "cumulative_evidence_view_hash": merged.content_hash,
        "analysis_request_hash": revised_request.content_hash,
        "delivery_request_hash": delivery_request.content_hash,
        "delivery_projection_hash": delivery.content_hash,
        "parent_evidence_immutable": parent_view == capture.analysis_request.evidence_view,
        "delivery_uses_cumulative_evidence": delivery_evidence_ids <= cumulative_evidence_ids,
        "production_assembly_runtime_proven": False,
        "production_assembly_reason": (
            "The offline acceptance fixture replaces retrieval, snapshot source, and scope registry; "
            "it does not execute one production Container instance."
        ),
        "formal_real_rag_benefit_proven": False,
    }
    receipt_path = tmp_path / "offline-receipt.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    interrupted = KnowledgeAgentExchange(snapshot=json.loads(json.dumps(capture.snapshot)))
    interrupted.restore(handoff.envelope, request)
    interrupted.attach_supplement(
        outcome.batch,
        outcome.admission_context,
        outcome.knowledge_scopes,
    )
    interrupted_before = json.loads(json.dumps(interrupted.snapshot))

    def fail_persist(_snapshot):
        raise RuntimeError("simulated finalization persistence interruption")

    with pytest.raises(RuntimeError, match="simulated finalization persistence interruption"):
        interrupted.commit_supplement(
            revised_request,
            delivery_request,
            delivery,
            persist_finalization=fail_persist,
        )
    assert interrupted.snapshot == interrupted_before
    assert interrupted.supplement is not None
    assert interrupted.finalization is None

    persisted = []
    resumed.commit_supplement(
        revised_request,
        delivery_request,
        delivery,
        persist_finalization=persisted.append,
    )
    assert persisted and persisted[0]["finalization"] == resumed.snapshot["finalization"]
    persisted_before_process_interrupt = []

    def persist_then_interrupt(snapshot):
        persisted_before_process_interrupt.append(json.loads(json.dumps(snapshot)))
        raise RuntimeError("simulated process interruption after finalization persistence")

    interrupted_after_persist = KnowledgeAgentExchange(
        snapshot=json.loads(json.dumps(capture.snapshot))
    )
    interrupted_after_persist.restore(handoff.envelope, request)
    interrupted_after_persist.attach_supplement(
        outcome.batch,
        outcome.admission_context,
        outcome.knowledge_scopes,
    )
    with pytest.raises(
        RuntimeError,
        match="simulated process interruption after finalization persistence",
    ):
        interrupted_after_persist.commit_supplement(
            revised_request,
            delivery_request,
            delivery,
            persist_finalization=persist_then_interrupt,
        )
    assert persisted_before_process_interrupt
    recovered_after_process_interrupt = KnowledgeAgentExchange(
        snapshot=persisted_before_process_interrupt[0]
    )
    recovered_after_process_interrupt.restore(handoff.envelope, request)
    assert recovered_after_process_interrupt.supplement is None
    assert recovered_after_process_interrupt.finalized_delivery() == delivery
    final_snapshot = json.loads(json.dumps(resumed.snapshot))
    assert resumed.finalization is not None
    assert final_snapshot["finalization"]["evidence_view_hash"] == merged.content_hash
    restored = KnowledgeAgentExchange(snapshot=final_snapshot)
    restored.restore(handoff.envelope, request)
    assert restored.supplement is None
    assert restored.finalized_delivery() == delivery
    replay_completion = _Completion("replayed answer must not regenerate")
    replay_events = [
        event
        async for event in _chat(
            handoff,
            runtime,
            replay_completion,
            request=request,
            entry=chat_service.run_chat_stream,
            knowledge_agent_exchange=restored,
        )
    ]
    assert not any(event.type == "error" for event in replay_events), [
        event.model_dump(mode="json") for event in replay_events
    ]
    assert sum(event.type == "done" for event in replay_events) == 1
    assert replay_events[-1].type == "done"
    assert replay_completion.operations == []
    assert restored.finalization == final_snapshot["finalization"]
    from app.domain.agent_run.knowledge_finalization import KnowledgeAgentFinalizationV1

    tampered = json.loads(json.dumps(final_snapshot))
    binding = KnowledgeAgentFinalizationV1.model_validate(tampered["finalization"])
    tampered["finalization"] = KnowledgeAgentFinalizationV1.build(
        supplement_batch_hash=binding.supplement_batch_hash,
        evidence_view_hash="e" * 64,
        analysis_request_hash=binding.analysis_request_hash,
        delivery_request_hash=binding.delivery_request_hash,
        delivery_projection=binding.delivery_projection,
        knowledge_scopes=binding.knowledge_scopes,
    ).model_dump(mode="json")
    tampered = seal(tampered)
    with pytest.raises(
        PermissionError,
        match="KNOWLEDGE_MATERIAL_FINALIZATION_BINDING_CHANGED",
    ):
        KnowledgeAgentExchange(snapshot=tampered).restore(handoff.envelope, request)
    with pytest.raises(ValueError, match="KNOWLEDGE_MATERIAL_ALREADY_FINALIZED"):
        restored.attach_supplement(
            outcome.batch,
            outcome.admission_context,
            outcome.knowledge_scopes,
        )
    assert restored.snapshot == final_snapshot
    replay = await invoke()
    assert replay.batch.results == outcome.batch.results and len(focused) == original_reads
    assert original.batch.content_hash == action.parent_batch.content_hash


@pytest.mark.anyio
async def test_current_access_revocation_blocks_supplement_before_any_new_retrieval(
    tmp_path, monkeypatch
):
    handoff, runtime, retrieval, store, control, original, action, focused, _ = await prepared(
        tmp_path,
        monkeypatch,
    )
    retrieval.denied = True
    with pytest.raises(PermissionError):
        await runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=MAX_EXECUTION_ELAPSED_MS,
            goal_control=SupervisorKnowledgeSupplement(control, action),
            supplement=action,
        )
    assert not focused
    saved = store.read(control.run_id)["supervisor_goal_execution"]
    assert not saved.get("supplements") and saved["used_calls"] == original.batch.used_calls
