"""SSE event contract — **FROZEN 2026-06-26** (P0 exit gate, human decision).

Event name decided: `answer_delta` (not `delta` — explicit, won't collide with
any future *_delta event such as a hypothetical retrieval_delta). Any further
change to this contract must update, in the same PR: packages/shared-types/ +
apps/web/src/types/events.ts + apps/web/src/utils/sseParser.ts + the regression
cases (iron law #10 — no silent contract change).

Temporary-attachment and analytics Citations retain canonical versioned objects
in final views, negotiated sections, or CitationsEvent. Legacy references remain
readable alongside CitationItemV2 and EvidenceSafeCitationV2 without changing
their identities or exposing backend locators.
Network Policy v1 preferences are versioned HTTP ingress fields; no SSE event
grants egress permission or changes the authoritative citation identity.

Canonical event order on the wire:
  start → context? → route → retrieval? → (answer_delta* | table) → citations? →
  warning* → (error)? → done
Adaptive analytics reuses V2 key_findings and metric_grid with sealed Claim/DataView
bindings; no new SSE event or client-side calculation authority is introduced.
Invariants the parser/tests enforce: start first, done last, no answer_delta
after error, citations not interleaved into answer_delta.

When `FF_V2_DELIVERY_VIEW_SSE_V1` is enabled, one authoritative `answer_view`
may follow the compatible text/table/citation events and must precede `done`.
It is idempotent by `content_hash`; a conflicting second view fails closed.
AnswerViewModelV2 may carry one ReportSnapshotV4-bound inline KPI summary.

When `FF_V2_EXECUTION_PROGRESS_SSE_V1` is enabled and the request explicitly
negotiates `execution-task-progress.v2`, governed native primaries may emit
`task_progress` snapshots after start and before error/done, including before
context/route. Unnegotiated requests keep their existing event order. See
docs/api/execution_task_progress_v2.md; snapshots never replace answer delivery.

Negotiated `verified_section` events carry independently verified facts before
the final answer; see docs/api/verified_section_stream_v1.md. They never replace
the final result, permission checks, or authoritative citation identities.
"""

from __future__ import annotations

import json
from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal, TypeAlias
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    model_serializer,
    model_validator,
)

from app.domain.agent_run.answer_view_model import AnswerViewModelV1, CitationItemV2
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.agent_run.evidence_v2 import EvidenceSafeCitationV2
from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
from app.domain.agent_run.delivery_stream_v1 import DeliveryPayload
from app.domain.agent_run.verified_section import VerifiedSectionViewV1
from app.domain.skill_runtime.managed import ManagedSkillArtifactV1, SkillRunStatus
from app.domain.skill_runtime.workbook import OfficeWorkbookSummaryV1
from app.domain.skill_runtime.manifest import SkillPinV1
from app.domain.query_routing.route_plan import SubjectChoiceViewV1

AnswerViewModel: TypeAlias = Annotated[
    AnswerViewModelV1 | AnswerViewModelV2,
    Field(discriminator="schema_version"),
]


class EventType(str, Enum):
    start = "start"
    context = "context"
    route = "route"
    retrieval = "retrieval"
    answer_delta = "answer_delta"
    table = "table"
    citations = "citations"
    answer_view = "answer_view"
    delivery_chunk = "delivery_chunk"
    verified_section = "verified_section"
    report_summary = "report_summary"
    task_progress = "task_progress"
    office_skill_run = "office_skill_run"
    agent_files = "agent_files"
    warning = "warning"
    error = "error"
    done = "done"


class CitationItem(BaseModel):
    """Single source of truth for a citation, end-to-end (iron law #9).
    Mirrored in packages/shared-types/src/chat.ts."""

    # PDF/DOCX full-revision citations reuse page/table_id/source_span from Evidence.

    citation_id: str
    source_type: Literal["table_fact", "chunk", "db_row", "public_web"] = "chunk"
    file_id: str | None = None
    file_name: str | None = None
    page: int | None = None
    table_id: str | None = None
    score: float | None = None
    source_span: str | None = None
    preview_text: str | None = None
    shipment_number: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")

    @model_serializer(mode="wrap")
    def _compatible_dump(self, handler):
        data = handler(self)
        if self.shipment_number is None:
            data.pop("shipment_number", None)
        return data

    @model_validator(mode="after")
    def _validate_public_web_locator(self) -> "CitationItem":
        if self.source_type != "public_web":
            return self
        if not self.file_name or not self.file_name.strip():
            raise ValueError("public web citation file_name must be non-empty")
        if not self.source_span or self.source_span != self.source_span.strip():
            raise ValueError("public web citation source_span must be an HTTPS URL")
        try:
            parsed = urlsplit(self.source_span)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError as exc:
            raise ValueError("public web citation source_span is invalid") from exc
        if (
            parsed.scheme.lower() != "https"
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
            or any(char.isspace() for char in self.source_span)
            or (port is not None and not 1 <= port <= 65535)
        ):
            raise ValueError("public web citation source_span must be a credential-free HTTPS URL")
        return self


class StartEvent(BaseModel):
    type: Literal[EventType.start] = EventType.start
    request_id: str
    session_id: str
    timestamp: str


class ContextEvent(BaseModel):
    type: Literal[EventType.context] = EventType.context
    dialogue_act: Literal[
        "new_question", "follow_up", "verify_previous_answer", "clarify", "correction"
    ]
    standalone_query: str
    inherits_previous_turn: bool = False


class RouteClarificationEvent(BaseModel):
    metric_choice_ref: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda v: v is None
    )
    proposal_ref: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda v: v is None
    )
    pending_route_state_id: str = Field(min_length=1, max_length=128)
    resume_token: str = Field(min_length=24, max_length=512)
    attempt: int = Field(ge=1)
    max_attempts: int = Field(ge=1)
    expires_at: datetime
    subject_choice: SubjectChoiceViewV1 | None = None

    @model_validator(mode="after")
    def _validate_credential(self) -> "RouteClarificationEvent":
        if self.metric_choice_ref and (self.proposal_ref or self.subject_choice):
            raise ValueError("conflicting clarification references")
        if self.attempt > self.max_attempts:
            raise ValueError("clarification attempt exceeds max_attempts")
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("clarification expiry must be timezone-aware")
        return self


RouteTerminalStage: TypeAlias = Literal[
    "routing",
    "authorization",
    "execution",
    "evidence",
    "analysis",
    "delivery",
]


class RouteEvent(BaseModel):
    type: Literal[EventType.route] = EventType.route
    route: Literal["doc", "db", "chat", "hybrid", "clarify"]
    reason: str = ""
    flags: dict[str, Any] = Field(default_factory=dict)
    clarification: RouteClarificationEvent | None = None
    terminal_stage: RouteTerminalStage | None = None


class SelectedResourceMeta(BaseModel):
    resource_id: str = Field(min_length=1, max_length=256)
    name: str = Field(min_length=1, max_length=256)


class ResourceSelectionTrace(BaseModel):
    schema_version: Literal["resource-selection-trace.v1"] = "resource-selection-trace.v1"
    selection_mode: Literal["auto", "scoped", "all_authorized"]
    strategy: Literal[
        "explicit_scope_ranked",
        "deterministic_ranked",
        "bounded_authorized_fanout",
        "no_candidate",
    ]
    outcome: Literal["selected", "no_candidate"]
    selector_version: str
    catalog_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    hard_scope_applied: bool
    candidate_count: int = Field(ge=0)
    selected_count: int = Field(ge=0)
    max_selected: int = Field(ge=1, le=10)
    selected_resources: list[SelectedResourceMeta] = Field(default_factory=list, max_length=10)
    searched_resource_ids: list[str] = Field(default_factory=list, max_length=10)
    hit_resource_ids: list[str] = Field(default_factory=list, max_length=10)
    failed_resource_ids: list[str] = Field(default_factory=list, max_length=10)
    reason_codes: list[str] = Field(default_factory=list, max_length=16)
    duration_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _validate_resource_projection(self) -> "ResourceSelectionTrace":
        selected_ids = [item.resource_id for item in self.selected_resources]
        if len(selected_ids) != len(set(selected_ids)):
            raise ValueError("selected resource IDs must be unique")
        if self.selected_count != len(selected_ids):
            raise ValueError("selected_count must match selected_resources")
        if self.candidate_count < self.selected_count:
            raise ValueError("candidate_count cannot be smaller than selected_count")
        selected = set(selected_ids)
        searched = set(self.searched_resource_ids)
        if not searched.issubset(selected):
            raise ValueError("searched resources must be selected resources")
        if not set(self.hit_resource_ids).issubset(searched):
            raise ValueError("hit resources must be searched resources")
        if not set(self.failed_resource_ids).issubset(searched):
            raise ValueError("failed resources must be searched resources")
        return self


class RetrievalEvent(BaseModel):
    type: Literal[EventType.retrieval] = EventType.retrieval
    planner: str
    table_fact_hits: int = 0
    vector_hits: int = 0
    rerank_hits: int = 0
    resource_selection: ResourceSelectionTrace | None = None


class AnswerDeltaEvent(BaseModel):
    type: Literal[EventType.answer_delta] = EventType.answer_delta
    content: str


class TablePresentationMeta(BaseModel):
    version: Literal["table-presentation.v1"] = "table-presentation.v1"
    progressive_reveal: bool = True
    row_batch_size: int = Field(default=1, ge=1, le=100)


class TableSourceMeta(BaseModel):
    """Citation-safe source identity for a structured table result."""

    version: Literal["table-source.v1"] = "table-source.v1"
    source_kind: Literal["database", "analytics"]
    source_profile: Literal["smoke", "validation_snapshot", "production"]
    source_id: str = Field(min_length=1, max_length=128)
    source_name: str | None = Field(default=None, max_length=256)


class TableEvent(BaseModel):
    type: Literal[EventType.table] = EventType.table
    columns: list[str]
    rows: list[list[Any]]
    table_name: str | None = None
    presentation: TablePresentationMeta | None = None
    source: TableSourceMeta | None = None


def _citation_version(value):
    return (
        value.get("schema_version", "legacy")
        if isinstance(value, dict)
        else getattr(value, "schema_version", "legacy")
    )


WireCitation: TypeAlias = Annotated[
    Annotated[CitationItem, Tag("legacy")]
    | Annotated[CitationItemV2, Tag("citation-item.v2")]
    | Annotated[EvidenceSafeCitationV2, Tag("evidence-safe-citation.v2")],
    Discriminator(_citation_version),
]


class CitationsEvent(BaseModel):
    type: Literal[EventType.citations] = EventType.citations
    items: list[WireCitation] = Field(default_factory=list)


class AnswerViewEvent(BaseModel):
    """Final governed Delivery projection; legacy answer text remains compatible."""

    type: Literal[EventType.answer_view] = EventType.answer_view
    view_model: AnswerViewModel


class DeliveryChunkEvent(BaseModel):
    """Request-local draft projection; final answer_view remains authoritative."""

    model_config = {"extra": "forbid"}
    type: Literal[EventType.delivery_chunk] = EventType.delivery_chunk
    schema_version: Literal["delivery-stream.v1", "delivery-stream.v2"] = "delivery-stream.v1"
    request_id: str = Field(min_length=1, max_length=256)
    trace_id: str = Field(min_length=1, max_length=256)
    view_model_id: str = Field(min_length=1, max_length=256)
    sequence: int = Field(ge=1, le=4096)
    payload: DeliveryPayload

    @model_validator(mode="after")
    def _same_request_trace(self):
        if self.trace_id != self.request_id:
            raise ValueError("delivery draft trace must equal request identity")
        return self


class TaskProgressEvent(BaseModel):
    """Opt-in V2 execution facts, after start and before done/error."""

    type: Literal[EventType.task_progress] = EventType.task_progress
    progress: ExecutionTaskProgressV2


class OfficeSkillRunEventV1(BaseModel):
    """Exact task identity and verified artifacts; never grants source access."""

    type: Literal[EventType.office_skill_run] = EventType.office_skill_run
    contract_version: Literal["office-skill-run.v1"] = "office-skill-run.v1"
    request_id: str
    run_id: str
    session_id: str
    status: SkillRunStatus
    skill_pin: SkillPinV1
    artifacts: tuple[ManagedSkillArtifactV1, ...] = ()
    workbook_summary: OfficeWorkbookSummaryV1 | None = None
    error_code: str | None = None

    @model_validator(mode="after")
    def _verified_only(self):
        if self.status == "succeeded" and (not self.artifacts or self.error_code):
            raise ValueError("successful office event requires verified artifacts")
        if self.status != "succeeded" and self.artifacts:
            raise ValueError("unverified office artifacts cannot be delivered")
        if self.status != "succeeded" and self.workbook_summary is not None:
            raise ValueError("unverified workbook summaries cannot be delivered")
        return self


class AgentFileItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    filename: str = Field(min_length=1, max_length=255, pattern=r"^[^\\/:\x00-\x1f]+$")
    url: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _filename(self):
        if not self.filename.strip() or self.filename in {".", ".."}:
            raise ValueError("invalid agent filename")
        return self


class AgentFilesEvent(BaseModel):
    """Server-registered downloads bound to one run; no facts or access grants."""

    model_config = ConfigDict(extra="forbid")
    type: Literal[EventType.agent_files] = EventType.agent_files
    run_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    files: tuple[AgentFileItem, ...] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def _bound_paths(self):
        if len({item.artifact_id for item in self.files}) != len(self.files):
            raise ValueError("duplicate agent artifact")
        if any(
            item.url != f"/api/chat/agent-runs/{self.run_id}/files/{item.artifact_id}"
            for item in self.files
        ):
            raise ValueError("agent download path does not match run and artifact")
        return self


class VerifiedSectionEvent(BaseModel):
    type: Literal[EventType.verified_section] = EventType.verified_section
    schema_version: Literal["verified-section-stream.v1"] = "verified-section-stream.v1"
    request_id: str
    trace_id: str
    sequence: int = Field(ge=1, le=128)
    section: VerifiedSectionViewV1


class ReportSummaryEvent(BaseModel):
    """Verified summary before artifact rendering; never an additional final view."""

    type: Literal[EventType.report_summary] = EventType.report_summary
    schema_version: Literal["report-delivery-progress.v1"] = "report-delivery-progress.v1"
    view_model: AnswerViewModelV2

    @model_validator(mode="after")
    def _pending_artifact_only(self):
        artifacts = self.view_model.artifacts
        if not artifacts or any(item.status != "pending" for item in artifacts):
            raise ValueError("report summary requires pending artifacts only")
        if any(
            action.enabled
            for block in self.view_model.blocks
            if block.kind == "actions"
            for action in block.actions
        ):
            raise ValueError("pending report summary cannot enable artifact actions")
        return self


class WarningEvent(BaseModel):
    type: Literal[EventType.warning] = EventType.warning
    code: str
    message: str


class ErrorEvent(BaseModel):
    type: Literal[EventType.error] = EventType.error
    code: str
    message: str


class DoneEvent(BaseModel):
    type: Literal[EventType.done] = EventType.done
    request_id: str
    latency_ms: int
    message_id: str | None = None


def sse(event: BaseModel) -> str:
    """Serialize a pydantic event model into an SSE block (`event:`/`data:` + blank line)."""
    etype = getattr(event, "type")
    etype = etype.value if isinstance(etype, EventType) else str(etype)
    data = json.dumps(
        event.model_dump(mode="json", exclude_none=isinstance(event, DoneEvent)), ensure_ascii=False
    )
    return f"event: {etype}\ndata: {data}\n\n"
