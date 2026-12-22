"""Model Access v1 wire contracts; runtime policy remains service-owned."""

from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.domain.model_access.embedding_snapshots import (
    EmbeddingSnapshotActivationTargetV1,
    ModelAccessEmbeddingSnapshotBindingV1,
)

from app.domain.model_access.reasoning import ReasoningEffort, reasoning_levels

ObjectId = Annotated[str, StringConstraints(min_length=1, max_length=256)]
AssetId = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]
Revision = PositiveInt
InitialRevision = Annotated[int, Field(strict=True, ge=0)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
PurposeId = Literal[
    "answer",
    "analysis_planning",
    "question_decompose",
    "query_rewrite",
    "conversation_title",
    "query_understanding",
    "workspace_intent",
    "attachment_analysis",
    "knowledge_analysis",
    "knowledge_base_rerank",
    "knowledge_base_profile",
    "document_topics",
    "document_rerank",
    "embedding",
    "ocr",
]
ModelKind = Literal["chat", "embedding", "rerank", "ocr"]
NetworkMode = Literal["intranet", "connected"]
CapabilityName = Literal["streaming", "vision", "structured_output", "tool_calls"]
ValidationState = Literal["draft", "validation_failed", "ready"]


class ModelAccessDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class ModelAccessRequestV1(ModelAccessDTO):
    schema_version: Literal["model-access.v1"]


class ProviderDescriptorV1(ModelAccessDTO):
    provider_key: ObjectId
    display_name: DisplayName
    logo_asset_id: AssetId | None = None
    adapter_ids: tuple[ObjectId, ...] = Field(max_length=100)
    catalog_discovery: Literal["unsupported", "public", "authenticated"]


class DestinationSummaryV1(ModelAccessDTO):
    destination_id: ObjectId
    destination_revision: Revision
    display_name: DisplayName
    network_mode: NetworkMode
    base_url: Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class EnvironmentAnswerModelV1(ModelAccessDTO):
    provider_key: Literal["glm", "ollama"]
    model_id: ObjectId
    role: Literal["primary", "fallback"]
    credential_configured: bool


class EnvironmentModelConfigurationV1(ModelAccessDTO):
    schema_version: Literal["environment-models.v1"] = "environment-models.v1"
    enabled: bool = False
    runtime_mode: Literal["compatibility", "managed", "test"] | None = None
    models: tuple[EnvironmentAnswerModelV1, ...] = Field(default=(), max_length=2)


class ConnectionInputV1(ModelAccessDTO):
    display_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
    ]
    provider_key: ObjectId
    adapter_id: ObjectId
    service_kind: Literal["model", "search"]
    base_url: Annotated[str, StringConstraints(min_length=1, max_length=2048)]
    destination_id: ObjectId
    destination_revision: Revision
    logo_asset_id: AssetId | None = None

    @field_validator("base_url")
    @classmethod
    def plain_http_base_url(cls, value: str) -> str:
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError:
            raise ValueError("invalid model endpoint") from None
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or "?" in value
            or "#" in value
            or "\\" in value
            or any(char.isspace() or ord(char) < 32 for char in value)
            or port == 0
        ):
            raise ValueError(
                "model endpoint must be an HTTP origin/path without credentials or parameters"
            )
        return value


class RetainCredentialV1(ModelAccessDTO):
    action: Literal["retain"]


class ReplaceCredentialV1(ModelAccessDTO):
    action: Literal["replace"]
    value: SecretStr = Field(repr=False, json_schema_extra={"writeOnly": True})

    @field_validator("value")
    @classmethod
    def usable_secret(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if (
            not raw.strip()
            or len(raw) > 8192
            or set(raw.strip()) <= set("*•●·")
            or raw.strip().lower() in {"[redacted]", "<redacted>", "redacted"}
            or any(char in raw for char in "\r\n\x00")
        ):
            raise ValueError("a nonempty, unmasked credential is required")
        return value


class RemoveCredentialV1(ModelAccessDTO):
    action: Literal["remove"]


CredentialInputV1 = Annotated[
    RetainCredentialV1 | ReplaceCredentialV1 | RemoveCredentialV1,
    Field(discriminator="action"),
]


class ConnectionDraftV1(ConnectionInputV1):
    connection_id: ObjectId
    revision: Revision
    credential_configured: bool
    credential_source: Literal["none", "encrypted", "env_compat"]
    state: Literal["draft", "validation_failed", "ready", "disabled"]
    updated_at: AwareDatetime


class ModelCapabilitiesV1(ModelAccessDTO):
    context_tokens: PositiveInt | None = None
    max_output_tokens: PositiveInt | None = None
    streaming: Annotated[bool, Field(strict=True)] | None = None
    vision: Annotated[bool, Field(strict=True)] | None = None
    structured_output: Annotated[bool, Field(strict=True)] | None = None
    tool_calls: Annotated[bool, Field(strict=True)] | None = None
    embedding_dimensions: PositiveInt | None = None
    embedding_space_id: ObjectId | None = None


class MetadataProvenanceWriteV1(ModelAccessDTO):
    source: Literal["builtin", "official", "admin_confirmed"]
    source_ref: Annotated[str, StringConstraints(max_length=2048)] | None = None


class MetadataProvenanceV1(MetadataProvenanceWriteV1):
    confirmed_by: ObjectId | None = None
    confirmed_at: AwareDatetime
    catalog_version: ObjectId | None = None


class ModelEntryWriteV1(ModelAccessDTO):
    recorded_version: DisplayName | None = None
    reasoning_effort: ReasoningEffort | None = None
    model_entry_id: ObjectId | None = None
    model_id: ObjectId
    display_name: DisplayName
    model_kind: ModelKind
    capabilities: ModelCapabilitiesV1
    metadata_provenance: MetadataProvenanceWriteV1


class ModelEntryV1(ModelAccessDTO):
    recorded_version: DisplayName | None = None
    reasoning_effort: ReasoningEffort | None = None
    model_entry_id: ObjectId
    revision: Revision
    connection_id: ObjectId
    model_id: ObjectId
    display_name: DisplayName
    model_kind: ModelKind
    capabilities: ModelCapabilitiesV1
    metadata_provenance: MetadataProvenanceV1
    catalog_presence: Literal["listed", "missing", "unknown", "manual"]
    validation_state: ValidationState


class CatalogEntryV1(ModelAccessDTO):
    reasoning_levels: tuple[ReasoningEffort, ...] = ()

    @model_validator(mode="after")
    def supported_reasoning(self) -> Self:
        object.__setattr__(
            self, "reasoning_levels", reasoning_levels(self.provider_key, self.model_id)
        )
        return self

    provider_key: ObjectId
    model_id: ObjectId
    display_name: DisplayName
    source: Literal["builtin", "discovered", "manual", "official"]
    model_version: DisplayName | None = None
    version_source: Literal["account", "deepseek_official", "reference"] | None = None
    reference_date: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    documentation_unavailable: bool = False
    previous_version: DisplayName | None = None
    previous_display_name: DisplayName | None = None
    metadata: ModelCapabilitiesV1 | None = None
    model_kind: ModelKind | None = None
    metadata_source_ref: Annotated[str, StringConstraints(max_length=2048)] | None = None
    account_listed: bool
    last_seen_at: AwareDatetime | None = None
    needs_review: bool


class CatalogSnapshotV1(ModelAccessDTO):
    catalog_version: ObjectId
    entries: tuple[CatalogEntryV1, ...] = Field(default=(), max_length=1000)
    updated_at: AwareDatetime | None = None
    refresh_state: Literal["never", "fresh", "stale", "failed", "unsupported"]
    last_success_at: AwareDatetime | None = None
    error_code: ObjectId | None = None


class PurposeBindingWriteV1(ModelAccessDTO):
    purpose_id: PurposeId
    network_mode: NetworkMode
    model_entry_id: ObjectId
    timeout_seconds: Annotated[int, Field(strict=True, ge=1, le=600)]
    max_output_tokens: PositiveInt | None = None


class PurposeBindingV1(PurposeBindingWriteV1):
    model_revision: Revision
    required_capabilities: tuple[CapabilityName, ...] = Field(default=(), max_length=4)


class SearchServiceWriteV1(ModelAccessDTO):
    connection_id: ObjectId
    adapter_id: ObjectId
    timeout_seconds: Annotated[int, Field(strict=True, ge=1, le=10)] = 10
    max_results: Annotated[int, Field(strict=True, ge=1, le=10)] = 5
    max_page_bytes: Annotated[int, Field(strict=True, ge=1, le=1048576)] = 1048576
    max_total_bytes: Annotated[int, Field(strict=True, ge=1, le=5242880)] = 5242880
    max_pages: Annotated[int, Field(strict=True, ge=0, le=5)] = 5


class SearchServiceConfigV1(SearchServiceWriteV1):
    connection_revision: Revision


class ConnectionWriteV1(ModelAccessDTO):
    connection_id: ObjectId | None = None
    input: ConnectionInputV1
    credential: CredentialInputV1 = Field(repr=False)
    models: tuple[ModelEntryWriteV1, ...] = Field(default=(), max_length=1000)

    @model_validator(mode="after")
    def new_connection_cannot_retain(self) -> Self:
        if self.connection_id is None and self.credential.action == "retain":
            raise ValueError("new connections cannot retain a credential")
        if self.input.service_kind == "search" and self.models:
            raise ValueError("search connections cannot contain models")
        return self


class ModelAccessDraftWriteV1(ModelAccessRequestV1):
    expected_revision: InitialRevision
    connections: tuple[ConnectionWriteV1, ...] = Field(max_length=100)
    purpose_bindings: tuple[PurposeBindingWriteV1, ...] = Field(max_length=30)
    search_service: SearchServiceWriteV1 | None = None


class ModelAccessDraftV1(ModelAccessDTO):
    draft_id: ObjectId
    revision: InitialRevision
    base_release_id: ObjectId | None = None
    connections: tuple[ConnectionDraftV1, ...] = Field(default=(), max_length=100)
    models: tuple[ModelEntryV1, ...] = Field(default=(), max_length=1000)
    purpose_bindings: tuple[PurposeBindingV1, ...] = Field(default=(), max_length=30)
    search_service: SearchServiceConfigV1 | None = None
    validation_state: ValidationState
    updated_at: AwareDatetime


class ModelAccessReleaseV1(ModelAccessDTO):
    release_id: ObjectId
    created_at: AwareDatetime
    created_by: ObjectId
    source_draft_revision: Revision
    previous_release_id: ObjectId | None = None
    connections: tuple[ConnectionDraftV1, ...] = Field(max_length=100)
    models: tuple[ModelEntryV1, ...] = Field(max_length=1000)
    purpose_bindings: tuple[PurposeBindingV1, ...] = Field(max_length=30)
    search_service: SearchServiceConfigV1 | None = None
    change_reason: Reason


class ModelAccessStateV1(ModelAccessDTO):
    active_release_id: ObjectId | None = None
    activation_revision: InitialRevision
    disabled_connection_ids: tuple[ObjectId, ...] = Field(default=(), max_length=1000)
    last_activation_at: AwareDatetime | None = None


class ConnectionOperationRequestV1(ModelAccessRequestV1):
    connection_id: ObjectId | None = None
    connection_revision: Revision | None = None
    connection_input: ConnectionInputV1 | None = None
    credential: CredentialInputV1 | None = Field(default=None, repr=False)
    credential_connection_id: ObjectId | None = None

    @model_validator(mode="after")
    def saved_or_unsaved_connection(self) -> Self:
        if self.connection_id is not None:
            if (
                self.connection_revision is None
                or self.connection_input is not None
                or self.credential_connection_id is not None
            ):
                raise ValueError("saved connections require revision and forbid inline input")
        elif (
            self.connection_revision is not None
            or self.connection_input is None
            or self.credential is None
        ):
            raise ValueError("unsaved connections require inline input and credential action")
        elif (self.credential.action == "retain") != (self.credential_connection_id is not None):
            raise ValueError("inline retain requires exactly one saved credential connection")
        return self


class ConnectionTestRequestV1(ConnectionOperationRequestV1):
    model_id: ObjectId | None = None
    purpose_id: PurposeId | None = None


class CatalogRefreshRequestV1(ConnectionOperationRequestV1):
    expected_catalog_version: ObjectId | None = None


class ConnectionTestResultV1(ModelAccessDTO):
    test_id: ObjectId
    status: Literal["passed", "failed"]
    checked_at: AwareDatetime
    expires_at: AwareDatetime
    connection_fingerprint: ObjectId
    model_id: ObjectId | None = None
    purpose_id: PurposeId | None = None
    latency_ms: Annotated[int, Field(strict=True, ge=0)] | None = None
    error_code: ObjectId | None = None


class DraftValidationRequestV1(ModelAccessRequestV1):
    expected_revision: InitialRevision


class DraftValidationIssueV1(ModelAccessDTO):
    code: ObjectId
    field_path: Annotated[str, StringConstraints(min_length=1, max_length=512)]


class DraftValidationResultV1(ModelAccessDTO):
    draft_revision: InitialRevision
    status: Literal["ready", "validation_failed"]
    issues: tuple[DraftValidationIssueV1, ...] = Field(default=(), max_length=1000)


class ReleaseRequestV1(ModelAccessRequestV1):
    expected_draft_revision: Revision
    expected_activation_revision: InitialRevision
    change_reason: Reason


class EmbeddingSnapshotFreezeRequestV1(ModelAccessRequestV1):
    expected_draft_revision: Revision
    network_mode: NetworkMode
    change_reason: Reason


class FrozenEmbeddingSnapshotV1(ModelAccessDTO):
    release: ModelAccessReleaseV1
    binding: ModelAccessEmbeddingSnapshotBindingV1


class EmbeddingSnapshotActivationRequestV1(ModelAccessRequestV1):
    snapshot_id: ObjectId
    network_mode: NetworkMode
    targets: tuple[EmbeddingSnapshotActivationTargetV1, ...] = Field(min_length=1, max_length=1000)
    expected_activation_revision: InitialRevision
    change_reason: Reason


class RollbackRequestV1(ModelAccessRequestV1):
    target_release_id: ObjectId
    expected_activation_revision: InitialRevision
    change_reason: Reason


class ConnectionStateRequestV1(ModelAccessRequestV1):
    expected_activation_revision: InitialRevision
    reason: Reason


class ReleaseActivationResultV1(ModelAccessDTO):
    release: ModelAccessReleaseV1
    state: ModelAccessStateV1


class ReleasePageV1(ModelAccessDTO):
    items: tuple[ModelAccessReleaseV1, ...] = Field(max_length=100)
    next_cursor: ObjectId | None = None
