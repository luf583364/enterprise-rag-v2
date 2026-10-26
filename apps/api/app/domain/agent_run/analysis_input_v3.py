"""Explicit multi-source Analysis input, sharing the original semantic gates."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2, _AnalysisInputPayloadV2
from app.domain.agent_run.evidence_v3 import (
    EVIDENCE_SUFFICIENCY_DECISION_V3_SCHEMA_VERSION,
    GOVERNED_EVIDENCE_BUNDLE_V3_SCHEMA_VERSION,
    EvidenceSufficiencyDecisionV3,
    GovernedEvidenceBundleV3,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256

ANALYSIS_INPUT_V3_SCHEMA_VERSION = "analysis-input.v3"


class _AnalysisInputPayloadV3(_AnalysisInputPayloadV2):
    evidence: GovernedEvidenceBundleV3
    sufficiency_decision: EvidenceSufficiencyDecisionV3

    @field_validator("evidence", "sufficiency_decision", mode="before")
    @classmethod
    def _revalidate_multi_source_instance(cls, value: object) -> object:
        if isinstance(value, (GovernedEvidenceBundleV3, EvidenceSufficiencyDecisionV3)):
            return value.model_dump(mode="python", round_trip=True)
        return value

    def _validate_artifact_refs(self) -> None:
        if self.directive_ref != self.directive.to_ref():
            raise ValueError("Analysis Directive ref must match the embedded V2 artifact")
        if (
            self.evidence_bundle_ref != self.evidence.to_ref()
            or self.evidence_bundle_ref.artifact_schema_version
            != GOVERNED_EVIDENCE_BUNDLE_V3_SCHEMA_VERSION
        ):
            raise ValueError("Evidence Bundle ref must match the embedded V3 artifact")
        decision = self.sufficiency_decision
        expected = VersionedArtifactRefV1(
            artifact_id=decision.decision_id,
            artifact_schema_version=EVIDENCE_SUFFICIENCY_DECISION_V3_SCHEMA_VERSION,
            revision=1,
            artifact_hash=decision.decision_hash,
        )
        if self.sufficiency_decision_ref != expected:
            raise ValueError("Sufficiency Decision ref must match the embedded V3 artifact")
        root = self.evidence.root_query_spec
        root.require_analysis_directive(self.directive)
        if self.evidence.source_manifest.directive_ref.ref_hash != self.directive_ref.ref_hash:
            raise ValueError("multi-source manifest must bind the original Directive")

    def _validate_scope_and_outcome(self) -> None:
        super()._validate_scope_and_outcome()
        if any(
            item.status not in {"covered", "limited"} for item in self.evidence.requirement_coverage
        ):
            raise ValueError("multi-source Analysis requires complete root Evidence coverage")

    def _validate_semantic_closure(self) -> None:
        super()._validate_semantic_closure()
        if any(
            item.candidate.subject_refs != self.directive.subject_refs
            for item in self.evidence.original_items
        ):
            raise ValueError(
                "original Evidence and alias subject bindings must match the Directive"
            )


class AnalysisInputV3(_AnalysisInputPayloadV3):
    schema_version: Literal[ANALYSIS_INPUT_V3_SCHEMA_VERSION] = ANALYSIS_INPUT_V3_SCHEMA_VERSION
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "AnalysisInputV3":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _AnalysisInputPayloadV3.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "AnalysisInputV3":
        if self.content_hash != canonical_sha256(
            self.model_dump(
                mode="json",
                exclude={"schema_version", "content_hash"},
            )
        ):
            raise ValueError("Analysis Input V3 content hash mismatch")
        self.evidence_data_as_of()
        return self

    @property
    def analysis_input_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.analysis_input_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )

    def evidence_data_as_of(self) -> datetime:
        envelopes = {
            item.to_ref(): item
            for batch in self.evidence.execution_batches
            for item in batch.results
        }
        watermarks = set()
        for item in self.evidence.original_items:
            envelope = envelopes.get(item.candidate.envelope_ref)
            if (
                envelope is None
                or envelope.freshness.status != "known"
                or envelope.freshness.data_as_of is None
            ):
                raise ValueError("Analysis Evidence requires a resolved known data_as_of")
            watermarks.add(envelope.freshness.data_as_of)
        if len(watermarks) != 1:
            raise ValueError("Analysis Evidence data_as_of values must be identical")
        return next(iter(watermarks))


AnalysisInput = Annotated[AnalysisInputV2 | AnalysisInputV3, Field(discriminator="schema_version")]


def revalidate_analysis_input(value: object) -> AnalysisInputV2 | AnalysisInputV3:
    """Keep version dispatch closed while rechecking model_copy and restored artifacts."""
    if isinstance(value, (AnalysisInputV2, AnalysisInputV3)):
        value = value.model_dump(mode="python", round_trip=True)
    if not isinstance(value, Mapping):
        raise ValueError("Analysis input requires a typed versioned artifact")
    version = value.get("schema_version")
    if version == "analysis-input.v2":
        return AnalysisInputV2.model_validate(value)
    if version == ANALYSIS_INPUT_V3_SCHEMA_VERSION:
        return AnalysisInputV3.model_validate(value)
    raise ValueError("unknown Analysis input schema")
