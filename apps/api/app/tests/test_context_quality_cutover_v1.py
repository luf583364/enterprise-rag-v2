"""Third-step quality closure and controlled context cutover."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.application.chat_service import (
    _QueryLogState,
    _record_context_quality_trace,
)
from app.core.config import FeatureFlags
from app.domain.context.quality import (
    ContextQualityComparisonV1,
    ContextQualitySideV1,
    ContextQualityThresholdsV1,
    decide_context_rollout,
    deterministic_canary_bucket,
    evaluate_context_quality_gate,
)
from app.domain.observability.span import SpanRecord


class _SpanSink:
    def __init__(self) -> None:
        self.spans: list[SpanRecord] = []

    def record_span(self, record: SpanRecord) -> None:
        self.spans.append(record)


def _comparison(
    pair_id: str,
    *,
    recall: float = 1.0,
    completeness: float = 1.0,
    citations: float = 1.0,
    legacy_latency: int = 100,
    budget_latency: int = 120,
) -> ContextQualityComparisonV1:
    return ContextQualityComparisonV1(
        pair_id=pair_id,
        legacy_request_id=f"{pair_id}-legacy",
        budget_request_id=f"{pair_id}-budget",
        query_fingerprint="a" * 64,
        scope_fingerprint="b" * 64,
        release_id="release-1",
        legacy=ContextQualitySideV1(
            evidence_recall=1.0,
            answer_completeness=1.0,
            citation_correctness=1.0,
            latency_ms=legacy_latency,
        ),
        budget_v1=ContextQualitySideV1(
            evidence_recall=recall,
            answer_completeness=completeness,
            citation_correctness=citations,
            latency_ms=budget_latency,
        ),
    )


def test_quality_gate_covers_all_four_metrics_and_requires_owner_approval() -> None:
    comparisons = [_comparison("pair-1"), _comparison("pair-2")]
    thresholds = ContextQualityThresholdsV1(min_pairs=2)

    pending = evaluate_context_quality_gate(
        comparisons,
        thresholds=thresholds,
        gate_id="gate-1",
        owner_approved=False,
    )
    approved = evaluate_context_quality_gate(
        comparisons,
        thresholds=thresholds,
        gate_id="gate-1",
        owner_approved=True,
    )

    assert pending.metrics_passed is True
    assert pending.passed is False
    assert "OWNER_GATE_PENDING" in pending.reason_codes
    assert approved.passed is True
    assert approved.mean_evidence_recall == 1.0
    assert approved.mean_answer_completeness == 1.0
    assert approved.mean_citation_correctness == 1.0
    assert approved.p95_latency_delta_ms == 20


@pytest.mark.parametrize(
    ("comparison", "expected_reason"),
    [
        (_comparison("recall", recall=0.8), "EVIDENCE_RECALL_BELOW_GATE"),
        (
            _comparison("complete", completeness=0.8),
            "ANSWER_COMPLETENESS_BELOW_GATE",
        ),
        (
            _comparison("citation", citations=0.8),
            "CITATION_CORRECTNESS_BELOW_GATE",
        ),
        (
            _comparison("latency", budget_latency=1000),
            "P95_LATENCY_DELTA_EXCEEDED",
        ),
    ],
)
def test_quality_regression_blocks_cutover(
    comparison: ContextQualityComparisonV1,
    expected_reason: str,
) -> None:
    decision = evaluate_context_quality_gate(
        [comparison],
        thresholds=ContextQualityThresholdsV1(min_pairs=1),
        gate_id="blocked-gate",
        owner_approved=True,
    )

    assert decision.passed is False
    assert expected_reason in decision.reason_codes


def test_shadow_canary_primary_and_rollback_boundaries_are_explicit() -> None:
    shared = {
        "enabled": True,
        "subject_id": "actor-a:session-1",
        "canary_basis_points": 10_000,
        "gate_id": "gate-1",
        "gate_passed": True,
        "primary_approved": False,
        "prerequisites_ready": True,
    }

    shadow = decide_context_rollout(mode="shadow", **shared)
    canary = decide_context_rollout(mode="canary", **shared)
    primary_blocked = decide_context_rollout(mode="primary", **shared)
    primary = decide_context_rollout(
        mode="primary",
        **{**shared, "primary_approved": True},
    )
    disabled = decide_context_rollout(
        mode="primary",
        **{**shared, "enabled": False, "primary_approved": True},
    )

    assert shadow.selected_path == "legacy"
    assert shadow.observe_budget_v1 is True
    assert canary.selected_path == "budget_v1"
    assert primary_blocked.selected_path == "legacy"
    assert "PRIMARY_APPROVAL_MISSING" in primary_blocked.reason_codes
    assert primary.selected_path == "budget_v1"
    assert disabled.selected_path == "legacy"
    assert disabled.observe_budget_v1 is False


def test_canary_bucket_is_stable_and_gate_failure_forces_legacy() -> None:
    subject = "tenant-a:actor-a:session-42"

    assert deterministic_canary_bucket(subject) == deterministic_canary_bucket(subject)
    decision = decide_context_rollout(
        enabled=True,
        mode="canary",
        subject_id=subject,
        canary_basis_points=10_000,
        gate_id="gate-1",
        gate_passed=False,
        primary_approved=False,
        prerequisites_ready=True,
    )

    assert decision.selected_path == "legacy"
    assert "QUALITY_GATE_NOT_PASSED" in decision.reason_codes


def test_cutover_trace_contains_only_safe_budget_counts_and_reasons() -> None:
    sink = _SpanSink()
    state = _QueryLogState(
        context_rollout_mode="canary",
        context_selected_assembly="budget_v1",
        context_rollout_bucket=42,
        context_quality_gate_id="gate-1",
        context_quality_gate_passed=True,
        context_rollout_reason_codes=["CANARY_BUCKET_SELECTED"],
        context_query_allocated_tokens=12,
        context_query_used_tokens=12,
        context_memory_allocated_tokens=100,
        context_memory_used_tokens=70,
        context_memory_dropped_blocks=1,
        context_memory_drop_reason_codes=["OPTIONAL_BLOCKS_DROPPED"],
        context_evidence_allocated_tokens=200,
        context_evidence_used_tokens=160,
        context_evidence_dropped_blocks=2,
        context_evidence_drop_reason_codes=["OPTIONAL_BLOCKS_DROPPED"],
        context_output_allocated_tokens=80,
        context_output_used_tokens=54,
    )

    _record_context_quality_trace(
        sink,
        query_log=state,
        request_id="request-1",
        release_id="release-1",
    )

    assert len(sink.spans) == 1
    span = sink.spans[0]
    assert span.name == "context.quality.cutover"
    assert span.attributes["selected_assembly"] == "budget_v1"
    assert span.attributes["evidence_dropped_blocks"] == 2
    assert "raw query" not in str(span.model_dump(mode="json"))


def test_cutover_flag_and_safe_configuration_mirrors(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_CONTEXT_QUALITY_CUTOVER", raising=False)
    assert FeatureFlags(_env_file=None).context_quality_cutover is False

    monkeypatch.setenv("FF_V2_CONTEXT_QUALITY_CUTOVER", "true")
    assert FeatureFlags(_env_file=None).context_quality_cutover is True

    root = Path(__file__).resolve().parents[4]
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    yaml_example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert "FF_V2_CONTEXT_QUALITY_CUTOVER=false" in env_example
    assert "CONTEXT_BUDGET_ROLLOUT_MODE=shadow" in env_example
    assert "CONTEXT_QUALITY_GATE_OWNER_APPROVED=false" in env_example
    assert yaml_example["feature_flags"]["context_quality_cutover"] is False
    assert yaml_example["context_quality_cutover"]["rollout_mode"] == "shadow"
    assert yaml_example["context_quality_cutover"]["primary_approved"] is False
