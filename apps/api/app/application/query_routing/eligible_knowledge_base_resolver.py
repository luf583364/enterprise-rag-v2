"""Resolve runnable KBs strictly inside one authorization ScopeGrant."""

from __future__ import annotations

from typing import Protocol

from app.application.orchestration.artifact_resolver import KnowledgeBaseSnapshotArtifactResolver
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotSource,
    validate_authorized_knowledge_base_snapshot_record,
)
from app.domain.knowledge_base.eligibility import (
    MAX_RETRIEVAL_TARGETS,
    EligibleKnowledgeBaseSet,
    KnowledgeBaseEligibilityExclusion,
    KnowledgeBaseEligibilityExclusionReason,
    KnowledgeBaseRetrievalTargets,
    readable_document_count,
)
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.knowledge_base.registry import (
    KnowledgeBase,
    KnowledgeBaseClassificationStatus,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


class EligibleKnowledgeBaseResolverError(ValueError):
    """Sanitized fail-closed error at the eligibility/target boundary."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class KnowledgeBaseEligibilityCatalog(Protocol):
    def get(self, kb_id: str) -> KnowledgeBase | None: ...


class EligibleKnowledgeBaseResolver:
    """Filter current readiness without broadening the immutable grant."""

    def __init__(
        self,
        *,
        knowledge_bases: KnowledgeBaseEligibilityCatalog,
        snapshot_source: AuthorizedKnowledgeBaseSnapshotSource,
        artifact_resolver: KnowledgeBaseSnapshotArtifactResolver,
    ) -> None:
        self._knowledge_bases = knowledge_bases
        self._snapshot_source = snapshot_source
        self._artifact_resolver = artifact_resolver

    def resolve(self, *, grant: AuthorizedScopeGrant) -> EligibleKnowledgeBaseSet:
        if grant.scope_outcome == "denied":
            raise EligibleKnowledgeBaseResolverError("KNOWLEDGE_BASE_ELIGIBILITY_SCOPE_DENIED")
        authorized_ids = tuple(sorted(set(grant.knowledge_base_ids)))
        eligible: list[str] = []
        exclusions: list[KnowledgeBaseEligibilityExclusion] = []
        for kb_id in authorized_ids:
            kb = self._knowledge_bases.get(kb_id)
            reason = _ordinary_exclusion(kb)
            if reason is not None:
                exclusions.append(_exclusion(kb_id, reason))
                continue
            assert kb is not None
            try:
                records = self._snapshot_source.read_authorized_release_records((kb_id,))
                if len(records) != 1 or records[0].knowledge_base.kb_id != kb_id:
                    raise EligibleKnowledgeBaseResolverError(
                        "KNOWLEDGE_BASE_ELIGIBILITY_BINDING_INVALID"
                    )
                snapshot_ref, _metadata = validate_authorized_knowledge_base_snapshot_record(
                    records[0]
                )
                excluded = snapshot_ref.excluded_document_ids
                if (excluded or records[0].content_version.manifest) and (
                    not set(excluded).isdisjoint(grant.document_ids)
                    if grant.document_ids
                    else not readable_document_count(records[0])
                ):
                    exclusions.append(_exclusion(kb_id, "RELEASE_CONTAINS_DELETED_DOCUMENTS"))
                    continue
            except KnowledgeBaseSnapshotError as exc:
                if exc.code == "KNOWLEDGE_BASE_SNAPSHOT_RELEASE_NOT_READY":
                    exclusions.append(_exclusion(kb_id, "RELEASE_NOT_READY"))
                    continue
                if exc.code == "KNOWLEDGE_BASE_LEGACY_RELEASE_MIX_FORBIDDEN":
                    exclusions.append(_exclusion(kb_id, "NO_ACTIVE_RELEASE"))
                    continue
                raise EligibleKnowledgeBaseResolverError(
                    "KNOWLEDGE_BASE_ELIGIBILITY_BINDING_INVALID"
                ) from exc
            except EligibleKnowledgeBaseResolverError:
                raise
            except Exception as exc:
                raise EligibleKnowledgeBaseResolverError(
                    "KNOWLEDGE_BASE_ELIGIBILITY_SOURCE_UNAVAILABLE"
                ) from exc

            try:
                self._artifact_resolver.resolve_knowledge_base_snapshot(snapshot_ref)
            except KnowledgeBaseSnapshotError as exc:
                if exc.code in {
                    "KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_UNAVAILABLE",
                    "KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_VERSION_MISSING",
                    "KNOWLEDGE_BASE_SNAPSHOT_CONTENT_VERSION_UNAVAILABLE",
                }:
                    exclusions.append(_exclusion(kb_id, "ARTIFACT_NOT_REOPENABLE"))
                    continue
                raise EligibleKnowledgeBaseResolverError(
                    "KNOWLEDGE_BASE_ELIGIBILITY_BINDING_INVALID"
                ) from exc
            except Exception as exc:
                raise EligibleKnowledgeBaseResolverError(
                    "KNOWLEDGE_BASE_ELIGIBILITY_ARTIFACT_UNAVAILABLE"
                ) from exc
            eligible.append(kb_id)

        return EligibleKnowledgeBaseSet(
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            knowledge_base_ids=tuple(eligible),
            exclusions=tuple(exclusions),
        )


def build_retrieval_targets(
    eligible_knowledge_base_ids: tuple[str, ...],
) -> KnowledgeBaseRetrievalTargets:
    normalized = tuple(sorted(set(eligible_knowledge_base_ids)))
    if len(normalized) > MAX_RETRIEVAL_TARGETS:
        raise EligibleKnowledgeBaseResolverError("KNOWLEDGE_BASE_RETRIEVAL_TARGET_LIMIT_EXCEEDED")
    return KnowledgeBaseRetrievalTargets(knowledge_base_ids=normalized)


def _ordinary_exclusion(
    kb: KnowledgeBase | None,
) -> KnowledgeBaseEligibilityExclusionReason | None:
    if kb is None:
        return "NOT_FOUND"
    if kb.classification_status is not KnowledgeBaseClassificationStatus.CONFIRMED:
        return "NOT_CONFIRMED"
    if kb.emergency_disabled:
        return "EMERGENCY"
    if kb.migration_state != "release_v1" or kb.active_release_id is None:
        return "NO_ACTIVE_RELEASE"
    return None


def _exclusion(
    kb_id: str,
    reason_code: KnowledgeBaseEligibilityExclusionReason,
) -> KnowledgeBaseEligibilityExclusion:
    return KnowledgeBaseEligibilityExclusion(kb_id=kb_id, reason_code=reason_code)
