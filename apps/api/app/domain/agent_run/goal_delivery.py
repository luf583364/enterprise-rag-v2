"""Internal Analysis -> Delivery contract for the new Goal path."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1
from app.domain.agent_run.goal_analysis_result import (
    GoalAnalysisBatchV1,
    GoalAnalysisBatchV2,
    GoalAnalysisBatchV3,
    SubjectFactResultV1,
    is_incomplete_answer,
    has_limited_answer,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import AuthorizedScopeGrantRefV3
from app.domain.query_routing.goal_registry import GoalOutputIntent


class GoalDeliveryClaimV1(ContractModel):
    claim_id: ContractId
    text: str = Field(min_length=1, max_length=16_000)
    dimension_id: NonEmptyStr | None = None
    subject_ids: tuple[ContractId, ...] = ()
    evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)
    citation_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _closed(self):
        if (
            len(self.subject_ids) != len(set(self.subject_ids))
            or len(self.evidence_ids) != len(set(self.evidence_ids))
            or len(self.citation_ids) != len(set(self.citation_ids))
            or len(self.evidence_ids) != len(self.citation_ids)
        ):
            raise ValueError("Goal Delivery Claim citation closure mismatch")
        return self


class GoalDeliveryEntryV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    standalone_query: NonEmptyStr
    output_intent: GoalOutputIntent
    subject_ids: tuple[ContractId, ...] = ()
    depends_on_goal_ids: tuple[ContractId, ...] = ()
    outcome: Literal["ready", "withheld", "refused", "failed", "blocked"]
    claims: tuple[GoalDeliveryClaimV1, ...] = ()
    limitation_codes: tuple[NonEmptyStr, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _closed(self):
        if (
            len(self.subject_ids) != len(set(self.subject_ids))
            or len(self.depends_on_goal_ids) != len(set(self.depends_on_goal_ids))
            or len(self.reason_codes) != len(set(self.reason_codes))
            or len(self.limitation_codes) != len(set(self.limitation_codes))
            or len({claim.claim_id for claim in self.claims}) != len(self.claims)
            or (self.outcome in {"ready", "partial"}) != bool(self.claims)
        ):
            raise ValueError("Goal Delivery entry content mismatch")
        return self


class GoalDeliveryRequestV1(ContractModel):
    schema_version: Literal["goal-delivery-request.v1"] = "goal-delivery-request.v1"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_ref: AuthorizedScopeGrantRefV3
    analysis_batch: GoalAnalysisBatchV1
    citation_catalog: tuple[CitationCatalogItemV1, ...] = Field(min_length=1, max_length=2_048)
    requested_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalDeliveryRequestV1":
        payload = {"schema_version": "goal-delivery-request.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        batch = self.analysis_batch
        evidence_ids = tuple(
            evidence_id for entry in batch.entries for evidence_id in entry.evidence_ids
        )
        citation_ids = tuple(
            citation_id for entry in batch.entries for citation_id in entry.citation_ids
        )
        deadline = min(
            filter(
                None,
                (
                    self.grant_ref.expires_at,
                    self.grant_ref.authorization_revalidate_at,
                ),
            )
        )
        if (
            (
                batch.request_id,
                batch.trace_id,
                batch.actor_id,
                batch.release_id,
                batch.route_hash,
                batch.grant_hash,
            )
            != (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_ref.grant_hash,
            )
            or self.requested_at.tzinfo is None
            or self.requested_at.utcoffset() is None
            or not batch.handoff_at <= self.requested_at < deadline
            or tuple(item.evidence_id for item in self.citation_catalog) != evidence_ids
            or tuple(item.citation_id for item in self.citation_catalog) != citation_ids
            or len(evidence_ids) != len(set(evidence_ids))
            or len(citation_ids) != len(set(citation_ids))
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("Goal Delivery request is not closed")
        return self


class GoalDeliveryProjectionV1(ContractModel):
    schema_version: Literal["goal-delivery-projection.v1"] = "goal-delivery-projection.v1"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    delivery_request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: Literal["ready", "partial", "refused", "failed"]
    entries: tuple[GoalDeliveryEntryV1, ...] = Field(min_length=1, max_length=32)
    citation_catalog: tuple[CitationCatalogItemV1, ...] = Field(max_length=2_048)
    projected_at: datetime
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalDeliveryProjectionV1":
        payload = {"schema_version": "goal-delivery-projection.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        statuses = {entry.outcome for entry in self.entries}
        expected = (
            "refused"
            if "refused" in statuses
            else "failed"
            if not statuses & {"ready", "withheld"}
            else "partial"
            if statuses - {"ready", "withheld"}
            else "ready"
        )
        if self.schema_version == "goal-delivery-projection.v3":
            expected = fact_delivery_outcome(self.entries)
        elif expected == "ready" and has_limited_answer(self.entries):
            expected = "partial"
        used = tuple(
            dict.fromkeys(
                citation_id
                for entry in self.entries
                for claim in entry.claims
                for citation_id in claim.citation_ids
            )
        )
        by_citation = {item.citation_id: item for item in self.citation_catalog}
        citation_pairs = {(item.evidence_id, item.citation_id) for item in self.citation_catalog}
        claim_pairs = {
            pair
            for entry in self.entries
            for claim in entry.claims
            for pair in zip(claim.evidence_ids, claim.citation_ids, strict=True)
        }
        if (
            self.projected_at.tzinfo is None
            or self.projected_at.utcoffset() is None
            or tuple(entry.ordinal for entry in self.entries)
            != self._expected_ordinals()
            or len({entry.goal_id for entry in self.entries if entry.goal_id is not None})
            != sum(entry.goal_id is not None for entry in self.entries)
            or len({entry.requirement_id for entry in self.entries}) != len(self.entries)
            or self.outcome != expected
            or (self.outcome == "refused" and any(entry.claims for entry in self.entries))
            or tuple(by_citation) != used
            or len(by_citation) != len(self.citation_catalog)
            or not claim_pairs <= citation_pairs
            or len(self.reason_codes) != len(set(self.reason_codes))
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("Goal Delivery projection is not closed")
        return self

    def _expected_ordinals(self):
        return tuple(range(1, len(self.entries) + 1))


class GoalDeliveryEntryV2(GoalDeliveryEntryV1):
    goal_id: ContractId | None
    outcome: Literal["ready", "withheld", "refused", "failed", "blocked", "unsupported"]

    @model_validator(mode="after")
    def _unmapped_has_no_goal(self):
        if self.goal_id is None and (
            self.outcome != "unsupported" or self.subject_ids or self.depends_on_goal_ids
        ):
            raise ValueError("unmapped Delivery requirement cannot fabricate a Goal")
        return self


class GoalDeliveryRequestV2(GoalDeliveryRequestV1):
    schema_version: Literal["goal-delivery-request.v2"] = "goal-delivery-request.v2"
    analysis_batch: GoalAnalysisBatchV2

    @classmethod
    def build(cls, **values: object) -> "GoalDeliveryRequestV2":
        payload = {"schema_version": "goal-delivery-request.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))


class GoalDeliveryProjectionV2(GoalDeliveryProjectionV1):
    schema_version: Literal["goal-delivery-projection.v2"] = "goal-delivery-projection.v2"
    entries: tuple[GoalDeliveryEntryV2, ...] = Field(min_length=1, max_length=32)

    @classmethod
    def build(cls, **values: object) -> "GoalDeliveryProjectionV2":
        payload = {"schema_version": "goal-delivery-projection.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))


def fact_delivery_outcome(entries):
    statuses = {e.outcome for e in entries}
    if "refused" in statuses:
        return "refused"
    if statuses & {"failed", "blocked", "unsupported"}:
        if statuses & {"ready", "partial"} and all(
            e.outcome in {"ready", "partial", "insufficient"} or is_incomplete_answer(e)
            for e in entries
        ):
            return "partial"
        return "failed"
    if statuses == {"insufficient"}:
        return "insufficient"
    return "ready" if statuses == {"ready"} and not has_limited_answer(entries) else "partial"


class GoalDeliveryEntryV3(GoalDeliveryEntryV2):
    outcome: Literal[
        "ready",
        "partial",
        "insufficient",
        "withheld",
        "refused",
        "failed",
        "blocked",
        "unsupported",
    ]
    subject_results: tuple[SubjectFactResultV1, ...] = ()

    @model_validator(mode="after")
    def _subjects(self):
        if self.outcome in {"ready", "partial", "insufficient"} and self.subject_ids:
            if tuple(s.subject_id for s in self.subject_results) != self.subject_ids:
                raise ValueError("Delivery subject coverage incomplete")
            claims = {c.claim_id: c for c in self.claims}
            used = []
            for subject in self.subject_results:
                for cid in subject.verified_claim_ids:
                    if cid not in claims or claims[cid].subject_ids != (subject.subject_id,):
                        raise ValueError("Delivery subject Claim mismatch")
                    used.append(cid)
            if len(used) != len(set(used)) or set(used) != set(claims):
                raise ValueError("Delivery subject Claim coverage incomplete")
            outcomes = {s.outcome for s in self.subject_results}
            expected = (
                "ready"
                if outcomes == {"verified"}
                else "insufficient"
                if outcomes == {"insufficient"}
                else "partial"
            )
            if self.outcome != expected:
                raise ValueError("Delivery subject outcome mismatch")
        elif self.subject_results or self.outcome in {"partial", "insufficient"}:
            raise ValueError("terminal Delivery cannot carry subject results")
        return self


class GoalDeliveryRequestV3(GoalDeliveryRequestV2):
    schema_version: Literal["goal-delivery-request.v3"] = "goal-delivery-request.v3"
    analysis_batch: GoalAnalysisBatchV3

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        return cls(
            **payload,
            content_hash=canonical_sha256(cls.model_construct(**payload).model_dump(mode="json")),
        )


class GoalDeliveryProjectionV3(GoalDeliveryProjectionV2):
    schema_version: Literal["goal-delivery-projection.v3"] = "goal-delivery-projection.v3"
    outcome: Literal["ready", "partial", "insufficient", "refused", "failed"]
    entries: tuple[GoalDeliveryEntryV3, ...] = Field(min_length=1, max_length=32)

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        return cls(
            **payload,
            content_hash=canonical_sha256(cls.model_construct(**payload).model_dump(mode="json")),
        )

    @model_validator(mode="after")
    def _fail_closed(self):
        if self.outcome in {"refused", "failed"} and (
            self.citation_catalog or any(e.claims for e in self.entries)
        ):
            raise ValueError("failed factual Delivery cannot carry facts")
        return self
