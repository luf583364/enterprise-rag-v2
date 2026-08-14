"""Freeze server-owned runtime provenance for QueryEnvelope v1."""

from __future__ import annotations

from typing import Any

from app.core.app_config import AppConfig
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import RuntimeSnapshot
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryVersionUnavailable,
    ScopeRegistryContext,
    SourceBindingVersionedScopeRegistryProvider,
    ScopeRegistryProvider,
)
from app.application.knowledge_scope_registry_provider import StaticScopeRegistryProvider

STANDARD_BUSINESS_MODEL_VERSION = "standard-business-model.v1"


class RuntimeSnapshotUnavailable(RuntimeError):
    pass


class RuntimeSnapshotProvider:
    """Build versions from immutable server configuration, never client input."""

    def __init__(
        self,
        *,
        release_id: str | None,
        app_config: AppConfig,
        registry: AgentRunRegistry,
        registry_provider: ScopeRegistryProvider | None = None,
        standard_business_model_version: str = STANDARD_BUSINESS_MODEL_VERSION,
    ) -> None:
        self._release_id = str(release_id or "").strip()
        self._app_config = app_config
        self._registry_provider = registry_provider or StaticScopeRegistryProvider(registry)
        self._business_model_version = standard_business_model_version.strip()

    def freeze(
        self,
        context: ScopeRegistryContext | None = None,
    ) -> RuntimeSnapshot:
        if not self._release_id:
            raise RuntimeSnapshotUnavailable("an active verified release is required")
        try:
            registry = self._registry_provider.snapshot(context)
        except ScopeRegistryVersionUnavailable as exc:
            raise RuntimeSnapshotUnavailable("source binding registry is unavailable") from exc
        if not registry.roles:
            raise RuntimeSnapshotUnavailable("capability registry is empty")
        if not registry.sources:
            raise RuntimeSnapshotUnavailable("source binding registry is empty")
        if not self._business_model_version:
            raise RuntimeSnapshotUnavailable("standard business model version is required")

        analytics = dict(self._app_config.analytics)
        source_profile = str(analytics.get("source_profile") or "").strip()
        if not source_profile:
            raise RuntimeSnapshotUnavailable("runtime data profile is missing")

        return RuntimeSnapshot(
            release_id=self._release_id,
            configuration_version=_version("configuration", _safe_configuration(self._app_config)),
            capability_registry_version=_version(
                "capability-registry",
                {
                    role: policy.model_dump(mode="json")
                    for role, policy in sorted(registry.roles.items())
                },
            ),
            standard_business_model_version=self._business_model_version,
            data_profile_version=_version(
                "data-profile",
                {
                    "source_profile": source_profile,
                    "source_name": analytics.get("source_name"),
                    "source_limitations": analytics.get("source_limitations", []),
                },
            ),
            source_binding_version=_source_binding_version(self._registry_provider, registry),
        )


def _version(namespace: str, value: Any) -> str:
    return f"{namespace}.sha256:{canonical_sha256(value)}"


def _source_binding_version(provider: ScopeRegistryProvider, registry: AgentRunRegistry) -> str:
    if isinstance(provider, SourceBindingVersionedScopeRegistryProvider):
        return provider.source_binding_version(registry)
    return _version(
        "source-binding",
        {
            "sources": [item.model_dump(mode="json") for item in registry.sources],
            "entities": [item.model_dump(mode="json") for item in registry.entities],
        },
    )


def _safe_configuration(config: AppConfig) -> dict[str, Any]:
    """Hash behavior-affecting configuration without secret/connector values."""

    payload = config.model_dump(mode="json")
    payload.pop("databases", None)
    for section in ("embedding", "llm"):
        value = payload.get(section)
        if isinstance(value, dict):
            payload[section] = _redact_secret_keys(value)
    return payload


def _redact_secret_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: (
                "<configured>"
                if any(token in key.casefold() for token in ("key", "password", "token", "secret"))
                and bool(item)
                else _redact_secret_keys(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_secret_keys(item) for item in value]
    return value
