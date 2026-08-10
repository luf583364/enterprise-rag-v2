"""Replaceable source-binding snapshot boundary for Query Routing.

The provider is deliberately independent from any workflow engine.  A future
LangGraph adapter consumes the resulting RoutePlan/ScopeGrant and must not own
resource discovery or authorization.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.domain.agent_run.registry import AgentRunRegistry


@dataclass(frozen=True, slots=True)
class ScopeRegistryContext:
    """Trusted identity hints available to an ACL-aware provider.

    The current provider applies the existing role/capability policy plus the
    logical KB owner/shared boundary. Keeping the context in the port lets a
    later department/tenant ACL provider narrow the catalog without changing
    RoutePlan or Execution contracts.
    """

    actor_id: str
    role: str
    workspace_preference: str


class ScopeRegistryProvider(Protocol):
    def snapshot(
        self,
        context: ScopeRegistryContext | None = None,
    ) -> AgentRunRegistry:
        """Return one immutable registry snapshot for a request boundary."""
