from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_result import (
    AttachmentRetrievedChunkFactV1,
    AttachmentTargetedRetrievalPayloadV1,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.agent_run.attachment_targeted_execution import (
    AttachmentTargetedExecutionRequestV1,
)


def _excerpt(*, rank: int = 1, protected: bool = True) -> AttachmentRetrievedChunkFactV1:
    return AttachmentRetrievedChunkFactV1(
        chunk_id="att-a:chunk:1:abc",
        segment_id="paragraph:12",
        attachment_ref="att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        file_name="manual.docx",
        text="targeted attachment text",
        content_hash="a" * 64,
        source_content_hash="b" * 64,
        manifest_hash="c" * 64,
        manifest_schema_version="attachment-analysis-manifest.v1",
        chunk_manifest_hash="d" * 64,
        parser_name="python-docx",
        parser_version="1.1.2",
        chunker_version="attachment-structural-chunker.v1",
        chunk_target_tokens=2_000,
        token_estimate=8,
        source_span="paragraph:12",
        char_start=0,
        char_end=24,
        retrieval_rank=rank,
        match_kind="exact_locator",
        fused_score=1.0,
        retrieval_universe_hash="e" * 64,
        index_content_hash="f" * 64,
        protected_locator_match=protected,
    )


def _payload() -> AttachmentTargetedRetrievalPayloadV1:
    return AttachmentTargetedRetrievalPayloadV1(
        excerpts=(_excerpt(),),
        retrieval_universe_hash="e" * 64,
        manifest_set_hash="b" * 64,
        attachment_refs=("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",),
    )


def test_targeted_payload_is_distinct_from_full_text_coverage_payload() -> None:
    payload = _payload()

    restored = AttachmentTargetedRetrievalPayloadV1.model_validate(payload.model_dump())

    assert restored == payload
    assert restored.payload_kind == "attachment_targeted_retrieval.v1"
    assert not hasattr(restored, "processed_chunks")


def test_targeted_payload_rejects_out_of_scope_or_inconsistent_universe_chunk() -> None:
    values = _payload().model_dump()
    values["excerpts"][0]["retrieval_universe_hash"] = "a" * 64

    with pytest.raises(ValidationError, match="universe mismatch"):
        AttachmentTargetedRetrievalPayloadV1.model_validate(values)

    values = _payload().model_dump()
    values["excerpts"][0]["attachment_ref"] = "att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    with pytest.raises(ValidationError, match="outside attachment scope"):
        AttachmentTargetedRetrievalPayloadV1.model_validate(values)


def test_exact_locator_result_must_be_marked_protected() -> None:
    with pytest.raises(ValidationError, match="exact locator retrieval result must be protected"):
        _excerpt(protected=False)


def test_targeted_execution_request_is_self_verifying_and_has_no_attachment_text() -> None:
    request = AttachmentTargetedExecutionRequestV1.create(
        request_ref=RequestRef(
            request_id="req-1",
            trace_id="req-1",
            agent_run_id="run-1",
            actor_id="user-1",
            workspace="knowledge",
            query_envelope_hash="a" * 64,
            context_packet_id="context-1",
            context_packet_revision=1,
        ),
        route_plan_id="route-1",
        route_plan_revision=1,
        route_plan_hash="b" * 64,
        scope_grant_ref=ScopeGrantRef(
            grant_id="grant-1",
            grant_version="scope-grant.v1",
            grant_hash="c" * 64,
            scope_outcome="full",
            issued_at=datetime(2026, 9, 3, tzinfo=UTC),
            expires_at=datetime(2026, 9, 3, tzinfo=UTC) + timedelta(minutes=5),
        ),
        runtime_ref=RuntimeRef(
            release_id="release-1",
            runtime_data_profile_id="temporary-attachment-profile",
            runtime_data_profile_version="profile-v1",
            capability_registry_version="capability-v1",
            source_binding_version="binding-v1",
            policy_snapshot_version="policy-v1",
        ),
        goal_id="goal-1",
        original_query="What does clause eight require?",
        requirement_ids=("requirement-1",),
        attachment_refs=("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",),
        manifest_set_hash="d" * 64,
        owner_session_binding_hash="e" * 64,
    )

    restored = AttachmentTargetedExecutionRequestV1.model_validate(request.model_dump())

    assert restored == request
    assert "text" not in request.model_dump()
