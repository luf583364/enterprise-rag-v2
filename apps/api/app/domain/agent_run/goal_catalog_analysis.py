"""Deterministic Analysis of Evidence-owned active-Release catalog identities."""

from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import goal_entry_analysis


from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.evidence.goal_catalog import (
    CatalogFailureReason,
    GoalCatalogEvidenceBatchV1,
    GoalCatalogEvidenceBatchV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


class GoalCatalogVerifiedDocumentV1(ContractModel):
    evidence_id: ContractId
    kb_id: ContractId
    release_id: ContractId
    revision_id: ContractId
    display_name: NonEmptyStr
    subject_ids: tuple[ContractId, ...] = ()


class GoalCatalogAnalysisEntryV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    standalone_query: NonEmptyStr
    outcome: Literal["ready", "empty", "refused"]
    documents: tuple[GoalCatalogVerifiedDocumentV1, ...] = Field(max_length=1_000)

    @model_validator(mode="after")
    def _closed(self):
        if (self.outcome == "ready") != bool(self.documents):
            raise ValueError("catalog Analysis entry content mismatch")
        return self


class GoalCatalogAnalysisBatchV1(ContractModel):
    schema_version: Literal["goal-catalog-analysis-batch.v1"] = "goal-catalog-analysis-batch.v1"
    request_id: ContractId
    actor_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: tuple[GoalCatalogAnalysisEntryV1, ...] = Field(min_length=1, max_length=32)
    analyzed_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalCatalogAnalysisBatchV1":
        payload = {"schema_version": "goal-catalog-analysis-batch.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _sealed(self):
        if (
            self.analyzed_at.tzinfo is None
            or self.analyzed_at.utcoffset() is None
            or len({item.goal_id for item in self.entries}) != len(self.entries)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("catalog Analysis batch is not sealed")
        return self


class GoalCatalogAnalysisEntryV2(GoalCatalogAnalysisEntryV1):
    outcome: Literal["ready", "empty", "refused", "failed", "blocked"]
    reason_code: CatalogFailureReason | None = None

    @model_validator(mode="after")
    def _terminal(self):
        if (self.outcome in {"failed", "blocked"}) != (self.reason_code is not None) or (
            self.outcome == "blocked"
        ) != (self.reason_code == "GOAL_CATALOG_DEPENDENCY_BLOCKED"):
            raise ValueError("catalog Analysis terminal reason mismatch")
        return self


class GoalCatalogAnalysisBatchV2(GoalCatalogAnalysisBatchV1):
    schema_version: Literal["goal-catalog-analysis-batch.v2"] = "goal-catalog-analysis-batch.v2"
    batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: tuple[GoalCatalogAnalysisEntryV2, ...] = Field(min_length=1, max_length=32)

    @classmethod
    def build(cls, **values: object) -> "GoalCatalogAnalysisBatchV2":
        payload = {"schema_version": "goal-catalog-analysis-batch.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))


@observe_result("analysis.goal_catalog", goal_entry_analysis)
def analyze_goal_catalog(
    evidence: GoalCatalogEvidenceBatchV1 | GoalCatalogEvidenceBatchV2,
    route: RoutePlanV3,
    grant: AuthorizedScopeGrantV3,
    *,
    analyzed_at: datetime,
) -> GoalCatalogAnalysisBatchV1 | GoalCatalogAnalysisBatchV2:
    """Verify only names/versions already proven by catalog Evidence."""
    if type(evidence) not in {GoalCatalogEvidenceBatchV1, GoalCatalogEvidenceBatchV2}:
        raise ValueError("GOAL_CATALOG_ANALYSIS_EVIDENCE_VERSION_UNSUPPORTED")
    evidence = type(evidence).model_validate(evidence.model_dump(mode="json"))
    version2 = type(evidence) is GoalCatalogEvidenceBatchV2
    route = type(route).model_validate(route.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    if (
        evidence.request_id != grant.request_id
        or evidence.actor_id != grant.actor_id
        or evidence.route_hash != canonical_sha256(route)
        or evidence.grant_hash != grant.grant_hash
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or not grant.issued_at
        <= analyzed_at
        < min(
            filter(
                None,
                (
                    grant.expires_at,
                    grant.authorization_revalidate_at,
                ),
            )
        )
    ):
        raise ValueError("GOAL_CATALOG_ANALYSIS_LINEAGE_MISMATCH")
    goals = {item.goal_id: item for item in route.goals}
    if {item.goal_id for item in evidence.entries} != {
        item.goal_id
        for item in route.goals
        if item.goal_type == "knowledge.question_answer"
        and item.output_intent == "document_catalog"
    }:
        raise ValueError("GOAL_CATALOG_ANALYSIS_GOAL_MISMATCH")
    entries = []
    for part in evidence.entries:
        goal = goals.get(part.goal_id)
        if (
            goal is None
            or goal.ordinal != part.ordinal
            or goal.requirement_id != part.requirement_id
            or goal.output_intent != "document_catalog"
        ):
            raise ValueError("GOAL_CATALOG_ANALYSIS_GOAL_MISMATCH")
        entry_type = GoalCatalogAnalysisEntryV2 if version2 else GoalCatalogAnalysisEntryV1
        entries.append(
            entry_type(
                ordinal=part.ordinal,
                goal_id=part.goal_id,
                requirement_id=part.requirement_id,
                standalone_query=goal.standalone_query,
                outcome="refused" if part.outcome == "uncovered" else part.outcome,
                documents=tuple(
                    GoalCatalogVerifiedDocumentV1(
                        evidence_id=item.evidence_id,
                        kb_id=item.identity.kb_id,
                        release_id=item.identity.release_id,
                        revision_id=item.identity.revision_id,
                        display_name=item.identity.display_name,
                        subject_ids=item.subject_ids,
                    )
                    for item in part.documents
                )
                if part.outcome == "ready"
                else (),
                **({"reason_code": part.reason_code} if version2 else {}),
            )
        )
    batch_type = GoalCatalogAnalysisBatchV2 if version2 else GoalCatalogAnalysisBatchV1
    return batch_type.build(
        request_id=grant.request_id,
        actor_id=grant.actor_id,
        route_hash=evidence.route_hash,
        grant_hash=grant.grant_hash,
        evidence_hash=evidence.content_hash,
        entries=tuple(entries),
        analyzed_at=analyzed_at,
        **({"batch_hash": evidence.batch_hash} if version2 else {}),
    )
