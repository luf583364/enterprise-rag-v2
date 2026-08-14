"""Ports deliberately projected to safe logical registry facts."""

from __future__ import annotations

from typing import Protocol


class ApprovedEntityRegistrySources(Protocol):
    def is_source_enabled(self, source_id: str) -> bool:
        """Return whether a logical source is enabled for entity bindings."""


class ApprovedEntityRegistryFields(Protocol):
    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        """Return whether a logical data-dictionary field is approved."""


class EntityRegistryMatcher(Protocol):
    def match(self, query: str):
        """Resolve deterministic matches from one already-published snapshot."""
