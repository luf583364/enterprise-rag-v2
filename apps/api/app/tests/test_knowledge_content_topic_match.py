"""Original excerpt matching never grants a document or business entity."""

from datetime import timedelta

import pytest

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.core.config import FeatureFlags
from app.domain.evidence.goal_admission_context import GoalDocumentAdmissionContextV5
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.decisions import default_admission_policy
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests.test_multi_goal_runtime_handoff import _handoff_runtime
from app.tests.test_authorized_knowledge_base_snapshot import NOW


@pytest.mark.anyio
async def test_literal_topic_proof_rechecks_original_excerpt_and_preserves_rollback(
    tmp_path, monkeypatch
):
    from app.tests import test_multi_goal_route_entry_v1 as routing
    from app.tests import test_multi_goal_runtime_handoff as runtime_module

    def case():
        candidate, envelope, packet = _query_context(
            (("介绍 governed", "knowledge.question_answer"),)
        )
        goal = candidate.goal_candidates[0].model_copy(
            update={"subject_mentions": ({"subject_id": "topic", "label": "governed"},)}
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
