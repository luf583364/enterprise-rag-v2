"""Deterministic pre-aggregation quality gates for sales/logistics facts.

The gate reports source defects and deduplicates relationship pairs only.  It
never changes a fact value, fills a missing value, or converts an anomaly to
zero.  Suspected sentinel dates are supplied by a versioned policy artifact;
no source-specific sentinel is embedded in these rules.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from decimal import Decimal
from typing import Iterable, Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_profile import (
    OR_EP_OPERATIONAL_PROFILE_FAMILY,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.sales_logistics_model import (
    LogisticsShipment,
    OrderShipmentBridge,
    SalesOrder,
    SalesOrderItem,
    ShipmentDriverRelation,
    ShipmentVehicleRelation,
)
from app.domain.analytics.source_binding import (
    P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2,
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

DATA_QUALITY_POLICY_SCHEMA_VERSION = "sales-logistics-data-quality-policy.v1"
DATA_QUALITY_GATE_SCHEMA_VERSION = "sales-logistics-data-quality-gate.v1"

EntityKind = Literal["sales_order", "sales_order_item", "logistics_shipment", "bridge"]
FindingSeverity = Literal["error", "warning", "limitation"]


def _aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


class SentinelDateRuleV1(ContractModel):
    """Versioned policy input for a suspected date value and its disposition."""

    rule_id: ContractId
    suspected_value: datetime
    affected_time_role_ids: tuple[ContractId, ...] = Field(min_length=1)
    disposition: Literal["retain_with_limitation", "reject_time_aggregation"]
    limitation_code: NonEmptyStr

    @field_validator("suspected_value")
    @classmethod
    def _sentinel_is_aware(cls, value: datetime) -> datetime:
        if not _aware(value):
            raise ValueError("suspected sentinel timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _roles_are_unique(self) -> "SentinelDateRuleV1":
        if len(self.affected_time_role_ids) != len(set(self.affected_time_role_ids)):
            raise ValueError("sentinel time roles must be unique")
        return self


class _DataQualityPolicyPayloadV1(ContractModel):
    policy_id: ContractId
    revision: int = Field(default=1, ge=1)
    policy_version: NonEmptyStr
    sentinel_date_rules: tuple[SentinelDateRuleV1, ...]

    @model_validator(mode="after")
    def _rules_are_unique(self) -> "_DataQualityPolicyPayloadV1":
        if len({item.rule_id for item in self.sentinel_date_rules}) != len(
            self.sentinel_date_rules
        ):
            raise ValueError("sentinel rule ids must be unique")
        return self


class SalesLogisticsDataQualityPolicyV1(_DataQualityPolicyPayloadV1):
    """Self-verifying policy so a rule change always changes gate lineage."""

    schema_version: Literal[DATA_QUALITY_POLICY_SCHEMA_VERSION] = DATA_QUALITY_POLICY_SCHEMA_VERSION
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "SalesLogisticsDataQualityPolicyV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _DataQualityPolicyPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "SalesLogisticsDataQualityPolicyV1":
        payload = _DataQualityPolicyPayloadV1(
            **self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("data quality policy content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.policy_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class DataQualityFindingV1(ContractModel):
    code: NonEmptyStr
    severity: FindingSeverity
    entity_kind: EntityKind
    record_ref: NonEmptyStr
    field_name: NonEmptyStr
    limitation_code: NonEmptyStr


class GrainGateV1(ContractModel):
    entity_kind: EntityKind
    dedupe_key_id: NonEmptyStr
    input_row_count: int = Field(ge=0)
    unique_row_count: int = Field(ge=0)
    duplicate_row_count: int = Field(ge=0)
    aggregation_eligible: bool

    @model_validator(mode="after")
    def _counts_close(self) -> "GrainGateV1":
        if self.unique_row_count + self.duplicate_row_count != self.input_row_count:
            raise ValueError("grain gate row counts must close")
        expected_eligibility = self.entity_kind == "bridge" or self.duplicate_row_count == 0
        if self.aggregation_eligible != expected_eligibility:
            raise ValueError("grain gate aggregation eligibility contradicts duplicate rows")
        return self


class BridgePairV1(ContractModel):
    source_order_id: NonEmptyStr
    source_shipment_id: NonEmptyStr


class SalesLogisticsDataQualityGateRefV1(VersionedArtifactRefV1):
    artifact_schema_version: Literal[DATA_QUALITY_GATE_SCHEMA_VERSION] = (
        DATA_QUALITY_GATE_SCHEMA_VERSION
    )


class _DataQualityGatePayloadV1(ContractModel):
    gate_id: ContractId
    revision: int = Field(default=1, ge=1)
    policy_ref: VersionedArtifactRefV1
    data_profile_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1)
    accepted_for_aggregation: bool
    grain_gates: tuple[GrainGateV1, GrainGateV1, GrainGateV1, GrainGateV1]
    deduplicated_bridge_pairs: tuple[BridgePairV1, ...]
    findings: tuple[DataQualityFindingV1, ...]
    fact_row_count: int = Field(ge=0)
    child_relation_row_count: int = Field(ge=0)

    @model_validator(mode="after")
    def _gate_is_closed(self) -> "_DataQualityGatePayloadV1":
        if self.policy_ref.artifact_schema_version != DATA_QUALITY_POLICY_SCHEMA_VERSION:
            raise ValueError("data quality gate requires a versioned quality policy ref")
        if len({item.artifact_id for item in self.data_profile_refs}) != len(
            self.data_profile_refs
        ):
            raise ValueError("data quality gate DataProfile refs must be unique")
        if any(
            item.artifact_schema_version
            not in {"single-source-data-profile.v1", "composite-data-profile.v1"}
            for item in self.data_profile_refs
        ):
            raise ValueError("data quality gate requires published DataProfile refs")
        expected_entities = (
            "sales_order",
            "sales_order_item",
            "logistics_shipment",
            "bridge",
        )
        if tuple(item.entity_kind for item in self.grain_gates) != expected_entities:
            raise ValueError("grain gates must preserve the canonical entity order")
        expected_accepted = not any(item.severity == "error" for item in self.findings) and all(
            item.aggregation_eligible for item in self.grain_gates
        )
        if self.accepted_for_aggregation != expected_accepted:
            raise ValueError("aggregation decision contradicts findings or grain gates")
        if self.fact_row_count != sum(item.input_row_count for item in self.grain_gates[:3]):
            raise ValueError("fact row count must exclude bridge and child relations")
        bridge_gate = self.grain_gates[3]
        if len(self.deduplicated_bridge_pairs) != bridge_gate.unique_row_count:
            raise ValueError("deduplicated bridge pairs must match the bridge grain gate")
        bridge_pairs = {
            (item.source_order_id, item.source_shipment_id)
            for item in self.deduplicated_bridge_pairs
        }
        if len(bridge_pairs) != len(self.deduplicated_bridge_pairs):
            raise ValueError("deduplicated bridge pairs must be unique")
        return self


class SalesLogisticsDataQualityGateV1(_DataQualityGatePayloadV1):
    """Self-verifying gate; only bridge relations receive safe deduplication."""

    schema_version: Literal[DATA_QUALITY_GATE_SCHEMA_VERSION] = DATA_QUALITY_GATE_SCHEMA_VERSION
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "SalesLogisticsDataQualityGateV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _DataQualityGatePayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "SalesLogisticsDataQualityGateV1":
        payload = _DataQualityGatePayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("data quality gate content hash mismatch")
        return self

    @property
    def gate_hash(self) -> str:
        return self.content_hash

    def to_ref(self) -> SalesLogisticsDataQualityGateRefV1:
        return SalesLogisticsDataQualityGateRefV1(
            artifact_id=self.gate_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )

    def require_query_scope(
        self,
        *,
        data_profile_refs: tuple[VersionedArtifactRefV1, ...],
        fact_grain: str,
        dedupe_key_ids: tuple[str, ...],
    ) -> None:
        """Fail closed unless this accepted gate covers the exact query grain."""

        if not self.accepted_for_aggregation:
            raise ValueError("analytics query requires an accepted data quality gate")
        if set(self.data_profile_refs) != set(data_profile_refs):
            raise ValueError("data quality gate DataProfile refs mismatch query")
        expected = {
            "sales_order_head": ("sales_order", ("source_order_id",)),
            "sales_order_item": ("sales_order_item", ("source_order_item_id",)),
            "logistics_shipment": ("logistics_shipment", ("source_shipment_id",)),
            "order_shipment_relation": (
                "bridge",
                ("source_order_id", "source_shipment_id"),
            ),
        }.get(fact_grain)
        if expected is None:
            raise ValueError("data quality gate cannot approve an unresolved cross-domain grain")
        entity_kind, expected_keys = expected
        gate = next(item for item in self.grain_gates if item.entity_kind == entity_kind)
        if (
            gate.input_row_count == 0
            or gate.unique_row_count == 0
            or any(
                item.code == "GRAIN_NOT_OBSERVED" and item.entity_kind == entity_kind
                for item in self.findings
            )
        ):
            raise ValueError("data quality gate does not observe the requested grain")
        if (
            not gate.aggregation_eligible
            or tuple(dedupe_key_ids) != expected_keys
            or gate.dedupe_key_id != "+".join(expected_keys)
        ):
            raise ValueError("data quality gate grain or dedupe keys mismatch query")


def build_sales_order_profile_quality_gate(
    *,
    gate_id: str,
    revision: int,
    profile: SingleSourceDataProfileV1,
    policy: SalesLogisticsDataQualityPolicyV1,
) -> SalesLogisticsDataQualityGateV1:
    """Build the sales-order gate from one exact observed OR DataProfile.

    Only the sales-order grain is observed by this single-source profile. The
    other canonical grains remain explicit zero-count placeholders and are not
    inferred from, joined to, or represented as observations of the OR source.
    """

    resolved_profile = SingleSourceDataProfileV1.model_validate(
        profile.model_dump(mode="json", round_trip=True)
    )
    resolved_policy = SalesLogisticsDataQualityPolicyV1.model_validate(
        policy.model_dump(mode="json", round_trip=True)
    )
    if (
        resolved_profile.profile_family != OR_EP_OPERATIONAL_PROFILE_FAMILY
        or resolved_profile.source_system != "or-sales-operational"
        or resolved_profile.source_role != "sales"
        or resolved_profile.source_binding_version
        != P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version
    ):
        raise ValueError("sales-order quality gate requires the OR operational profile")
    if resolved_profile.row_count == 0:
        raise ValueError("sales-order quality gate requires a non-empty source observation")
    order_key = next(
        (
            item
            for item in resolved_profile.key_uniqueness
            if item.semantic_key_id == "source_order_id"
        ),
        None,
    )
    if (
        order_key is None
        or order_key.observed_row_count != resolved_profile.row_count
        or order_key.distinct_key_count != resolved_profile.row_count
        or order_key.null_key_count != 0
        or order_key.duplicate_key_count != 0
        or not order_key.is_unique
        or not order_key.is_non_null
    ):
        raise ValueError("source_order_id profile observation is not aggregation-safe")
    order_period = next(
        (
            item
            for item in resolved_profile.date_ranges
            if item.time_role_id == "sales_order_period"
        ),
        None,
    )
    if (
        order_period is None
        or order_period.non_null_row_count != resolved_profile.row_count
        or order_period.range_end != resolved_profile.data_as_of
    ):
        raise ValueError("sales_order_period profile observation is not aggregation-safe")
    required_quality_ids = (
        "source_order_id_valid_ratio",
        "source_order_id_unique_ratio",
        "sales_order_period_valid_ratio",
    )
    quality = {item.quality_metric_id: item for item in resolved_profile.data_quality}
    if resolved_profile.limitations or any(
        quality_id not in quality
        or quality[quality_id].unit != "ratio"
        or quality[quality_id].value != Decimal("1")
        or quality[quality_id].status != "pass"
        or quality[quality_id].limitation_code is not None
        for quality_id in required_quality_ids
    ):
        raise ValueError("OR profile quality observations do not approve aggregation")
    if resolved_policy.sentinel_date_rules:
        raise ValueError("profile-derived gate cannot claim unexecuted row-level policy rules")

    empty_grains = (
        GrainGateV1(
            entity_kind="sales_order_item",
            dedupe_key_id="source_order_item_id",
            input_row_count=0,
            unique_row_count=0,
            duplicate_row_count=0,
            aggregation_eligible=True,
        ),
        GrainGateV1(
            entity_kind="logistics_shipment",
            dedupe_key_id="source_shipment_id",
            input_row_count=0,
            unique_row_count=0,
            duplicate_row_count=0,
            aggregation_eligible=True,
        ),
        GrainGateV1(
            entity_kind="bridge",
            dedupe_key_id="source_order_id+source_shipment_id",
            input_row_count=0,
            unique_row_count=0,
            duplicate_row_count=0,
            aggregation_eligible=True,
        ),
    )
    return SalesLogisticsDataQualityGateV1.create(
        gate_id=gate_id,
        revision=revision,
        policy_ref=resolved_policy.to_ref(),
        data_profile_refs=(resolved_profile.to_ref(),),
        accepted_for_aggregation=True,
        grain_gates=(
            GrainGateV1(
                entity_kind="sales_order",
                dedupe_key_id="source_order_id",
                input_row_count=resolved_profile.row_count,
                unique_row_count=order_key.distinct_key_count,
                duplicate_row_count=order_key.duplicate_key_count,
                aggregation_eligible=True,
            ),
            *empty_grains,
        ),
        deduplicated_bridge_pairs=(),
        findings=tuple(
            DataQualityFindingV1(
                code="GRAIN_NOT_OBSERVED",
                severity="limitation",
                entity_kind=entity_kind,
                record_ref="profile-scope",
                field_name="grain",
                limitation_code="GRAIN_NOT_OBSERVED",
            )
            for entity_kind in (
                "sales_order_item",
                "logistics_shipment",
                "bridge",
            )
        ),
        fact_row_count=resolved_profile.row_count,
        child_relation_row_count=0,
    )


def build_logistics_shipment_profile_quality_gate(
    *,
    gate_id: str,
    revision: int,
    profile: SingleSourceDataProfileV1,
    policy: SalesLogisticsDataQualityPolicyV1,
) -> SalesLogisticsDataQualityGateV1:
    """Build a shipment-grain gate from one aggregate-only EP profile.

    The profile observes the complete ``EP_EXPRESSORDER`` shipment grain. Its
    delivery-period observation is narrower by definition: only states 6, 7,
    and 8 with a non-null ``LEAVEOUTDATE`` are actual outbound shipments.
    Nothing in this gate allocates shipment tonnes to orders or products.
    """

    resolved_profile = SingleSourceDataProfileV1.model_validate(
        profile.model_dump(mode="json", round_trip=True)
    )
    resolved_policy = SalesLogisticsDataQualityPolicyV1.model_validate(
        policy.model_dump(mode="json", round_trip=True)
    )
    if (
        resolved_profile.profile_family != OR_EP_OPERATIONAL_PROFILE_FAMILY
        or resolved_profile.source_system != "ep-logistics-operational"
        or resolved_profile.source_role != "logistics"
        or resolved_profile.source_binding_version
        != P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version
    ):
        raise ValueError("logistics-shipment quality gate requires the EP operational profile")
    if resolved_profile.row_count == 0:
        raise ValueError("logistics-shipment quality gate requires a non-empty source observation")

    shipment_key = next(
        (
            item
            for item in resolved_profile.key_uniqueness
            if item.semantic_key_id == "source_shipment_id"
        ),
        None,
    )
    if (
        shipment_key is None
        or shipment_key.observed_row_count != resolved_profile.row_count
        or shipment_key.distinct_key_count != resolved_profile.row_count
        or shipment_key.null_key_count != 0
        or shipment_key.duplicate_key_count != 0
        or not shipment_key.is_unique
        or not shipment_key.is_non_null
    ):
        raise ValueError("source_shipment_id profile observation is not aggregation-safe")

    outbound_period = next(
        (
            item
            for item in resolved_profile.date_ranges
            if item.time_role_id == "shipment_leave_out_period"
        ),
        None,
    )
    if (
        outbound_period is None
        or outbound_period.non_null_row_count == 0
        or outbound_period.range_end != resolved_profile.data_as_of
    ):
        raise ValueError("shipment_leave_out_period profile observation is not aggregation-safe")

    required_pass_ratios = (
        "source_shipment_id_valid_ratio",
        "source_shipment_id_unique_ratio",
        "actual_outbound_transport_tonne_valid_ratio",
    )
    quality = {item.quality_metric_id: item for item in resolved_profile.data_quality}
    if any(
        quality_id not in quality
        or quality[quality_id].unit != "ratio"
        or quality[quality_id].value != Decimal("1")
        or quality[quality_id].status != "pass"
        or quality[quality_id].limitation_code is not None
        for quality_id in required_pass_ratios
    ):
        raise ValueError("EP profile quality observations do not approve aggregation")
    negative_presence = quality.get("actual_outbound_transport_tonne_negative_presence")
    if (
        negative_presence is None
        or negative_presence.unit != "count"
        or negative_presence.value != Decimal("0")
        or negative_presence.status != "pass"
        or negative_presence.limitation_code is not None
    ):
        raise ValueError("EP profile transport-tonne observations do not approve aggregation")
    freight_semantics = quality.get("carrier_freight_semantics_confirmed_ratio")
    if (
        freight_semantics is None
        or freight_semantics.unit != "ratio"
        or freight_semantics.value != Decimal("0")
        or freight_semantics.status != "unconfirmed"
        or freight_semantics.limitation_code != "CARRIER_FREIGHT_RAW_SEMANTICS_UNCONFIRMED"
        or set(resolved_profile.limitations) != {"CARRIER_FREIGHT_RAW_SEMANTICS_UNCONFIRMED"}
    ):
        raise ValueError("EP profile must retain the unconfirmed carrier-freight limitation")
    if resolved_policy.sentinel_date_rules:
        raise ValueError("profile-derived gate cannot claim unexecuted row-level policy rules")

    empty_sales_grains = (
        GrainGateV1(
            entity_kind="sales_order",
            dedupe_key_id="source_order_id",
            input_row_count=0,
            unique_row_count=0,
            duplicate_row_count=0,
            aggregation_eligible=True,
        ),
        GrainGateV1(
            entity_kind="sales_order_item",
            dedupe_key_id="source_order_item_id",
            input_row_count=0,
            unique_row_count=0,
            duplicate_row_count=0,
            aggregation_eligible=True,
        ),
    )
    bridge_gate = GrainGateV1(
        entity_kind="bridge",
        dedupe_key_id="source_order_id+source_shipment_id",
        input_row_count=0,
        unique_row_count=0,
        duplicate_row_count=0,
        aggregation_eligible=True,
    )
    findings = tuple(
        DataQualityFindingV1(
            code="GRAIN_NOT_OBSERVED",
            severity="limitation",
            entity_kind=entity_kind,
            record_ref="profile-scope",
            field_name="grain",
            limitation_code="GRAIN_NOT_OBSERVED",
        )
        for entity_kind in ("sales_order", "sales_order_item", "bridge")
    ) + (
        DataQualityFindingV1(
            code="SOURCE_SEMANTICS_UNCONFIRMED",
            severity="limitation",
            entity_kind="logistics_shipment",
            record_ref="profile-scope",
            field_name="carrier_freight_raw",
            limitation_code="CARRIER_FREIGHT_RAW_SEMANTICS_UNCONFIRMED",
        ),
    )
    return SalesLogisticsDataQualityGateV1.create(
        gate_id=gate_id,
        revision=revision,
        policy_ref=resolved_policy.to_ref(),
        data_profile_refs=(resolved_profile.to_ref(),),
        accepted_for_aggregation=True,
        grain_gates=(
            *empty_sales_grains,
            GrainGateV1(
                entity_kind="logistics_shipment",
                dedupe_key_id="source_shipment_id",
                input_row_count=resolved_profile.row_count,
                unique_row_count=shipment_key.distinct_key_count,
                duplicate_row_count=shipment_key.duplicate_key_count,
                aggregation_eligible=True,
            ),
            bridge_gate,
        ),
        deduplicated_bridge_pairs=(),
        findings=findings,
        fact_row_count=resolved_profile.row_count,
        child_relation_row_count=0,
    )


def evaluate_sales_logistics_batch(
    *,
    gate_id: str,
    orders: tuple[SalesOrder, ...],
    order_items: tuple[SalesOrderItem, ...],
    shipments: tuple[LogisticsShipment, ...],
    bridges: tuple[OrderShipmentBridge, ...],
    policy: SalesLogisticsDataQualityPolicyV1,
    data_profile_refs: tuple[VersionedArtifactRefV1, ...],
    driver_relations: tuple[ShipmentDriverRelation, ...] = (),
    vehicle_relations: tuple[ShipmentVehicleRelation, ...] = (),
    revision: int = 1,
) -> SalesLogisticsDataQualityGateV1:
    """Evaluate one closed batch without mutating or repairing canonical facts."""

    findings: list[DataQualityFindingV1] = []
    order_gate = _grain_gate(
        entity_kind="sales_order",
        dedupe_key_id="source_order_id",
        keys=(item.source_order_id for item in orders),
        findings=findings,
        bridge_deduplication=False,
    )
    item_gate = _grain_gate(
        entity_kind="sales_order_item",
        dedupe_key_id="source_order_item_id",
        keys=(item.source_order_item_id for item in order_items),
        findings=findings,
        bridge_deduplication=False,
    )
    shipment_gate = _grain_gate(
        entity_kind="logistics_shipment",
        dedupe_key_id="source_shipment_id",
        keys=(item.source_shipment_id for item in shipments),
        findings=findings,
        bridge_deduplication=False,
    )

    bridge_keys = tuple((item.source_order_id, item.source_shipment_id) for item in bridges)
    bridge_gate = _grain_gate(
        entity_kind="bridge",
        dedupe_key_id="source_order_id+source_shipment_id",
        keys=(f"{order_id}\u001f{shipment_id}" for order_id, shipment_id in bridge_keys),
        findings=findings,
        bridge_deduplication=True,
    )

    for item in sorted(orders, key=lambda value: value.source_order_id):
        _required_business_number(
            findings, "sales_order", item.source_order_id, "order_num", item.order_num
        )
        _required_datetime(
            findings,
            policy,
            "sales_order",
            item.source_order_id,
            "order_date",
            "sales_order_period",
            item.order_date,
        )
        _negative_decimals(
            findings,
            "sales_order",
            item.source_order_id,
            (
                ("total_amount", item.total_amount),
                ("actual_payable_amount", item.actual_payable_amount),
                ("coupon_amount", item.coupon_amount),
                ("handling_fee", item.handling_fee),
                ("actual_trading_fee", item.actual_trading_fee),
            ),
        )

    for item in sorted(order_items, key=lambda value: value.source_order_item_id):
        _required_business_number(
            findings,
            "sales_order_item",
            item.source_order_item_id,
            "order_num",
            item.order_num,
        )
        _negative_decimals(
            findings,
            "sales_order_item",
            item.source_order_item_id,
            (
                ("sale_quantity", item.sale_quantity),
                ("sale_price", item.sale_price),
                ("no_send_quantity", item.no_send_quantity),
                ("balance_price", item.balance_price),
            ),
        )

    shipment_time_fields = (
        ("flow_created_at", "flow_created_at"),
        ("pickup_at_candidate", "pickup_at_candidate"),
        ("leave_out_at", "shipment_leave_out_period"),
        ("receipt_uploaded_at", "receipt_uploaded_at"),
    )
    for item in sorted(shipments, key=lambda value: value.source_shipment_id):
        _required_business_number(
            findings,
            "logistics_shipment",
            item.source_shipment_id,
            "express_num",
            item.express_num,
        )
        for field_name, time_role_id in shipment_time_fields:
            _optional_datetime(
                findings,
                policy,
                item.source_shipment_id,
                field_name,
                time_role_id,
                getattr(item, field_name),
            )
        _negative_decimals(
            findings,
            "logistics_shipment",
            item.source_shipment_id,
            (
                ("transport_tonne", item.transport_tonne),
                ("carrier_freight_raw", item.carrier_freight_raw),
            ),
        )

    for item in sorted(
        bridges, key=lambda value: (value.source_order_id, value.source_shipment_id)
    ):
        record_ref = f"{item.source_order_id}->{item.source_shipment_id}"
        if item.relation_type == "resolved_exact_business_keys":
            _required_business_number(findings, "bridge", record_ref, "order_num", item.order_num)
            _required_business_number(
                findings, "bridge", record_ref, "express_num", item.express_num
            )

    findings_tuple = tuple(
        sorted(
            findings,
            key=lambda item: (
                item.entity_kind,
                item.record_ref,
                item.field_name,
                item.code,
                item.limitation_code,
            ),
        )
    )
    return SalesLogisticsDataQualityGateV1.create(
        gate_id=gate_id,
        revision=revision,
        policy_ref=policy.to_ref(),
        data_profile_refs=data_profile_refs,
        accepted_for_aggregation=not any(item.severity == "error" for item in findings_tuple)
        and all(
            item.aggregation_eligible
            for item in (order_gate, item_gate, shipment_gate, bridge_gate)
        ),
        grain_gates=(order_gate, item_gate, shipment_gate, bridge_gate),
        deduplicated_bridge_pairs=tuple(
            BridgePairV1(source_order_id=order_id, source_shipment_id=shipment_id)
            for order_id, shipment_id in sorted(set(bridge_keys))
        ),
        findings=findings_tuple,
        fact_row_count=len(orders) + len(order_items) + len(shipments),
        child_relation_row_count=len(driver_relations) + len(vehicle_relations),
    )


def _grain_gate(
    *,
    entity_kind: EntityKind,
    dedupe_key_id: str,
    keys: Iterable[str],
    findings: list[DataQualityFindingV1],
    bridge_deduplication: bool,
) -> GrainGateV1:
    materialized = tuple(keys)
    counts = Counter(materialized)
    duplicate_rows = sum(count - 1 for count in counts.values())
    if not materialized:
        findings.append(
            DataQualityFindingV1(
                code="GRAIN_NOT_OBSERVED",
                severity="limitation",
                entity_kind=entity_kind,
                record_ref="batch-scope",
                field_name="grain",
                limitation_code="GRAIN_NOT_OBSERVED",
            )
        )
    for key, count in sorted(counts.items()):
        if count > 1:
            findings.append(
                DataQualityFindingV1(
                    code="DUPLICATE_GRAIN_KEY",
                    severity="warning" if bridge_deduplication else "error",
                    entity_kind=entity_kind,
                    record_ref=key.replace("\u001f", "->"),
                    field_name=dedupe_key_id,
                    limitation_code=(
                        "BRIDGE_RELATION_DEDUPLICATED"
                        if bridge_deduplication
                        else "FACT_GRAIN_DUPLICATE"
                    ),
                )
            )
    return GrainGateV1(
        entity_kind=entity_kind,
        dedupe_key_id=dedupe_key_id,
        input_row_count=len(materialized),
        unique_row_count=len(counts),
        duplicate_row_count=duplicate_rows,
        aggregation_eligible=bridge_deduplication or duplicate_rows == 0,
    )


def _required_business_number(
    findings: list[DataQualityFindingV1],
    entity_kind: EntityKind,
    record_ref: str,
    field_name: str,
    value: object,
) -> None:
    if not isinstance(value, str) or not value.strip():
        findings.append(
            DataQualityFindingV1(
                code="REQUIRED_BUSINESS_NUMBER_MISSING",
                severity="error",
                entity_kind=entity_kind,
                record_ref=record_ref,
                field_name=field_name,
                limitation_code="REQUIRED_BUSINESS_NUMBER_INVALID",
            )
        )


def _required_datetime(
    findings: list[DataQualityFindingV1],
    policy: SalesLogisticsDataQualityPolicyV1,
    entity_kind: EntityKind,
    record_ref: str,
    field_name: str,
    time_role_id: str,
    value: object,
) -> None:
    if not isinstance(value, datetime):
        findings.append(
            DataQualityFindingV1(
                code="REQUIRED_DATETIME_MISSING",
                severity="error",
                entity_kind=entity_kind,
                record_ref=record_ref,
                field_name=field_name,
                limitation_code="REQUIRED_TIME_VALUE_INVALID",
            )
        )
        return
    _check_datetime(findings, policy, entity_kind, record_ref, field_name, time_role_id, value)


def _optional_datetime(
    findings: list[DataQualityFindingV1],
    policy: SalesLogisticsDataQualityPolicyV1,
    record_ref: str,
    field_name: str,
    time_role_id: str,
    value: object,
) -> None:
    if value is None:
        findings.append(
            DataQualityFindingV1(
                code="OPTIONAL_DATETIME_MISSING",
                severity="limitation",
                entity_kind="logistics_shipment",
                record_ref=record_ref,
                field_name=field_name,
                limitation_code="SOURCE_TIME_VALUE_MISSING",
            )
        )
        return
    if not isinstance(value, datetime):
        findings.append(
            DataQualityFindingV1(
                code="DATETIME_TYPE_INVALID",
                severity="error",
                entity_kind="logistics_shipment",
                record_ref=record_ref,
                field_name=field_name,
                limitation_code="SOURCE_TIME_VALUE_INVALID",
            )
        )
        return
    _check_datetime(
        findings,
        policy,
        "logistics_shipment",
        record_ref,
        field_name,
        time_role_id,
        value,
    )


def _check_datetime(
    findings: list[DataQualityFindingV1],
    policy: SalesLogisticsDataQualityPolicyV1,
    entity_kind: EntityKind,
    record_ref: str,
    field_name: str,
    time_role_id: str,
    value: datetime,
) -> None:
    if not _aware(value):
        findings.append(
            DataQualityFindingV1(
                code="TIMEZONE_UNAWARE_DATETIME",
                severity="error",
                entity_kind=entity_kind,
                record_ref=record_ref,
                field_name=field_name,
                limitation_code="SOURCE_TIME_VALUE_INVALID",
            )
        )
        return
    for rule in policy.sentinel_date_rules:
        if time_role_id in rule.affected_time_role_ids and value == rule.suspected_value:
            findings.append(
                DataQualityFindingV1(
                    code="SUSPECTED_DATE_SENTINEL",
                    severity=(
                        "error" if rule.disposition == "reject_time_aggregation" else "limitation"
                    ),
                    entity_kind=entity_kind,
                    record_ref=record_ref,
                    field_name=field_name,
                    limitation_code=rule.limitation_code,
                )
            )


def _negative_decimals(
    findings: list[DataQualityFindingV1],
    entity_kind: EntityKind,
    record_ref: str,
    values: tuple[tuple[str, object], ...],
) -> None:
    for field_name, value in values:
        if value is None:
            continue
        if isinstance(value, float) or not isinstance(value, Decimal):
            findings.append(
                DataQualityFindingV1(
                    code="DECIMAL_TYPE_INVALID",
                    severity="error",
                    entity_kind=entity_kind,
                    record_ref=record_ref,
                    field_name=field_name,
                    limitation_code="SOURCE_DECIMAL_TYPE_INVALID",
                )
            )
            continue
        if value < 0:
            findings.append(
                DataQualityFindingV1(
                    code="NEGATIVE_NUMERIC_VALUE",
                    severity="error",
                    entity_kind=entity_kind,
                    record_ref=record_ref,
                    field_name=field_name,
                    limitation_code="NEGATIVE_SOURCE_VALUE_RETAINED",
                )
            )
