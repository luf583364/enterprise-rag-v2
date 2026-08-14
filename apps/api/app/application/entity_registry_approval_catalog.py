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
