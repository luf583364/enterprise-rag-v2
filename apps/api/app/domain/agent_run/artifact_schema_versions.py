"""Schema literals for versioned AgentRun artifacts owned by application services.

Keeping these data-free constants in Domain lets checkpoint contracts validate
artifact refs without importing Application implementations. Owning modules
re-export the same constants for backward-compatible imports.
"""

EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION = "execution-control-context.v2"
GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION = (
    "governed-monthly-sales-execution-input.v1"
)
GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION = (
    "governed-analytics-execution-input.v2"
)

__all__ = [
    "EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION",
    "GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION",
    "GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION",
]
