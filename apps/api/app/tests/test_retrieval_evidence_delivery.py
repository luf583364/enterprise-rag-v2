"""Synthetic release -> global retrieval -> governed admission -> citation delivery."""

import json
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256

import pytest

from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.application.evidence.knowledge_base_evidence_membership import (
    ExactKnowledgeBaseEvidenceMembershipVerifier,
)
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.application.orchestration.artifact_resolver import (
    KnowledgeBaseSnapshotDocumentLineageInspection,
    ResolvedKnowledgeBaseRetrievalArtifacts,
)
from app.application.orchestration.fixed_e0_primary_runtime import (
    BatchFirstDocumentAnalysis,
    FixedE0PrimaryRuntimeError,
)
from app.domain.knowledge_base.documents import ContentVersionManifestItem
from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.knowledge_base.releases import KnowledgeBaseRelease
from app.domain.retrieval.planner import RetrievalIndexBinding, RetrievalPlanner
from app.domain.retrieval.policy import RetrievalProfile
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.rerank import cross_encoder
from app.infrastructure.rerank.cross_encoder import CrossEncoderConfig, CrossEncoderReranker
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.tests import test_fixed_e0_primary_contract as base
from app.tests import test_knowledge_skill_selected_scope as skills
from app.tests.test_fixed_e0_multi_kb_execution import _request_level_packet
from app.tests.test_fixed_e0_primary_contract import NOW
from app.tests.test_knowledge_semantic_analysis import Completion, _dynamic_support
from app.tests.test_multi_kb_global_rerank import _CountingEmbedding


class Releases:
    """In-memory immutable artifacts with a separately revocable access check."""

    def __init__(self, store, rows, deny=None):
        self.records = {}
        self.stages = []
        self.read = set()
        self.deny = deny
        for kb in ("kb-default", "kb-hr"):
            records, members = [], {}
            ref = skills._snapshot_ref(kb)
            for index, (target, name, page, text) in enumerate(rows):
                if target != kb:
                    continue
                doc = f"doc-{name}"
                contents = "\n".join(t for k, title, _, t in rows if k == kb and title == name)
                digest = sha256(contents.encode()).hexdigest()
                members[doc] = ContentVersionManifestItem(
                    document_id=doc,
                    revision_id=f"rev-{name}",
                    revision_number=1,
                    content_hash=digest,
                    display_name=f"{name}.pdf",
                    enabled=True,
                )
                records.append(
                    VectorRecord(
                        id=f"chunk-{index}",
                        text=text,
                        metadata={
                            "kb_id": kb,
                            "file_id": doc,
                            "document_id": doc,
                            "revision_id": f"rev-{name}",
                            "revision_content_hash": digest,
                            "content_version_id": ref.content_version_id,
                            "file_name": f"{name}.pdf",
                            "page": page,
                            "enabled": True,
                            "source_span": f"page-{page}-chunk-{index}",
                        },
                    )
                )
            store.upsert(kb, records)
            self.records[kb] = ResolvedKnowledgeBaseRetrievalArtifacts(
                snapshot_ref=ref,
                document_index_binding=RetrievalIndexBinding(
                    collection=kb, index_version=ref.document_index_version_id
                ),
                document_chunk_ids=tuple(sorted(r.id for r in records)),
                table_fact_index_version_id=ref.table_fact_index_version_id,
                table_facts=(),
                content_version_manifest=tuple(members[k] for k in sorted(members)),
            )

    def inspect_snapshot_document_lineage(self, ref):
        return KnowledgeBaseSnapshotDocumentLineageInspection(
            snapshot_ref=ref,
            content_manifest_hash="c" * 64,
            content_version_manifest=self.records[ref.kb_id].content_version_manifest,
        )

    def resolve_knowledge_base_snapshot(self, ref):
        self.read.add(ref.kb_id)
        result = self.records[ref.kb_id]
        assert ref.release_id == result.snapshot_ref.release_id
        return replace(result, snapshot_ref=ref)

    def get_release(self, kb_id, release_id):
        ref = self.records[kb_id].snapshot_ref
        assert ref.release_id == release_id
        return KnowledgeBaseRelease(
            **ref.model_dump(
                exclude={
                    "schema_version",
                    "migration_state",
                    "release_manifest_hash",
                    "captured_row_version",
                }
            ),
            status="ready",
            created_at=NOW,
            ready_at=NOW,
            retain_until=NOW + timedelta(days=365),
        )

    def require_access(self, *, stage, targets, **kw):
        self.stages.append(stage)
        if self.deny == stage or (
            self.deny == "before_rerank"
            and stage == "backend_read"
            and self.read == self.records.keys()
        ):
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED")


def scenario(
    monkeypatch, query, rows, scorer, *, deny=None, context=2, hybrid=True, completion=None
):
    original = base._route_plan

    def route(**kwargs):
        plan = original(**kwargs)
        return plan.model_copy(
            update={
                "goals": (plan.goals[0].model_copy(update={"standalone_query": query}),),
                "query_resolution": plan.query_resolution.model_copy(
                    update={"effective_query": query}
                ),
            }
        )

    monkeypatch.setattr(base, "_route_plan", route)
    packet = _request_level_packet("global")
    embedding = _CountingEmbedding()
    store = InMemoryVectorStore(embedding)
    releases = Releases(store, rows, deny)
    verifier = ExactKnowledgeBaseEvidenceMembershipVerifier(
        version_reader=releases, artifact_resolver=releases
    )
    monkeypatch.setattr(skills, "_Membership", lambda: verifier)
    retrieval = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            store,
            collection="unused",
            identifier_hybrid_enabled=hybrid,
        ),
        reranker=CrossEncoderReranker(CrossEncoderConfig(model_path="unused"), scorer=scorer),
        default_top_k=context,
        identifier_hybrid_enabled=hybrid,
        knowledge_base_artifact_resolver=releases,
        knowledge_base_access_guard=releases,
        require_knowledge_base_access_guard=True,
        clock=lambda: NOW,
        multi_kb_profile=RetrievalProfile(rerank_strategy="global", per_resource_recall_top_k=2),
        global_kb_rerank_enabled=True,
    )
    primary, _ = skills._runtime(retrieval)
    if completion is not None:
        primary._analysis_service = BatchFirstDocumentAnalysis(
            knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
            verifier=ClaimVerifierV2(
                semantic_verifier=KnowledgeSemanticEntailmentVerifier(completion)
            ),
        )
    packs = []
    finalize = retrieval.finalize_multi_kb

    def capture(*args, **kwargs):
        pack = finalize(*args, **kwargs)
        packs.append(pack)
        return pack

    monkeypatch.setattr(retrieval, "finalize_multi_kb", capture)
    return primary, packet, releases, embedding, packs


QUESTION = "《项目资料》和《项目简报》分别说试验生产线有多长？"
RECORDS = [
    ("kb-default", "通知", 1, "试验生产线项目竣工。"),
    ("kb-default", "概况", 1, "试验生产线施工概况说明。"),
    ("kb-default", "项目资料", 2, "试验生产线全长500米。"),
    ("kb-default", "项目简报", 3, "试验生产线全长552米。"),
]
MODEL = [
    ("kb-default", "型号表", 1, "型号 SCF35S，规格 30K"),
    ("kb-default", "型号表", 2, "型号 SCF35J，规格 40K"),
    ("kb-default", "型号表", 3, "型号 SCF35，规格 60K，线密度 3600 g/km"),
    ("kb-default", "型号表", 4, "型号 SCF35，规格 120K，线密度 7000 g/km"),
]
LEAVE = [
    ("kb-default", "制度", 3, "年休假的最小请假单位为半天或4小时。"),
    ("kb-hr", "补充规定", 4, "工龄满1年不满10年可休5天，病假累计2个月以上不享受当年年休假。"),
]


LEAVE_QUERY = "工龄8年，病假累计正好2个月，能休年休假吗？最小请假单位呢？"
MODEL_QUERY = "列出 SCF35 的规格与线密度。"
TOTAL_QUERY = "能确认全国已运营基地总数吗？"
PLAN = [("kb-default", "宣传页", 1, "项目计划建设基地3个。")]


def reverse_order(pairs):
    return [0.1 * (i + 1) for i in range(len(pairs))]


def citations_match(view, rows, indices):
    block = view.blocks[0]
    assert view.status == "ready"
    assert len(view.citations) == len(indices)
    assert len(set(block.citation_ids)) == len(set(block.binding.evidence_ids)) == len(indices)
    assert set(block.citation_ids) == {c.citation_id for c in view.citations}
    assert set(block.binding.evidence_ids) == {c.evidence_id for c in view.citations}
    assert {(c.file_id, c.page, c.preview_text, c.source_span) for c in view.citations} == {
        (f"doc-{rows[i][1]}", rows[i][2], rows[i][3], f"page-{rows[i][2]}-chunk-{i}")
        for i in indices
    }


@pytest.mark.parametrize(
    "query,rows,indices",
    [
        pytest.param(QUESTION, RECORDS, (2, 3), id="R04"),
        pytest.param(LEAVE_QUERY, LEAVE, (0, 1), id="R03"),
        pytest.param(MODEL_QUERY, MODEL, (2, 3), id="K04"),
    ],
)
def test_global_rerank_and_citation_closure(monkeypatch, query, rows, indices):
    seen = []

    def scorer(pairs):
        seen.extend(pairs)
        return reverse_order(pairs)

    primary, packet, releases, embedding, packs = scenario(monkeypatch, query, rows, scorer)
    delivered = skills._deliver(primary, packet)
    assert delivered.state.lifecycle == "delivery_ready"
    assert releases.stages[-1] == "evidence_ingress"
    assert embedding.query_calls == 1
    (pack,) = packs
    assert pack.reranked and pack.rerank_invocation_count == 1
    assert seen == [(query, rows[i][3]) for i in indices]
    assert [i.text for i in pack.items] == [text for _, text in reversed(seen)]
    view = delivered.delivery_artifact.answer_view
    citations_match(view, rows, indices)
    assert set(view.blocks[0].body.split("\n\n")) == {text for _, text in seen}


@pytest.mark.parametrize("fault", ["queue", "timeout", "error", "bad_scores"])
def test_fallback_preserves_order_and_citations(monkeypatch, fault, caplog):
    if fault == "queue":
        monkeypatch.setattr(cross_encoder, "_REQUEST_TIMEOUT_SECONDS", 0.0)

    def scorer(_):
        if fault == "bad_scores":
            return []
        if fault == "timeout":
            raise TimeoutError
        raise RuntimeError

    primary, packet, _, _, packs = scenario(monkeypatch, QUESTION, RECORDS, scorer)
    view = skills._deliver(primary, packet).delivery_artifact.answer_view
    (pack,) = packs
    assert "keeping original order" in caplog.text
    assert not pack.reranked and pack.rerank_invocation_count == int(fault != "queue")
    assert [i.text for i in pack.items] == [row[3] for row in RECORDS[2:]]
    citations_match(view, RECORDS, (2, 3))


@pytest.mark.parametrize("stage", ["backend_read", "before_rerank", "evidence_ingress"])
def test_revocation_stops_delivery(monkeypatch, stage):
    primary, packet, releases, embedding, packs = scenario(
        monkeypatch, QUESTION, RECORDS, reverse_order, deny=stage
    )
    with pytest.raises(FixedE0PrimaryRuntimeError, match="KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE"):
        skills._deliver(primary, packet)
    assert releases.stages[-1] == (
        "evidence_ingress" if stage == "evidence_ingress" else "backend_read"
    )
    assert embedding.query_calls == int(stage != "backend_read")
    assert len(packs) == int(stage == "evidence_ingress")


def draft(text, *, cite_excerpt=None):
    def reply(request):
        payload = json.loads(request.prompt.split("\n", 1)[1])
        ids = [
            item["evidence_id"]
            for item in payload["EVIDENCE"]
            if cite_excerpt is None or item["text"] == cite_excerpt
        ]
        return json.dumps(
            {
                "answer_kind": "direct_answer",
                "missing_conditions": [],
                "claims": [
                    {
                        "text": text,
                        "evidence_ids": ids,
                    }
                ],
            },
            ensure_ascii=False,
        )

    return reply


@pytest.mark.parametrize(
    "query,rows,indices,summary",
    [
        pytest.param(
            QUESTION,
            RECORDS,
            (2, 3),
            "《项目资料》为500米，《项目简报》为552米，不能确认最终实测值。",
            id="R04",
        ),
        pytest.param(
            LEAVE_QUERY,
            LEAVE,
            (0, 1),
            "正常为5天，病假累计满2个月不享受当年年休假。请假单位是半天或4小时。",
            id="R03",
        ),
    ],
)
def test_semantic_answer(monkeypatch, query, rows, indices, summary):
    completion = Completion(draft(summary), _dynamic_support)
    primary, packet, _, _, _ = scenario(
        monkeypatch, query, rows, reverse_order, completion=completion
    )
    view = skills._deliver(primary, packet).delivery_artifact.answer_view
    assert len(completion.requests) == 2
    assert view.blocks[0].body == summary
    payload = json.loads(completion.requests[0].prompt.split("\n", 1)[1])
    assert payload["USER_QUESTION"] == query
    assert [(row["source"]["file_name"], row["text"]) for row in payload["EVIDENCE"]] == [
        (f"{rows[i][1]}.pdf", rows[i][3]) for i in reversed(indices)
    ]
    citations_match(view, rows, indices)


@pytest.mark.parametrize(
    "rows,outputs,reason",
    [
        pytest.param([], (), "KNOWLEDGE_SEMANTIC_EVIDENCE_UNAVAILABLE", id="empty"),
        pytest.param(
            PLAN,
            ('{"answer_kind":"insufficient","missing_conditions":[],"claims":[]}',),
            "KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY",
            id="partial",
        ),
        pytest.param(
            PLAN,
            (
                draft("已运营基地共3个。"),
                '{"outcome":"unsupported","relevance":"off_topic","evidence_ids":[]}',
            ),
            "KNOWLEDGE_SEMANTIC_NOT_ENTAILED",
            id="unsupported",
        ),
    ],
)
def test_incomplete_scope_is_not_an_answer(monkeypatch, rows, outputs, reason):
    completion = Completion(*outputs)
    primary, packet, _, _, packs = scenario(
        monkeypatch, TOTAL_QUERY, rows, reverse_order, completion=completion
    )
    with pytest.raises(FixedE0PrimaryRuntimeError, match=reason):
        skills._deliver(primary, packet)
    assert len(completion.requests) == len(outputs)
    assert len(packs[0].items) == len(rows)
    if outputs:
        payload = json.loads(completion.requests[0].prompt.split("\n", 1)[1])
        assert payload["USER_QUESTION"] == TOTAL_QUERY
        assert [row["text"] for row in payload["EVIDENCE"]] == [PLAN[0][3]]


def test_dense_only_control_exposes_identifier_collision(monkeypatch):
    # Observe recall only. The disabled control is not an accepted answer.
    primary, packet, _, _, packs = scenario(
        monkeypatch, MODEL_QUERY, MODEL, reverse_order, hybrid=False
    )
    skills._deliver(primary, packet)
    assert {i.text for i in packs[0].items} == {row[3] for row in MODEL[:2]}


def test_identifier_beats_a_wrong_reranker(monkeypatch):
    def misrank(pairs):
        return [0.1 if "SCF35，" in text else 0.9 for _, text in pairs]

    # Exact hits suppress neighbours within one KB. Put the neighbours in the second KB.
    rows = [("kb-hr", "参考表", page, text) for _, _, page, text in MODEL[:2]] + MODEL[2:]
    primary, packet, _, _, packs = scenario(monkeypatch, MODEL_QUERY, rows, misrank)
    view = skills._deliver(primary, packet).delivery_artifact.answer_view
    assert packs[0].rerank_input_count == 4
    assert [i.score for i in packs[0].items] == [0.1, 0.1]
    citations_match(view, MODEL, (2, 3))


def test_weak_ranking_cannot_override_semantic_rejection(monkeypatch):
    # Even if the unrelated passage has a genuine ID, the unsupported claim must fail.
    rows = [*RECORDS[2:], ("kb-hr", "流程", 1, "流程说明。")]

    text = rows[-1][3]
    completion = Completion(
        draft(text, cite_excerpt=text),
        '{"outcome":"unsupported","relevance":"off_topic","evidence_ids":[]}',
    )
    primary, packet, _, _, packs = scenario(
        monkeypatch, QUESTION, rows, lambda p: [0.9] * len(p), context=4, completion=completion
    )
    with pytest.raises(FixedE0PrimaryRuntimeError, match="KNOWLEDGE_SEMANTIC_NOT_ENTAILED"):
        skills._deliver(primary, packet)
    assert len(completion.requests) == 2
    assert {i.text for i in packs[0].items} == {row[3] for row in rows}


def test_manifest_drift_after_recall_prevents_answer(monkeypatch):
    def scorer(pairs):
        ref = releases.records["kb-default"]
        releases.records["kb-default"] = replace(
            ref, document_chunk_ids=ref.document_chunk_ids[:-1]
        )
        return reverse_order(pairs)

    completion = Completion()
    primary, packet, releases, _, packs = scenario(
        monkeypatch, QUESTION, RECORDS, scorer, completion=completion
    )
    with pytest.raises(FixedE0PrimaryRuntimeError, match="KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE"):
        skills._deliver(primary, packet)
    assert packs[0].reranked and len(packs[0].items) == 2
    assert not completion.requests
