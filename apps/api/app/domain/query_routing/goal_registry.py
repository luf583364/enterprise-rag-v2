"""Versioned semantic Goal registry for the Query Routing layer.

The registry describes user outcomes and their evidence/slot requirements. It
must never contain execution capabilities, provider settings, physical data
bindings, or customer-specific configuration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, TypeAlias

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.query_routing.hashing import canonical_sha256

GOAL_REGISTRY_SCHEMA_VERSION = "goal-registry.v1"

GoalDomain: TypeAlias = Literal["knowledge", "business", "conversation"]
DocumentAnswerPurpose: TypeAlias = Literal["document_content", "business_validity"]
GoalOutputIntent: TypeAlias = Literal[
    "answer",
    "list",
    "summary",
    "comparison",
    "export",
    "report",
    "document_catalog",
]
EvidenceKind: TypeAlias = Literal[
    "business_record",
    "governed_document",
    "temporary_attachment",
    "aggregate_metric",
    "comparison_baseline",
    "conversation_context",
    "public_web",
]


class GoalDefinition(BaseModel):
    """One governed atomic outcome definition, independent of execution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    goal_type: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$")
    domain: GoalDomain
    allowed_evidence_kinds: tuple[EvidenceKind, ...] = Field(
        default_factory=tuple,
        max_length=16,
    )
    required_evidence_kinds: tuple[EvidenceKind, ...] = Field(
        default_factory=tuple,
        max_length=16,
    )
    structured_file_evidence_kinds: tuple[EvidenceKind, ...] = Field(default_factory=tuple)
    blocking_slot_types: tuple[str, ...] = Field(default_factory=tuple, max_length=32)

    @model_validator(mode="after")
    def _validate_semantic_sets(self) -> "GoalDefinition":
        if len(self.allowed_evidence_kinds) != len(set(self.allowed_evidence_kinds)):
            raise ValueError("allowed evidence kinds must be unique")
        if len(self.required_evidence_kinds) != len(set(self.required_evidence_kinds)):
            raise ValueError("required evidence kinds must be unique")
        if not set(self.required_evidence_kinds).issubset(self.allowed_evidence_kinds):
            raise ValueError("required evidence kinds must be allowed")
        if self.structured_file_evidence_kinds and (
            self.goal_type != "business.order.lookup"
            or self.required_evidence_kinds != ("business_record",)
            or self.structured_file_evidence_kinds != ("governed_document",)
            or not set(self.structured_file_evidence_kinds).issubset(self.allowed_evidence_kinds)
        ):
            raise ValueError("structured file evidence requires the approved record source profile")
        if len(self.blocking_slot_types) != len(set(self.blocking_slot_types)):
            raise ValueError("blocking slot types must be unique")
        if any(not item.strip() for item in self.blocking_slot_types):
            raise ValueError("blocking slot types must be non-empty")
        return self

    def required_kinds_for_source(
        self, *, structured_file_lookup: bool
    ) -> tuple[EvidenceKind, ...]:
        if structured_file_lookup and self.structured_file_evidence_kinds:
            return self.structured_file_evidence_kinds
        return self.required_evidence_kinds


class GoalRegistry(BaseModel):
    """Immutable, fail-closed registry used by RoutePlan validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[GOAL_REGISTRY_SCHEMA_VERSION] = GOAL_REGISTRY_SCHEMA_VERSION
    registry_version: str = Field(min_length=1)
    goals: tuple[GoalDefinition, ...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def _goal_types_are_unique(self) -> "GoalRegistry":
        goal_types = [definition.goal_type for definition in self.goals]
        if len(goal_types) != len(set(goal_types)):
            raise ValueError("goal types must be unique")
        return self

    @property
    def registry_hash(self) -> str:
        """Content hash of governed registry fields, excluding this property."""

        return canonical_sha256(
            {
                "schema_version": self.schema_version,
                "registry_version": self.registry_version,
                "goals": [goal.model_dump(mode="json") for goal in self.goals],
            }
        )

    @classmethod
    def from_yaml(cls, path: Path | str) -> "GoalRegistry":
        registry_path = Path(path)
        if not registry_path.is_file():
            raise FileNotFoundError(f"goal registry not found: {registry_path}")
        payload = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("goal registry root must be a mapping")
        return cls.model_validate(payload)

    def require(self, goal_type: str) -> GoalDefinition:
        for definition in self.goals:
            if definition.goal_type == goal_type:
                return definition
        raise KeyError(f"unregistered goal type: {goal_type}")
