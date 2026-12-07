"""Analysis-owned request coverage; verdicts over the existing plan, never a new plan."""
import re
from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.analysis_directive import AnalysisDirective


ATTACHMENT_REQUEST_COVERAGE_VERSION = 'attachment-request-coverage.v1'


def request_coverage_units(directive: AnalysisDirective) -> tuple[tuple[str, str], ...]:
    # Lossless query clauses are review coordinates, not inferred task categories.
    query = directive.resolved_query
    ends = [match.end() for match in re.finditer(r'[，,。；;\n]+', query)]
    if not ends or ends[-1] != len(query):
        ends.append(len(query))
    starts = [0, *ends[:-1]]
    units = [(f'R{index}', query[start:end]) for index, (start, end) in enumerate(zip(starts, ends), 1)
             if query[start:end].strip()]
    for index, requirement in enumerate(directive.dimension_requirements, 1):
        if requirement.required:
            units.extend((f'D{index}.{number}', dimension)
                         for number, dimension in enumerate(requirement.dimension_ids, 1))
    return tuple(units)


class AttachmentRequirementGapV1(ContractModel):
    requirement_id: ContractId
    requirement: NonEmptyStr
    reason: NonEmptyStr
    candidate_claim_ids: tuple[ContractId, ...] = ()


class AttachmentRequirementCoverageV1(ContractModel):
    requirement_id: ContractId
    requirement: NonEmptyStr
    status: Literal['answered', 'uncertain', 'unfulfilled', 'context']
    claim_ids: tuple[ContractId, ...] = ()
    explanation: NonEmptyStr | None = None

    @model_validator(mode='after')
    def _closed(self):
        if len(set(self.claim_ids)) != len(self.claim_ids):
            raise ValueError('coverage claim references must be unique')
        if self.status in {'answered', 'uncertain'} and not self.claim_ids:
            raise ValueError('answered or uncertain requirements need substantive candidate content')
        if self.status != 'answered' and self.explanation is None:
            raise ValueError('uncertainty, missing content and context need a specific explanation')
        if self.status == 'context' and self.claim_ids:
            raise ValueError('context-only text cannot assert delivery coverage')
        return self


class AttachmentRequestCoverageV1(ContractModel):
    schema_version: Literal['attachment-request-coverage.v1'] = ATTACHMENT_REQUEST_COVERAGE_VERSION
    analysis_input_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    candidate_set_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    items: tuple[AttachmentRequirementCoverageV1, ...] = ()
    failure_code: NonEmptyStr | None = None

    @model_validator(mode='after')
    def _closed(self):
        if bool(self.items) == bool(self.failure_code):
            raise ValueError('coverage requires either a complete review or an explicit technical failure')
        if len({item.requirement_id for item in self.items}) != len(self.items):
            raise ValueError('each request unit needs one coverage decision')
        return self

    def missing(self, available_claim_ids: set[str]) -> tuple[AttachmentRequirementGapV1, ...]:
        gaps = []
        for item in self.items:
            if item.status == 'context':
                continue
            lost = not set(item.claim_ids) <= available_claim_ids
            if item.status == 'unfulfilled' or lost:
                gaps.append(AttachmentRequirementGapV1(
                    requirement_id=item.requirement_id, requirement=item.requirement,
                    reason=(item.explanation if item.status == 'unfulfilled' else
                            '支撑该要求的内容未全部通过核验或未进入交付，需要补齐或说明有依据的未知。'),
                    candidate_claim_ids=item.claim_ids))
        return tuple(gaps)

    def limitations(self, available_claim_ids: set[str]) -> tuple[str, ...]:
        if self.failure_code:
            return ('ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE',)
        gaps = self.missing(available_claim_ids)
        return (('ATTACHMENT_REQUEST_COVERAGE_INCOMPLETE',
                 *(f'未完成请求“{gap.requirement}”：{gap.reason}' for gap in gaps)) if gaps else ())
