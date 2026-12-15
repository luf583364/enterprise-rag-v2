"""Exact scalar Analysis over policy-protected per-order Evidence."""

from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import goal_entry_analysis


from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator, model_serializer
from app.domain.agent_run.product_trend_analysis import analyze_product_trend
from app.domain.entity_registry.relations import ResultRelationProofV1

from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    BusinessRecordsPayload,
    OrderRangeRecordsPayloadV1,
)
from app.domain.db.lf_order_detail import DETAIL_GOAL_RULES
from app.domain.evidence.citation_mapper import CitationProjection
from app.domain.evidence.goal_business_records import (
    GoalBusinessEvidenceBatchV1,
    GoalBusinessEvidenceBatchV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


class GoalBusinessAnalysisEntryV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    standalone_query: NonEmptyStr
    outcome: Literal["ready", "empty"]
    payload: BusinessRecordsPayload | AggregateMetricsPayload | None = None
    evidence_ids: tuple[ContractId, ...] = ()
    citations: tuple[CitationProjection, ...] = ()
    limitation_codes: tuple[ContractId, ...] = ()
    trend_insights: tuple[str, ...] = ()
    relation_proofs: tuple[ResultRelationProofV1, ...] = ()

    @model_serializer(mode="wrap")
    def _compatible_dump(self, handler):
        data = handler(self)
        if not self.trend_insights:
            data.pop("trend_insights", None)
        if not self.relation_proofs:
            data.pop("relation_proofs", None)
        return data

    @property
    def has_known_gaps(self) -> bool:
        """Available records do not imply complete requested fields or rows."""
        missing = bool(
            isinstance(self.payload, BusinessRecordsPayload) and self.payload.missing_fields
        )
        return missing or (
            bool(
                {"RESULT_TRUNCATED", "LF_ORDER_GRADE_UNREGISTERED"}.intersection(
                    self.limitation_codes
                )
            )
        )

    @model_validator(mode="after")
    def _closed(self):
        if isinstance(self.payload, AggregateMetricsPayload):
            count = len(self.payload.metrics)
            expected_trend: tuple[str, ...] = ()
        else:
            count = len(self.payload.records) if self.payload is not None else 0
            expected_trend = analyze_product_trend(self.payload)
        if self.trend_insights != expected_trend:
            raise ValueError("PRODUCT_TREND_ANALYSIS_MISMATCH")
        if (
            (self.outcome == "ready")
            != (bool(count) or isinstance(self.payload, OrderRangeRecordsPayloadV1))
            or count != len(self.evidence_ids)
            or count != len(self.citations)
            or len(set(self.evidence_ids)) != count
            or any(citation.source_type != "db_row" for citation in self.citations)
        ):
            raise ValueError("business Analysis record correspondence mismatch")
        return self


class GoalBusinessAnalysisBatchV1(ContractModel):
    schema_version: Literal["goal-business-analysis-batch.v1"] = "goal-business-analysis-batch.v1"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: tuple[GoalBusinessAnalysisEntryV1, ...] = Field(min_length=1, max_length=32)
    analyzed_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _sealed(self):
        if (
            self.analyzed_at.tzinfo is None
            or self.analyzed_at.utcoffset() is None
            or len({entry.goal_id for entry in self.entries}) != len(self.entries)
            or tuple(entry.ordinal for entry in self.entries)
            != tuple(sorted(entry.ordinal for entry in self.entries))
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("business Analysis seal mismatch")
        return self


class GoalBusinessAnalysisEntryV2(GoalBusinessAnalysisEntryV1):
    payload: BusinessRecordsPayload | OrderRangeRecordsPayloadV1 | None = None


class GoalBusinessAnalysisBatchV2(GoalBusinessAnalysisBatchV1):
    schema_version: Literal["goal-business-analysis-batch.v2"] = "goal-business-analysis-batch.v2"
    entries: tuple[GoalBusinessAnalysisEntryV2, ...] = Field(min_length=1, max_length=32)


@observe_result("analysis.goal_business", goal_entry_analysis)
def analyze_goal_business(
    evidence: GoalBusinessEvidenceBatchV1,
    route: RoutePlanV3,
    grant: AuthorizedScopeGrantV3,
    *,
    analyzed_at: datetime,
):
    if type(evidence) not in {GoalBusinessEvidenceBatchV1, GoalBusinessEvidenceBatchV2}:
        raise ValueError("GOAL_BUSINESS_EVIDENCE_VERSION_UNSUPPORTED")
    evidence = type(evidence).model_validate(evidence.model_dump(mode="json"))
    entry_type = (
        GoalBusinessAnalysisEntryV2
        if type(evidence) is GoalBusinessEvidenceBatchV2
        else GoalBusinessAnalysisEntryV1
    )
    batch_type = (
        GoalBusinessAnalysisBatchV2
        if type(evidence) is GoalBusinessEvidenceBatchV2
        else GoalBusinessAnalysisBatchV1
    )
    route = type(route).model_validate(route.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    if (
        (
            evidence.request_id,
            evidence.trace_id,
            evidence.actor_id,
            evidence.release_id,
            evidence.route_hash,
            evidence.grant_hash,
        )
        != (
            grant.request_id,
            grant.trace_id,
            grant.actor_id,
            grant.release_id,
            canonical_sha256(route),
            grant.grant_hash,
        )
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or analyzed_at.tzinfo is None
        or analyzed_at.utcoffset() is None
        or not grant.issued_at
        <= evidence.assessed_at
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
        raise ValueError("GOAL_BUSINESS_ANALYSIS_LINEAGE_MISMATCH")
    goals = {goal.goal_id: goal for goal in route.goals}
    entries = []
    for entry in evidence.entries:
        goal = goals.get(entry.goal_id)
        if (
            goal is None
            or goal.goal_type
            not in {"business.order.lookup", "business.descriptive_analysis", "business.comparison"}
            and goal.goal_type not in DETAIL_GOAL_RULES
            or (goal.ordinal, goal.requirement_id) != (entry.ordinal, entry.requirement_id)
        ):
            raise ValueError("GOAL_BUSINESS_ANALYSIS_GOAL_MISMATCH")
        if isinstance(entry.payload, OrderRangeRecordsPayloadV1) and (
            entry.payload.query.goal_id != goal.goal_id
            or entry.payload.query.query_hash != canonical_sha256(goal.standalone_query)
            or entry.payload.query.resolved_slot_refs != goal.resolved_slot_refs
            or entry.payload.query.data_profile_version != grant.data_profile_version
        ):
            raise ValueError("ORDER_RANGE_ANALYSIS_PARAMETER_MISMATCH")
        # Each scalar is an exact copy of the corresponding Evidence row;
        # there is no model, calculation, field guessing or inferred status.
        entries.append(
            entry_type(
                ordinal=entry.ordinal,
                goal_id=entry.goal_id,
                requirement_id=entry.requirement_id,
                standalone_query=goal.standalone_query,
                outcome=entry.outcome,
                payload=entry.payload,
                evidence_ids=entry.evidence_ids,
                citations=entry.citations,
                limitation_codes=entry.limitation_codes,
                trend_insights=(
                    analyze_product_trend(entry.payload)
                    if isinstance(entry.payload, BusinessRecordsPayload)
                    else ()
                ),
                relation_proofs=entry.relation_proofs,
            )
        )
    return batch_type.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_hash=evidence.route_hash,
        grant_hash=grant.grant_hash,
        evidence_hash=evidence.content_hash,
        batch_hash=evidence.batch_hash,
        entries=tuple(entries),
        analyzed_at=analyzed_at,
    )
