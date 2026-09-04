"""Ports deliberately projected to safe logical registry facts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class EnabledEntityRegistrySource:
    """A safe, enabled logical source projected to registry administration."""

    source_id: str
    display_name: str
    source_type: Literal["knowledge", "analytics"]


class ApprovedEntityRegistrySources(Protocol):
    def is_source_enabled(self, source_id: str) -> bool:
        """Return whether a logical source is enabled for entity bindings."""

    def enabled_sources(self) -> tuple[EnabledEntityRegistrySource, ...]:
        """Return enabled source metadata without connection details."""


class ApprovedEntityRegistryFields(Protocol):
    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        """Return whether a logical data-dictionary field is approved."""

    def approved_fields(self) -> tuple[object, ...]:
        """Return safe, operator-selectable logical field metadata only."""


class EntityRegistryMatcher(Protocol):
    def match(self, query: str):
        """Resolve deterministic matches from one already-published snapshot."""
