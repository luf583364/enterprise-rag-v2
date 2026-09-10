"""Versioned, server-owned retrieval targets for a knowledge Skill invocation."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.resource_selection import AUTO_MAX_SELECTED
from app.domain.knowledge_base.snapshots import AuthorizedKnowledgeBaseCatalogSnapshot
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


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
