"""Context-quality comparison, gate, and rollout contracts.

The contracts contain only bounded metrics, hashes, counts, and reason codes.
They never carry query, conversation, Evidence, prompt, or answer text.
"""

from __future__ import annotations

import hashlib
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTEXT_QUALITY_COMPARISON_SCHEMA_VERSION = "context_quality_comparison.v1"
CONTEXT_QUALITY_GATE_SCHEMA_VERSION = "context_quality_gate.v1"
CONTEXT_ROLLOUT_DECISION_SCHEMA_VERSION = "context_rollout_decision.v1"

ContextRolloutMode = Literal["shadow", "canary", "primary"]
ContextAssemblyPath = Literal["legacy", "budget_v1"]


class _FrozenContract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ContextQualitySideV1(_FrozenContract):
    """Safe quality projection for one side of an auditable pair."""

    evidence_recall: float = Field(ge=0, le=1)
    answer_completeness: float = Field(ge=0, le=1)
    citation_correctness: float = Field(ge=0, le=1)
    latency_ms: int = Field(ge=0)


class ContextQualityComparisonV1(_FrozenContract):
    """Legacy/budget-v1 quality measurements over the same governed scope."""

    schema_version: Literal[CONTEXT_QUALITY_COMPARISON_SCHEMA_VERSION] = (
        CONTEXT_QUALITY_COMPARISON_SCHEMA_VERSION
    )
    pair_id: str = Field(min_length=1, max_length=200)
    legacy_request_id: str = Field(min_length=1, max_length=200)
    budget_request_id: str = Field(min_length=1, max_length=200)
    query_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    release_id: str | None = Field(default=None, max_length=200)
    legacy: ContextQualitySideV1
    budget_v1: ContextQualitySideV1

    @property
    def latency_delta_ms(self) -> int:
        return self.budget_v1.latency_ms - self.legacy.latency_ms


class ContextQualityThresholdsV1(_FrozenContract):
    """Owner-reviewed non-regression thresholds for one gate evaluation."""

    min_pairs: int = Field(default=30, ge=1, le=100_000)
    min_evidence_recall: float = Field(default=0.98, ge=0, le=1)
    min_answer_completeness: float = Field(default=0.98, ge=0, le=1)
    min_citation_correctness: float = Field(default=0.99, ge=0, le=1)
    max_recall_drop: float = Field(default=0.0, ge=0, le=1)
    max_completeness_drop: float = Field(default=0.0, ge=0, le=1)
    max_citation_correctness_drop: float = Field(default=0.0, ge=0, le=1)
    max_p95_latency_delta_ms: int = Field(default=250, ge=0, le=3_600_000)


class ContextQualityGateDecisionV1(_FrozenContract):
    """Deterministic quality result plus the mandatory human approval bit."""

    schema_version: Literal[CONTEXT_QUALITY_GATE_SCHEMA_VERSION] = (
        CONTEXT_QUALITY_GATE_SCHEMA_VERSION
    )
    gate_id: str = Field(min_length=1, max_length=200)
    comparison_count: int = Field(ge=0)
    metrics_passed: bool
    owner_approved: bool
    passed: bool
    mean_evidence_recall: float = Field(ge=0, le=1)
    mean_answer_completeness: float = Field(ge=0, le=1)
    mean_citation_correctness: float = Field(ge=0, le=1)
    p95_latency_delta_ms: int
    reason_codes: tuple[str, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _approval_is_required(self) -> "ContextQualityGateDecisionV1":
        if self.passed != (self.metrics_passed and self.owner_approved):
            raise ValueError("quality gate passed must require metrics and owner approval")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("quality gate reason codes must be unique")
        return self


class ContextRolloutDecisionV1(_FrozenContract):
    """One request's explicit, deterministic, and auditable assembly choice."""

    schema_version: Literal[CONTEXT_ROLLOUT_DECISION_SCHEMA_VERSION] = (
        CONTEXT_ROLLOUT_DECISION_SCHEMA_VERSION
    )
    requested_mode: ContextRolloutMode
    selected_path: ContextAssemblyPath
    observe_budget_v1: bool
    canary_bucket: int = Field(ge=0, lt=10_000)
    canary_basis_points: int = Field(ge=0, le=10_000)
    gate_id: str | None = Field(default=None, max_length=200)
    gate_passed: bool = False
    primary_approved: bool = False
    reason_codes: tuple[str, ...] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def _new_path_is_governed(self) -> "ContextRolloutDecisionV1":
        if self.selected_path == "budget_v1" and not self.gate_passed:
            raise ValueError("budget_v1 path requires a passed quality gate")
        if (
            self.requested_mode == "primary"
            and self.selected_path == "budget_v1"
            and not self.primary_approved
        ):
            raise ValueError("primary budget_v1 path requires explicit primary approval")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("rollout reason codes must be unique")
        return self


def evaluate_context_quality_gate(
    comparisons: list[ContextQualityComparisonV1],
    *,
    thresholds: ContextQualityThresholdsV1,
    gate_id: str,
    owner_approved: bool,
) -> ContextQualityGateDecisionV1:
    """Evaluate paired quality measurements without reading raw payloads."""

    count = len(comparisons)
    mean_recall = _mean(item.budget_v1.evidence_recall for item in comparisons)
    mean_completeness = _mean(item.budget_v1.answer_completeness for item in comparisons)
    mean_citations = _mean(item.budget_v1.citation_correctness for item in comparisons)
    mean_recall_delta = _mean(
        item.budget_v1.evidence_recall - item.legacy.evidence_recall for item in comparisons
    )
    mean_completeness_delta = _mean(
        item.budget_v1.answer_completeness - item.legacy.answer_completeness for item in comparisons
    )
    mean_citation_delta = _mean(
        item.budget_v1.citation_correctness - item.legacy.citation_correctness
        for item in comparisons
    )
    p95_latency_delta = _p95(item.latency_delta_ms for item in comparisons)

    reasons: list[str] = []
    checks = (
        (count >= thresholds.min_pairs, "INSUFFICIENT_PAIRED_SAMPLES"),
        (mean_recall >= thresholds.min_evidence_recall, "EVIDENCE_RECALL_BELOW_GATE"),
        (
            mean_completeness >= thresholds.min_answer_completeness,
            "ANSWER_COMPLETENESS_BELOW_GATE",
        ),
        (
            mean_citations >= thresholds.min_citation_correctness,
            "CITATION_CORRECTNESS_BELOW_GATE",
        ),
        (
            mean_recall_delta >= -thresholds.max_recall_drop,
            "EVIDENCE_RECALL_REGRESSION",
        ),
        (
            mean_completeness_delta >= -thresholds.max_completeness_drop,
            "ANSWER_COMPLETENESS_REGRESSION",
        ),
        (
            mean_citation_delta >= -thresholds.max_citation_correctness_drop,
            "CITATION_CORRECTNESS_REGRESSION",
        ),
        (
            p95_latency_delta <= thresholds.max_p95_latency_delta_ms,
            "P95_LATENCY_DELTA_EXCEEDED",
        ),
    )
    for passed, failure_code in checks:
        if not passed:
            reasons.append(failure_code)
    metrics_passed = not reasons
    if metrics_passed:
        reasons.append("QUALITY_METRICS_PASSED")
    if owner_approved:
        reasons.append("OWNER_GATE_APPROVED")
    else:
        reasons.append("OWNER_GATE_PENDING")

    return ContextQualityGateDecisionV1(
        gate_id=gate_id,
        comparison_count=count,
        metrics_passed=metrics_passed,
        owner_approved=owner_approved,
        passed=metrics_passed and owner_approved,
        mean_evidence_recall=mean_recall,
        mean_answer_completeness=mean_completeness,
        mean_citation_correctness=mean_citations,
        p95_latency_delta_ms=p95_latency_delta,
        reason_codes=tuple(reasons),
    )


def decide_context_rollout(
    *,
    enabled: bool,
    mode: ContextRolloutMode,
    subject_id: str,
    canary_basis_points: int,
    gate_id: str | None,
    gate_passed: bool,
    primary_approved: bool,
    prerequisites_ready: bool,
) -> ContextRolloutDecisionV1:
    """Choose Legacy or budget-v1 without randomness or scope expansion."""

    normalized_basis_points = min(max(int(canary_basis_points), 0), 10_000)
    bucket = deterministic_canary_bucket(subject_id)
    shared = {
        "requested_mode": mode,
        "canary_bucket": bucket,
        "canary_basis_points": normalized_basis_points,
        "gate_id": gate_id,
        "gate_passed": gate_passed,
        "primary_approved": primary_approved,
    }
    if not enabled:
        return ContextRolloutDecisionV1(
            **shared,
            selected_path="legacy",
            observe_budget_v1=False,
            reason_codes=("CONTEXT_QUALITY_CUTOVER_DISABLED",),
        )
    if not prerequisites_ready:
        return ContextRolloutDecisionV1(
            **shared,
            selected_path="legacy",
            observe_budget_v1=False,
            reason_codes=("CONTEXT_CUTOVER_PREREQUISITE_MISSING", "LEGACY_FALLBACK"),
        )
    if mode == "shadow":
        return ContextRolloutDecisionV1(
            **shared,
            selected_path="legacy",
            observe_budget_v1=True,
            reason_codes=("SHADOW_LEGACY_AUTHORITATIVE",),
        )
    if not gate_passed:
        return ContextRolloutDecisionV1(
            **shared,
            selected_path="legacy",
            observe_budget_v1=True,
            reason_codes=("QUALITY_GATE_NOT_PASSED", "LEGACY_FALLBACK"),
        )
    if mode == "canary":
        selected = bucket < normalized_basis_points
        return ContextRolloutDecisionV1(
            **shared,
            selected_path="budget_v1" if selected else "legacy",
            observe_budget_v1=True,
            reason_codes=(("CANARY_BUCKET_SELECTED",) if selected else ("CANARY_BUCKET_LEGACY",)),
        )
    if not primary_approved:
        return ContextRolloutDecisionV1(
            **shared,
            selected_path="legacy",
            observe_budget_v1=True,
            reason_codes=("PRIMARY_APPROVAL_MISSING", "LEGACY_FALLBACK"),
        )
    return ContextRolloutDecisionV1(
        **shared,
        selected_path="budget_v1",
        observe_budget_v1=True,
        reason_codes=("PRIMARY_BUDGET_V1",),
    )


def deterministic_canary_bucket(subject_id: str) -> int:
    """Return a stable 0..9999 bucket without retaining the subject."""

    digest = hashlib.sha256(subject_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % 10_000


def _mean(values) -> float:
    items = list(values)
    return sum(items) / len(items) if items else 0.0


def _p95(values) -> int:
    items = sorted(values)
    if not items:
        return 0
    index = min(len(items) - 1, max(0, math.ceil(len(items) * 0.95) - 1))
    return items[index]
