"""Pure production source-binding contracts; no I/O, driver, or SQL logic."""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.semantic_refs import StatusPolicyRefV1
from app.domain.analytics.sales_logistics_model import (
    LogisticsShipment,
    OrderShipmentBridge,
    SalesOrder,
    SalesOrderItem,
)
from app.domain.analytics.sales_model import CanonicalSalesRecord
from app.domain.query_routing.hashing import canonical_sha256


class SourceFieldMapping(BaseModel):
    canonical_field: str
    source_field: str | None = None
    transform: str | None = None
    confirmed_by_owner: bool = False

    @field_validator("canonical_field")
    @classmethod
    def _require_canonical_field(cls, value: str) -> str:
        if value not in CanonicalSalesRecord.model_fields:
            raise ValueError(f"unknown canonical sales field: {value}")
        return value


class SalesSourceBinding(BaseModel):
    binding_id: str
    source_kind: Literal["query_catalog_item", "readonly_view"]
    source_ref: str
    field_mappings: list[SourceFieldMapping]
    status: Literal["draft", "owner_confirmed", "enabled"]

    @model_validator(mode="after")
    def _validate_status_constraints(self) -> "SalesSourceBinding":
        canonical_fields = [mapping.canonical_field for mapping in self.field_mappings]
        if len(canonical_fields) != len(set(canonical_fields)):
            raise ValueError("canonical fields may only be mapped once")
        if set(canonical_fields) != set(CanonicalSalesRecord.model_fields):
            raise ValueError("binding must contain every CanonicalSalesRecord field")
        if self.status in {"owner_confirmed", "enabled"} and not all(
            mapping.confirmed_by_owner and mapping.source_field for mapping in self.field_mappings
        ):
            raise ValueError(
                "owner_confirmed/enabled bindings require every field to be mapped and confirmed"
            )
        return self


DRAFT_SALES_SOURCE_BINDING = SalesSourceBinding(
    binding_id="sales-production-draft",
    source_kind="readonly_view",
    source_ref="pending_owner_dba_survey",
    field_mappings=[
        SourceFieldMapping(canonical_field=field_name)
        for field_name in CanonicalSalesRecord.model_fields
    ],
    status="draft",
)


SOURCE_BINDING_V2_SCHEMA_VERSION = "sales-logistics-source-binding.v2"
P0_OWNER_DECISION_REF = "DA-P0-2026-08-21"
LF_OWNER_DECISION_REF = "DA-LF-2024-2025-2026-08-24"
OR_EP_OPERATIONAL_PROFILE_FAMILY = "or-ep-operational.v1"

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PhysicalFieldName = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]*$")]
PhysicalSourceRef = Annotated[
    str,
    StringConstraints(pattern=r"^[A-Z][A-Z0-9_]*\.[A-Z][A-Z0-9_]*$"),
]
CanonicalEntityName = Literal[
    "SalesOrder",
    "SalesOrderItem",
    "LogisticsShipment",
    "OrderShipmentBridge",
]
FactGrain = Literal[
    "sales_order_head",
    "sales_order_item",
    "logistics_shipment",
    "order_shipment_relation",
]


class SourceFieldMappingV2(BaseModel):
    """One reviewed physical-to-logical mapping within a V2 binding artifact."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    logical_field: NonEmptyStr
    source_field: PhysicalFieldName | None = None
    mapping_status: Literal["exact", "unpublished"]
    projection_policy: Literal["safe", "restricted", "unpublished"]

    @model_validator(mode="after")
    def _mapping_shape_is_consistent(self) -> "SourceFieldMappingV2":
        if self.mapping_status == "exact":
            if self.source_field is None or self.projection_policy == "unpublished":
                raise ValueError("exact mappings require a source field and projection policy")
        elif self.source_field is not None or self.projection_policy != "unpublished":
            raise ValueError("unpublished mappings cannot name or project a physical field")
        return self


class SourceTimeRoleBindingV2(BaseModel):
    """An approved semantic time role bound to one exact field mapping."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    time_role_id: NonEmptyStr
    logical_field: NonEmptyStr
    source_field: PhysicalFieldName


class _SourceBindingDefinitionV2(BaseModel):
    """Versioned, entity-aware source binding for governed analytics.

    This extends the existing source-binding module instead of creating a
    second registry. It is descriptive only: no credentials, connection
    strings, executable SQL, or runtime connector behavior are accepted.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    _ENTITY_MODELS: ClassVar[dict[str, type[BaseModel]]] = {
        "SalesOrder": SalesOrder,
        "SalesOrderItem": SalesOrderItem,
        "LogisticsShipment": LogisticsShipment,
        "OrderShipmentBridge": OrderShipmentBridge,
    }
    _EXPECTED_GRAIN: ClassVar[dict[str, str]] = {
        "SalesOrder": "sales_order_head",
        "SalesOrderItem": "sales_order_item",
        "LogisticsShipment": "logistics_shipment",
        "OrderShipmentBridge": "order_shipment_relation",
    }
    _EXPECTED_DEDUPE_KEYS: ClassVar[dict[str, tuple[str, ...]]] = {
        "SalesOrder": ("source_order_id",),
        "SalesOrderItem": ("source_order_item_id",),
        "LogisticsShipment": ("source_shipment_id",),
        "OrderShipmentBridge": ("source_order_id", "source_shipment_id"),
    }
    _PRIMARY_KEY_ALIAS_FIELDS: ClassVar[dict[str, frozenset[str]]] = {
        "SalesOrder": frozenset({"source_order_id", "order_num"}),
        "LogisticsShipment": frozenset({"source_shipment_id", "express_num"}),
    }
    _EXPECTED_SOURCE_SYSTEM_BY_REF: ClassVar[dict[str, str]] = {
        "DISSUSER.OR_ORDER": "or-sales-operational",
        "DISSUSER.OR_ORDERPRODUCT": "or-sales-operational",
        "EXPUSER.EP_EXPRESSORDER": "ep-logistics-operational",
        "DISSUSER.LF_CESHI": "sales_lf_2024_2025",
        "EXPUSER.LF_CESHI": "logistics_lf_2024_2025",
    }
    _FORBIDDEN_SAFE_SOURCE_TOKENS: ClassVar[tuple[str, ...]] = (
        "PHONE",
        "MOBILE",
        "TEL",
        "IDENTITY",
        "IDCARD",
        "ID_CARD",
        "CONTACT",
        "ADDRESS",
        "CONSIGNEE",
        "RECEIVER",
        "DRIVER",
        "VEHICLE",
        "CAR_NUM",
        "CARNUM",
    )

    binding_id: NonEmptyStr
    revision: int = Field(default=1, ge=1)
    binding_version: NonEmptyStr
    owner_decision_ref: Literal[P0_OWNER_DECISION_REF, LF_OWNER_DECISION_REF]
    entity_name: CanonicalEntityName
    source_ref: PhysicalSourceRef
    source_primary_key: tuple[PhysicalFieldName, ...] = Field(min_length=1)
    fact_grain: FactGrain
    dedupe_keys: tuple[NonEmptyStr, ...] = Field(min_length=1)
    time_roles: tuple[SourceTimeRoleBindingV2, ...] = ()
    status_policy_refs: tuple[StatusPolicyRefV1, ...] = ()
    approved_source_fields: tuple[PhysicalFieldName, ...] = Field(min_length=1)
    field_mappings: tuple[SourceFieldMappingV2, ...] = Field(min_length=1)
    owner_confirmed: bool

    @model_validator(mode="after")
    def _binding_is_closed_and_safe(self) -> "_SourceBindingDefinitionV2":
        entity_model = self._ENTITY_MODELS[self.entity_name]
        logical_fields = [item.logical_field for item in self.field_mappings]
        exact_mappings = {
            item.logical_field: item
            for item in self.field_mappings
            if item.mapping_status == "exact"
        }
        exact_source_fields = [
            item.source_field for item in self.field_mappings if item.mapping_status == "exact"
        ]

        if self.fact_grain != self._EXPECTED_GRAIN[self.entity_name]:
            raise ValueError("fact grain does not match the canonical entity")
        if tuple(self.dedupe_keys) != self._EXPECTED_DEDUPE_KEYS[self.entity_name]:
            raise ValueError("dedupe keys do not match the canonical fact grain")
        if len(logical_fields) != len(set(logical_fields)):
            raise ValueError("logical fields may only be mapped once")
        source_field_logical_fields: dict[str, set[str]] = {}
        for item in self.field_mappings:
            if item.mapping_status == "exact" and item.source_field is not None:
                source_field_logical_fields.setdefault(item.source_field, set()).add(
                    item.logical_field
                )
        allowed_alias_fields = self._PRIMARY_KEY_ALIAS_FIELDS.get(self.entity_name)
        for source_field, mapped_logical_fields in source_field_logical_fields.items():
            if len(mapped_logical_fields) == 1:
                continue
            if (
                allowed_alias_fields is None
                or mapped_logical_fields != allowed_alias_fields
                or source_field not in self.source_primary_key
            ):
                raise ValueError("physical source fields may only be mapped once")
        unknown_logical_fields = set(logical_fields) - set(entity_model.model_fields)
        if unknown_logical_fields:
            raise ValueError(f"unknown logical fields: {sorted(unknown_logical_fields)}")
        if len(self.source_primary_key) != len(set(self.source_primary_key)):
            raise ValueError("source primary-key fields must be unique")
        if len(self.approved_source_fields) != len(set(self.approved_source_fields)):
            raise ValueError("approved source fields must be unique")
        if not set(self.source_primary_key) <= set(self.approved_source_fields):
            raise ValueError("source primary key must use approved physical fields")
        if not set(exact_source_fields) <= set(self.approved_source_fields):
            raise ValueError("exact mappings must use owner-approved physical fields")
        if not set(self.source_primary_key) <= set(exact_source_fields):
            raise ValueError("source primary key must be represented by an exact mapping")

        for mapping in self.field_mappings:
            if mapping.projection_policy != "safe" or mapping.source_field is None:
                continue
            if any(token in mapping.source_field for token in self._FORBIDDEN_SAFE_SOURCE_TOKENS):
                raise ValueError("PII or restricted physical fields cannot enter safe projection")

        if len(self.time_roles) != len({item.time_role_id for item in self.time_roles}):
            raise ValueError("time roles must be unique")
        for role in self.time_roles:
            mapping = exact_mappings.get(role.logical_field)
            if mapping is None or mapping.source_field != role.source_field:
                raise ValueError("time roles must reference a matching exact field mapping")
        status_policy_ids = [item.status_policy_id for item in self.status_policy_refs]
        if len(status_policy_ids) != len(set(status_policy_ids)):
            raise ValueError("status policy references must be unique")
        return self


class SourceBindingDraftTemplateV2(_SourceBindingDefinitionV2):
    """Owner-reviewed physical mapping that is not a published artifact."""

    profile_ref: None = None
    status: Literal["draft"] = "draft"

    def publish(
        self,
        *,
        profile: SingleSourceDataProfileV1,
        status: Literal["owner_confirmed", "enabled"],
    ) -> "SourceBindingV2":
        return SourceBindingV2.create(
            profile=profile,
            status=status,
            **self.model_dump(exclude={"profile_ref", "status"}),
        )


class _SourceBindingPayloadV2(_SourceBindingDefinitionV2):
    profile_ref: VersionedArtifactRefV1
    status: Literal["owner_confirmed", "enabled"]

    @model_validator(mode="after")
    def _publication_is_closed(self) -> "_SourceBindingPayloadV2":
        if self.profile_ref.artifact_schema_version != "single-source-data-profile.v1":
            raise ValueError("published binding requires a SingleSourceDataProfile ref")
        if not self.owner_confirmed:
            raise ValueError("owner-confirmed or enabled bindings require owner confirmation")
        if self.status == "enabled":
            entity_model = self._ENTITY_MODELS[self.entity_name]
            exact_fields = {
                item.logical_field for item in self.field_mappings if item.mapping_status == "exact"
            }
            required_fields = {
                name for name, field in entity_model.model_fields.items() if field.is_required()
            }
            missing_required = required_fields - exact_fields
            if missing_required:
                raise ValueError(
                    f"enabled bindings require exact mappings for: {sorted(missing_required)}"
                )
        return self


class SourceBindingV2(_SourceBindingPayloadV2):
    """Self-verifying source-binding artifact with exact profile lineage."""

    schema_version: Literal[SOURCE_BINDING_V2_SCHEMA_VERSION] = SOURCE_BINDING_V2_SCHEMA_VERSION
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(
        cls,
        *,
        profile: SingleSourceDataProfileV1,
        **values: object,
    ) -> "SourceBindingV2":
        if "profile_ref" in values:
            raise ValueError("profile_ref must be derived from a resolved DataProfile artifact")
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        resolved_profile = SingleSourceDataProfileV1.model_validate(profile.model_dump())
        binding_version = values.get("binding_version")
        if resolved_profile.source_binding_version != binding_version:
            raise ValueError("DataProfile source binding version mismatch")
        source_ref = values.get("source_ref")
        expected_source_system = (
            cls._EXPECTED_SOURCE_SYSTEM_BY_REF.get(source_ref)
            if isinstance(source_ref, str)
            else None
        )
        if expected_source_system is None:
            raise ValueError("binding source_ref has no exact source-system assignment")
        if resolved_profile.source_system != expected_source_system:
            raise ValueError("DataProfile source system does not match binding source")
        values["profile_ref"] = resolved_profile.to_ref()
        payload = _SourceBindingPayloadV2.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "SourceBindingV2":
        payload = _SourceBindingPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("source binding content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.binding_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2 = SourceBindingDraftTemplateV2(
    binding_id="or-order-sales-order",
    binding_version="or-order-sales-order.v1",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    entity_name="SalesOrder",
    source_ref="DISSUSER.OR_ORDER",
    source_primary_key=("ORDERID",),
    fact_grain="sales_order_head",
    dedupe_keys=("source_order_id",),
    time_roles=(
        SourceTimeRoleBindingV2(
            time_role_id="sales_order_period",
            logical_field="order_date",
            source_field="ORDERDATE",
        ),
    ),
    status_policy_refs=(
        StatusPolicyRefV1(
            status_policy_id="sales_order_metric_validity",
            definition_version="v1",
        ),
    ),
    approved_source_fields=(
        "ORDERID",
        "ORDERNUM",
        "ORDERDATE",
        "ORDERSTATE",
        "BUYCOMPANYNAME",
        "TOTALAMOUNT",
        "REALTOTALPRICE",
    ),
    field_mappings=(
        SourceFieldMappingV2(
            logical_field="source_order_id",
            source_field="ORDERID",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="order_num",
            source_field="ORDERNUM",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="order_date",
            source_field="ORDERDATE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="order_status",
            source_field="ORDERSTATE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="sales_customer",
            source_field="BUYCOMPANYNAME",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="total_amount",
            source_field="TOTALAMOUNT",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="actual_payable_amount",
            source_field="REALTOTALPRICE",
            mapping_status="exact",
            projection_policy="safe",
        ),
    ),
    status="draft",
    owner_confirmed=True,
)


P0_OR_ORDERPRODUCT_SOURCE_BINDING_TEMPLATE_V2 = SourceBindingDraftTemplateV2(
    binding_id="or-orderproduct-sales-order-item",
    binding_version="or-orderproduct-sales-order-item.v1",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    entity_name="SalesOrderItem",
    source_ref="DISSUSER.OR_ORDERPRODUCT",
    source_primary_key=("ORDERPRODUCTID",),
    fact_grain="sales_order_item",
    dedupe_keys=("source_order_item_id",),
    status_policy_refs=(
        StatusPolicyRefV1(
            status_policy_id="sales_order_metric_validity",
            definition_version="v1",
        ),
    ),
    approved_source_fields=("ORDERPRODUCTID", "ORDERID", "SALECOUNT", "SALEPRICE"),
    field_mappings=(
        SourceFieldMappingV2(
            logical_field="source_order_item_id",
            source_field="ORDERPRODUCTID",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="source_order_id",
            source_field="ORDERID",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="order_num",
            mapping_status="unpublished",
            projection_policy="unpublished",
        ),
        SourceFieldMappingV2(
            logical_field="sale_quantity",
            source_field="SALECOUNT",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="sale_price",
            source_field="SALEPRICE",
            mapping_status="exact",
            projection_policy="safe",
        ),
    ),
    status="draft",
    owner_confirmed=True,
)


P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2 = SourceBindingDraftTemplateV2(
    binding_id="ep-expressorder-logistics-shipment",
    binding_version="ep-expressorder-logistics-shipment.v1",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    entity_name="LogisticsShipment",
    source_ref="EXPUSER.EP_EXPRESSORDER",
    source_primary_key=("EXPRESSORDERID",),
    fact_grain="logistics_shipment",
    dedupe_keys=("source_shipment_id",),
    time_roles=(
        SourceTimeRoleBindingV2(
            time_role_id="flow_created_at",
            logical_field="flow_created_at",
            source_field="ADDTIME",
        ),
        SourceTimeRoleBindingV2(
            time_role_id="pickup_at_candidate",
            logical_field="pickup_at_candidate",
            source_field="PICKDATE",
        ),
        SourceTimeRoleBindingV2(
            time_role_id="shipment_leave_out_period",
            logical_field="leave_out_at",
            source_field="LEAVEOUTDATE",
        ),
        SourceTimeRoleBindingV2(
            time_role_id="receipt_uploaded_at",
            logical_field="receipt_uploaded_at",
            source_field="DELIVERYTIME",
        ),
    ),
    status_policy_refs=(
        StatusPolicyRefV1(
            status_policy_id="logistics_task_validity",
            definition_version="v1",
        ),
    ),
    approved_source_fields=(
        "EXPRESSORDERID",
        "EXPRESSNUM",
        "STATE",
        "TRANSPORTTONNE",
        "ADDTIME",
        "PICKDATE",
        "LEAVEOUTDATE",
        "DELIVERYTIME",
        "EXPFREIGHT",
    ),
    field_mappings=(
        SourceFieldMappingV2(
            logical_field="source_shipment_id",
            source_field="EXPRESSORDERID",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="express_num",
            source_field="EXPRESSNUM",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="logistics_customer",
            mapping_status="unpublished",
            projection_policy="unpublished",
        ),
        SourceFieldMappingV2(
            logical_field="transport_tonne",
            source_field="TRANSPORTTONNE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="flow_created_at",
            source_field="ADDTIME",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="pickup_at_candidate",
            source_field="PICKDATE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="leave_out_at",
            source_field="LEAVEOUTDATE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="receipt_uploaded_at",
            source_field="DELIVERYTIME",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="state",
            source_field="STATE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="carrier_freight_raw",
            source_field="EXPFREIGHT",
            mapping_status="exact",
            projection_policy="safe",
        ),
    ),
    status="draft",
    owner_confirmed=True,
)


LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2 = SourceBindingDraftTemplateV2(
    binding_id="sales-lf-2024-2025-sales-order",
    binding_version="sales-lf-2024-2025-sales-order.v1",
    owner_decision_ref=LF_OWNER_DECISION_REF,
    entity_name="SalesOrder",
    source_ref="DISSUSER.LF_CESHI",
    source_primary_key=("ORDER_NUM",),
    fact_grain="sales_order_head",
    dedupe_keys=("source_order_id",),
    time_roles=(
        SourceTimeRoleBindingV2(
            time_role_id="sales_order_period",
            logical_field="order_date",
            source_field="ORDER_DATE",
        ),
    ),
    status_policy_refs=(
        StatusPolicyRefV1(
            status_policy_id="sales_order_metric_validity",
            definition_version="v1",
        ),
    ),
    approved_source_fields=(
        "ORDER_NUM",
        "ORDER_DATE",
        "ORDER_TYPE",
        "STATE_NAME",
        "BUY_COMPANY_NAME",
        "TOTAL_AMOUNT",
        "REAL_TOTAL_PRICE",
    ),
    field_mappings=(
        SourceFieldMappingV2(
            logical_field="source_order_id",
            source_field="ORDER_NUM",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="order_num",
            source_field="ORDER_NUM",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="order_date",
            source_field="ORDER_DATE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="order_type",
            source_field="ORDER_TYPE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="order_status",
            source_field="STATE_NAME",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="sales_customer",
            source_field="BUY_COMPANY_NAME",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="total_amount",
            source_field="TOTAL_AMOUNT",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="actual_payable_amount",
            source_field="REAL_TOTAL_PRICE",
            mapping_status="exact",
            projection_policy="safe",
        ),
    ),
    status="draft",
    owner_confirmed=True,
)


LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2 = SourceBindingDraftTemplateV2(
    binding_id="logistics-lf-2024-2025-logistics-shipment",
    binding_version="logistics-lf-2024-2025-logistics-shipment.v1",
    owner_decision_ref=LF_OWNER_DECISION_REF,
    entity_name="LogisticsShipment",
    source_ref="EXPUSER.LF_CESHI",
    source_primary_key=("EXPRESS_NUM",),
    fact_grain="logistics_shipment",
    dedupe_keys=("source_shipment_id",),
    time_roles=(
        SourceTimeRoleBindingV2(
            time_role_id="flow_created_at",
            logical_field="flow_created_at",
            source_field="ADD_TIME",
        ),
        SourceTimeRoleBindingV2(
            time_role_id="pickup_at_candidate",
            logical_field="pickup_at_candidate",
            source_field="PICK_DATE",
        ),
        SourceTimeRoleBindingV2(
            time_role_id="shipment_leave_out_period",
            logical_field="leave_out_at",
            source_field="LEAVE_OUT_DATE",
        ),
        SourceTimeRoleBindingV2(
            time_role_id="receipt_uploaded_at",
            logical_field="receipt_uploaded_at",
            source_field="DELIVERY_TIME",
        ),
    ),
    status_policy_refs=(
        StatusPolicyRefV1(
            status_policy_id="logistics_task_validity",
            definition_version="v1",
        ),
    ),
    approved_source_fields=(
        "EXPRESS_NUM",
        "ORDER_NUM",
        "TRANSPORT_TONNE",
        "LEAVE_OUT_DATE",
        "DELIVERY_TIME",
        "ADD_TIME",
        "PICK_DATE",
        "EXP_COMPANY",
        "EXP_FREIGHT",
        "STATE_NAME",
    ),
    field_mappings=(
        SourceFieldMappingV2(
            logical_field="source_shipment_id",
            source_field="EXPRESS_NUM",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="express_num",
            source_field="EXPRESS_NUM",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="transport_tonne",
            source_field="TRANSPORT_TONNE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="flow_created_at",
            source_field="ADD_TIME",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="pickup_at_candidate",
            source_field="PICK_DATE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="leave_out_at",
            source_field="LEAVE_OUT_DATE",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="receipt_uploaded_at",
            source_field="DELIVERY_TIME",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="carrier",
            source_field="EXP_COMPANY",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="carrier_freight_raw",
            source_field="EXP_FREIGHT",
            mapping_status="exact",
            projection_policy="safe",
        ),
        SourceFieldMappingV2(
            logical_field="state",
            source_field="STATE_NAME",
            mapping_status="exact",
            projection_policy="safe",
        ),
    ),
    status="draft",
    owner_confirmed=True,
)


LF_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2: tuple[
    SourceBindingDraftTemplateV2,
    SourceBindingDraftTemplateV2,
] = (
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
)


P0_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2: tuple[
    SourceBindingDraftTemplateV2,
    ...,
] = (
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    P0_OR_ORDERPRODUCT_SOURCE_BINDING_TEMPLATE_V2,
    P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2,
)

# No P0 binding is published until an observed SingleSourceDataProfile artifact
# is resolved and supplied to ``SourceBindingDraftTemplateV2.publish``.
P0_SALES_LOGISTICS_SOURCE_BINDINGS_V2: tuple[SourceBindingV2, ...] = ()
