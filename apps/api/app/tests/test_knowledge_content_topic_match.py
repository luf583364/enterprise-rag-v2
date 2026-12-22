"""Original excerpt matching never grants a document or business entity."""

from datetime import timedelta

import pytest

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.core.config import FeatureFlags
from app.domain.agent_run.understanding import SubjectMentionV1
from app.domain.evidence.goal_admission_context import GoalDocumentAdmissionContextV5
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.decisions import default_admission_policy
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests.test_multi_goal_runtime_handoff import _handoff_runtime
from app.tests.test_authorized_knowledge_base_snapshot import NOW


def _topic_runtime(tmp_path, monkeypatch, labels):
    from app.tests import test_multi_goal_route_entry_v1 as routing
    from app.tests import test_multi_goal_runtime_handoff as runtime_module

    def case():
        candidate, envelope, packet = _query_context(
            (("介绍 " + " 和 ".join(labels), "knowledge.question_answer"),)
        )
        goal = candidate.goal_candidates[0].model_copy(
            update={
                "subject_mentions": tuple(
                    SubjectMentionV1(subject_id=f"topic-{index}", label=label)
                    for index, label in enumerate(labels)
                )
            }
        )
        candidate = type(candidate).model_validate(
            {**candidate.model_dump(mode="json"), "goal_candidates": [goal.model_dump(mode="json")]}
        )
        envelope = envelope.model_copy(
            update={
                "requested_resources": RequestedResources(
                    selection_mode="scoped", knowledge_base_ids=("kb-a",)
                )
            }
        )
        return candidate, envelope, packet

    registry = GoalRegistry(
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
    monkeypatch.setattr(routing, "_case", case)
    monkeypatch.setattr(routing, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_module, "_GOAL_REGISTRY", registry)
    handoff, runtime, _, tool = _handoff_runtime(tmp_path)
    source = tool._snapshots._source
    source.read_authorized_release_records = lambda ids: tuple(
        record for record in source.records if record.knowledge_base.kb_id in ids
    )
    runtime._knowledge_undated_content_v1 = True
    return handoff, runtime


@pytest.mark.anyio
@pytest.mark.parametrize("labels", [("reviewed",), ("reviewed", "governed")])
async def test_content_match_preserves_current_reviewed_topic(tmp_path, monkeypatch, labels):
    from app.domain.knowledge_base.business_date_review import DocumentTopicReviewV1

    handoff, runtime = _topic_runtime(tmp_path, monkeypatch, labels)

    class Reader:
        def active_topic_review_for(self, lineage):
            return DocumentTopicReviewV1(
                document_id=lineage.document_id,
                revision_id=lineage.document_revision_id,
                content_hash=lineage.content_hash,
                topics=("reviewed",),
                reviewed_by="reviewer",
                reviewed_at=NOW,
            ), "a" * 64

    runtime._topic_review_reader = Reader()
    runtime._knowledge_content_topic_match_v1 = True
    runtime._subject_clarification_v1 = True
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    context = outcome.admission_context
    assert context.topic_proofs
    expected = tuple(sorted(s.subject_id for s in handoff.route.goals[0].subjects))
    assert len(expected) == len(labels)
    assert all(item.observed_subject_refs == expected for item in context.items)
    assert bool(getattr(context, "content_subject_matches", ())) == ("governed" in labels)


@pytest.mark.anyio
async def test_literal_topic_proof_rechecks_original_excerpt_and_preserves_rollback(
    tmp_path, monkeypatch
):
    handoff, runtime = _topic_runtime(tmp_path, monkeypatch, ("governed",))
    disabled = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert all(item.observed_subject_refs == () for item in disabled.admission_context.items)
    runtime._goal_replay.clear()
    runtime._knowledge_content_topic_match_v1 = True
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    context = outcome.admission_context
    assert isinstance(context, GoalDocumentAdmissionContextV5)
    assert context.topic_proofs == ()  # No invented human review.
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        admission_context=context,
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=context.runtime_ref.policy_snapshot_version
        )
    ).admit_goal_documents(
        processing,
        admission_context=context,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    governance = assembler.assemble_goal_governance(processing, admission, context, handoff.route)
    assert governance.sufficiency == "sufficient"
    view = assembler.build_goal_document_evidence_view(
        processing,
        admission,
        context,
        handoff.route,
        governance,
        handoff.grant,
        built_at=NOW + timedelta(seconds=3),
    )
    assert view.items[0].citation.evidence_id == view.items[0].evidence_id
    goal = handoff.route.goals[0]
    for change in (
        {"goal_type": "business.descriptive_analysis"},
        {"standalone_query": "最新 governed"},
        {"subjects": (goal.subjects[0].model_copy(update={"resolved_entity_ref": "business:1"}),)},
        {"subjects": (*goal.subjects, goal.subjects[0].model_copy(update={"subject_id": "other"}))},
    ):
        with pytest.raises(ValueError, match="GOAL_CONTENT_TOPIC_SCOPE_INVALID"):
            context.require_processing(
                processing,
                batch=outcome.batch,
                grant=handoff.grant,
                route=handoff.route.model_copy(update={"goals": (goal.model_copy(update=change),)}),
                scopes=outcome.knowledge_scopes,
            )
    match = context.content_subject_matches[0]
    for change in (
        {"excerpt_hash": "0" * 64},
        {"char_start": 1},
        {"char_end": 10000},
        {"subject_id": "foreign"},
    ):
        forged = context.model_copy(
            update={"content_subject_matches": (match.model_copy(update=change),)}
        )
        with pytest.raises(ValueError, match="GOAL_CONTENT_TOPIC_EXCERPT_MISMATCH"):
            forged.require_processing(
                processing,
                batch=outcome.batch,
                grant=handoff.grant,
                route=handoff.route,
                scopes=outcome.knowledge_scopes,
            )


def test_topic_rule_defaults_off(monkeypatch):
    monkeypatch.delenv("FF_V2_KNOWLEDGE_CONTENT_TOPIC_MATCH_V1", raising=False)
    assert not FeatureFlags(_env_file=None).knowledge_content_topic_match_v1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("title", "question", "output", "condition"),
    [
        ("产品手册2024.pdf", "介绍公司", "answer", ""),
        ("产品手册2024.pdf", "介绍公司", "answer", "，按2026年的情况"),
        ("产品手册2024.pdf", "介绍公司", "answer", "，按最新版本"),
        ("检验规范2024.png", "解释取样方式", "answer", ""),
        ("流程图.JPG", "说明办理顺序", "answer", ""),
        ("报销细则.jpeg", "介绍材料", "answer", "，按2026年的情况"),
        ("材料性能对照.xlsx", "查询型号 SCF55 的线密度", "answer", ""),
        ("材料性能对照.xlsx", "列出型号 SCF55 的所有规格", "list", ""),
        ("工程概述.docx", "和《建设进度.docx》分别说明产线长度", "answer", ""),
    ],
)
async def test_named_file_answer_binds_source_before_retrieval_and_keeps_time_conditions(
    tmp_path, monkeypatch, title, question, output, condition
):
    from app.tests import test_multi_goal_route_entry_v1 as routing
    from app.tests import test_multi_goal_runtime_handoff as runtime_module
    from app.tests.test_multi_goal_document_identity import (
        _record_with_documents,
        _with_document_subjects,
    )
    from app.tests.test_authorized_knowledge_base_snapshot import FakeSnapshotSource
    from app.tests.test_knowledge_revision_full_text import GOALS

    second = "建设进度.docx"
    titles = (title, second) if second in question else (title,)
    pairs = {("kb-a", "doc-a")}
    if len(titles) == 2:
        pairs.add(("kb-b", "doc-b"))

    def case():
        candidate, envelope, packet = _query_context(
            (
                (
                    f"仅根据《{title}》{question}{condition}，不使用其他文件",
                    "knowledge.question_answer",
                ),
            )
        )
        candidate = _with_document_subjects(candidate, packet.effective_query, titles)
        goal = candidate.goal_candidates[0].model_copy(
            update={"output_intent": output, "document_answer_purpose": "document_content"}
        )
        envelope = envelope.model_copy(
            update={"requested_resources": RequestedResources(selection_mode="all_authorized")}
        )
        return candidate.model_copy(update={"goal_candidates": (goal,)}), envelope, packet

    source = FakeSnapshotSource(
        (
            _record_with_documents("kb-a", (("doc-a", title, True),)),
            _record_with_documents("kb-b", (("doc-b", second, True),)),
        )
    )
    source.read_authorized_release_records = lambda ids: tuple(
        record for record in source.records if record.knowledge_base.kb_id in ids
    )
    monkeypatch.setattr(routing, "_case", case)
    monkeypatch.setattr(routing, "_source", lambda **_: source)
    monkeypatch.setattr(routing, "_GOAL_REGISTRY", GOALS)
    monkeypatch.setattr(runtime_module, "_GOAL_REGISTRY", GOALS)
    if "最新" in condition:
        _, service, _, _, envelope, packet = routing._runtime(tmp_path, enabled=True)
        service._multi_goal_execution_enabled = True
        assert service.plan(packet=packet, envelope=envelope).status == "clarify"
        return  # No current-version authority was fabricated from the filename.
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path)
    assert handoff.envelope.requested_resources.selection_mode == "all_authorized"
    assert handoff.grant.goal_grants[0].document_ids == tuple(sorted(doc for _, doc in pairs))
    assert handoff.grant.goal_grants[0].knowledge_base_ids == tuple(sorted(kb for kb, _ in pairs))
    runtime._knowledge_undated_content_v1 = True
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert sorted(kb for kb, _ in retrieval.calls) == sorted(kb for kb, _ in pairs)
    context = outcome.admission_context
    assert {
        (item.exact_document_binding.kb_id, item.exact_document_binding.document_id)
        for item in context.items
    } == pairs
    assert all(item.observed_subject_refs for item in context.items)
    # The undated excerpt policy covers direct answers, not completeness of a list.
    eligible = not condition and output == "answer"
    assert all(
        (item.freshness.reason_code == "DOCUMENT_CONTENT_DATE_UNREVIEWED") == eligible
        for item in context.items
    )
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        admission_context=context,
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=context.runtime_ref.policy_snapshot_version
        )
    ).admit_goal_documents(
        processing,
        admission_context=context,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    governance = assembler.assemble_goal_governance(processing, admission, context, handoff.route)
    assert (governance.sufficiency == "sufficient") == eligible
