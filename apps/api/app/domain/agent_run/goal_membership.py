"""Shared, data-only proof of an actual knowledge membership-verifier success."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel


class GoalMembershipReceiptV1(ContractModel):
    schema_version: Literal["goal-membership-receipt.v1"] = "goal-membership-receipt.v1"
    verifier_version: Literal["knowledge-base-evidence-membership.v1"] = (
        "knowledge-base-evidence-membership.v1"
    )
    node_id: ContractId
    result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    lineages_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    verified_at: datetime

    @model_validator(mode="after")
    def _aware(self):
        if self.verified_at.tzinfo is None or self.verified_at.utcoffset() is None:
            raise ValueError("membership verification time must be aware")
        return self
