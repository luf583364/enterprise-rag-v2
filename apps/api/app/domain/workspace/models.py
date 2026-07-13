"""Frozen domain vocabulary for the Workspace Dispatcher."""

from typing import Literal, TypeAlias

WorkspaceMode: TypeAlias = Literal["knowledge", "business"]
BusinessCapability: TypeAlias = Literal[
    "business_lookup",
    "descriptive_analytics",
    "report_generation",
    "general_chat",
    "clarify",
]
