"""Compound document-inventory questions retain topic and source boundaries."""

import json
from datetime import timedelta

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.analysis.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.knowledge_inventory import document_inventory_facets
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2
from app.domain.agent_run.delivery_v1 import DeliveryPlanRequestV1
from app.domain.agent_run.delivery_ports import (
    ServerCitationCatalogEntryV1,
    ServerCitationCatalogV1,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.tests.test_delivery_planner_v1 import _delivery_case
from app.tests.test_knowledge_semantic_analysis import Completion, knowledge_input
from app.tests.test_route_plan_cutover import _planned_proceed

QUESTION = "介绍一下东华能源在聚丙烯、碳纤维和员工差旅制度方面有哪些已收录资料。"
FACETS = ("聚丙烯", "碳纤维", "员工差旅制度")


def _inventory_input():
    value = knowledge_input(
        "聚丙烯资料介绍了产品牌号。",
        "员工差旅制度资料介绍了出差申请。",
        query=QUESTION,
    )
    directive = value.directive.model_copy(
        update={
            "dimension_ids": FACETS,
            "reason_codes": ("KNOWLEDGE_DOCUMENT_INVENTORY_FACETS",),
        }
    )
    return value.model_copy(update={"directive": directive})


def _proposal(value, *, second_dimension="员工差旅制度", merged=False):
    ids = [item.evidence_id for item in value.evidence.items]
    return json.dumps(
        {
            "answer_kind": "direct_answer",
            "missing_conditions": [],
            "claims": [
                {
                    "text": "介绍了产品牌号。",
                    "dimension_id": "聚丙烯",
                    "evidence_ids": ids if merged else [ids[0]],
                },
                {
                    "text": "介绍了出差申请。",
                    "dimension_id": second_dimension,
                    "evidence_ids": [ids[1]],
                },
            ],
        },
        ensure_ascii=False,
    )


def _approve_batch(request):
    claims = json.loads(request.prompt.split("\n", 1)[1])["CLAIMS"]
    return json.dumps(
        {
            "decisions": [
                {
                    "claim_id": claim["claim_id"],
                    "outcome": "supported",
                    "relevance": "answers_question",
                    "evidence_ids": claim["evidence_ids"],
                }
                for claim in claims
            ]
        }
    )


def test_only_bounded_multi_topic_inventory_queries_are_split():
    assert document_inventory_facets(QUESTION) == FACETS
    assert document_inventory_facets("介绍一下东华能源。") == ()
    assert document_inventory_facets("聚丙烯有哪些已收录资料？") == ()
    assert document_inventory_facets("在聚丙烯、聚丙烯方面有哪些已收录资料？") == ()


def test_routing_directive_preserves_inventory_topic_order_without_extra_goal():
    plan = _planned_proceed().plan
    goal = plan.goals[0].model_copy(
        update={"goal_type": "knowledge.question_answer", "standalone_query": QUESTION}
    )
    result = AnalysisDirectiveService().build(plan.model_copy(update={"goals": (goal,)}))
    assert result.directive is not None
    assert result.directive.dimension_ids == FACETS
    assert "KNOWLEDGE_DOCUMENT_INVENTORY_FACETS" in result.directive.reason_codes


def test_inventory_claims_are_per_document_and_missing_topic_is_named_after_verification():
    value = _inventory_input()
    completion = Completion(_proposal(value), _approve_batch)
    candidates = KnowledgeQuestionAnswerStrategy(completion).propose(value)
    assert candidates.outcome == "ready"
    assert [claim.dimension_id for claim in candidates.claims] == ["聚丙烯", "员工差旅制度"]
    assert candidates.claims[0].text == "介绍了产品牌号。"
    assert json.loads(completion.requests[0].prompt.split("\n", 1)[1])[
        "REQUESTED_DIMENSIONS"
    ] == list(FACETS)
    verification = ClaimVerifierV2(
        semantic_verifier=KnowledgeSemanticEntailmentVerifier(completion)
    ).verify(value, candidates)
    assert [claim.dimension_id for claim in verification.verified_claims] == [
        "聚丙烯",
        "员工差旅制度",
    ]
    assert "KNOWLEDGE_INVENTORY_FACET_MISSING:碳纤维" in verification.limitations
    snapshot = VerifiedSnapshotBuilderV2().build(value, verification).snapshot
    assert snapshot is not None
    assert [claim.dimension_id for claim in snapshot.verified_claims] == ["聚丙烯", "员工差旅制度"]
    assert [request.operation for request in completion.requests] == [
        "knowledge_answer",
        "knowledge_verify",
    ]


def test_inventory_refuses_cross_document_or_unapproved_topic_claims():
    value = _inventory_input()
    for proposal, reason in (
        (_proposal(value, merged=True), "KNOWLEDGE_INVENTORY_DOCUMENT_SCOPE_MISMATCH"),
        (
            _proposal(value, second_dimension="无关主题"),
            "KNOWLEDGE_INVENTORY_DIMENSION_OUT_OF_SCOPE",
        ),
    ):
        candidates = KnowledgeQuestionAnswerStrategy(Completion(proposal)).propose(value)
        assert candidates.outcome == "unsupported"
        assert reason in candidates.reason_codes


def test_rejected_topic_is_reported_as_insufficient_after_independent_verification():
    value = _inventory_input()

    def review(request):
        claims = json.loads(request.prompt.split("\n", 1)[1])["CLAIMS"]
        return json.dumps(
            {
                "decisions": [
                    {
                        "claim_id": claim["claim_id"],
                        "outcome": "unsupported"
                        if claim["dimension_id"] == "聚丙烯"
                        else "supported",
                        "relevance": "off_topic"
                        if claim["dimension_id"] == "聚丙烯"
                        else "answers_question",
                        "evidence_ids": []
                        if claim["dimension_id"] == "聚丙烯"
                        else claim["evidence_ids"],
                    }
                    for claim in claims
                ]
            }
        )

    completion = Completion(_proposal(value), review)
    candidates = KnowledgeQuestionAnswerStrategy(completion).propose(value)
    verification = ClaimVerifierV2(
        semantic_verifier=KnowledgeSemanticEntailmentVerifier(completion)
    ).verify(value, candidates)
    assert [claim.dimension_id for claim in verification.verified_claims] == ["员工差旅制度"]
    assert "KNOWLEDGE_INVENTORY_FACET_MISSING:聚丙烯" in verification.limitations
    assert "KNOWLEDGE_INVENTORY_FACET_MISSING:碳纤维" in verification.limitations


def test_old_claims_omit_new_optional_dimension_from_hash_payload():
    value = knowledge_input("普通员工出差住宿标准为每晚300元。")
    candidate = (
        KnowledgeQuestionAnswerStrategy(
            Completion(
                json.dumps(
                    {
                        "answer_kind": "direct_answer",
                        "missing_conditions": [],
                        "claims": [
                            {
                                "text": "普通员工住宿标准为300元。",
                                "evidence_ids": [value.evidence.items[0].evidence_id],
                            }
                        ],
                    }
                )
            )
        )
        .propose(value)
        .claims[0]
    )
    assert "dimension_id" not in candidate.model_dump(mode="json")
    assert canonical_sha256(candidate) == canonical_sha256(candidate.model_dump(mode="json"))


def test_delivery_uses_separate_topic_sections_without_repeated_summary():
    handoff, snapshot, output, catalog, request, _ = _delivery_case()
    base = snapshot.verified_claims[0]
    assert "dimension_id" not in base.model_dump(mode="json")
    claims = (
        base.model_copy(
            update={
                "claim_id": "claim-poly",
                "dimension_id": "聚丙烯",
                "text": "《聚丙烯资料》：产品介绍。",
            }
        ),
        base.model_copy(
            update={
                "claim_id": "claim-travel",
                "dimension_id": "员工差旅制度",
                "text": "《差旅制度》：申请流程。",
            }
        ),
    )
    payload = snapshot.model_dump(exclude={"schema_version", "content_hash"})
    payload["verified_claims"] = claims
    payload["limitations"] = ("KNOWLEDGE_INVENTORY_FACET_MISSING:碳纤维",)
    inventory_snapshot = VerifiedAnalysisSnapshotV2.create(**payload)
    built = AnalysisSnapshotBuildResultV2(
        build_result_id="inventory-snapshot-result",
        verification_result_ref=ArtifactRef(
            artifact_id="inventory-verification", revision=1, artifact_hash="a" * 64
        ),
        outcome="built",
        snapshot=inventory_snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    inventory_output = AnalysisOutputAdapterV1().adapt(
        handoff, built, produced_at=output.produced_at
    )
    inventory_request = DeliveryPlanRequestV1(
        idempotency_key="inventory-delivery",
        analysis_output=inventory_output,
        analysis_output_ref=inventory_output.to_ref(),
        delivery_request=request.delivery_request,
        citation_catalog=catalog,
    )
    planned = DeterministicDeliveryPlannerV1().plan(inventory_request, inventory_snapshot)
    assert planned.plan is not None
    assert [
        section.label_key for section in planned.plan.sections if section.kind == "key_findings"
    ] == ["聚丙烯", "员工差旅制度"]
    assert not any(section.kind == "summary" for section in planned.plan.sections)
    server_catalog = ServerCitationCatalogV1(
        public_catalog=catalog,
        entries=(
            ServerCitationCatalogEntryV1(
                citation=catalog.items[0],
                knowledge_base_lineage=KnowledgeBaseEvidenceLineageV1(
                    source_kind="chunk",
                    kb_id="kb-1",
                    kb_release_id="release-1",
                    content_version_id="content-v2",
                    document_index_version_id="index-1",
                    document_id="file-1",
                    document_revision_id="revision-1",
                    chunk_id="chunk-1",
                    content_hash="b" * 64,
                ),
            ),
        ),
        created_at=inventory_output.produced_at,
        retain_until=inventory_output.produced_at + timedelta(days=360),
    )
    view = DeterministicAnswerViewProjectorV1().project(
        planned,
        inventory_output,
        inventory_snapshot,
        catalog,
        server_citation_catalog=server_catalog,
    )
    assert [block.label for block in view.blocks if block.kind == "key_findings"] == [
        "聚丙烯",
        "员工差旅制度",
    ]
    findings = [block for block in view.blocks if block.kind == "key_findings"]
    assert findings[0].items[0].text.startswith("《source.md》（版本 content-v2；lines:1-5）：")
    assert planned.outcome == "planned_degraded"
    assert view.status == "partial"
    assert any(
        item.message == "碳纤维：暂无足够证据说明已收录哪些资料。"
        for block in view.blocks
        if block.kind == "limitations"
        for item in block.items
    )
