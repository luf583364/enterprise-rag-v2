"""Network Policy v1: client preference is separate from server-owned authority."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.domain.model_access.contracts import (
    InitialRevision,
    ModelAccessDTO,
    ModelKind,
    NetworkMode,
    ObjectId,
    PositiveInt,
    PurposeId,
    Reason,
    Revision,
)
from app.domain.network_policy.targets import DestinationPolicy

AnswerMethod = Literal["intranet", "cloud", "web_search"]
EgressPurpose = PurposeId | Literal["web_search"]
SourceKind = Literal[
    "document",
    "attachment",
    "conversation_turn",
    "public_web",
    "database_record",
    "analytics_summary",
    "synthetic_tool_observation",
    "business_tool_observation",
    "skill_package",
]
ContentHash = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
MAX_EGRESS_WIRE_BYTES = 5_242_880
MAX_OCR_SOURCE_BYTES = 50 * 1024 * 1024
# Preserve the existing Pillow decompression-bomb warning boundary.
MAX_OCR_IMAGE_PIXELS = 89_478_485
ORIGINAL_ATTACHMENT_SOURCE_PREFIX = "original:"
AttachmentModelPurpose = Literal[
    "answer",
    "attachment_analysis",
    "ocr",
    "query_understanding",
    "query_rewrite",
    "question_decompose",
    "embedding",
]


class AttachmentModelPreauthorizationRuleV1(ModelAccessDTO):
    """Deployment approval, supplied only by typed server configuration."""

    policy_id: ObjectId
    revision: Revision
    approval_ref: ObjectId
    workspace_id: ObjectId
    data_profile_version: ObjectId
    destination_id: ObjectId
    destination_revision: Revision
    purposes: tuple[AttachmentModelPurpose, ...] = Field(min_length=1, max_length=7)

    @field_validator("purposes")
    @classmethod
    def unique_purposes(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("attachment policy purposes must be unique")
        return tuple(sorted(values))

    @field_validator("workspace_id", "data_profile_version", "destination_id")
    @classmethod
    def exact_scope(cls, value):
        if "*" in value or value.strip() != value:
            raise ValueError("attachment policy scope must be exact")
        return value


class AttachmentPreauthorizationRecipientV1(ModelAccessDTO):
    destination_id: ObjectId
    destination_revision: Revision
    purposes: tuple[AttachmentModelPurpose, ...] = Field(min_length=1, max_length=7)


class AttachmentModelPreauthorizationV1(ModelAccessDTO):
    """Read-only preparation hint; never an authorization token."""

    schema_version: Literal["attachment-model-preauthorization.v1"] = (
        "attachment-model-preauthorization.v1"
    )
    policy_hash: ContentHash
    recipients: tuple[AttachmentPreauthorizationRecipientV1, ...] = Field(
        min_length=1, max_length=100
    )


def original_attachment_source_id(attachment_ref: str) -> str:
    return f"{ORIGINAL_ATTACHMENT_SOURCE_PREFIX}{attachment_ref}"


class NetworkPreferenceV1(ModelAccessDTO):
    contract_version: Literal["network-policy.v1"]
    answer_method: AnswerMethod
    answer_model_entry_id: ObjectId | None = None
    expected_availability_revision: ObjectId


class SessionNetworkBindingV1(ModelAccessDTO):
    session_id: ObjectId
    actor_id: ObjectId
    workspace_id: ObjectId
    data_profile_version: ObjectId
    answer_method: AnswerMethod
    answer_model_entry_id: ObjectId | None = None
    recipient_set_hash: ContentHash
    revision: Revision
    created_at: AwareDatetime


class ResolvedNetworkContextV1(ModelAccessDTO):
    schema_version: Literal["resolved-network-context.v1"]
    request_id: ObjectId
    trace_id: ObjectId
    actor_id: ObjectId
    auth_session_id: ObjectId
    workspace_id: ObjectId
    conversation_session_id: ObjectId
    network_binding_revision: Revision
    answer_method: AnswerMethod
    answer_model_entry_id: ObjectId | None = None
    recipient_set_hash: ContentHash
    release_id: ObjectId
    data_profile_version: ObjectId
    source_binding_version: ObjectId
    model_access_release_id: ObjectId
    authorization_revision: InitialRevision
    network_policy_revision: Revision


class SourceVersionRefV1(ModelAccessDTO):
    kind: SourceKind
    source_id: ObjectId
    version: ObjectId
    content_hash: ContentHash


class EgressGrantCreateV1(ModelAccessDTO):
    source_kind: Literal["document", "attachment"]
    source_id: ObjectId
    source_version: ObjectId
    content_hash: ContentHash
    destination_id: ObjectId
    destination_revision: Revision
    purpose: EgressPurpose
    reason: Reason
    expires_at: AwareDatetime | None = None


class EgressGrantV1(EgressGrantCreateV1):
    grant_id: ObjectId
    status: Literal["ACTIVE", "REVOKED"]
    revision: Revision
    approved_by: ObjectId
    approved_at: AwareDatetime
    revoked_by: ObjectId | None = None
    revoked_at: AwareDatetime | None = None


class EgressGrantStatusWriteV1(ModelAccessDTO):
    expected_revision: Revision
    status: Literal["ACTIVE", "REVOKED"]


class ScopedEgressGrantV1(EgressGrantV1):
    """Internal persistence projection; never accept scope from a client."""

    workspace_id: ObjectId
    data_profile_version: ObjectId


class SourceAuthorizationV1(ModelAccessDTO):
    """Current source identity and all direct parents from the trusted resolver."""

    source: SourceVersionRefV1
    in_request_scope: bool
    currently_readable: bool
    lineage_resolved: bool
    parents: tuple[SourceVersionRefV1, ...] = Field(default=(), max_length=1000)


class SkillPackageSourceV1(SourceAuthorizationV1):
    """Fresh catalog authorization, never accepted from a chat request or package."""

    model_use_scope: Literal["intranet_only", "configured_models"]
    state_revision: Revision

    @model_validator(mode="after")
    def _package_source(self) -> "SkillPackageSourceV1":
        if self.source.kind != "skill_package" or self.parents:
            raise ValueError("skill package source must be a catalog-authorized root")
        return self


class SkillPackagePermitV1(ModelAccessDTO):
    schema_version: Literal["skill-package-permit.v1"] = "skill-package-permit.v1"
    sources: tuple[SkillPackageSourceV1, ...] = Field(min_length=1, max_length=32)
    context: ResolvedNetworkContextV1
    binding: PurposeDestinationBindingV1


class TurnAdmissionV1(ModelAccessDTO):
    """Server record made after this turn's recipient disclosure was validated."""

    source: SourceVersionRefV1
    request_id: ObjectId
    session_id: ObjectId
    network_binding_revision: Revision
    recipient_set_hash: ContentHash
    purposes: tuple[EgressPurpose, ...] = Field(max_length=15)

    @model_validator(mode="after")
    def conversation_source_only(self) -> Self:
        if self.source.kind != "conversation_turn":
            raise ValueError("turn admission requires a conversation turn")
        return self


class PurposeDestinationBindingV1(ModelAccessDTO):
    """One retained, validated release binding supplied by the model resolver."""

    model_access_release_id: ObjectId
    purpose: EgressPurpose
    network_mode: NetworkMode
    connection_id: ObjectId
    connection_revision: Revision
    credential_revision: Revision | None = None
    model_entry_id: ObjectId | None = None
    model_revision: Revision | None = None
    destination_id: ObjectId
    destination_revision: Revision

    @model_validator(mode="after")
    def model_or_search(self) -> Self:
        if self.purpose == "web_search":
            if self.model_entry_id is not None or self.model_revision is not None:
                raise ValueError("search cannot contain a model binding")
        elif self.model_entry_id is None or self.model_revision is None:
            raise ValueError("model calls require an exact model revision")
        return self


class OcrPageMediaV1(ModelAccessDTO):
    """Server-measured single-page metadata; binary/base64 never enters this DTO."""

    source: SourceVersionRefV1
    source_byte_size: Annotated[int, Field(strict=True, ge=1, le=MAX_OCR_SOURCE_BYTES)]
    # Original PDF page number, not the number of pages selected for this call.
    page_number: Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]
    media_type: Literal["image/png", "image/jpeg"]
    image_hash: ContentHash
    image_byte_size: Annotated[int, Field(strict=True, ge=1, le=MAX_EGRESS_WIRE_BYTES)]
    width: Annotated[int, Field(strict=True, ge=1, le=MAX_OCR_IMAGE_PIXELS)]
    height: Annotated[int, Field(strict=True, ge=1, le=MAX_OCR_IMAGE_PIXELS)]
    wire_bytes: Annotated[int, Field(strict=True, ge=1, le=MAX_EGRESS_WIRE_BYTES)]


class AnalyticsSummaryInputV1(ModelAccessDTO):
    """Server-only projection identity; contains no rows, SQL or prompt text."""

    schema_version: Literal["analytics-summary-input.v1"] = "analytics-summary-input.v1"
    source: SourceVersionRefV1
    snapshot_hash: ContentHash
    scope_grant_hash: ContentHash
    runtime_lineage_hash: ContentHash
    query_envelope_hash: ContentHash
    prompt_hash: ContentHash
    metric_ids: tuple[ObjectId, ...] = Field(min_length=1, max_length=1)
    source_ids: tuple[ObjectId, ...] = Field(min_length=1, max_length=1)
    authorized_until: AwareDatetime

    @model_validator(mode="after")
    def summary_source_only(self) -> Self:
        if self.source.kind != "analytics_summary" or self.source.version != self.snapshot_hash:
            raise ValueError("summary source must identify its exact Analysis snapshot")
        return self


class AnalyticsSummaryPermitV1(ModelAccessDTO):
    schema_version: Literal["analytics-summary-permit.v1"] = "analytics-summary-permit.v1"
    summary: AnalyticsSummaryInputV1
    context: ResolvedNetworkContextV1
    binding: PurposeDestinationBindingV1


class _SyntheticPlanningPayloadV1(ModelAccessDTO):
    schema_version: Literal["synthetic-planning-input.v1"] = "synthetic-planning-input.v1"
    producer_ref_hash: ContentHash
    scenario_ref_hash: ContentHash
    request_ref_hash: ContentHash
    scope_grant_hash: ContentHash
    runtime_lineage_hash: ContentHash
    request_id: ObjectId
    trace_id: ObjectId
    actor_id: ObjectId
    workspace_id: ObjectId
    data_profile_version: ObjectId
    release_id: ObjectId
    source_binding_version: ObjectId
    authorization_revision: InitialRevision
    grant_issued_at: AwareDatetime
    grant_expires_at: AwareDatetime
    grant_revalidate_at: AwareDatetime | None = None
    planner_request_hash: ContentHash
    step_index: Annotated[int, Field(strict=True, ge=1, le=64)]
    result_ref_hashes: tuple[ContentHash, ...] = Field(default=(), max_length=64)
    observation_ref_hashes: tuple[ContentHash, ...] = Field(default=(), max_length=64)
    prompt_hash: ContentHash
    authorized_until: AwareDatetime

    @model_validator(mode="after")
    def exact_artifact_shapes(self) -> Self:
        # The producer resolves whole typed refs; hashes avoid a control-plane/runtime cycle.
        if any(
            len(set(refs)) != len(refs)
            for refs in (self.result_ref_hashes, self.observation_ref_hashes)
        ):
            raise ValueError("synthetic planning requires unique complete-ref hashes")
        if len(self.result_ref_hashes) != len(self.observation_ref_hashes) or (
            self.step_index == 1
        ) != (not self.result_ref_hashes):
            raise ValueError("only the initial planning step has no result/observation pairs")
        if self.grant_issued_at >= self.grant_expires_at:
            raise ValueError("synthetic planning grant timestamps must be ordered")
        return self


class SyntheticPlanningInputV1(_SyntheticPlanningPayloadV1):
    """Exact synthetic projection identity; trusted producers prove its origin separately."""

    source: SourceVersionRefV1

    @classmethod
    def create(cls, *, source_id: str, **values: object) -> Self:
        # Query Routing imports network context while initializing its package.
        from app.domain.query_routing.hashing import canonical_sha256

        payload = _SyntheticPlanningPayloadV1.model_validate(values)
        return cls(
            **payload.model_dump(),
            source=SourceVersionRefV1(
                kind="synthetic_tool_observation",
                source_id=source_id,
                version=payload.planner_request_hash,
                content_hash=canonical_sha256(payload),
            ),
        )

    @property
    def projection_hash(self) -> str:
        from app.domain.query_routing.hashing import canonical_sha256

        return canonical_sha256(self.model_dump(mode="json", exclude={"source"}, round_trip=True))

    @model_validator(mode="after")
    def exact_source_identity(self) -> Self:
        if (
            self.source.kind != "synthetic_tool_observation"
            or self.source.version != self.planner_request_hash
            or self.source.content_hash != self.projection_hash
        ):
            raise ValueError("synthetic planning source must bind the complete projection")
        return self


class SyntheticPlanningPermitV1(ModelAccessDTO):
    schema_version: Literal["synthetic-planning-permit.v1"] = "synthetic-planning-permit.v1"
    input: SyntheticPlanningInputV1
    context: ResolvedNetworkContextV1
    binding: PurposeDestinationBindingV1


class BusinessPlanningApprovalV1(ModelAccessDTO):
    """Server supplied, request-specific approval; never accepted from query JSON.

    No production issuer is configured by the engineering implementation.
    A fresh provider read must confirm this exact approval before every call.
    """

    schema_version: Literal["business-planning-approval.v1"] = "business-planning-approval.v1"
    approval_id: ObjectId
    revision: Revision
    input_contract: Literal["business-planning-observation.v1"] = "business-planning-observation.v1"
    context: ResolvedNetworkContextV1
    binding: PurposeDestinationBindingV1
    request_ref_hash: ContentHash
    scope_grant_hash: ContentHash
    runtime_lineage_hash: ContentHash
    max_call_seconds: Annotated[int, Field(strict=True, ge=1, le=600)]
    issued_at: AwareDatetime
    expires_at: AwareDatetime

    @model_validator(mode="after")
    def local_planning_only(self) -> Self:
        if (
            self.context.answer_method != "intranet"
            or self.binding.network_mode != "intranet"
            or self.binding.purpose != "analysis_planning"
            or self.binding.model_access_release_id != self.context.model_access_release_id
            or self.issued_at >= self.expires_at
        ):
            raise ValueError("business planning approval requires an exact local planning binding")
        return self


class _BusinessPlanningInputPayloadV1(ModelAccessDTO):
    """Hashes only; raw values and prompt text never enter audit metadata."""

    schema_version: Literal["business-planning-input.v1"] = "business-planning-input.v1"
    approval_hash: ContentHash
    planner_request_hash: ContentHash
    prompt_hash: ContentHash
    authorized_until: AwareDatetime


class BusinessPlanningInputV1(_BusinessPlanningInputPayloadV1):
    source: SourceVersionRefV1

    @classmethod
    def create(cls, *, source_id: str, **fields: object) -> Self:
        from app.domain.query_routing.hashing import canonical_sha256

        payload = _BusinessPlanningInputPayloadV1.model_validate(fields)
        return cls(
            **payload.model_dump(),
            source=SourceVersionRefV1(
                kind="business_tool_observation",
                source_id=source_id,
                version=payload.planner_request_hash,
                content_hash=canonical_sha256(payload),
            ),
        )

    @model_validator(mode="after")
    def exact_source(self) -> Self:
        from app.domain.query_routing.hashing import canonical_sha256

        expected = canonical_sha256(self.model_dump(mode="json", exclude={"source"}))
        if (
            self.source.kind != "business_tool_observation"
            or self.source.version != self.planner_request_hash
            or self.source.content_hash != expected
        ):
            raise ValueError("business planning source must bind its complete input")
        return self


class BusinessPlanningPermitV1(ModelAccessDTO):
    schema_version: Literal["business-planning-permit.v1"] = "business-planning-permit.v1"
    input: BusinessPlanningInputV1
    approval: BusinessPlanningApprovalV1


class EgressCallV1(ModelAccessDTO):
    call_id: ObjectId
    context: ResolvedNetworkContextV1
    binding: PurposeDestinationBindingV1
    input_sources: tuple[SourceVersionRefV1, ...] = Field(min_length=1, max_length=1000)
    input_text: SecretStr = Field(repr=False, exclude=True)
    input_tokens: InitialRevision
    max_input_tokens: PositiveInt
    max_input_bytes: Annotated[int, Field(strict=True, ge=1, le=MAX_EGRESS_WIRE_BYTES)]
    deadline: AwareDatetime
    media: OcrPageMediaV1 | None = None
    analytics_summary: AnalyticsSummaryPermitV1 | None = None
    synthetic_planning: SyntheticPlanningPermitV1 | None = None
    business_planning: BusinessPlanningPermitV1 | None = None
    skill_packages: SkillPackagePermitV1 | None = None

    @field_validator("input_text")
    @classmethod
    def bounded_text(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) > MAX_EGRESS_WIRE_BYTES:
            raise ValueError("egress input exceeds the maximum budget")
        return value


class NetworkPolicyFactsV1(ModelAccessDTO):
    """Fresh server facts for this call, never cached as a reusable permission."""

    workspace_id: ObjectId
    data_profile_version: ObjectId
    network_policy_revision: Revision
    session_binding: SessionNetworkBindingV1
    purpose_bindings: tuple[PurposeDestinationBindingV1, ...] = Field(max_length=1000)
    destinations: tuple[DestinationPolicy, ...] = Field(max_length=100)
    disabled_connection_ids: tuple[ObjectId, ...] = Field(default=(), max_length=1000)
    sources: tuple[SourceAuthorizationV1, ...] = Field(max_length=1000)
    grants: tuple[ScopedEgressGrantV1, ...] = Field(default=(), max_length=1000)
    attachment_preauthorizations: tuple[AttachmentModelPreauthorizationRuleV1, ...] = Field(
        default=(), max_length=100
    )
    turn_admissions: tuple[TurnAdmissionV1, ...] = Field(default=(), max_length=1000)
    original_purpose_authorized: bool
    audit_available: bool


class EgressDecisionV1(ModelAccessDTO):
    schema_version: Literal["egress-decision.v1"] = "egress-decision.v1"
    outcome: Literal["allow", "deny"]
    reason_code: ObjectId
    policy_revision: Revision
    checked_at: AwareDatetime
    call_id: ObjectId


class NetworkRecipientV1(ModelAccessDTO):
    destination_id: ObjectId
    destination_revision: Revision
    display_name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    service_host: Annotated[str, StringConstraints(min_length=1, max_length=253)]
    purposes: tuple[EgressPurpose, ...] = Field(max_length=15)


class NetworkModelSummaryV1(ModelAccessDTO):
    purpose_id: PurposeId
    display_name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    model_id: ObjectId
    model_kind: ModelKind


from app.domain.model_access.reasoning import ReasoningEffort


class AnswerModelOptionV1(ModelAccessDTO):
    reasoning_levels: tuple[ReasoningEffort, ...] = ()
    reasoning_effort: ReasoningEffort | None = None
    model_entry_id: ObjectId
    display_name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    model_id: ObjectId
    is_default: bool = False
    provider_key: ObjectId | None = None
    provider_display_name: (
        Annotated[str, StringConstraints(min_length=1, max_length=120)] | None
    ) = None
    logo_asset_id: ObjectId | None = None


class AnswerMethodAvailabilityV1(ModelAccessDTO):
    answer_method: AnswerMethod
    available: bool
    reason_code: ObjectId | None = None
    recipients: tuple[NetworkRecipientV1, ...] = Field(default=(), max_length=100)
    model_summary: tuple[NetworkModelSummaryV1, ...] = Field(default=(), max_length=14)
    answer_model_options: tuple[AnswerModelOptionV1, ...] = Field(default=(), max_length=1000)


class NetworkAvailabilityV1(ModelAccessDTO):
    contract_version: Literal["model-access.v1"] = "model-access.v1"
    availability_revision: ObjectId
    default_answer_method: AnswerMethod | None = None
    methods: tuple[AnswerMethodAvailabilityV1, ...] = Field(max_length=3)
    network_binding_revision: Revision | None = None
    attachment_preauthorization: AttachmentModelPreauthorizationV1 | None = None
