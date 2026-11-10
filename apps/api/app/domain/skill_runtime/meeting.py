"""Owner-reviewed structured_meeting.v1; candidates never imply verification."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Text = Annotated[str, Field(min_length=1, max_length=32000)]
Verdict = Literal["entailed", "contradicted", "unknown"]


class MeetingSpanV1(ContractModel):
    source_id: ContractId
    text_sha256: Digest
    locator: Text
    quote: Text
    start: int = Field(strict=True, ge=0)
    end: int = Field(strict=True, gt=0)

    @model_validator(mode="after")
    def bounds(self):
        if not self.start < self.end <= len(self.quote):
            raise ValueError("MEETING_SPAN_INVALID")
        return self


class MeetingCheckedScopeV1(ContractModel):
    source_id: ContractId
    text_sha256: Digest
    first_line: int = Field(strict=True, ge=1)
    last_line: int = Field(strict=True, ge=1)

    @model_validator(mode="after")
    def bounds(self):
        if self.last_line < self.first_line:
            raise ValueError("MEETING_SCOPE_INVALID")
        return self


class MeetingFieldV1(ContractModel):
    value: Text
    spans: tuple[MeetingSpanV1, ...] = Field(min_length=1, max_length=16)


class MeetingTaskV1(MeetingFieldV1):
    mode: Literal["exact_extract", "grounded_rephrase"]


class MeetingNullableFieldV1(ContractModel):
    value: MeetingFieldV1 | None
    reason: Literal["not_stated", "ambiguous", "explicitly_undetermined"] | None
    checked_scope: tuple[MeetingCheckedScopeV1, ...] = Field(min_length=1, max_length=16)
    reason_spans: tuple[MeetingSpanV1, ...] = Field(default=(), max_length=16)

    @model_validator(mode="after")
    def unknown_is_explicit(self):
        if (self.value is None) != (self.reason is not None):
            raise ValueError("MEETING_NULL_REASON_INVALID")
        if self.reason in {"ambiguous", "explicitly_undetermined"} and not self.reason_spans:
            raise ValueError("MEETING_NULL_SUPPORT_REQUIRED")
        return self


class MeetingKindV1(MeetingFieldV1):
    value: Literal["discussion", "proposal", "decision", "action"]


class MeetingDecisionV1(MeetingFieldV1):
    value: Literal["proposed", "decided", "not_decided", "unknown"]


class MeetingItemV1(ContractModel):
    item_id: ContractId
    task: MeetingTaskV1
    owner: MeetingNullableFieldV1
    deadline: MeetingNullableFieldV1
    kind: MeetingKindV1
    decision_state: MeetingDecisionV1


class MeetingCandidateV1(ContractModel):
    schema_version: Literal["structured_meeting.v1"] = "structured_meeting.v1"
    outcome: Literal["items", "no_items"]
    checked_scope: tuple[MeetingCheckedScopeV1, ...] = Field(min_length=1, max_length=16)
    items: tuple[MeetingItemV1, ...] = Field(default=(), max_length=200)

    @model_validator(mode="after")
    def items_are_explicit(self):
        if bool(self.items) != (self.outcome == "items"):
            raise ValueError("MEETING_NO_ITEMS_INVALID")
        if len({i.item_id for i in self.items}) != len(self.items):
            raise ValueError("MEETING_DUPLICATE_ITEM")
        return self


class MeetingFieldVerdictsV1(ContractModel):
    task: Verdict
    owner: Verdict
    deadline: Verdict
    kind: Verdict
    decision_state: Verdict


class MeetingItemCheckV1(ContractModel):
    item_id: ContractId
    fields: MeetingFieldVerdictsV1


class MeetingSemanticCheckV1(ContractModel):
    """Created only by the controlled verifier, never accepted from Agent sidecars."""

    schema_version: Literal["meeting-semantic-check.v1"] = "meeting-semantic-check.v1"
    candidate_sha256: Digest
    source_bundle_sha256: Digest
    verifier_pin: ContractId
    checked_scope: tuple[MeetingCheckedScopeV1, ...] = Field(min_length=1, max_length=16)
    coverage_verdict: Verdict
    no_items_verdict: Verdict
    items: tuple[MeetingItemCheckV1, ...] = Field(default=(), max_length=200)

    @model_validator(mode="after")
    def unique(self):
        if len({i.item_id for i in self.items}) != len(self.items):
            raise ValueError("MEETING_DUPLICATE_CHECK")
        return self
