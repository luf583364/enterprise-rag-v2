"""Session/message DTOs (P1-2). Mirrored in apps/web/src/types/sessions.ts
once the frontend wires server sessions (Codex task; until then the web app
keeps its local Pinia pools — the shapes here already match its ChatSession
`type: "dialogue" | "qa"` split so the swap is mechanical)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.network_policy.contracts import (
    NetworkAvailabilityV1,
    NetworkPreferenceV1,
    SessionNetworkBindingV1,
)
from app.schemas.events import AgentFilesEvent, OfficeSkillRunEventV1
from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
from app.domain.agent_run.supervisor_progress import (
    SupervisorTaskPlanProjectionV1,
    SupervisorTaskStateProjectionV1,
)

SessionType = Literal["dialogue", "qa"]


class SessionDTO(BaseModel):
    session_id: str
    session_type: SessionType
    title: str = ""
    display_title: str | None = None
    message_revision: int = 0
    created_at: str
    updated_at: str
    network_binding: SessionNetworkBindingV1 | None = None


class SessionNetworkUpdateDTO(SessionDTO):
    network_availability: NetworkAvailabilityV1 | None = None


class CreateSessionRequest(BaseModel):
    session_type: SessionType
    title: str = ""
    # Optional client-supplied id: the frontend is the id authority (it must
    # work fully offline-local), the server just mirrors whatever id the
    # client already uses. Falls back to a server-generated id when absent.
    session_id: str | None = None
    network_preference: NetworkPreferenceV1 | None = None

    @model_validator(mode="before")
    @classmethod
    def controlled_request_is_strict(cls, value):
        if isinstance(value, dict) and "network_preference" in value:
            if value["network_preference"] is None or set(value) - set(cls.model_fields):
                raise ValueError("network session requires a complete, strict preference")
        return value


class UpdateSessionNetworkBindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    network_preference: NetworkPreferenceV1
    expected_binding_revision: int = Field(ge=0)


class RenameSessionRequest(BaseModel):
    title: str


class ConversationTitleSuggestionRequest(BaseModel):
    first_message: str = Field(min_length=1, max_length=4_000)


class ConversationTitleSuggestionDTO(BaseModel):
    title: str = Field(min_length=2, max_length=18)
    source: Literal["model", "fallback"]


class MessageAttachmentRefsDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attachment_refs: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1, max_length=32
    )


class StructuredResultBlockDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    payload: dict[str, Any]

    @model_validator(mode="after")
    def validate_attachments(self):
        if self.kind == "attachments":
            self.payload = MessageAttachmentRefsDTO.model_validate(self.payload).model_dump()
        return self


class MessageStructuredResultV1DTO(BaseModel):
    execution_progress: ExecutionTaskProgressV2 | None = None
    supervisor_plan: SupervisorTaskPlanProjectionV1 | None = None
    supervisor_state: SupervisorTaskStateProjectionV1 | None = None
    model_config = ConfigDict(extra="forbid")

    version: Literal["message-structured-result.v1"]
    blocks: list[StructuredResultBlockDTO] = Field(default_factory=list, max_length=16)
    office_skill_run: OfficeSkillRunEventV1 | None = None
    agent_files: AgentFilesEvent | None = None


class AttachmentAnalysisRequestDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=16_000)
    attachment_refs: list[str] = Field(min_length=1, max_length=32)


class MessageStructuredResultV2DTO(BaseModel):
    shipment_followup: str | None = Field(default=None, max_length=200000)
    execution_progress: ExecutionTaskProgressV2 | None = None
    supervisor_plan: SupervisorTaskPlanProjectionV1 | None = None
    supervisor_state: SupervisorTaskStateProjectionV1 | None = None
    model_config = ConfigDict(extra="forbid")

    version: Literal["message-structured-result.v2"]
    attachment_analysis_request: AttachmentAnalysisRequestDTO | None = None
    office_skill_run: OfficeSkillRunEventV1 | None = None
    agent_files: AgentFilesEvent | None = None
    answer_view_model: Annotated[
        AnswerViewModelV1 | AnswerViewModelV2,
        Field(discriminator="schema_version"),
    ]


MessageStructuredResultDTO = Annotated[
    MessageStructuredResultV1DTO | MessageStructuredResultV2DTO,
    Field(discriminator="version"),
]


class MessageDTO(BaseModel):
    message_id: str
    session_id: str
    role: Literal["user", "assistant"]
    content: str
    citations: list[dict[str, Any]] | None = (
        None  # Preserve canonical legacy or versioned citation objects.
    )
    structured_result: MessageStructuredResultDTO | None = None
    request_id: str | None = None  # joins a message to its observability trace
    ordinal: int | None = None
    session_revision: int | None = None
    idempotent_replay: bool = False
    delivery_status: Literal["pending", "complete", "failed"] | None = None
    error_code: str | None = None
    created_at: str


class AppendMessageRequest(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    citations: list[dict[str, Any]] | None = None
    structured_result: MessageStructuredResultDTO | None = None
    request_id: str | None = None
    # Supplying both fields selects strict idempotent/optimistic writes. Omitting
    # both keeps pre-QR-02 clients writable through an actor-scoped, atomic
    # compatibility path. Supplying only one is rejected.
    idempotency_key: str | None = Field(default=None, max_length=128)
    expected_revision: int | None = Field(default=None, ge=0)


class SessionMemoryCapabilityDTO(BaseModel):
    session_id: str
    enabled: bool
    mode: Literal["disabled", "shadow", "primary"]
    session_revision: int
    turn_state: Literal["ready", "in_progress"]
    client_history_required: bool
    client_message_writes_allowed: bool
    expected_revision_required: bool
