"""Evidence boundary for complete, active-Release Goal document catalogs."""

from typing import Literal
from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import goal_catalog_evidence

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import DocumentCatalogPayloadV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.goal_continuation import GoalExecutionBatchV2
from app.domain.knowledge_base.business_date_review import DocumentTopicReviewV1
from app.domain.knowledge_base.snapshots import (
    AuthorizedDocumentIdentityV1,
    AuthorizedKnowledgeBaseCatalogSnapshot,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1


class GoalCatalogEvidenceDocumentV1(ContractModel):
    evidence_id: ContractId
    identity: AuthorizedDocumentIdentityV1
    subject_ids: tuple[ContractId, ...] = ()


class GoalCatalogEvidenceEntryV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    subject_ids: tuple[ContractId, ...] = ()
    outcome: Literal["ready", "empty", "uncovered"]
    documents: tuple[GoalCatalogEvidenceDocumentV1, ...] = Field(max_length=1_000)

    @model_validator(mode="after")
    def _closed(self):
        if (
            self.subject_ids != tuple(sorted(set(self.subject_ids)))
            or len({item.evidence_id for item in self.documents}) != len(self.documents)
            or any(not set(item.subject_ids) <= set(self.subject_ids) for item in self.documents)
            or self.outcome == "empty"
            and (self.subject_ids or self.documents)
            or self.outcome == "ready"
            and self.subject_ids
            and not set(self.subject_ids)
            <= {part for item in self.documents for part in item.subject_ids}
            or self.outcome == "uncovered"
            and not self.subject_ids
        ):
            raise ValueError("catalog Evidence coverage is inconsistent")
        return self


class GoalCatalogEvidenceBatchV1(ContractModel):
    schema_version: Literal["goal-catalog-evidence-batch.v1"] = "goal-catalog-evidence-batch.v1"
    request_id: ContractId
    actor_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    current_snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: tuple[GoalCatalogEvidenceEntryV1, ...] = Field(min_length=1, max_length=32)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalCatalogEvidenceBatchV1":
        payload = {"schema_version": "goal-catalog-evidence-batch.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _sealed(self):
        ids = tuple(item.goal_id for item in self.entries)
        if (
            len(ids) != len(set(ids))
            or tuple(item.ordinal for item in self.entries)
            != tuple(sorted(item.ordinal for item in self.entries))
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("catalog Evidence batch is not sealed")
        return self


CatalogFailureReason = Literal[
    "GOAL_CATALOG_EXECUTION_EMPTY",
    "GOAL_CATALOG_EXECUTION_FAILED",
    "GOAL_CATALOG_EXECUTION_TIMEOUT",
    "GOAL_CATALOG_EXECUTION_CANCELLED",
    "GOAL_CATALOG_DEPENDENCY_BLOCKED",
]


class GoalCatalogEvidenceEntryV2(GoalCatalogEvidenceEntryV1):
    outcome: Literal["ready", "empty", "uncovered", "failed", "blocked"]
    reason_code: CatalogFailureReason | None = None

    @model_validator(mode="after")
    def _terminal(self):
        terminal = self.outcome in {"failed", "blocked"}
        if (
            terminal != (self.reason_code is not None)
            or terminal
            and self.documents
            or (self.outcome == "blocked")
            != (self.reason_code == "GOAL_CATALOG_DEPENDENCY_BLOCKED")
        ):
            raise ValueError("catalog terminal Evidence must have no payload")
        return self


class GoalCatalogEvidenceBatchV2(GoalCatalogEvidenceBatchV1):
    schema_version: Literal["goal-catalog-evidence-batch.v2"] = "goal-catalog-evidence-batch.v2"
    entries: tuple[GoalCatalogEvidenceEntryV2, ...] = Field(min_length=1, max_length=32)

    @classmethod
    def build(cls, **values: object) -> "GoalCatalogEvidenceBatchV2":
        payload = {"schema_version": "goal-catalog-evidence-batch.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))


@observe_result("evidence.goal_catalog", goal_catalog_evidence)
def govern_goal_catalog(
    route: RoutePlanV3,
    grant: AuthorizedScopeGrantV3,
    batch: GoalExecutionBatchV1 | GoalExecutionBatchV2,
    scopes: tuple[GoalKnowledgeScopeV1, ...],
    current_snapshot: AuthorizedKnowledgeBaseCatalogSnapshot,
    current_identities: tuple[AuthorizedDocumentIdentityV1, ...],
    reviewed: dict[tuple[str, str], tuple[DocumentTopicReviewV1, str] | None],
    *,
    contract_version: Literal[1, 2] = 1,
) -> GoalCatalogEvidenceBatchV1 | GoalCatalogEvidenceBatchV2:
    """Confirm complete current identities and exact reviewed subject ownership."""
    route = type(route).model_validate(route.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    if type(batch) not in (
        {GoalExecutionBatchV1, GoalExecutionBatchV2}
        if contract_version == 2
        else {GoalExecutionBatchV1}
    ):
        raise ValueError("GOAL_CATALOG_BATCH_VERSION_UNSUPPORTED")
    batch = type(batch).model_validate(batch.model_dump(mode="json"))
    catalog_goals = tuple(
        goal
        for goal in route.goals
        if goal.goal_type == "knowledge.question_answer"
        and goal.output_intent == "document_catalog"
    )
    by_result = {
        item.goal_id: item for item in batch.results if item.capability_id == "knowledge_catalog"
    }
    if type(batch) is GoalExecutionBatchV2 and any(
        ref.goal_id in by_result for ref in batch.continuation_refs
    ):
        raise ValueError("GOAL_CATALOG_CURRENT_EXECUTION_REQUIRED")
    by_scope = {item.node_scope.node_id: item for item in scopes}
    current_refs = {ref.kb_id: ref for ref in current_snapshot.knowledge_bases}
    if (
        not catalog_goals
        or set(by_result) != {goal.goal_id for goal in catalog_goals}
        or batch.request_id != grant.request_id
        or batch.actor_id != grant.actor_id
        or batch.trace_id != grant.trace_id
        or batch.release_id != grant.release_id
        or batch.parent_grant_hash != grant.grant_hash
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or current_snapshot.scope_grant_hash != grant.grant_hash
        or current_snapshot.request_id != grant.request_id
        or not max(item.completed_at for item in by_result.values())
        <= current_snapshot.captured_at
        < min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
        or set(reviewed) != {(item.kb_id, item.document_id) for item in current_identities}
        or any(
            (
                item.kb_id not in current_refs
                or item.release_id != current_refs[item.kb_id].release_id
            )
            for item in current_identities
        )
        or any(item.status == "denied" for item in batch.results)
    ):
        raise ValueError("GOAL_CATALOG_EVIDENCE_LINEAGE_MISMATCH")
    if contract_version not in {1, 2}:
        raise ValueError("GOAL_CATALOG_CONTRACT_VERSION_UNSUPPORTED")
    entry_type = GoalCatalogEvidenceEntryV2 if contract_version == 2 else GoalCatalogEvidenceEntryV1
    entries = []
    for goal in catalog_goals:
        result = by_result[goal.goal_id]
        scope = by_scope.get(result.node_id)
        payload = result.typed_payload
        if (
            scope is None
            or scope.grant != grant
            or scope.node_scope.goal_id != goal.goal_id
            or scope.node_scope.requirement_id != goal.requirement_id
            or result.requirement_id != goal.requirement_id
            or not grant.issued_at
            <= result.started_at
            <= result.completed_at
            <= current_snapshot.captured_at
            or scope.node_scope.route_plan_hash != canonical_sha256(route)
            or scope.node_scope.content_hash != result.node_scope_hash
            or scope.node_scope.output_type != "document_catalog.v1"
            or result.tool_name != "knowledge_catalog"
            or any(current_refs.get(ref.kb_id) != ref for ref in scope.snapshot.knowledge_bases)
        ):
            raise ValueError("GOAL_CATALOG_EVIDENCE_SOURCE_MISMATCH")
        scope.require_current(current_snapshot.captured_at)
        if contract_version == 2 and result.status in {
            "empty",
            "failed",
            "timeout",
            "cancelled",
            "blocked",
        }:
            if payload is not None or result.source_versions:
                raise ValueError("GOAL_CATALOG_TERMINAL_PAYLOAD_FORBIDDEN")
            reason = {
                "empty": "GOAL_CATALOG_EXECUTION_EMPTY",
                "failed": "GOAL_CATALOG_EXECUTION_FAILED",
                "timeout": "GOAL_CATALOG_EXECUTION_TIMEOUT",
                "cancelled": "GOAL_CATALOG_EXECUTION_CANCELLED",
                "blocked": "GOAL_CATALOG_DEPENDENCY_BLOCKED",
            }[result.status]
            entries.append(
                GoalCatalogEvidenceEntryV2(
                    ordinal=goal.ordinal,
                    goal_id=goal.goal_id,
                    requirement_id=goal.requirement_id,
                    subject_ids=tuple(sorted(item.subject_id for item in goal.subjects)),
                    outcome="blocked" if result.status == "blocked" else "failed",
                    reason_code=reason,
                    documents=(),
                )
            )
            continue
        if (
            result.status != "ok"
            or not isinstance(payload, DocumentCatalogPayloadV1)
            or payload.snapshot_hash != scope.snapshot.snapshot_hash
            or result.source_versions
            != {f"kb:{ref.kb_id}": ref.ref_hash for ref in scope.snapshot.knowledge_bases}
        ):
            raise ValueError("GOAL_CATALOG_EVIDENCE_SOURCE_MISMATCH")
        source_docs = {source.kb_id: source.document_ids for source in scope.sources}
        expected = tuple(
            sorted(
                (
                    item
                    for item in current_identities
                    if item.kb_id in source_docs
                    and (not source_docs[item.kb_id] or item.document_id in source_docs[item.kb_id])
                ),
                key=lambda item: (item.kb_id, item.document_id),
            )
        )
        if tuple(item.identity for item in payload.items) != expected:
            raise ValueError("GOAL_CATALOG_EVIDENCE_NOT_COMPLETE")
        subjects = {item.subject_id: item.display_label for item in goal.subjects}
        documents = []
        for item in payload.items:
            identity = item.identity
            current_review = reviewed.get((identity.kb_id, identity.document_id))
            if (
                current_review is None
                and (item.reviewed_topics or item.topic_review_hash)
                or current_review is not None
                and (
                    (
                        current_review[0].document_id,
                        current_review[0].revision_id,
                        current_review[0].content_hash,
                    )
                    != (identity.document_id, identity.revision_id, identity.content_hash)
                    or (current_review[0].topics, current_review[1])
                    != (item.reviewed_topics, item.topic_review_hash)
                )
            ):
                raise ValueError("GOAL_CATALOG_TOPIC_REVIEW_MISMATCH")
            matched = tuple(
                sorted(
                    subject_id
                    for subject_id, label in subjects.items()
                    if label in item.reviewed_topics
                )
            )
            if subjects and not matched:
                continue
            evidence_id = (
                "goal-catalog-"
                + canonical_sha256(
                    (
                        batch.content_hash,
                        result.content_hash,
                        goal.goal_id,
                        identity.model_dump(mode="json"),
                        item.topic_review_hash,
                    )
                )[:24]
            )
            documents.append(
                GoalCatalogEvidenceDocumentV1(
                    evidence_id=evidence_id,
                    identity=identity,
                    subject_ids=matched,
                )
            )
        required = tuple(sorted(subjects))
        covered = {subject_id for item in documents for subject_id in item.subject_ids}
        outcome = (
            "uncovered"
            if required and not set(required) <= covered
            else "empty"
            if not documents
            else "ready"
        )
        entries.append(
            entry_type(
                ordinal=goal.ordinal,
                goal_id=goal.goal_id,
                requirement_id=goal.requirement_id,
                subject_ids=required,
                outcome=outcome,
                documents=tuple(documents),
            )
        )
    batch_type = GoalCatalogEvidenceBatchV2 if contract_version == 2 else GoalCatalogEvidenceBatchV1
    return batch_type.build(
        request_id=grant.request_id,
        actor_id=grant.actor_id,
        route_hash=canonical_sha256(route),
        grant_hash=grant.grant_hash,
        batch_hash=batch.content_hash,
        current_snapshot_hash=current_snapshot.snapshot_hash,
        entries=tuple(entries),
    )
