"""Source identity, review, actual read receipt and whole-document admission gates."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.evidence.goal_revision_full_text_evidence import (
    build_goal_revision_full_text_evidence,
)
from app.core.config import FeatureFlags
from app.domain.evidence.goal_revision_full_text import GoalRevisionFullTextEvidenceBatchV1
from app.domain.knowledge_base.business_date_review import DocumentBusinessDateReviewV1
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_knowledge_revision_full_text import _case
from app.tests._configuration_surface_fixtures import configuration_surface_path


@pytest.mark.anyio
async def test_trusted_builder_current_clock_complete_partition_and_missing_review():
    handoff, runtime, _, source, _, _ = _case(("complete source\r\n" * 500).encode())
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    snapshots = AuthorizedKnowledgeBaseSnapshotService(
        source, clock=lambda: NOW + timedelta(seconds=3)
    )
    identity = outcome.batch.results[0].typed_payload.documents[0].identity
    review = DocumentBusinessDateReviewV1(
        document_id=identity.document_id,
        revision_id=identity.revision_id,
        content_hash=identity.content_hash,
        effective_date=NOW.date(),
        reviewed_by="reviewer:test",
        reviewed_at=NOW,
    )
    dates = SimpleNamespace(
        active_date_review_for_identity=lambda actual, ref: (
            (review, "d" * 64)
            if actual == identity and ref.release_id == identity.release_id
            else None
        )
    )
    evidence = build_goal_revision_full_text_evidence(
        handoff,
        outcome,
        snapshots,
        dates,
        NOW + timedelta(seconds=2),
        clock=lambda: NOW + timedelta(seconds=4),
    )
    assert evidence.assessed_at == NOW + timedelta(seconds=4)
    assert evidence.eligible_goal_ids == (handoff.route.goals[0].goal_id,)
    assert len(evidence.items) > 1 and len(evidence.decisions) == len(evidence.items)
    ordered = sorted(evidence.items, key=lambda item: item.revision_blob_proof.char_start)
    assert "".join(item.content.text for item in ordered) == "complete source\r\n" * 500
    assert all(
        item.provenance.index_version is None and item.content.knowledge_base_lineage is None
        for item in evidence.items
    )
    assert GoalRevisionFullTextEvidenceBatchV1.model_validate(evidence.model_dump()) == evidence
    removed = evidence.items[:-1]
    entry = evidence.entries[0].model_copy(
        update={"evidence_ids": tuple(item.evidence_id for item in removed)}
    )
    with pytest.raises(ValueError, match="INCOMPLETE"):
        GoalRevisionFullTextEvidenceBatchV1.build(
            **{
                field: getattr(evidence, field)
                for field in type(evidence).model_fields
                if field not in {"content_hash", "schema_version", "items", "entries"}
            },
            items=removed,
            entries=(entry,),
        )
    no_receipt = replace(outcome, revision_read_receipts=())
    with pytest.raises(ValueError, match="READ_RECEIPT_INCOMPLETE"):
        build_goal_revision_full_text_evidence(
            handoff, no_receipt, snapshots, dates, NOW + timedelta(seconds=4)
        )
    forged = replace(
        outcome,
        revision_read_receipts=(
            outcome.revision_read_receipts[0].model_copy(update={"result_hash": "f" * 64}),
        ),
    )
    with pytest.raises(ValueError, match="READ_RECEIPT_MISMATCH"):
        build_goal_revision_full_text_evidence(
            handoff, forged, snapshots, dates, NOW + timedelta(seconds=4)
        )
    unknown = build_goal_revision_full_text_evidence(
        handoff,
        outcome,
        snapshots,
        SimpleNamespace(active_date_review_for_identity=lambda _identity, _ref: None),
        NOW + timedelta(seconds=4),
    )
    assert unknown.entries[0].reason_codes == ("DOCUMENT_BUSINESS_DATE_UNKNOWN",)
    assert unknown.entries[0].outcome == "refused" and not unknown.items
    wrong = SimpleNamespace(
        active_date_review_for_identity=lambda _identity, _ref: (
            review.model_copy(update={"revision_id": "another-revision"}),
            "d" * 64,
        )
    )
    with pytest.raises(ValueError, match="BUSINESS_DATE_PROOF_MISMATCH"):
        build_goal_revision_full_text_evidence(
            handoff, outcome, snapshots, wrong, NOW + timedelta(seconds=4)
        )
    changed = source.records[0]
    source.records = (
        replace(
            changed, knowledge_base=changed.knowledge_base.model_copy(update={"row_version": 2})
        ),
    )
    with pytest.raises(ValueError, match="READ_RECEIPT_MISMATCH"):
        build_goal_revision_full_text_evidence(
            handoff, outcome, snapshots, dates, NOW + timedelta(seconds=4)
        )


def test_fulltext_flag_complete_default_off_mirrors_and_on_prerequisites(monkeypatch):
    monkeypatch.delenv("FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1", raising=False)
    assert FeatureFlags(_env_file=None).kb_document_full_text_goal_v1 is False
    root = Path(__file__).resolve().parents[4]
    for name, enabled in ((".env", True), (".env.example", False)):
        lines = (configuration_surface_path(root, name)).read_text(encoding="utf-8").splitlines()
        index = lines.index(f"FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1={str(enabled).lower()}")
        assert lines[index - 1].startswith("#") and "Release" in lines[index - 1]
    for name, enabled in (("application.local.yaml", True), ("application.example.yaml", False)):
        mirror = yaml.safe_load(
            (configuration_surface_path(root, str(Path("apps/api/config") / name))).read_text(
                encoding="utf-8"
            )
        )
        assert mirror["feature_flags"]["kb_document_full_text_goal_v1"] is enabled
    with pytest.raises(ValueError, match="FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1 requires"):
        FeatureFlags(_env_file=None, kb_document_full_text_goal_v1=True)
    flags = FeatureFlags(
        _env_file=None,
        kb_document_full_text_goal_v1=True,
        kb_business_date_review_v1=True,
        knowledge_base_release_pipeline=True,
        knowledge_base_registry=True,
        multi_goal_execution_v1=True,
        multi_goal_route_entry_v1=True,
        goal_execution_resolution_v1=True,
        query_envelope_v1=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
        route_plan_v1=True,
        pending_route_state=True,
        knowledge_base_snapshot_pinning=True,
    )
    assert flags.kb_document_full_text_goal_v1 is True
