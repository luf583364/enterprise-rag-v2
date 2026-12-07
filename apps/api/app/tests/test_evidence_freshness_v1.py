from datetime import timedelta

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.agent_run.execution_result import (
    BusinessRecord,
    BusinessRecordsPayload,
    ConversationContextPayload,
    DocumentExcerpt,
    DocumentExcerptsPayload,
    Freshness,
)
from app.domain.evidence.freshness import (
    EvidenceFreshnessPolicy,
    FreshnessRule,
    assess_freshness,
    default_freshness_policy,
)
from app.domain.evidence.normalizers import default_normalizer_registry
from app.tests._evidence_ingress_fixtures import NOW, batch, ingress_context, result


def _candidate(kind: str, freshness: Freshness):
    if kind == "document_support":
        payload = DocumentExcerptsPayload(
            excerpts=(
                DocumentExcerpt(
                    excerpt_id="excerpt-1",
                    source_type="chunk",
                    text="document without a governed cutoff",
                    knowledge_base_id="kb-default",
                    file_id="file-1",
                ),
            )
        )
        source_kind = "knowledge_document"
        source_id = "kb-default"
        capability_id = "knowledge_search"
    elif kind == "context_reference":
        payload = ConversationContextPayload(
            context_packet_id="packet-1",
            context_packet_revision=1,
            selected_turn_refs=("turn-1",),
        )
        source_kind = "context_packet"
        source_id = "packet-1"
        capability_id = "conversation_context"
    else:
        payload = BusinessRecordsPayload(
            columns=("order_no",),
            records=(
                BusinessRecord(
                    record_id="row-1",
                    values={"order_no": "SAFE-001"},
                ),
            ),
        )
        source_kind = "governed_database"
        source_id = "sales-smoke"
        capability_id = "business_lookup"
    envelope = result(
        payload=payload,
        tool_call_id=f"call-{kind}",
        node_id=f"node-{kind}",
        capability_id=capability_id,
        source_kind=source_kind,  # type: ignore[arg-type]
        source_id=source_id,
        requirement_id=f"requirement-{kind}",
        evidence_kind=kind,
        freshness=freshness,
    )
    execution = batch(envelope)
    processing = EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )
    return processing.candidates[0]


def test_document_unknown_freshness_remains_admissible_but_never_claims_covered() -> None:
    candidate = _candidate(
        "document_support",
        Freshness(status="unknown", reason_code="DOCUMENT_DATE_UNKNOWN"),
    )

    assessment = assess_freshness(
        candidate,
        default_freshness_policy(),
        assessed_at=NOW,
    )

    assert assessment.outcome == "unknown"
    assert assessment.admission_effect == "accept_with_limitation"
    assert "FRESHNESS_UNKNOWN_NOT_COVERED" in assessment.reason_codes
    assert "coverage" not in assessment.model_dump()


def test_database_unknown_freshness_is_rejected_instead_of_faked_as_current() -> None:
    candidate = _candidate(
        "business_record",
        Freshness(status="unknown", reason_code="DATABASE_CUTOFF_UNKNOWN"),
    )

    assessment = assess_freshness(
        candidate,
        default_freshness_policy(),
        assessed_at=NOW,
    )

    assert assessment.outcome == "unknown"
    assert assessment.admission_effect == "reject"
    assert assessment.data_as_of is None


def test_explicit_max_age_rejects_stale_known_data() -> None:
    candidate = _candidate(
        "business_record",
        Freshness(status="known", data_as_of=NOW - timedelta(seconds=120)),
    )
    policy = EvidenceFreshnessPolicy(
        policy_id="freshness-test",
        policy_version="v1",
        rules=(
            FreshnessRule(
                candidate_kind="business_record",
                max_age_seconds=60,
                unknown_effect="reject",
            ),
        ),
    )

    assessment = assess_freshness(candidate, policy, assessed_at=NOW)

    assert assessment.outcome == "known_stale"
    assert assessment.age_seconds == 120
    assert assessment.admission_effect == "reject"


def test_context_not_applicable_is_accepted_by_its_own_rule() -> None:
    candidate = _candidate(
        "context_reference",
        Freshness(status="not_applicable", reason_code="CONTEXT_REF_ONLY"),
    )

    assessment = assess_freshness(
        candidate,
        default_freshness_policy(),
        assessed_at=NOW,
    )

    assert assessment.outcome == "not_applicable"
    assert assessment.admission_effect == "accept"


def test_future_data_as_of_is_rejected_outside_clock_skew() -> None:
    candidate = _candidate(
        "business_record",
        Freshness(status="known", data_as_of=NOW + timedelta(minutes=1)),
    )

    assessment = assess_freshness(
        candidate,
        default_freshness_policy(),
        assessed_at=NOW,
    )

    assert assessment.outcome == "invalid_future"
    assert assessment.admission_effect == "reject"
