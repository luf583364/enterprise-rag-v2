"""Registered read-only recovery policy; never a model-issued execution grant."""

from typing import Literal

from pydantic import Field, field_validator

from app.domain.query_routing.query_envelope import ContractModel


class GoalRecoveryPolicyV1(ContractModel):
    schema_version: Literal["goal-recovery-policy.v1"] = "goal-recovery-policy.v1"
    operation: Literal["read_only"] = "read_only"
    max_attempts: Literal[2] = 2
    retryable_error_codes: tuple[str, ...] = Field(min_length=1, max_length=16)

    @field_validator("retryable_error_codes")
    @classmethod
    def transient_errors_only(cls, codes):
        if len(codes) != len(set(codes)) or any(
            not code
            or not code.isascii()
            or not code.replace("_", "").isalnum()
            or any(
                word in code.upper()
                for word in ("DENIED", "AUTH", "PERMISSION", "SCOPE", "INVALID", "AMBIGUOUS")
            )
            for code in codes
        ):
            raise ValueError("recovery cannot retry a policy, identity or validation failure")
        return codes

    def permits(self, result, attempts):
        return (
            result.status in {"failed", "timeout"}
            and attempts < self.max_attempts
            and result.error_code in self.retryable_error_codes
        )
