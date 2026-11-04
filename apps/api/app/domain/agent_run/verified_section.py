"""Opt-in Analysis -> Delivery section boundary; never a completed answer."""

from collections.abc import Callable
from typing import Literal, Protocol

from pydantic import Field, model_validator

from app.domain.agent_run.claims import VerifiedClaimV2
from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.answer_view_model import CitationItemV2, FindingItemV1
from app.domain.query_routing.query_envelope import ContractId, ContractModel


class VerifiedAnalysisSectionV1(ContractModel):
    schema_version: Literal["verified-analysis-section.v1"] = "verified-analysis-section.v1"
    analysis_input_ref: ArtifactRef
    claim: VerifiedClaimV2


VerifiedSectionConsumer = Callable[[VerifiedAnalysisSectionV1], None]
VerifiedSectionConsumerFactory = Callable[[AnalysisInputV1], VerifiedSectionConsumer | None]


class VerifiedSectionViewV1(ContractModel):
    schema_version: Literal["verified-section-view.v1"] = "verified-section-view.v1"
    section_id: ContractId
    analysis_input_ref: ArtifactRef
    finding: FindingItemV1
    citations: tuple[CitationItemV2, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _closed(self):
        if self.finding.statement_kind != "fact":
            raise ValueError("independent section delivery requires a factual claim")
        if (
            len({item.citation_id for item in self.citations}) != len(self.citations)
            or {item.citation_id for item in self.citations} != set(self.finding.citation_ids)
            or {item.evidence_id for item in self.citations} != set(self.finding.evidence_ids)
        ):
            raise ValueError("section citation closure mismatch")
        return self


class PendingSectionDelivery(Protocol):
    @property
    def request_id(self) -> str: ...

    @property
    def trace_id(self) -> str: ...

    def deliver(self) -> VerifiedSectionViewV1: ...
