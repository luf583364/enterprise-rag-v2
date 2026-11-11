"""Versioned, server-owned retrieval targets for a knowledge Skill invocation."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.resource_selection import AUTO_MAX_SELECTED
from app.domain.knowledge_base.snapshots import AuthorizedKnowledgeBaseCatalogSnapshot
from app.domain.knowledge_base.eligibility import MAX_RETRIEVAL_TARGETS
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.agent_run.goal_execution_plan import GoalNodeScopeBindingV1


class KnowledgeSkillSourceV1(ContractModel):
    source_id: ContractId
    kb_id: ContractId
    document_ids: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _documents_are_unique(self):
        if self.document_ids != tuple(sorted(set(self.document_ids))):
            raise ValueError("knowledge Skill document scope must be sorted and unique")
        return self


class KnowledgeSkillScopeV1(ContractModel):
    """Selection is a subset of the original grant, never a replacement grant."""

    schema_version: Literal["knowledge-skill-scope.v1"] = "knowledge-skill-scope.v1"
    grant: AuthorizedScopeGrant
    snapshot: AuthorizedKnowledgeBaseCatalogSnapshot
    # Routing order is retained for deterministic rank-fusion tie breaks.
    sources: tuple[KnowledgeSkillSourceV1, ...] = Field(min_length=1, max_length=AUTO_MAX_SELECTED)
    auth_session_id: ContractId
    identity_version: ContractId

    @model_validator(mode="after")
    def _scope_is_closed(self):
        grant, snapshot = self.grant, self.snapshot
        if (
            snapshot.request_id != grant.request_id
            or snapshot.trace_id != grant.trace_id
            or snapshot.scope_grant_id != grant.grant_id
            or snapshot.scope_grant_hash != grant.grant_hash
        ):
            raise ValueError("knowledge Skill snapshot/grant mismatch")
        kb_ids = tuple(source.kb_id for source in self.sources)
        if len(kb_ids) != len(set(kb_ids)):
            raise ValueError("knowledge Skill targets must be unique")
        snapshot_ids = {ref.kb_id for ref in snapshot.knowledge_bases}
        if not set(kb_ids) <= snapshot_ids & set(grant.knowledge_base_ids):
            raise ValueError("knowledge Skill target is outside snapshot/grant")
        for source in self.sources:
            if source.source_id not in grant.authorized_source_ids:
                raise ValueError("knowledge Skill source is not authorized")
            if grant.document_ids and not set(source.document_ids) <= set(grant.document_ids):
                raise ValueError("knowledge Skill document scope is not authorized")
        return self

    def require_current(self, now: datetime) -> None:
        if not (
            self.grant.issued_at <= now < self.grant.expires_at
            and self.snapshot.captured_at <= now < self.snapshot.expires_at
        ):
            raise ValueError("knowledge Skill scope/snapshot expired")


class GoalKnowledgeScopeV1(KnowledgeSkillScopeV1):
    """Original v3 authorization plus exact node subset; never a new Grant."""

    schema_version: Literal["goal-knowledge-scope.v1"] = "goal-knowledge-scope.v1"
    grant: AuthorizedScopeGrantV3
    sources: tuple[KnowledgeSkillSourceV1, ...] = Field(
        min_length=1, max_length=MAX_RETRIEVAL_TARGETS
    )
    node_scope: GoalNodeScopeBindingV1

    @model_validator(mode="after")
    def _exact_goal_scope(self):
        node, grant = self.node_scope, self.grant
        goal = next((item for item in grant.goal_grants if item.goal_id == node.goal_id), None)
        if (
            goal is None
            or node.goal_grant != goal
            or (
                node.parent_grant_hash != grant.grant_hash
                or node.parent_grant_id != grant.grant_id
                or node.request_id != grant.request_id
                or node.actor_id != grant.actor_id
                or node.release_id != grant.release_id
                or goal.attachment_refs
                or set(goal.knowledge_base_ids) != {source.kb_id for source in self.sources}
                or set(goal.authorized_source_ids) != {source.source_id for source in self.sources}
                or (
                    goal.document_ids
                    and set(goal.document_ids)
                    != {doc for source in self.sources for doc in source.document_ids}
                )
                or set(goal.knowledge_base_ids)
                != {ref.kb_id for ref in self.snapshot.knowledge_bases}
                or not set(goal.row_policy_refs) <= set(grant.row_policy_refs)
                or not set(goal.field_policy_refs) <= set(grant.field_policy_refs)
            )
        ):
            raise ValueError("Goal retrieval scope mismatch")
        if (proof := grant.document_scope_derivation) is not None and goal.document_ids:
            expected = {
                (pair.source_id, pair.identity.kb_id, pair.identity.document_id)
                for pair in proof.pairs
                if pair.goal_id == goal.goal_id
            }
            actual = {
                (source.source_id, source.kb_id, doc)
                for source in self.sources
                for doc in source.document_ids
            }
            if actual != expected:
                raise ValueError("Goal document derivation source pair mismatch")
        return self

    def require_current(self, now: datetime) -> None:
        super().require_current(now)
        if now >= self.node_scope.expires_at:
            raise ValueError("Goal retrieval scope expired")
