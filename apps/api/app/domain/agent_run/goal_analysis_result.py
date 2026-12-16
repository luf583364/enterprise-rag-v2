"""Sealed per-Goal verified knowledge Analysis results."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.claims import CalculationLineageV2, ClaimRejectionV2, VerifiedClaimV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.goal_registry import GoalOutputIntent
from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED


ANSWER_INCOMPLETE_REASONS = frozenset(
    {
        "KNOWLEDGE_ANSWER_INCOMPLETE",
        "KNOWLEDGE_ANSWER_REQUIRES_CLARIFICATION",
    }
)


def is_incomplete_answer(entry):
    reasons = set(entry.reason_codes)
    return (
        entry.outcome == "failed"
        and bool(reasons & ANSWER_INCOMPLETE_REASONS)
        and reasons <= ANSWER_INCOMPLETE_REASONS | {"GOAL_ANALYSIS_FAILED"}
    )


def has_limited_answer(entries):
    return any(
        {"KNOWLEDGE_ANSWER_INCOMPLETE", DOCUMENT_CONTENT_DATE_UNREVIEWED}
        & set(getattr(entry, "limitation_codes", ()))
        for entry in entries
    )


class GoalAnalysisResultV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    standalone_query: NonEmptyStr
    output_intent: GoalOutputIntent
    subject_ids: tuple[ContractId, ...] = ()
    depends_on_goal_ids: tuple[ContractId, ...] = ()
    outcome: Literal["verified", "refused", "failed"]
    allocated_budget: AnalysisBudget | None = None
    candidate_set_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    verified_claims: tuple[VerifiedClaimV2, ...] = ()
    calculations: tuple[CalculationLineageV2, ...] = Field(default=(), exclude_if=lambda v: not v)
    rejected_claims: tuple[ClaimRejectionV2, ...] = ()
    evidence_ids: tuple[ContractId, ...] = ()
    citation_ids: tuple[ContractId, ...] = ()
    limitation_codes: tuple[NonEmptyStr, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)
    elapsed_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _closed(self):
        calculations = {c.calculation_id: c.input_evidence_ids for c in self.calculations}
        used = [claim for claim in self.verified_claims if claim.calculation_ref is not None]
        if (
            len(calculations) != len(self.calculations)
            or set(calculations) != {c.calculation_ref for c in used}
            or any(
                calculations[c.calculation_ref] != tuple(r.evidence_id for r in c.evidence_refs)
                for c in used
            )
        ):
            raise ValueError("Goal Analysis calculation must bind its exact input evidence")
        refs = {ref.evidence_id for claim in self.verified_claims for ref in claim.evidence_refs}
        rejected_refs = {
            evidence_id for claim in self.rejected_claims for evidence_id in claim.evidence_ids
        }
        if (
            len(self.evidence_ids) != len(set(self.evidence_ids))
            or len(self.citation_ids) != len(set(self.citation_ids))
            or len(self.evidence_ids) != len(self.citation_ids)
            or len(self.subject_ids) != len(set(self.subject_ids))
            or len(self.depends_on_goal_ids) != len(set(self.depends_on_goal_ids))
            or self.goal_id in self.depends_on_goal_ids
            or not refs <= set(self.evidence_ids)
            or not rejected_refs <= set(self.evidence_ids)
            or len(self.reason_codes) != len(set(self.reason_codes))
            or len(self.limitation_codes) != len(set(self.limitation_codes))
        ):
            raise ValueError("Goal Analysis result Evidence closure mismatch")
        if self.outcome in {"verified", "partial"}:
            if not self.verified_claims or self.candidate_set_hash is None:
                raise ValueError("verified Goal Analysis requires verified Claims")
        elif self.verified_claims:
            raise ValueError("non-verified Goal Analysis cannot carry verified Claims")
        if (
            (self.candidate_set_hash is None) != (self.allocated_budget is None)
            or self.candidate_set_hash is None
            and self.rejected_claims
        ):
            raise ValueError("Goal Analysis candidate metadata mismatch")
        return self


class GoalAnalysisBatchV1(ContractModel):
    schema_version: Literal["goal-analysis-batch.v1"] = "goal-analysis-batch.v1"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    analysis_request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    handoff_at: datetime
    budget_ceiling: AnalysisBudget
    outcome: Literal["verified", "refused", "partial", "failed"]
    entries: tuple[GoalAnalysisResultV1, ...] = Field(min_length=1, max_length=32)
    elapsed_ms: int = Field(ge=0)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalAnalysisBatchV1":
        payload = {"schema_version": "goal-analysis-batch.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        outcomes = {entry.outcome for entry in self.entries}
        expected = (
            "refused"
            if "refused" in outcomes
            else "failed"
            if "verified" not in outcomes
            else "partial"
            if outcomes != {"verified"}
            else "verified"
        )
        if expected == "verified" and has_limited_answer(self.entries):
            expected = "partial"
        if self.schema_version == "goal-analysis-batch.v3":
            expected = fact_analysis_outcome(self.entries)
        budgets = tuple(
            entry.allocated_budget for entry in self.entries if entry.allocated_budget is not None
        )
        if (
            self.request_id != self.trace_id
            or self.handoff_at.tzinfo is None
            or self.handoff_at.utcoffset() is None
            or tuple(entry.ordinal for entry in self.entries) != self._expected_ordinals()
            or len({entry.goal_id for entry in self.entries if entry.goal_id is not None})
            != sum(entry.goal_id is not None for entry in self.entries)
            or len({entry.requirement_id for entry in self.entries}) != len(self.entries)
            or self.outcome != expected
            or sum(item.max_claims for item in budgets) > self.budget_ceiling.max_claims
            or sum(item.max_comparison_cells for item in budgets)
            > self.budget_ceiling.max_comparison_cells
            or sum(item.max_output_tokens for item in budgets)
            > self.budget_ceiling.max_output_tokens
            or sum(item.max_duration_ms for item in budgets) > self.budget_ceiling.max_duration_ms
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("Goal Analysis batch is not closed")
        known = {entry.goal_id for entry in self.entries}
        dependencies = {entry.goal_id: entry.depends_on_goal_ids for entry in self.entries}
        if any(
            not set(items) <= known | self._external_dependency_ids()
            for items in dependencies.values()
        ):
            raise ValueError("Goal Analysis dependency is unknown")
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(goal_id: str) -> None:
            if goal_id in visiting:
                raise ValueError("Goal Analysis dependency graph is cyclic")
            if goal_id in visited:
                return
            visiting.add(goal_id)
            for dependency_id in dependencies[goal_id]:
                if dependency_id in dependencies:
                    visit(dependency_id)
            visiting.remove(goal_id)
            visited.add(goal_id)

        for goal_id in dependencies:
            visit(goal_id)
        return self

    def _expected_ordinals(self):
        return tuple(range(1, len(self.entries) + 1))

    def _external_dependency_ids(self):
        return set()


class GoalAnalysisResultV2(GoalAnalysisResultV1):
    goal_id: ContractId | None
    outcome: Literal["verified", "refused", "failed", "unsupported", "blocked"]

    @model_validator(mode="after")
    def _terminal_is_fact_free(self):
        if (
            (self.goal_id is None and self.outcome != "unsupported")
            or self.outcome in {"unsupported", "blocked"}
            and (
                self.allocated_budget is not None
                or self.candidate_set_hash is not None
                or self.verified_claims
                or self.rejected_claims
                or self.evidence_ids
                or self.citation_ids
            )
            or self.goal_id is None
            and (self.subject_ids or self.depends_on_goal_ids)
        ):
            raise ValueError("terminal Goal Analysis cannot carry facts or a fabricated Goal")
        return self


class GoalAnalysisBatchV2(GoalAnalysisBatchV1):
    schema_version: Literal["goal-analysis-batch.v2"] = "goal-analysis-batch.v2"
    entries: tuple[GoalAnalysisResultV2, ...] = Field(min_length=1, max_length=32)

    @classmethod
    def build(cls, **values: object) -> "GoalAnalysisBatchV2":
        payload = {"schema_version": "goal-analysis-batch.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))


class SubjectFactResultV1(ContractModel):
    subject_id: ContractId
    display_label: NonEmptyStr
    outcome: Literal["verified", "insufficient"]
    verified_claim_ids: tuple[ContractId, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _closed(self):
        if (
            (self.outcome == "verified") != bool(self.verified_claim_ids)
            or len(set(self.verified_claim_ids)) != len(self.verified_claim_ids)
            or self.outcome == "insufficient"
            and self.reason_codes != ("KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY",)
        ):
            raise ValueError("subject fact result is not closed")
        return self


def fact_analysis_outcome(entries):
    outcomes = {entry.outcome for entry in entries}
    if "refused" in outcomes:
        return "refused"
    if outcomes - {"verified", "partial", "insufficient"}:
        if outcomes & {"verified", "partial"} and all(
            e.outcome in {"verified", "partial", "insufficient"} or is_incomplete_answer(e)
            for e in entries
        ):
            return "partial"
        return "failed"
    if outcomes == {"insufficient"}:
        return "insufficient"
    return "verified" if outcomes == {"verified"} and not has_limited_answer(entries) else "partial"


class GoalAnalysisResultV3(GoalAnalysisResultV2):
    outcome: Literal[
        "verified", "partial", "insufficient", "refused", "failed", "unsupported", "blocked"
    ]
    subject_results: tuple[SubjectFactResultV1, ...] = ()

    @model_validator(mode="after")
    def _subject_closure(self):
        if self.outcome in {"verified", "partial", "insufficient"} and self.subject_ids:
            if tuple(s.subject_id for s in self.subject_results) != self.subject_ids:
                raise ValueError("subject fact coverage incomplete")
            claims = {c.claim_id: c for c in self.verified_claims}
            used = []
            for subject in self.subject_results:
                for cid in subject.verified_claim_ids:
                    if cid not in claims or claims[cid].scope.subject_refs != (subject.subject_id,):
                        raise ValueError("subject fact claim scope mismatch")
                    used.append(cid)
            if len(used) != len(set(used)) or set(used) != set(claims):
                raise ValueError("subject fact claims incomplete")
            if fact_analysis_outcome(self.subject_results) != self.outcome:
                raise ValueError("subject fact outcome mismatch")
        elif self.subject_results or self.outcome in {"partial", "insufficient"}:
            raise ValueError("terminal or unbound result cannot carry subject facts")
        return self


class GoalAnalysisBatchV3(GoalAnalysisBatchV2):
    schema_version: Literal["goal-analysis-batch.v3"] = "goal-analysis-batch.v3"
    outcome: Literal["verified", "partial", "insufficient", "refused", "failed"]
    entries: tuple[GoalAnalysisResultV3, ...] = Field(min_length=1, max_length=32)

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        return cls(
            **payload,
            content_hash=canonical_sha256(cls.model_construct(**payload).model_dump(mode="json")),
        )
