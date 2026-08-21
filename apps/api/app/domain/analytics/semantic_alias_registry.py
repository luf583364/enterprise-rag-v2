"""Controlled aliases for the existing analytics semantic registries.

Aliases never choose between multiple business meanings.  Ambiguous Chinese
terms return a typed clarification result so Query Routing can ask the owner or
caller to select one canonical metric or dimension.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr

SEMANTIC_ALIAS_RESOLUTION_V1 = "semantic-alias-resolution.v1"

AliasKind = Literal["metric", "dimension"]
AliasResolutionStatus = Literal["resolved", "clarification_required", "not_found"]


class SemanticAliasResolutionV1(ContractModel):
    schema_version: Literal[SEMANTIC_ALIAS_RESOLUTION_V1] = SEMANTIC_ALIAS_RESOLUTION_V1
    alias_kind: AliasKind
    normalized_alias: NonEmptyStr
    status: AliasResolutionStatus
    resolved_id: NonEmptyStr | None = None
    candidate_ids: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    reason_code: NonEmptyStr

    @model_validator(mode="after")
    def _shape_matches_status(self) -> "SemanticAliasResolutionV1":
        if len(self.candidate_ids) != len(set(self.candidate_ids)):
            raise ValueError("alias candidates must be unique")
        if self.status == "resolved":
            if self.resolved_id is None or self.candidate_ids != (self.resolved_id,):
                raise ValueError("resolved alias requires exactly its resolved candidate")
        elif self.status == "clarification_required":
            if self.resolved_id is not None or len(self.candidate_ids) < 2:
                raise ValueError("ambiguous alias requires multiple candidates and no selection")
        elif self.resolved_id is not None or self.candidate_ids:
            raise ValueError("unknown alias cannot carry candidates or a selection")
        return self


def resolve_controlled_alias(
    alias: str,
    *,
    alias_kind: AliasKind,
    aliases: dict[str, tuple[str, ...]],
) -> SemanticAliasResolutionV1:
    """Resolve one registry-owned alias without guessing across meanings."""

    normalized = " ".join(alias.strip().casefold().split())
    if not normalized:
        raise ValueError("semantic alias must not be empty")
    candidates = aliases.get(normalized, ())
    if not candidates:
        return SemanticAliasResolutionV1(
            alias_kind=alias_kind,
            normalized_alias=normalized,
            status="not_found",
            reason_code="SEMANTIC_ALIAS_NOT_FOUND",
        )
    if len(candidates) > 1:
        return SemanticAliasResolutionV1(
            alias_kind=alias_kind,
            normalized_alias=normalized,
            status="clarification_required",
            candidate_ids=candidates,
            reason_code="SEMANTIC_ALIAS_AMBIGUOUS",
        )
    return SemanticAliasResolutionV1(
        alias_kind=alias_kind,
        normalized_alias=normalized,
        status="resolved",
        resolved_id=candidates[0],
        candidate_ids=candidates,
        reason_code="SEMANTIC_ALIAS_RESOLVED",
    )


__all__ = [
    "SEMANTIC_ALIAS_RESOLUTION_V1",
    "SemanticAliasResolutionV1",
    "resolve_controlled_alias",
]
