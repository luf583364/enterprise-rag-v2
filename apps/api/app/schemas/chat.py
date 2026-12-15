"""Chat request/response DTOs. Mirrored in packages/shared-types/src/chat.ts."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, PrivateAttr, model_validator

from app.domain.workspace.models import WorkspaceMode
from app.domain.network_policy.contracts import AnswerMethod
from app.domain.query_routing.pending_state import PendingRouteResume
from app.domain.query_routing.query_envelope import AnalysisOutputArtifactRefV2
from app.schemas.events import WireCitation, RouteClarificationEvent, OfficeSkillRunEventV1
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.skill_runtime.manifest import SkillPinV1
from app.domain.skill_runtime.office import OfficeFormat
from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1


class OfficeSkillSelectionV1(ContractModel):
    """Legacy request shape retained so the retired feature can return an explicit rejection."""

    pin: SkillPinV1
    output_format: OfficeFormat = "docx"
    title: str = Field(default="会议纪要", min_length=1, max_length=200)
    workbook_plan: OfficeWorkbookPlanV1 | None = None
    workbook_proposal_ref: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    workbook_proposal_revision: int | None = Field(default=None, ge=1)


class InstructionSkillSelectionV1(ContractModel):
    schema_version: Literal["instruction-skill-selection.v1"] = "instruction-skill-selection.v1"
    pin: SkillPinV1


class ChatTurn(BaseModel):
    role: str
    content: str
    _knowledge_citations: tuple[dict, ...] = PrivateAttr(default=())


from app.domain.model_access.reasoning import ReasoningEffort


class ChatRequest(BaseModel):
    reasoning_effort: ReasoningEffort | None = None
    network_contract_version: Literal["network-policy.v1"] | None = None
    answer_method: AnswerMethod | None = None
    expected_network_binding_revision: int | None = Field(default=None, strict=True, ge=0)
    attachment_analysis_refresh: bool = False
    message: str
    skill_selection: OfficeSkillSelectionV1 | None = None
    instruction_skill_selection: InstructionSkillSelectionV1 | None = None
    session_id: str = "default"
    kb_id: str | None = None
    resource_scope_mode: Literal["auto", "scoped", "all_authorized"] | None = None
    resource_ids: list[str] = Field(default_factory=list, max_length=32)
    attachment_refs: list[str] = Field(default_factory=list, max_length=32)
    collection_name: str | None = None
    history: list[ChatTurn] = Field(default_factory=list)
    stream: bool = True
    # Untrusted presentation intent. Query Routing reconciles it with a
    # verified Goal; omitted legacy requests keep answer delivery.
    delivery_preference: Literal["answer", "analysis", "report"] = "answer"
    # Untrusted selection from a server-provided artifact list. The server must
    # still resolve and authorize the exact revision and transitive closure.
    requested_analysis_output_ref: AnalysisOutputArtifactRefV2 | None = None
    # Client preference only. Query Routing owns the final route and tool
    # selection. ``knowledge`` remains the legacy-client default; the unified
    # dialogue UI sends ``auto`` explicitly.
    workspace_mode: WorkspaceMode = "knowledge"
    routing_trace_id: UUID | None = None
    # Client-generated retry correlation only. The server remains authoritative
    # for request_id/trace_id and binds this value to the owned session.
    client_correlation_id: str | None = Field(default=None, min_length=1, max_length=64)
    execution_progress_version: Literal["execution-task-progress.v2"] | None = None
    report_delivery_progress_version: Literal["report-delivery-progress.v1"] | None = None
    delivery_stream_version: Literal["delivery-stream.v1", "delivery-stream.v2"] | None = None
    verified_section_stream_version: Literal["verified-section-stream.v1"] | None = None
    expected_session_revision: int | None = Field(default=None, ge=0)
    clarification_resume: PendingRouteResume | None = None

    @model_validator(mode="before")
    @classmethod
    def _network_request_rejects_unknown_fields(cls, value: object) -> object:
        if (
            isinstance(value, dict)
            and any(
                key in value
                for key in (
                    "network_contract_version",
                    "answer_method",
                    "expected_network_binding_revision",
                )
            )
            and set(value) - cls.model_fields.keys()
        ):
            raise ValueError("network_request_invalid")
        return value

    @model_validator(mode="after")
    def _validate_resource_scope(self) -> "ChatRequest":
        if self.instruction_skill_selection is not None and (
            self.skill_selection is not None
            or self.attachment_refs
            or self.resource_ids
            or self.kb_id
            or self.collection_name
            or self.resource_scope_mode == "scoped"
            or self.requested_analysis_output_ref is not None
            or self.delivery_preference != "answer"
            or self.workspace_mode == "business"
            or self.answer_method == "web_search"
            or self.clarification_resume is not None
        ):
            raise ValueError("instruction skills accept current chat text only")
        if (
            self.report_delivery_progress_version is not None
            and self.execution_progress_version is None
        ):
            raise ValueError("report delivery progress requires execution-task-progress.v2")
        normalized_ids = [item.strip() for item in self.resource_ids]
        normalized_attachments = [item.strip() for item in self.attachment_refs]
        if any(not item for item in normalized_ids) or len(normalized_ids) != len(
            set(normalized_ids)
        ):
            raise ValueError("resource_ids must be non-empty and unique")
        if any(not item for item in normalized_attachments) or len(normalized_attachments) != len(
            set(normalized_attachments)
        ):
            raise ValueError("attachment_refs must be non-empty and unique")
        if (
            self.resource_scope_mode == "scoped"
            and not normalized_ids
            and not normalized_attachments
            and not self.kb_id
        ):
            raise ValueError("scoped resource selection requires resource_ids")
        if self.resource_scope_mode in {"auto", "all_authorized"} and (
            normalized_ids or self.kb_id
        ):
            raise ValueError("automatic resource selection cannot include explicit resources")
        if self.kb_id and normalized_ids and normalized_ids != [self.kb_id.strip()]:
            raise ValueError("kb_id and resource_ids must identify the same legacy scope")
        if self.requested_analysis_output_ref is not None and self.delivery_preference != "report":
            raise ValueError("historical AnalysisOutput selection requires report delivery")
        self.resource_ids[:] = normalized_ids
        self.attachment_refs[:] = normalized_attachments
        return self


class ChatResponse(BaseModel):
    """Non-stream shape (kept for legacy/test parity). The streaming path emits
    the events in schemas/events.py instead."""

    answer: str = ""
    office_skill_run: OfficeSkillRunEventV1 | None = None
    table: dict | None = None
    route: str = ""
    citations: list[WireCitation] = Field(default_factory=list)
    request_id: str = ""
    clarification: RouteClarificationEvent | None = None
