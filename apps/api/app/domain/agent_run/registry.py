"""Versioned, fail-closed authorization, source and entity registry for AgentRun."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.domain.agent_run.policy import AuthorizationContext
from app.domain.agent_run.resolver import EntityReference, SourceBindingReference


class RolePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    capabilities: set[str] = Field(default_factory=set)
    data_policy: dict[str, bool] = Field(default_factory=dict)
    row_policy_refs: frozenset[str] = Field(default_factory=frozenset)
    field_policy_refs: frozenset[str] = Field(default_factory=frozenset)

    @field_serializer("capabilities", "row_policy_refs", "field_policy_refs", when_used="json")
    def serialize_policy_set(self, value: set[str] | frozenset[str]) -> list[str]:
        return sorted(value)


class SourceRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: str
    # The stable source_id remains the contract key.  This label is the
    # administrator-facing name used by source-aware management screens.
    display_name: str = ""
    source_type: Literal["knowledge", "analytics", "public_web"]
    status: Literal["draft", "enabled", "disabled"]
    knowledge_base_ids: frozenset[str] = Field(default_factory=frozenset)
    document_ids: frozenset[str] = Field(default_factory=frozenset)
    attachment_refs: frozenset[str] = Field(default_factory=frozenset)
    # Explicit execution capabilities.  Empty keeps compatibility with the
    # legacy registry and is projected from source_type by ``capability_ids``.
    capabilities: frozenset[
        Literal[
            "knowledge_text_search",
            "structured_file_lookup",
            "governed_database_lookup",
            "aggregate_query",
            "web_search",
            "external_news_public_read",
        ]
    ] = Field(default_factory=frozenset)
    # Server-only authorization provenance. It participates in the immutable
    # source-binding hash but is never projected to public chat/SSE contracts.
    authorization_fingerprint: str | None = None

    @field_serializer(
        "knowledge_base_ids", "document_ids", "attachment_refs", "capabilities", when_used="json"
    )
    def serialize_source_set(self, value: frozenset[str]) -> list[str]:
        # A deepcopy or process restart may change set iteration order without
        # changing authority. Version fingerprints must preserve that equality.
        return sorted(value)

    def capability_ids(self) -> frozenset[str]:
        """Return the non-overridable capabilities of this source binding."""

        if self.capabilities:
            return self.capabilities
        if self.source_type == "knowledge":
            return frozenset({"knowledge_text_search"})
        if self.source_type == "public_web":
            return frozenset({"web_search"})
        return frozenset({"governed_database_lookup", "aggregate_query"})


class EntityRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str
    entity_type: str
    canonical_name: str
    aliases: list[str] = Field(default_factory=list)
    source_ids: dict[str, str] = Field(default_factory=dict)
    status: Literal["draft", "enabled", "disabled"]


class AgentRunRegistry(BaseModel):
    """The only registry accepted by the new policy and deterministic resolver."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    roles: dict[str, RolePolicy] = Field(default_factory=dict)
    sources: list[SourceRegistration] = Field(default_factory=list)
    entities: list[EntityRegistration] = Field(default_factory=list)

    @classmethod
    def from_yaml(cls, path: Path | str | None) -> "AgentRunRegistry":
        if path is None or not str(path).strip() or not Path(path).exists():
            return cls()
        payload = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls.model_validate(payload)

    def authorization_for(self, role: str) -> AuthorizationContext:
        policy = self.roles.get(role)
        return AuthorizationContext(
            role=role,
            allowed_capabilities=set(policy.capabilities) if policy else set(),
        )

    def role_policy(self, role: str) -> RolePolicy | None:
        return self.roles.get(role)

    def enabled_sources(self, source_type: Literal["knowledge", "analytics", "public_web"]):
        return tuple(
            source
            for source in self.sources
            if source.source_type == source_type and source.status == "enabled"
        )

    def enabled_source(self, source_id: str) -> SourceRegistration | None:
        return next(
            (
                source
                for source in self.sources
                if source.source_id == source_id and source.status == "enabled"
            ),
            None,
        )

    def capability_ids_for(self, source_binding_id: str) -> frozenset[str] | None:
        """Return one enabled source binding's server-owned capability set.

        This is a read-only projection used by the fixed E0 plan compiler.  It
        never selects a source or widens a request's authorized scope.
        """

        source = self.enabled_source(source_binding_id)
        return source.capability_ids() if source is not None else None

    def entity_is_bound_to_source(self, entity_id: str, source_id: str) -> bool:
        return any(
            entity.entity_id == entity_id
            and entity.status == "enabled"
            and source_id in entity.source_ids
            for entity in self.entities
        )

    def knowledge_source_id(self) -> str | None:
        return next(
            (
                source.source_id
                for source in self.sources
                if source.source_type == "knowledge" and source.status == "enabled"
            ),
            None,
        )

    def analytics_binding(self, workspace: str) -> SourceBindingReference | None:
        if workspace not in {"business", "hybrid"}:
            return None
        source = next(
            (
                source
                for source in self.sources
                if source.source_type == "analytics"
                and source.status == "enabled"
                and "aggregate_query" in source.capability_ids()
            ),
            None,
        )
        return (
            SourceBindingReference(binding_id=source.source_id, status="enabled")
            if source
            else None
        )

    def enabled_source_ids(self) -> set[str]:
        return {source.source_id for source in self.sources if source.status == "enabled"}

    def resolve(self, mentions: list[str]) -> list[EntityReference]:
        resolved: list[EntityReference] = []
        for mention in mentions:
            normalized_mention = _normalize(mention)
            matches = [
                entity
                for entity in self.entities
                if any(
                    alias == normalized_mention or (len(alias) >= 2 and alias in normalized_mention)
                    for alias in {
                        _normalize(entity.canonical_name),
                        *(_normalize(item) for item in entity.aliases),
                    }
                )
            ]
            if len(matches) != 1 or matches[0].status != "enabled":
                continue
            entity = matches[0]
            resolved.append(
                EntityReference(
                    entity_id=entity.entity_id,
                    display_name=entity.canonical_name,
                    entity_type=entity.entity_type,
                )
            )
        return list({item.entity_id: item for item in resolved}.values())


def _normalize(value: str) -> str:
    return "".join(str(value or "").strip().lower().split())
