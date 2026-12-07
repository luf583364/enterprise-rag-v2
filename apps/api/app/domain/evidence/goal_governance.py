"""Goal-only document deduplication, conflict, coverage and sufficiency."""

from dataclasses import dataclass
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.evidence import (
    EvidenceConflict,
    EvidenceDuplicateGroup,
    EvidenceRequirementSpec,
    RequirementCoverage,
)
from app.domain.agent_run.execution_result import RequirementBinding
from app.domain.agent_run.sufficiency import unresolved_coverage_ids
from app.domain.evidence.conflicts import detect_evidence_conflicts
from app.domain.evidence.coverage import coverage_from_admitted_ids
from app.domain.evidence.deduplication import evidence_semantic_key
from app.domain.evidence.goal_admission import (
    GoalDocumentAdmissionResultV1,
    admits_undated_document_content,
)
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
    GoalDocumentAdmissionContextV3,
    GoalDocumentAdmissionContextV4,
    GoalDocumentAdmissionContextV5,
    GoalDocumentAdmissionContextV6,
)
from app.domain.evidence.goal_documents import GoalDocumentProcessingV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import RoutePlanV3


class GoalGovernedDocumentRefV1(ContractModel):
    evidence_id: ContractId
    candidate_id: ContractId
    goal_id: ContractId
    requirement_id: ContractId
    admission_decision_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class GoalDocumentGovernanceV1(ContractModel):
    """Evidence-only result; never an Analysis input or answer by itself."""

    schema_version: Literal["goal-document-governance.v1"] = "goal-document-governance.v1"
    processing_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    admission_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    context_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    admitted_evidence: tuple[GoalGovernedDocumentRefV1, ...]
    retained_evidence_ids: tuple[ContractId, ...]
    duplicate_groups: tuple[EvidenceDuplicateGroup, ...]
    conflicts: tuple[EvidenceConflict, ...]
    requirement_coverage: tuple[RequirementCoverage, ...]
    unresolved_requirement_ids: tuple[ContractId, ...]
    sufficiency: Literal["sufficient", "refused"]
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentGovernanceV1":
        payload = {"schema_version": "goal-document-governance.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _sealed(self):
        admitted = {item.evidence_id for item in self.admitted_evidence}
        retained = set(self.retained_evidence_ids)
        duplicate = {
            item for group in self.duplicate_groups for item in group.duplicate_evidence_ids
        }
        if (
            len(admitted) != len(self.admitted_evidence)
            or len({item.candidate_id for item in self.admitted_evidence})
            != len(self.admitted_evidence)
            or len(retained) != len(self.retained_evidence_ids)
            or len(duplicate)
            != sum(len(group.duplicate_evidence_ids) for group in self.duplicate_groups)
            or retained & duplicate
            or retained | duplicate != admitted
            or any(
                group.representative_evidence_id not in retained for group in self.duplicate_groups
            )
            or any(not set(conflict.item_ids) <= retained for conflict in self.conflicts)
            or any(
                not (set(item.matching_item_ids) | set(item.mismatched_item_ids)) <= retained
                for item in self.requirement_coverage
            )
            or len({item.requirement_id for item in self.requirement_coverage})
            != len(self.requirement_coverage)
            or len(self.unresolved_requirement_ids) != len(set(self.unresolved_requirement_ids))
            or (self.sufficiency == "sufficient") != (not self.unresolved_requirement_ids)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("Goal document governance result is not closed")
        return self


class GoalSubjectCoverageV2(ContractModel):
    goal_id: ContractId
    requirement_id: ContractId
    subject_id: ContractId
    coverage: RequirementCoverage


class GoalDocumentGovernanceV2(GoalDocumentGovernanceV1):
    """V2 exposes separate subject coverage without changing V1 consumers."""

    schema_version: Literal["goal-document-governance.v2"] = "goal-document-governance.v2"
    subject_coverage: tuple[GoalSubjectCoverageV2, ...]

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentGovernanceV2":
        payload = {"schema_version": "goal-document-governance.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _subjects_are_closed(self):
        keys = [
            (item.goal_id, item.requirement_id, item.subject_id) for item in self.subject_coverage
        ]
        retained = set(self.retained_evidence_ids)
        if (
            len(keys) != len(set(keys))
            or any(
                item.coverage.requirement_id
                != _subject_requirement_id(
                    item.requirement_id,
                    item.subject_id,
                )
                for item in self.subject_coverage
            )
            or any(
                not (set(item.coverage.matching_item_ids) | set(item.coverage.mismatched_item_ids))
                <= retained
                for item in self.subject_coverage
            )
            or any(
                item.coverage.status != "covered"
                and item.requirement_id not in self.unresolved_requirement_ids
                for item in self.subject_coverage
            )
        ):
            raise ValueError("Goal subject coverage is not closed")
        return self


def _subject_requirement_id(requirement_id: str, subject_id: str) -> str:
    return f"goal-subject:{canonical_sha256((requirement_id, subject_id))[:24]}"


@dataclass(frozen=True, slots=True)
class _ComparableCandidate:
    """The shared conflict projection only reads these governed fields."""

    candidate_kind: Literal["document_support"]
    requirement_binding: RequirementBinding
    subject_refs: tuple[str, ...]
    entity_refs: tuple[str, ...]
    temporal_scope: object
    runtime_ref: object
    provenance: tuple[object, ...]
    content: object


@dataclass(frozen=True, slots=True)
class _ComparableItem:
    evidence_id: str
    candidate: _ComparableCandidate


def govern_goal_documents(
    processing: GoalDocumentProcessingV1,
    admission: GoalDocumentAdmissionResultV1,
    context: GoalDocumentAdmissionContextV1
    | GoalDocumentAdmissionContextV2
    | GoalDocumentAdmissionContextV3
    | GoalDocumentAdmissionContextV4
    | GoalDocumentAdmissionContextV5
    | GoalDocumentAdmissionContextV6,
    route: RoutePlanV3,
) -> GoalDocumentGovernanceV1 | GoalDocumentGovernanceV2:
    """Only admitted, deduplicated and observed-subject-bound IDs may count."""
    processing = GoalDocumentProcessingV1.model_validate(processing.model_dump(mode="json"))
    admission = GoalDocumentAdmissionResultV1.model_validate(admission.model_dump(mode="json"))
    if type(context) not in {
        GoalDocumentAdmissionContextV1,
        GoalDocumentAdmissionContextV2,
        GoalDocumentAdmissionContextV3,
        GoalDocumentAdmissionContextV4,
        GoalDocumentAdmissionContextV5,
        GoalDocumentAdmissionContextV6,
    }:
        raise ValueError("GOAL_GOVERNANCE_CONTEXT_VERSION_UNSUPPORTED")
    context = type(context).model_validate(context.model_dump(mode="json"))
    multi_document = (
        type(context)
        in {
            GoalDocumentAdmissionContextV2,
            GoalDocumentAdmissionContextV3,
            GoalDocumentAdmissionContextV5,
            GoalDocumentAdmissionContextV6,
        }
        or type(context) is GoalDocumentAdmissionContextV4
        and bool(context.subject_bindings or context.topic_proofs)
    )
    route_type = type(route)
    route = route_type.model_validate(route.model_dump(mode="json"))
    grant_ref = route.scope.authorized_scope_grant_ref
    if (
        admission.processing_hash != processing.result_hash
        or admission.context_hash != context.content_hash
        or admission.route_hash != canonical_sha256(route)
        or context.compilation_hash != processing.compilation_hash
        or context.batch_hash != processing.batch_hash
        or route.request_ref.request_id != context.request_id
        or route.request_ref.trace_id != context.trace_id
        or grant_ref is None
        or (grant_ref.grant_id, grant_ref.grant_version, grant_ref.grant_hash)
        != (context.grant_id, context.grant_version, context.grant_hash)
        or route.policy_summary.policy_snapshot_version
        != context.runtime_ref.policy_snapshot_version
    ):
        raise ValueError("GOAL_GOVERNANCE_INPUT_MISMATCH")
    candidates = {item.candidate_id: item for item in processing.candidates}
    proofs = {item.candidate_id: item for item in context.items}
    decisions = {item.candidate_id: item for item in admission.decisions}
    goals = {item.goal_id: item for item in route.goals}
    if (
        set(candidates) != set(proofs)
        or set(candidates) != set(decisions)
        or any(
            (decision.goal_id, decision.requirement_id, decision.node_id)
            != (candidate.goal_id, candidate.requirement_id, candidate.node_id)
            or (proof.goal_id, proof.requirement_id, proof.node_id, proof.result_hash)
            != (
                candidate.goal_id,
                candidate.requirement_id,
                candidate.node_id,
                candidate.result_hash,
            )
            or decision.candidate_hash
            != canonical_sha256(
                {
                    "candidate": candidate.model_dump(mode="json"),
                    "proof": proof.model_dump(mode="json"),
                }
            )
            or decision.policy_proof_hash != proof.policy_proof.proof_hash
            or decision.provenance_assessment.candidate_id != candidate_id
            or decision.freshness_assessment.candidate_id != candidate_id
            for candidate_id, candidate in candidates.items()
            for decision, proof in ((decisions[candidate_id], proofs[candidate_id]),)
        )
    ):
        raise ValueError("GOAL_GOVERNANCE_CANDIDATE_SET_MISMATCH")
    for candidate_id, candidate in candidates.items():
        goal, proof = goals.get(candidate.goal_id), proofs[candidate_id]
        requirements = (
            [
                item
                for item in goal.evidence_requirements
                if item.evidence_kind == "governed_document"
            ]
            if goal
            else []
        )
        if (
            goal is None
            or goal.requirement_id != candidate.requirement_id
            or len(requirements) != 1
            or proof.requirement_binding.subject_refs != requirements[0].subject_refs
            or proof.formal_time_scope != requirements[0].time_scope
            or proof.formal_granularity != requirements[0].granularity
            or proof.required != requirements[0].required
            or proof.must_cite != requirements[0].must_cite
        ):
            raise ValueError("GOAL_GOVERNANCE_ROUTE_REQUIREMENT_MISMATCH")
    refs, views, groups = [], {}, {}
    for candidate_id in admission.admitted_candidate_ids:
        candidate, proof, decision = (
            candidates[candidate_id],
            proofs[candidate_id],
            decisions[candidate_id],
        )
        # Re-admission changes assessment time, not the candidate's identity within its authorized request.
        evidence_id = (
            f"goal-evidence-{canonical_sha256((context.request_id, context.grant_hash, decision.candidate_hash))[:24]}"
        )
        ref = GoalGovernedDocumentRefV1(
            evidence_id=evidence_id,
            candidate_id=candidate_id,
            goal_id=candidate.goal_id,
            requirement_id=candidate.requirement_id,
            admission_decision_hash=canonical_sha256(decision),
        )
        refs.append(ref)
        views[evidence_id] = _ComparableItem(
            evidence_id=evidence_id,
            candidate=_ComparableCandidate(
                candidate_kind="document_support",
                requirement_binding=proof.requirement_binding,
                subject_refs=proof.observed_subject_refs,
                entity_refs=(),
                temporal_scope=proof.temporal_scope,
                runtime_ref=context.runtime_ref,
                provenance=(proof.provenance,),
                content=candidate.content,
            ),
        )
        key = evidence_semantic_key(
            requirement_id=candidate.requirement_id,
            evidence_kind=proof.requirement_binding.evidence_kind,
            subject_refs=proof.observed_subject_refs,
            entity_refs=(),
            temporal_scope=proof.temporal_scope,
            freshness=proof.freshness,
            provenance=(proof.provenance,),
            content=candidate.content,
            grant_hash=context.grant_hash,
            runtime_ref=context.runtime_ref,
        )
        groups.setdefault(key, []).append(ref)
    retained, duplicates = [], []
    for key in sorted(groups):
        members = sorted(groups[key], key=lambda item: item.evidence_id)
        first = members[0]
        retained.append(first.evidence_id)
        if len(members) > 1:
            duplicate_ids = tuple(item.evidence_id for item in members[1:])
            fingerprint = canonical_sha256(
                {
                    "semantic_key": key,
                    "representative": first.evidence_id,
                    "duplicates": duplicate_ids,
                }
            )
            duplicates.append(
                EvidenceDuplicateGroup(
                    group_id=f"duplicate-{fingerprint[:24]}",
                    requirement_id=first.requirement_id,
                    semantic_key=key,
                    representative_evidence_id=first.evidence_id,
                    duplicate_evidence_ids=duplicate_ids,
                )
            )
    retained = tuple(sorted(retained))
    conflicts = detect_evidence_conflicts(tuple(views[item_id] for item_id in retained)).conflicts
    ref_by_id = {item.evidence_id: item for item in refs}
    content_only_ids = {
        item_id
        for item_id in retained
        if admits_undated_document_content(
            decisions[ref_by_id[item_id].candidate_id],
            proofs[ref_by_id[item_id].candidate_id],
        )
    }
    coverage, subject_coverage, unavailable = [], [], []
    for goal in route.goals:
        requirements = [
            req
            for req in goal.evidence_requirements
            if req.evidence_kind == "governed_document" and req.required
        ]
        if len(requirements) != 1:
            unavailable.append(goal.requirement_id)
            continue
        requirement = requirements[0]
        spec = EvidenceRequirementSpec(
            requirement_id=goal.requirement_id,
            evidence_kind="governed_document",
            subject_refs=requirement.subject_refs,
            minimum_distinct_items=1,
        )
        required_subjects = set(requirement.subject_refs) | {
            item.subject_id for item in goal.subjects
        }
        same_goal = tuple(
            item_id for item_id in retained if ref_by_id[item_id].goal_id == goal.goal_id
        )
        if multi_document and required_subjects:
            for subject_id in sorted(required_subjects):
                subject_spec = EvidenceRequirementSpec(
                    requirement_id=_subject_requirement_id(goal.requirement_id, subject_id),
                    evidence_kind="governed_document",
                    subject_refs=(subject_id,),
                    minimum_distinct_items=1,
                )
                matching = tuple(
                    item_id
                    for item_id in same_goal
                    if subject_id in proofs[ref_by_id[item_id].candidate_id].observed_subject_refs
                )
                limited = tuple(
                    item_id
                    for item_id in matching
                    if decisions[ref_by_id[item_id].candidate_id].outcome
                    == "accepted_with_limitation"
                    and item_id not in content_only_ids
                )
                qualified = tuple(item_id for item_id in matching if item_id not in limited)
                relevant_conflicts = tuple(
                    conflict.conflict_id
                    for conflict in conflicts
                    if conflict.requirement_id == goal.requirement_id
                    and set(conflict.item_ids) & set(matching)
                )
                subject_result = coverage_from_admitted_ids(
                    subject_spec,
                    matching=matching,
                    qualified=qualified,
                    limited=limited,
                    mismatched=tuple(item_id for item_id in same_goal if item_id not in matching),
                    conflicts=relevant_conflicts,
                )
                subject_coverage.append(
                    GoalSubjectCoverageV2(
                        goal_id=goal.goal_id,
                        requirement_id=goal.requirement_id,
                        subject_id=subject_id,
                        coverage=subject_result,
                    )
                )
                if subject_result.status != "covered":
                    unavailable.append(goal.requirement_id)
            continue
        matching = tuple(
            item_id
            for item_id in same_goal
            if required_subjects
            <= set(proofs[ref_by_id[item_id].candidate_id].observed_subject_refs)
        )
        limited = tuple(
            item_id
            for item_id in matching
            if decisions[ref_by_id[item_id].candidate_id].outcome == "accepted_with_limitation"
            and item_id not in content_only_ids
        )
        qualified = tuple(item_id for item_id in matching if item_id not in limited)
        relevant_conflicts = tuple(
            conflict.conflict_id
            for conflict in conflicts
            if conflict.requirement_id == goal.requirement_id
            and set(conflict.item_ids) & set(matching)
        )
        coverage.append(
            coverage_from_admitted_ids(
                spec,
                matching=matching,
                qualified=qualified,
                limited=limited,
                mismatched=tuple(item_id for item_id in same_goal if item_id not in matching),
                conflicts=relevant_conflicts,
            )
        )
    unresolved = tuple(
        sorted(
            {
                *unresolved_coverage_ids(tuple(coverage)),
                *unavailable,
                *(item.requirement_id for item in route.unmapped_requirements),
            }
        )
    )
    sufficient = not unresolved
    governance_type = GoalDocumentGovernanceV2 if multi_document else GoalDocumentGovernanceV1
    return governance_type.build(
        processing_hash=processing.result_hash,
        admission_hash=admission.content_hash,
        context_hash=context.content_hash,
        admitted_evidence=tuple(sorted(refs, key=lambda item: item.evidence_id)),
        retained_evidence_ids=retained,
        duplicate_groups=tuple(duplicates),
        conflicts=conflicts,
        requirement_coverage=tuple(coverage),
        unresolved_requirement_ids=unresolved,
        sufficiency="sufficient" if sufficient else "refused",
        reason_codes=("GOAL_EVIDENCE_SUFFICIENT",)
        if sufficient
        else ("GOAL_EVIDENCE_INSUFFICIENT",),
        **({"subject_coverage": tuple(subject_coverage)} if multi_document else {}),
    )
