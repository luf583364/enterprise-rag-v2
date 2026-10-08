"""Read-only source registrations from the server's approved query catalog."""

from collections.abc import Mapping

from app.core.app_config import DatabaseSlotConfig
from app.domain.agent_run.registry import AgentRunRegistry, SourceRegistration
from app.domain.db.catalog import QueryCatalog
from app.domain.db.access import supports_governed_database_execution
from app.domain.db.slots import DbQueryType


def database_query_source_bindings(catalog: QueryCatalog) -> dict[DbQueryType, str]:
    """Pin the same first-match query selected by QueryCatalog, without SQL access."""
    bindings: dict[DbQueryType, str] = {}
    for item in catalog.all():
        bindings.setdefault(item.query_type, item.db_slot)
    return bindings


def with_database_query_sources(
    registry: AgentRunRegistry,
    catalog: QueryCatalog,
    databases: Mapping[str, DatabaseSlotConfig],
) -> AgentRunRegistry:
    sources = {source.source_id: source for source in registry.sources}
    for slot in sorted(set(database_query_source_bindings(catalog).values())):
        config = databases.get(slot)
        # A registered but unavailable connection remains visible to admin as
        # disabled, and cannot become an authorized executable source.
        enabled = bool(
            config
            and config.enabled
            and config.is_complete
            and config.readonly
            and supports_governed_database_execution(config.driver)
        )
        source = SourceRegistration(
            source_id=slot,
            display_name=slot,
            source_type="analytics",
            status="enabled" if enabled else "disabled",
            capabilities=frozenset({"governed_database_lookup"}),
        )
        if slot in sources and sources[slot] != source:
            raise ValueError("database slot conflicts with another registered source")
        sources[slot] = source
    return registry.model_copy(update={"sources": list(sources.values())}, deep=True)
