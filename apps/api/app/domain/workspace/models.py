"""Frozen domain vocabulary for the Workspace Dispatcher."""

from typing import Literal, TypeAlias

WorkspaceMode: TypeAlias = Literal["auto", "knowledge", "business"]
WorkspaceRoute: TypeAlias = Literal["knowledge", "analytics", "hybrid", "clarify"]
RoutingPreference: TypeAlias = Literal["auto", "knowledge", "analytics"]
BusinessCapability: TypeAlias = Literal[
    "business_lookup",
    "descriptive_analytics",
    "report_generation",
    "general_chat",
    "clarify",
]
