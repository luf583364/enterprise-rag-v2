from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_result import (
    Freshness,
    PublicWebResultItemV1,
    PublicWebResultsPayloadV1,
    ToolResultEnvelope,
)
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.freshness import assess_freshness, default_freshness_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.provenance import assess_provenance, default_provenance_policy
from app.tests._evidence_ingress_fixtures import NOW, batch, ingress_context, result


def _payload() -> PublicWebResultsPayloadV1:
    return PublicWebResultsPayloadV1(
        query="公开行业资讯",
        status="partial",
        reason_codes=("PAGE_FETCH_PARTIAL",),
        results=(
            PublicWebResultItemV1(
                rank=1,
                source_id="web-result-1",
                url="https://example.com/news/1",
                title="公开资讯一",
                snippet="搜索结果摘要",
                fetch_status="snippet_only",
            ),
            PublicWebResultItemV1(
                rank=2,
                source_id="web-result-2",
                url="https://example.org/news/2",
                title="公开资讯二",
                snippet="正文摘要",
                fetched_text="已获取的公开网页正文",
                fetched_at=NOW,
                fetch_status="fetched",
                content_hash="a" * 64,
            ),
        ),
    )


def _envelope() -> ToolResultEnvelope:
    return result(
        payload=_payload(),
        tool_call_id="call-web-search",
        node_id="node-web-search",
        capability_id="web.search",
        source_kind="public_web",
        source_id="published-search-connection",
        requirement_id="public-web-required",
        evidence_kind="public_web",
        data_classification="internal",
    )


def test_public_web_payload_round_trips_through_execution_contract() -> None:
    envelope = _envelope()

    restored = ToolResultEnvelope.model_validate(envelope.model_dump(mode="json"))

    assert restored == envelope
    assert restored.payload_descriptor.payload_kind == "public_web_results.v1"
    assert restored.payload_descriptor.item_count == 2
    assert restored.provenance[0].source_kind == "public_web"


def test_public_web_payload_rejects_unsafe_or_unverifiable_results() -> None:
    with pytest.raises(ValidationError, match="credential-free HTTPS"):
        PublicWebResultItemV1(
            rank=1,
            source_id="unsafe-result",
            url="http://user:secret@example.com/news",
            title="不安全链接",
            snippet="摘要",
            fetch_status="snippet_only",
        )

    with pytest.raises(ValidationError, match="requires text, timestamp, and hash"):
        PublicWebResultItemV1(
            rank=1,
            source_id="missing-body",
            url="https://example.com/news",
            title="缺少正文",
            fetch_status="fetched",
        )


def test_public_web_normalizer_preserves_results_and_marks_snippet_limitations() -> None:
    envelope = _envelope()

    candidates = default_normalizer_registry().normalize(envelope, batch(envelope))

    assert tuple(item.content.source_id for item in candidates) == (
        "web-result-1",
        "web-result-2",
    )
    assert tuple(item.content.rank for item in candidates) == (1, 2)
    assert candidates[0].normalizer_key == "public_web_results@v1"
    assert candidates[0].content.fetch_status == "snippet_only"
    assert candidates[0].limitation_codes == (
        "PUBLIC_WEB_SEARCH_PARTIAL",
        "PUBLIC_WEB_SNIPPET_ONLY",
    )
    assert candidates[1].content.fetched_text == "已获取的公开网页正文"
    assert candidates[1].limitation_codes == ("PUBLIC_WEB_SEARCH_PARTIAL",)


def test_public_web_admission_cannot_upgrade_snippet_to_fetched_evidence() -> None:
    payload = PublicWebResultsPayloadV1(
        query="公开行业资讯",
        status="complete",
        results=(
            PublicWebResultItemV1(
                rank=1,
                source_id="web-result-snippet",
                url="https://example.com/news/snippet",
                title="摘要级公开资料",
                snippet="只有搜索摘要",
                fetch_status="snippet_only",
            ),
        ),
    )
    envelope = result(
        payload=payload,
        tool_call_id="call-web-snippet",
        node_id="node-web-snippet",
        capability_id="web.search",
        source_kind="public_web",
        source_id="published-search-connection",
        requirement_id="public-web-required",
        evidence_kind="public_web",
        data_classification="internal",
    )
    execution = batch(envelope)
    processing = EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )
    candidate = processing.candidates[0].model_copy(update={"limitation_codes": ()})
    processing = processing.model_copy(update={"candidates": (candidate,)})

    admitted = EvidenceAdmissionGate(
        default_admission_policy(policy_snapshot_version="policy-v1")
    ).admit(processing, assessed_at=NOW)

    assert admitted.decisions[0].outcome == "accepted_with_limitation"
    assert "PUBLIC_WEB_SNIPPET_ONLY" in admitted.decisions[0].reason_codes
    assert admitted.items[0].candidate.content.fetched_text is None


def test_public_web_provenance_verifies_source_version_and_fetch_time() -> None:
    envelope = _envelope()
    execution = batch(envelope)
    candidate = default_normalizer_registry().normalize(envelope, execution)[1]

    verified = assess_provenance(candidate, default_provenance_policy(), assessed_at=NOW)

    assert verified.status == "verified"
    assert verified.source_refs[0].startswith(
        "public_web:published-search-connection@published-search-connection-v1#"
    )

    future_content = candidate.content.model_copy(update={"fetched_at": NOW + timedelta(minutes=1)})
    future_candidate = candidate.model_copy(update={"content": future_content})
    rejected = assess_provenance(
        future_candidate,
        default_provenance_policy(),
        assessed_at=NOW,
    )

    assert rejected.status == "rejected"
    assert "PUBLIC_WEB_FETCHED_AT_IN_FUTURE" in rejected.reason_codes
    assert "PUBLIC_WEB_FETCH_AFTER_PROVENANCE_RETRIEVAL" in rejected.reason_codes


def test_public_web_unknown_freshness_stays_admissible_only_with_limitation() -> None:
    envelope = _envelope()
    execution = batch(envelope)
    candidate = default_normalizer_registry().normalize(envelope, execution)[0]
    candidate = candidate.model_copy(
        update={
            "freshness": Freshness(
                status="unknown",
                reason_code="PUBLIC_WEB_PUBLISHED_AT_UNKNOWN",
            )
        }
    )

    assessment = assess_freshness(
        candidate,
        default_freshness_policy(),
        assessed_at=NOW,
    )

    assert assessment.outcome == "unknown"
    assert assessment.admission_effect == "accept_with_limitation"
    assert "FRESHNESS_UNKNOWN_NOT_COVERED" in assessment.reason_codes
