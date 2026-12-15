"""Early Delivery of a completed independent Goal; reuse its Evidence-owned citations."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.application.execution.execution_progress import current_section_observer
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.answer_view_model import CitationItemV2, FindingItemV1
from app.domain.agent_run.claims import VerifiedClaimV2
from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV1
from app.domain.agent_run.goal_analysis_result import GoalAnalysisResultV1
from app.domain.agent_run.verified_section import VerifiedSectionViewV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1


@dataclass(frozen=True)
class PendingGoalSection:
    source: GoalAnalysisRequestV1
    result: GoalAnalysisResultV1
    claim: VerifiedClaimV2
    scope: GoalKnowledgeScopeV1
    revalidate: Callable[..., None]

    @property
    def request_id(self) -> str:
        return self.source.request_id

    @property
    def trace_id(self) -> str:
        return self.source.trace_id

    def deliver(self) -> VerifiedSectionViewV1:
        source, scope = self.source, self.scope
        now = datetime.now(UTC)
        scope.require_current(now)
        if (
            scope.grant.authorization_revalidate_at is not None
            and now >= scope.grant.authorization_revalidate_at
        ):
            raise PermissionError("Goal authorization revalidation deadline reached")
        if (
            scope.grant.request_id,
            scope.grant.actor_id,
            scope.grant.release_id,
            scope.grant.grant_hash,
        ) != (
            source.request_id,
            source.actor_id,
            source.release_id,
            source.grant_hash,
        ) or scope.node_scope.goal_id != self.result.goal_id:
            raise PermissionError("Goal section grant binding mismatch")
        items = {
            item.evidence_id: item
            for item in source.evidence_view.items
            if item.goal_id == self.result.goal_id
        }
        selected = {item.kb_id: item for item in scope.sources}
        citations = []
        for ref in self.claim.evidence_refs:
            item = items.get(ref.evidence_id)
            if item is None or (item.evidence_hash, item.requirement_id) != (
                ref.evidence_hash,
                ref.requirement_id,
            ):
                raise ValueError("Goal section Evidence mismatch")
            lineage = item.content.knowledge_base_lineage
            if lineage is None or lineage.kb_id not in selected:
                raise PermissionError("Goal section source is outside selected scope")
            binding = selected[lineage.kb_id]
            if binding.document_ids and lineage.document_id not in binding.document_ids:
                raise PermissionError("Goal section document is outside selected scope")
            citations.append(CitationItemV2.model_validate(item.citation.model_dump()))
        revalidate_goal_knowledge_scope(scope, self.revalidate, stage="delivery")
        identity = canonical_sha256(
            {"request": source.content_hash, "claim": self.claim.model_dump(mode="json")}
        )
        return VerifiedSectionViewV1(
            section_id=f"verified-section-{identity[:24]}",
            analysis_input_ref=ArtifactRef(
                artifact_id=f"goal-analysis-{source.content_hash[:24]}",
                revision=1,
                artifact_hash=source.content_hash,
            ),
            finding=FindingItemV1(
                finding_id=f"section-finding-{identity[:24]}",
                claim_id=self.claim.claim_id,
                statement_kind="fact",
                text=self.claim.text,
                evidence_ids=tuple(item.evidence_id for item in citations),
                citation_ids=tuple(item.citation_id for item in citations),
            ),
            citations=tuple(citations),
        )


def goal_verified_section_consumer(
    source: GoalAnalysisRequestV1,
    scopes: Sequence[GoalKnowledgeScopeV1],
    revalidate_access: Callable[..., None] | None,
) -> Callable[[GoalAnalysisResultV1], None] | None:
    observer = current_section_observer(source.request_id)
    if observer is None or revalidate_access is None:
        return None
    by_goal = {scope.node_scope.goal_id: scope for scope in scopes}

    def consume(result: GoalAnalysisResultV1) -> None:
        # Whole-Goal coverage and dependencies retain their existing acceptance gate.
        if (
            result.outcome != "verified"
            or result.depends_on_goal_ids
            or result.limitation_codes
            or result.output_intent in {"summary", "comparison"}
            or result.goal_id not in by_goal
        ):
            return
        for claim in result.verified_claims:
            if claim.statement_kind == "fact" and not claim.text.startswith("{"):
                observer.add_section(
                    PendingGoalSection(
                        source, result, claim, by_goal[result.goal_id], revalidate_access
                    )
                )

    return consume


def revalidate_goal_knowledge_scope(
    scope: GoalKnowledgeScopeV1,
    revalidate: Callable[..., None] | None,
    *,
    stage: str,
) -> None:
    if revalidate is None:
        return
    revalidate(
        stage=stage,
        scope_grant=scope.grant,
        auth_session_id=scope.auth_session_id,
        identity_version=scope.identity_version,
        snapshot_refs=scope.snapshot.knowledge_bases,
        source_bindings=tuple(
            sorted(
                (KnowledgeBaseSourceBinding(**item.model_dump()) for item in scope.sources),
                key=lambda item: (item.source_id, item.kb_id, item.document_ids),
            )
        ),
    )
