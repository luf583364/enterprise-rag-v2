"""Administrator metadata contract; this catalog grants no tool execution rights."""

from datetime import UTC, datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

ResourceKey = Literal["knowledge", "sales", "logistics", "foreign_trade"]
SectionStatus = Literal[
    "ready", "partial", "empty", "disabled", "forbidden", "unavailable", "unknown"
]
Text = Annotated[str, Field(min_length=1, max_length=512)]
CatalogReason = Literal[
    "CATALOG_DISABLED",
    "CATALOG_READ_FORBIDDEN",
    "CATALOG_DEPENDENCY_UNAVAILABLE",
    "CATALOG_VERSION_CHANGED",
    "CATALOG_METADATA_UNKNOWN",
    "CATALOG_LIMIT_EXCEEDED",
    "CATALOG_NOT_WIRED",
    "CATALOG_NOT_PREPARED",
    "CATALOG_AUDIT_UNAVAILABLE",
]


class CatalogModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CatalogReadIssue(CatalogModel):
    authority: Literal["queries", "knowledge", "foreign_trade", "entity_registry", "unknown"]
    status: Literal["disabled", "forbidden", "unavailable", "unknown"]
    reason_code: CatalogReason


class AuthorityRef(CatalogModel):
    kind: Literal[
        "query_rule",
        "knowledge_base",
        "kb_release",
        "entity_registry_release",
        "foreign_trade_snapshot",
    ]
    id: Text
    version: Text | None = None
    definition_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Verification(CatalogModel):
    status: Literal["not_verified", "verified", "failed"] = "not_verified"
    checked_at: AwareDatetime | None = None
    basis_ref: Text | None = None
    subject_ref: AuthorityRef | None = None
    dependency_refs: tuple[AuthorityRef, ...] = ()
    coverage_ref: Text | None = None
    valid_until: AwareDatetime | None = None

    @model_validator(mode="after")
    def exact_receipt(self):
        if self.status != "not_verified" and not (
            self.checked_at
            and self.basis_ref
            and self.subject_ref
            and self.subject_ref.version
            and self.coverage_ref
            and self.valid_until
            and self.checked_at < self.valid_until
            and self.checked_at <= datetime.now(UTC) < self.valid_until
            and all(ref.version for ref in self.dependency_refs)
        ):
            raise ValueError("verification requires an exact, resolvable receipt binding")
        return self


class ResourceView(CatalogModel):
    resource_key: ResourceKey
    display_name: Text
    mode: Literal["knowledge_release", "read_only_database", "offline_snapshot"]
    source_ids: tuple[Text, ...]
    configuration: Literal["ready", "incomplete", "disabled", "unknown"]
    publication: Literal["published", "not_published", "unknown"]
    authority_refs: tuple[AuthorityRef, ...] = ()
    data_as_of: Text | None = None
    verification: Verification = Field(default_factory=Verification)
    limitations: tuple[Text, ...] = ()


class ServiceView(CatalogModel):
    resource_key: ResourceKey
    display_name: Text
    kind: Literal["controlled_query", "knowledge_retrieval", "snapshot_read"]
    authority_ref: AuthorityRef
    source_id: Text | None = None
    source_version: Text | None = None
    data_as_of: Text | None = None
    enabled: bool | None = None
    ready: bool | None = None
    source_ready: bool | None = None
    revision: int | None = Field(default=None, ge=0)
    metric_id: Text | None = None
    input_summary: tuple[Text, ...] = ()
    output_summary: tuple[Text, ...] = ()
    verification: Verification = Field(default_factory=Verification)
    limitations: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def verification_subject_matches(self):
        if self.verification.status != "not_verified" and (
            self.verification.subject_ref != self.authority_ref
            or self.authority_ref.kind == "query_rule"
            and not self.authority_ref.definition_hash
        ):
            raise ValueError("verification subject must match this exact service definition")
        return self


class MappingView(CatalogModel):
    resource_key: ResourceKey
    registry_release_ref: AuthorityRef
    source_id: Text
    reviewed_binding_count: int = Field(ge=0)
    metric_ids: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def published_registry_only(self):
        if self.registry_release_ref.kind != "entity_registry_release":
            raise ValueError("mapping must reference a published Entity Registry release")
        return self


T = TypeVar("T")


class Section(CatalogModel, Generic[T]):
    status: SectionStatus
    observed_at: AwareDatetime | None = None
    reason_code: CatalogReason | None = None
    items: tuple[T, ...] = ()

    @model_validator(mode="after")
    def no_hidden_items(self):
        if self.status not in ("ready", "partial") and self.items:
            raise ValueError("non-readable sections cannot contain items")
        if self.status == "ready" and not self.items:
            raise ValueError("use empty for an authoritative empty section")
        return self


class HubCatalog(CatalogModel):
    schema_version: Literal["data-service-hub.catalog.v0.1"] = "data-service-hub.catalog.v0.1"
    request_id: Text
    generated_at: AwareDatetime
    consistency: Literal["per_authority"] = "per_authority"
    resources: Section[ResourceView]
    services: Section[ServiceView]
    mappings: Section[MappingView]
    issues: tuple[CatalogReadIssue, ...] = ()

    @model_validator(mode="after")
    def visible_references(self):
        visible = {item.resource_key: set(item.source_ids) for item in self.resources.items}
        for item in (*self.services.items, *self.mappings.items):
            if item.resource_key not in visible or item.source_id not in visible[item.resource_key]:
                raise ValueError("catalog entry must reference a visible source")
        return self
