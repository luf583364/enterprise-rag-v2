"""Versioned finalization binding for resumable governed knowledge delivery."""

from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.goal_delivery import (
    GoalDeliveryProjectionV1,
    GoalDeliveryProjectionV2,
    GoalDeliveryProjectionV3,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1


class KnowledgeAgentFinalizationV1(ContractModel):
    schema_version: Literal["knowledge-agent-finalization.v1"] = (
        "knowledge-agent-finalization.v1"
    )
    supplement_batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_view_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    analysis_request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    delivery_request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    delivery_projection: GoalDeliveryProjectionV1 | GoalDeliveryProjectionV2 | GoalDeliveryProjectionV3 = Field(
        discriminator="schema_version",
    )
    knowledge_scopes: tuple[GoalKnowledgeScopeV1, ...] = Field(
        min_length=1,
        max_length=64,
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "KnowledgeAgentFinalizationV1":
        payload = {
            "schema_version": cls.model_fields["schema_version"].default,
            **values,
        }
        return cls(
            **payload,
            content_hash=canonical_sha256(
                cls.model_construct(**payload).model_dump(mode="json")
            ),
        )

    @model_validator(mode="after")
    def _closed(self) -> "KnowledgeAgentFinalizationV1":
        if (
            self.delivery_projection.delivery_request_hash
            != self.delivery_request_hash
            or self.content_hash
            != canonical_sha256(
                self.model_dump(mode="json", exclude={"content_hash"})
            )
        ):
            raise ValueError("Knowledge finalization binding is not closed")
        return self
