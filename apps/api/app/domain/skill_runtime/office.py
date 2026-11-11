"""Office skill contracts; generated files remain unverified execution candidates.

These server-side DTOs are deliberately separate from the E0 read-only manifest.
Only opaque artifact identities cross the execution boundary, never local paths.
"""

from __future__ import annotations

from hashlib import sha256
from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.skill_runtime.manifest import SkillPinV1
from app.domain.skill_runtime.meeting import MeetingCandidateV1, MeetingSemanticCheckV1
from app.domain.skill_runtime.workbook_copy import CopyCheckV1, CopyDeliveryBindingV1
from app.domain.skill_runtime.workbook import (
    OfficeWorkbookPlanV1,
    OfficeWorkbookBindingV1,
    OfficeWorkbookInspectionV1,
    OfficeWorkbookSummaryV1,
)

OfficeSkillKind = Literal[
    "meeting_minutes", "policy_comparison", "verified_report", "source_report", "table_processing"
]
OfficeFormat = Literal["docx", "pptx", "xlsx"]
OFFICE_GOAL_TYPE = "office.document.create"
OFFICE_CAPABILITY_ID = "office_skill_execute"
OFFICE_MAX_ELAPSED_MS = 240_000
OFFICE_MAX_SOURCES = 16
OFFICE_MAX_SOURCE_CHARS = 500_000
OFFICE_MAX_TOTAL_SOURCE_CHARS = 1_000_000
OFFICE_DOCUMENT_HEADINGS = {
    "meeting_minutes": "会议纪要",
    "policy_comparison": "制度对比报告",
    "verified_report": "分析报告",
    "source_report": "摘要报告",
    "table_processing": "表格处理",
}


OFFICE_HEADINGS = frozenset(
    {
        "会议纪要",
        "会议主题",
        "会议内容",
        "会议结论",
        "议题",
        "讨论要点",
        "行动项",
        "待确认事项",
        "制度对比报告",
        "制度对比",
        "制度一",
        "制度二",
        "原文摘录",
        "制度一原文",
        "制度二原文",
        "核对结果",
        "摘要报告",
        "分析报告",
        "报告摘要",
        "数据摘要",
        "已验证结论",
        "证据与来源",
        "说明",
        "限制",
        "原始材料摘录",
    }
)
OFFICE_UNKNOWN_VALUES = frozenset(
    {
        "待确认",
        "负责人：待确认",
        "完成时间：待确认",
        "日期：待确认",
        "预算：待确认",
        "负责人：未提供",
        "完成时间：未提供",
        "日期：未提供",
        "预算：未提供",
    }
)
OFFICE_MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class OfficeSourceV1(ContractModel):
    """Source text materialized by the server after ownership/authorization checks."""

    source_id: ContractId
    source_kind: Literal["owned_attachment", "owned_text", "verified_analysis"]
    source_version: NonEmptyStr
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    text: str = Field(min_length=1, max_length=OFFICE_MAX_SOURCE_CHARS)
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    actor_id: ContractId
    session_id: ContractId
    locator: NonEmptyStr
    attachment_ref: ContractId | None = None
    verified_analysis_id: ContractId | None = None

    @model_validator(mode="after")
    def _source_is_closed(self) -> "OfficeSourceV1":
        if sha256(self.text.encode("utf-8")).hexdigest() != self.text_sha256:
            raise ValueError("OFFICE_SOURCE_TEXT_HASH_MISMATCH")
        if (self.source_kind == "owned_attachment") != (self.attachment_ref is not None):
            raise ValueError("OFFICE_ATTACHMENT_SOURCE_BINDING_INVALID")
        if (self.source_kind == "verified_analysis") != (self.verified_analysis_id is not None):
            raise ValueError("OFFICE_ANALYSIS_SOURCE_BINDING_INVALID")
        return self


class OfficeSkillInvocationV1(ContractModel):
    schema_version: Literal["office-skill-invocation.v1"] = "office-skill-invocation.v1"
    pin: SkillPinV1
    publication_revision: int = Field(ge=1)
    kind: OfficeSkillKind
    output_format: OfficeFormat = "docx"
    title: NonEmptyStr = Field(max_length=200)
    parameters: dict[str, str] = Field(default_factory=dict, max_length=16)
    sources: tuple[OfficeSourceV1, ...] = Field(min_length=1, max_length=OFFICE_MAX_SOURCES)
    workbook_plan: OfficeWorkbookPlanV1 | None = None
    workbook_binding: OfficeWorkbookBindingV1 | None = None

    @model_validator(mode="after")
    def _invocation_is_closed(self) -> "OfficeSkillInvocationV1":
        if self.kind == "table_processing":
            if (
                self.workbook_plan is None
                or self.workbook_binding is None
                or self.output_format != "xlsx"
            ):
                raise ValueError("OFFICE_WORKBOOK_PLAN_REQUIRED")
            if self.workbook_binding.plan_sha256 != self.workbook_plan.content_hash:
                raise ValueError("OFFICE_WORKBOOK_PLAN_CHANGED")
        elif self.workbook_plan is not None or self.workbook_binding is not None:
            raise ValueError("OFFICE_WORKBOOK_PLAN_NOT_APPLICABLE")
        if len({source.source_id for source in self.sources}) != len(self.sources):
            raise ValueError("OFFICE_SOURCE_ID_DUPLICATED")
        if any(
            not key.strip() or len(key) > 64 or len(value) > 4_000
            for key, value in self.parameters.items()
        ):
            raise ValueError("OFFICE_PARAMETERS_INVALID")
        if sum(len(source.text) for source in self.sources) > OFFICE_MAX_TOTAL_SOURCE_CHARS:
            raise ValueError("OFFICE_SOURCE_BUDGET_EXCEEDED")
        if self.kind == "verified_report" and not any(
            source.source_kind == "verified_analysis" for source in self.sources
        ):
            raise ValueError("OFFICE_VERIFIED_ANALYSIS_REQUIRED")
        if self.kind == "source_report" and any(
            source.source_kind == "verified_analysis" for source in self.sources
        ):
            raise ValueError("OFFICE_CURRENT_MATERIAL_REQUIRED")
        if self.kind == "policy_comparison" and len(self.sources) < 2:
            raise ValueError("OFFICE_COMPARISON_SOURCES_REQUIRED")
        return self

    @property
    def content_hash(self) -> str:
        # Preserve persisted pre-workbook invocations and their exact pinned hashes.
        return canonical_sha256(
            self.model_dump(exclude={"workbook_plan", "workbook_binding"})
            if self.workbook_plan is None
            else self
        )


class OfficeExecutionBindingV1(ContractModel):
    """Server-derived authority passed to the isolated executor, not client input."""

    run_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    session_id: ContractId
    workspace_id: ContractId
    invocation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    execution_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _same_request(self) -> "OfficeExecutionBindingV1":
        if self.request_id != self.trace_id:
            raise ValueError("OFFICE_REQUEST_TRACE_MISMATCH")
        return self


class OfficeSourceSupportV1(ContractModel):
    source_id: ContractId
    source_text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    locator: NonEmptyStr
    quote: NonEmptyStr = Field(max_length=32_000)


class OfficePolicyDiffV1(ContractModel):
    change_kind: Literal["added", "deleted", "modified", "unchanged"]
    before: tuple[OfficeSourceSupportV1, ...] = Field(default=(), max_length=128)
    after: tuple[OfficeSourceSupportV1, ...] = Field(default=(), max_length=128)


class OfficeCandidateBlockV1(ContractModel):
    block_id: ContractId
    kind: Literal["fact", "heading", "unknown", "policy_diff"]
    text: NonEmptyStr = Field(max_length=32_000)
    supports: tuple[OfficeSourceSupportV1, ...] = Field(default=(), max_length=16)
    policy_diff: OfficePolicyDiffV1 | None = None

    @model_validator(mode="after")
    def _diff_is_explicit(self) -> "OfficeCandidateBlockV1":
        if (self.kind == "policy_diff") != (self.policy_diff is not None):
            raise ValueError("OFFICE_POLICY_DIFF_BINDING_INVALID")
        if self.policy_diff is not None and self.supports:
            raise ValueError("OFFICE_POLICY_DIFF_DUPLICATE_SUPPORT")
        return self


class OfficeCandidateSourceRefV1(ContractModel):
    source_id: ContractId
    source_kind: Literal["owned_attachment", "owned_text", "verified_analysis"]
    source_version: NonEmptyStr
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class OfficeArtifactCandidateV1(ContractModel):
    artifact_id: ContractId
    format: OfficeFormat
    media_type: NonEmptyStr
    byte_size: int = Field(gt=0, le=52_428_800)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    # Produced by a trusted extractor reading the actual stored output bytes.
    # DSH claims JSON must never populate these inspection fields directly.
    extracted_text: str = Field(min_length=1, max_length=1_000_000)
    extracted_text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    inspection_version: Literal["office-byte-inspection.v1"] = "office-byte-inspection.v1"

    @model_validator(mode="after")
    def _inspection_is_closed(self) -> "OfficeArtifactCandidateV1":
        if sha256(self.extracted_text.encode("utf-8")).hexdigest() != self.extracted_text_sha256:
            raise ValueError("OFFICE_ARTIFACT_TEXT_HASH_MISMATCH")
        return self


class OfficeCandidatePayloadV1(ContractModel):
    payload_kind: Literal["office_candidate.v1"] = "office_candidate.v1"
    invocation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    pin: SkillPinV1
    publication_revision: int = Field(ge=1)
    source_refs: tuple[OfficeCandidateSourceRefV1, ...] = Field(min_length=1, max_length=16)
    artifacts: tuple[OfficeArtifactCandidateV1, ...] = Field(min_length=1, max_length=3)
    blocks: tuple[OfficeCandidateBlockV1, ...] = Field(min_length=1, max_length=512)
    verification_state: Literal["candidate"] = "candidate"
    meeting: MeetingCandidateV1 | None = None
    meeting_check: MeetingSemanticCheckV1 | None = None

    @model_validator(mode="after")
    def _identities_unique(self) -> "OfficeCandidatePayloadV1":
        if (self.meeting is None) != (self.meeting_check is None):
            raise ValueError("OFFICE_MEETING_CHECK_REQUIRED")
        if len({item.artifact_id for item in self.artifacts}) != len(self.artifacts):
            raise ValueError("OFFICE_ARTIFACT_ID_DUPLICATED")
        if len({item.block_id for item in self.blocks}) != len(self.blocks):
            raise ValueError("OFFICE_BLOCK_ID_DUPLICATED")
        return self


class OfficeWorkbookCandidatePayloadV1(ContractModel):
    payload_kind: Literal["office_workbook_candidate.v1"] = "office_workbook_candidate.v1"
    copy_check: CopyCheckV1 | None = None
    copy_delivery_binding: CopyDeliveryBindingV1 | None = None
    selected_artifact: OfficeArtifactCandidateV1 | None = None

    @model_validator(mode="after")
    def _copy_proof_complete(self):
        fields = (self.copy_check, self.copy_delivery_binding, self.selected_artifact)
        if any(x is not None for x in fields) and not all(x is not None for x in fields):
            raise ValueError("OFFICE_COPY_PROOF_INCOMPLETE")
        if self.copy_check is not None and (
            len(self.artifacts) != 2 or self.artifacts[1] != self.selected_artifact
        ):
            raise ValueError("OFFICE_COPY_SELECTION_ARTIFACT_REQUIRED")
        if self.copy_check is None and len(self.artifacts) != 1:
            raise ValueError("OFFICE_WORKBOOK_ARTIFACT_SET_INVALID")
        return self

    invocation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    pin: SkillPinV1
    publication_revision: int = Field(ge=1)
    source_refs: tuple[OfficeCandidateSourceRefV1, ...] = Field(min_length=2, max_length=16)
    artifacts: tuple[OfficeArtifactCandidateV1, ...] = Field(min_length=1, max_length=2)
    inspection: OfficeWorkbookInspectionV1
    verification_state: Literal["candidate"] = "candidate"


class OfficeVerifiedArtifactV1(ContractModel):
    artifact_id: ContractId
    format: OfficeFormat
    media_type: NonEmptyStr
    byte_size: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    extracted_text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class OfficeDeliveryV1(ContractModel):
    schema_version: Literal["office-delivery.v1"] = "office-delivery.v1"
    request_id: ContractId
    run_id: ContractId
    title: NonEmptyStr
    pin: SkillPinV1
    publication_revision: int = Field(ge=1)
    artifacts: tuple[OfficeVerifiedArtifactV1, ...] = Field(min_length=1, max_length=3)
    source_ids: tuple[ContractId, ...]
    verification: Literal[
        "verified_extracts",
        "verified_text_diff",
        "verified_workbook_operations",
        "verified_structured_meeting",
    ] = "verified_extracts"
    workbook_summary: OfficeWorkbookSummaryV1 | None = None
    limitation_codes: tuple[str, ...] = ("OFFICE_EXTRACTIVE_VERIFICATION_ONLY",)
