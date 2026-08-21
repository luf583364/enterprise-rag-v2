"""Neutral versioned semantic-definition references for governed analytics.

These value objects are shared by semantic definitions, Query Routing, and
Execution planning.  They identify logical registry definitions only; physical
tables, columns, SQL, providers, and connectors are intentionally absent.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AliasChoices, Field, StringConstraints

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1

SEMANTIC_DEFINITION_ARTIFACT_SCHEMA_VERSION = "analytics-semantic-definition.v1"

SemanticId = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]
DefinitionVersion = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=64,
        pattern=r"^[a-z0-9][a-z0-9._-]*$",
    ),
]


class _SemanticRef(ContractModel):
    definition_version: DefinitionVersion

    @property
    def ref_hash(self) -> str:
        """Fingerprint the exact semantic identifier and definition version."""

        return canonical_sha256(self)


class MetricRefV2(_SemanticRef):
    metric_id: SemanticId


class DimensionRefV2(_SemanticRef):
    dimension_id: SemanticId


class TimeRoleRefV2(_SemanticRef):
    time_role_id: SemanticId


class StatusPolicyRefV1(_SemanticRef):
    status_policy_id: SemanticId = Field(
        validation_alias=AliasChoices("status_policy_id", "filter_policy_id")
    )

    @property
    def filter_policy_id(self) -> str:
        """Compatibility accessor while Routing adopts status-policy naming."""

        return self.status_policy_id


class SemanticDefinitionArtifactRefV1(VersionedArtifactRefV1):
    """Content-addressed identity for one resolved semantic definition."""

    artifact_schema_version: Literal[SEMANTIC_DEFINITION_ARTIFACT_SCHEMA_VERSION] = (
        SEMANTIC_DEFINITION_ARTIFACT_SCHEMA_VERSION
    )
    definition_kind: Literal["metric", "dimension", "time_role", "status_policy"]
    semantic_id: SemanticId
    definition_version: DefinitionVersion


# Import compatibility without parallel contracts: every legacy name below is
# the exact same class object as its neutral shared reference.
MetricDefinitionRefV2 = MetricRefV2
DimensionDefinitionRefV2 = DimensionRefV2
StatusPolicyDefinitionRefV1 = StatusPolicyRefV1
FilterPolicyRefV2 = StatusPolicyRefV1


__all__ = [
    "DefinitionVersion",
    "DimensionDefinitionRefV2",
    "DimensionRefV2",
    "FilterPolicyRefV2",
    "MetricDefinitionRefV2",
    "MetricRefV2",
    "SEMANTIC_DEFINITION_ARTIFACT_SCHEMA_VERSION",
    "SemanticDefinitionArtifactRefV1",
    "SemanticId",
    "StatusPolicyDefinitionRefV1",
    "StatusPolicyRefV1",
    "TimeRoleRefV2",
]
