"""Versioned, fail-closed authorization, source and entity registry for AgentRun."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.policy import AuthorizationContext
from app.domain.agent_run.resolver import EntityReference, SourceBindingReference


class RolePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    capabilities: set[str] = Field(default_factory=set)
    data_policy: dict[str, bool] = Field(default_factory=dict)


class SourceRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: str
    source_type: Literal["knowledge", "analytics"]
    status: Literal["draft", "enabled", "disabled"]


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
                if source.source_type == "analytics" and source.status == "enabled"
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
            matches = [
                entity
                for entity in self.entities
                if _normalize(mention)
                in {
                    _normalize(entity.canonical_name),
                    *(_normalize(item) for item in entity.aliases),
                }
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
