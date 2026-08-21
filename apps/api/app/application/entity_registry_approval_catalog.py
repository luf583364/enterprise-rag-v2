"""Safe logical approval adapters for Entity Registry administration."""

from __future__ import annotations

from app.domain.agent_run.registry import AgentRunRegistry


class AgentRunApprovedEntitySources:
    """Project only enabled logical sources from the governed runtime registry."""

    def __init__(self, registry: AgentRunRegistry) -> None:
        self._registry = registry

    def is_source_enabled(self, source_id: str) -> bool:
        return self._registry.enabled_source(source_id) is not None


class DenyAllEntityRegistryFields:
    """Fail closed until an owner-approved logical field catalog is attached."""

    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        del source_id, logical_field_ref
        return False


class P0SalesAnalyticsApprovedEntityFields:
    """Owner-approved logical Entity fields for the first analytics slice.

    This is intentionally a one-field allowlist. Phone, address, contact,
    driver and vehicle attributes cannot be admitted by spelling variants or
    by physical-column names.
    """

    _APPROVED = frozenset({("or-sales-operational", "sales_customer")})

    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        return (source_id.strip(), logical_field_ref.strip()) in self._APPROVED
