from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.orchestration.document_rag_primary_runtime import DocumentRagPrimaryError
from app.application.orchestration.execution_evidence_shadow import (
    _knowledge_observation_for_kb,
    _merged_projection_status,
    capture_capability_result,
)
from app.application.conversation.legacy_capability_projector import LegacyCapabilityProjector
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.tests.test_document_rag_primary_runtime import _runtime
from app.tests.test_route_plan_fixtures import _env, _packet


def _pack(*, failed: tuple[str, ...] = (), with_evidence: bool = False) -> EvidencePack:
    return EvidencePack(
        query="policy",
        index_version="policy-v3",
        items=(
            [
                EvidenceItem(
                    text="Approval requires two reviewers.",
                    score=0.94,
                    source_type="chunk",
                    kb_id="kb_default",
                    file_id="policy",
                    file_name="policy.pdf",
                    page=3,
                    index_version="policy-v3",
                )
            ]
            if with_evidence
            else []
        ),
        searched_resource_ids=["kb_default", *sorted(set(failed) - {"kb_default"})],
        hit_resource_ids=["kb_default"] if with_evidence else [],
        failed_resource_ids=list(failed),
        partial_result=bool(failed),
        unavailable_source_count=len(failed),
    )


@pytest.mark.parametrize(
    ("failed", "with_evidence", "expected_status", "expected_code"),
    [
        ((), False, "completed", None),
        (("kb_default",), False, "failed", "KNOWLEDGE_SOURCE_UNAVAILABLE"),
        (("kb_other",), True, "partial", "KNOWLEDGE_SOURCES_PARTIALLY_UNAVAILABLE"),
        (("kb_default",), True, "partial", "KNOWLEDGE_SOURCES_PARTIALLY_UNAVAILABLE"),
    ],
)
def test_knowledge_projection_distinguishes_empty_failed_and_partial(
    failed, with_evidence, expected_status, expected_code
) -> None:
    projection = LegacyCapabilityProjector().project_v1(
        "knowledge_search",
        _pack(failed=failed, with_evidence=with_evidence),
        expected_knowledge_base_id="kb_default",
    )

    assert projection.result_status == expected_status
    if expected_code is None:
        assert not projection.warning_codes
    else:
        assert expected_code in projection.warning_codes
        assert expected_code in projection.limitation_codes


def _run_primary(pack: EvidencePack):
    runtime, plan, grant, _directive = _runtime()
    grant = grant.model_copy(update={"knowledge_base_ids": tuple(pack.searched_resource_ids)})
    plan = plan.model_copy(
        update={
            "scope": plan.scope.model_copy(update={"authorized_scope_grant_ref": grant.to_ref()})
        }
    )
    directive = AnalysisDirectiveService().build(plan)
    return runtime.run(
        capture_capability_result(
            "knowledge_search", pack, duration_ms=7, completed_at=datetime.now(UTC)
        ),
        envelope=_env("request-1"),
        route_plan=plan,
        grant=grant,
        context_packet=_packet("policy", "request-1"),
        analysis_directive=directive.directive,
        analysis_directive_decision=directive.decision,
    )


@pytest.mark.parametrize("failed_kb", ["kb_default", "kb_other"])
def test_document_primary_keeps_available_evidence_and_discloses_partial_failure(failed_kb) -> None:
    result = _run_primary(_pack(failed=(failed_kb,), with_evidence=True))

    assert result.view_model.status == "partial"
    assert "Approval requires two reviewers." in result.compatibility_text
    assert "部分知识源暂时不可用，回答基于当前可用资料。" in result.compatibility_text
    assert "kb_other" not in result.compatibility_text
    assert len(result.citations) == 1
    assert any(
        item.code == "KNOWLEDGE_SOURCES_PARTIALLY_UNAVAILABLE"
        for block in result.view_model.blocks
        if block.kind == "limitations"
        for item in block.items
    )


def test_document_primary_cannot_deliver_when_the_only_source_failed() -> None:
    with pytest.raises(DocumentRagPrimaryError):
        _run_primary(_pack(failed=("kb_default",)))


def test_other_source_failure_does_not_turn_a_healthy_empty_source_into_failure() -> None:
    observation = capture_capability_result(
        "knowledge_search",
        _pack(failed=("kb_other",)),
        duration_ms=7,
        completed_at=datetime.now(UTC),
    )
    healthy = _knowledge_observation_for_kb(observation, "kb_default")
    failed = _knowledge_observation_for_kb(observation, "kb_other")
    projector = LegacyCapabilityProjector()

    assert (
        projector.project_v1(
            "knowledge_search", healthy.result, expected_knowledge_base_id="kb_default"
        ).result_status
        == "completed"
    )
    assert (
        projector.project_v1(
            "knowledge_search", failed.result, expected_knowledge_base_id="kb_other"
        ).result_status
        == "failed"
    )


def test_document_primary_retains_failure_ids_from_legacy_packs_without_partial_summary() -> None:
    pack = _pack(failed=("kb_other",), with_evidence=True).model_copy(
        update={"partial_result": False, "unavailable_source_count": 0}
    )

    result = _run_primary(pack)

    assert result.view_model.status == "partial"
    assert "部分知识源暂时不可用，回答基于当前可用资料。" in result.compatibility_text


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (("completed", "failed"), "partial"),
        (("completed", "failed", "denied"), "denied"),
        (("partial", "cancelled", "failed"), "cancelled"),
        (("failed", "denied", "cancelled"), "denied"),
    ],
)
def test_aggregate_keeps_security_denial_and_cancellation_authoritative(statuses, expected):
    assert _merged_projection_status(statuses) == expected
