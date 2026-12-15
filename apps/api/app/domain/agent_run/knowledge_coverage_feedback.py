from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.analysis_directive import (
    AnalysisDirectiveRef,
    required_analysis_dimensions,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class KnowledgeCoverageFeedbackV1(ContractModel):
    schema_version: Literal["knowledge-coverage-feedback.v1"] = "knowledge-coverage-feedback.v1"
    kind: Literal["answer_coverage"] = "answer_coverage"
    request_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    analysis_request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    goal_id: ContractId
    requirement_id: ContractId
    subject_id: ContractId | None = None
    directive_ref: AnalysisDirectiveRef
    missing_dimension_ids: tuple[NonEmptyStr, ...] = Field(max_length=64)
    missing_aspects: tuple[str, ...] = Field(default=(), max_length=8)
    evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)
    verified_claims_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_code: Literal["KNOWLEDGE_ANSWER_INCOMPLETE"] = "KNOWLEDGE_ANSWER_INCOMPLETE"
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(
        cls,
        request,
        entry,
        claims,
        *,
        subject_id=None,
        missing_aspects=(),
        missing_overview_points=(),
    ):
        covered = {claim.dimension_id for claim in claims}
        missing = [
            dimension
            for dimension in required_analysis_dimensions(entry.directive)
            if dimension not in covered
        ]
        values = dict(
            schema_version=cls.model_fields["schema_version"].default,
            kind="answer_coverage",
            request_id=request.request_id,
            actor_id=request.actor_id,
            release_id=request.release_id,
            route_hash=request.route_hash,
            grant_hash=request.grant_hash,
            analysis_request_hash=request.content_hash,
            goal_id=entry.goal.goal_id,
            requirement_id=entry.goal.requirement_id,
            subject_id=subject_id,
            directive_ref=entry.directive.to_ref(),
            missing_dimension_ids=tuple(dict.fromkeys([*missing, *missing_overview_points])),
            missing_aspects=tuple(missing_aspects),
            evidence_ids=tuple(
                sorted({ref.evidence_id for claim in claims for ref in claim.evidence_refs})
            ),
            verified_claims_hash=canonical_sha256(
                [claim.model_dump(mode="json") for claim in claims]
            ),
            reason_code="KNOWLEDGE_ANSWER_INCOMPLETE",
        )
        payload = cls.model_construct(**values).model_dump(mode="json")
        feedback = cls(**values, content_hash=canonical_sha256(payload))
        feedback.require_request(request)
        return feedback

    @model_validator(mode="after")
    def _closed(self):
        if (
            not self.missing_dimension_ids
            and not self.missing_aspects
            or any(
                len(items) != len(set(items))
                for items in (self.missing_dimension_ids, self.missing_aspects, self.evidence_ids)
            )
            or any(
                not aspect.strip() or aspect != aspect.strip() or len(aspect) > 128
                for aspect in self.missing_aspects
            )
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("KNOWLEDGE_COVERAGE_FEEDBACK_INVALID")
        return self

    def require_request(self, request):
        type(self).model_validate(self.model_dump(mode="json"))
        entries = request.ready_entries if hasattr(request, "ready_entries") else request.entries
        entry = next((item for item in entries if item.goal.goal_id == self.goal_id), None)
        allowed = {
            item.evidence_id
            for item in request.evidence_view.items
            if item.goal_id == self.goal_id
            and item.requirement_id == self.requirement_id
            and (self.subject_id is None or self.subject_id in item.subject_refs)
        }
        if (
            entry is None
            or entry.goal.goal_type != "knowledge.question_answer"
            or (
                self.request_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_hash,
                self.analysis_request_hash,
            )
            != (
                request.request_id,
                request.actor_id,
                request.release_id,
                request.route_hash,
                request.grant_hash,
                request.content_hash,
            )
            or self.requirement_id != entry.goal.requirement_id
            or self.directive_ref != entry.directive.to_ref()
            or self.subject_id is not None
            and self.subject_id not in {subject.subject_id for subject in entry.goal.subjects}
            or not set(self.missing_dimension_ids)
            <= (
                set(required_analysis_dimensions(entry.directive)) | set(entry.goal.overview_points)
            )
            or not set(self.evidence_ids) <= allowed
            or any(
                entry.directive.resolved_query.count(aspect) != 1 for aspect in self.missing_aspects
            )
        ):
            raise ValueError("KNOWLEDGE_COVERAGE_FEEDBACK_BINDING_CHANGED")
        return self
