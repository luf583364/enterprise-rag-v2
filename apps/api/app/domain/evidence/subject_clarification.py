"""Subject choices establish user intent, never factual or execution authority."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.query_routing.route_plan import SubjectChoiceOptionV1


class SubjectNameProposalV1(ContractModel):
    node_id: ContractId
    label: str = Field(min_length=2, max_length=256)
    char_start: int = Field(ge=0)
    char_end: int = Field(gt=0)
    excerpt_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _span_length_matches(self):
        if self.char_end - self.char_start != len(self.label):
            raise ValueError("subject proposal span invalid")
        return self


class SubjectChoiceSourceV1(ContractModel):
    option: SubjectChoiceOptionV1
    candidate_id: ContractId
    proposal: SubjectNameProposalV1
    lineage: KnowledgeBaseEvidenceLineageV1

    @model_validator(mode="after")
    def _name_matches_proposal(self):
        if self.option.label != self.proposal.label:
            raise ValueError("subject option changed source name")
        return self


class SubjectClarificationEvidenceV1(ContractModel):
    schema_version: Literal["subject-clarification-evidence.v1"] = (
        "subject-clarification-evidence.v1"
    )
    request_id: ContractId
    actor_id: ContractId
    session_id: ContractId
    goal_id: ContractId
    requirement_id: ContractId
    subject_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    governance_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    release_id: ContractId
    reason: Literal["ambiguous_subject", "unresolved_subject"]
    sources: tuple[SubjectChoiceSourceV1, ...] = Field(default=(), max_length=16)
    expires_at: datetime
    proof_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values):
        draft = cls.model_construct(**values)
        return cls(**values, proof_hash=canonical_sha256(draft.model_dump(mode="json")))

    @model_validator(mode="after")
    def _sealed(self):
        if self.expires_at.utcoffset() is None or self.proof_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"proof_hash"})
        ):
            raise ValueError("subject clarification proof invalid")
        if len({s.option.label for s in self.sources}) != len(self.sources):
            raise ValueError("duplicate subject choice")
        if len({s.option.option_id for s in self.sources}) != len(self.sources):
            raise ValueError("duplicate subject choice ID")
        if (self.reason == "ambiguous_subject") != (len(self.sources) > 1):
            raise ValueError("subject clarification reason mismatch")
        return self
