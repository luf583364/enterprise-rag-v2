"""Safe logical approval adapters for Entity Registry administration."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.entity_registry.ports import EnabledEntityRegistrySource


@dataclass(frozen=True)
class ApprovedEntityRegistryField:
    """One selectable, owner-approved logical entity-binding field.

    This deliberately contains no physical schema, query, or credential data.
    The object is projected to the administration UI only so operators select a
    reviewed source/field pair instead of typing identifiers from memory.
    """

    source_id: str
    logical_field_ref: str
    display_name: str


class AgentRunApprovedEntitySources:
    """Project only enabled logical sources from the governed runtime registry."""

    def __init__(self, registry: AgentRunRegistry) -> None:
        self._registry = registry

    def is_source_enabled(self, source_id: str) -> bool:
        return self._registry.enabled_source(source_id) is not None

    def enabled_sources(self) -> tuple[EnabledEntityRegistrySource, ...]:
        return tuple(
            EnabledEntityRegistrySource(
                source_id=source.source_id,
                display_name=source.display_name or source.source_id,
                source_type=source.source_type,
            )
            for source in self._registry.sources
            if source.status == "enabled"
        )


class DenyAllEntityRegistryFields:
    """Fail closed until an owner-approved logical field catalog is attached."""

    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        del source_id, logical_field_ref
        return False

    def approved_fields(self) -> tuple[ApprovedEntityRegistryField, ...]:
        return ()


class P0SalesAnalyticsApprovedEntityFields:
    """Owner-approved logical Entity fields for the first analytics slice.

    This is intentionally a one-field allowlist. Phone, address, contact,
    driver and vehicle attributes cannot be admitted by spelling variants or
    by physical-column names.
    """

    _APPROVED_FIELDS = (
        ApprovedEntityRegistryField(
            # The Entity Registry stores the governed runtime source binding,
            # not the lower-level analytics source-system label.  The LF
            # acceptance registry is the enabled sales source in the local
            # runtime; ``or-sales-operational`` remains analytics provenance.
            source_id="sales_lf_2024_2025",
            logical_field_ref="sales_customer",
            display_name="销售客户",
        ),
    )
    _APPROVED = frozenset((item.source_id, item.logical_field_ref) for item in _APPROVED_FIELDS)

    def __init__(self, *, additional_fields=()):
        self._fields = self._APPROVED_FIELDS + tuple(additional_fields)
        self._approved = frozenset(
            (item.source_id, item.logical_field_ref) for item in self._fields
        )

    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        return (source_id.strip(), logical_field_ref.strip()) in self._approved

    def approved_fields(self) -> tuple[ApprovedEntityRegistryField, ...]:
        return self._fields
