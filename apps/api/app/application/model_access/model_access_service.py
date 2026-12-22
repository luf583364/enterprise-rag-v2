"""Model administration: validated drafts, synthetic probes and explicit releases."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Callable, Protocol
from urllib.parse import urlsplit
from uuid import uuid4

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.model_access.catalog import (
    PURPOSE_KINDS,
    STRUCTURED_PURPOSES,
    builtin_catalog,
    provider_for,
    supports_catalog,
)
from app.domain.model_access.contracts import (
    CatalogRefreshRequestV1,
    ConnectionDraftV1,
    ConnectionInputV1,
    ConnectionOperationRequestV1,
    ConnectionTestRequestV1,
    EnvironmentModelConfigurationV1,
    ModelAccessDraftV1,
    ModelAccessDraftWriteV1,
    ModelAccessReleaseV1,
    ModelEntryV1,
    PurposeBindingV1,
)
from app.domain.model_access.embedding_snapshots import (
    EmbeddingSnapshotActivationTargetV1,
    EmbeddingSnapshotReadinessError,
    ModelAccessEmbeddingSnapshotBindingV1,
    intranet_embedding_candidate,
)
from app.domain.network_policy.targets import DestinationDenied, DestinationPolicy
from app.domain.network_policy.contracts import PurposeDestinationBindingV1
from app.infrastructure.governed_http import ProviderRequestFailed
from app.infrastructure.llm.model_access_probe import ModelAccessProbe
from app.infrastructure.embedding.model_access_provider import PublishedEmbeddingProvider
from app.infrastructure.model_access_secrets import (
    ModelAccessSecretProvider,
    ModelAccessSecretUnavailable,
)
from app.infrastructure.persistence.sqlite_model_access_store import (
    ModelAccessScope,
    ModelAccessStoreError,
    SQLiteModelAccessStore,
)


class ModelAccessError(RuntimeError):
    def __init__(self, code: str, status: int = 422) -> None:
        self.code, self.status = code, status
        super().__init__(code)


class EmbeddingSnapshotReadiness(Protocol):
    def require_ready(
        self,
        binding: ModelAccessEmbeddingSnapshotBindingV1,
        targets: tuple[EmbeddingSnapshotActivationTargetV1, ...],
    ) -> None: ...


class EmbeddingTargetAuthorizer(Protocol):
    def assert_can_operate(
        self,
        *,
        authorization: AuthorizationContext,
        kb_id: str | None,
        required_capability: str,
    ) -> None: ...


@dataclass(frozen=True)
class FrozenEmbeddingSnapshot:
    release: ModelAccessReleaseV1
    binding: ModelAccessEmbeddingSnapshotBindingV1


@dataclass(frozen=True, repr=False)
class FrozenEmbeddingSnapshotRuntime:
    """Server-only material needed to open a governed embedding provider."""

    binding: ModelAccessEmbeddingSnapshotBindingV1
    connection: ConnectionDraftV1
    model: ModelEntryV1
    purpose_binding: PurposeBindingV1
    destination: DestinationPolicy
    policy_binding: PurposeDestinationBindingV1
    secret: Callable[[], str | None]

    def provider(self, authorize: Callable[[str], None]) -> PublishedEmbeddingProvider:
        return PublishedEmbeddingProvider(
            self.connection,
            self.model,
            self.purpose_binding,
            self.destination,
            secret=self.secret,
            authorize=authorize,
        )


class FrozenEmbeddingSnapshotResolver:
    """Resolve an immutable release without accepting client model material."""

    def __init__(
        self,
        store: SQLiteModelAccessStore,
        scope: ModelAccessScope,
        destinations: tuple[DestinationPolicy, ...],
    ) -> None:
        self._store = store
        self._scope = scope
        self._destinations = {item.destination_id: item for item in destinations}

    def allows_kb_publish(self, snapshot_id: str, network_mode: str) -> bool:
        state = self._store.get_state(self._scope)
        if state.get("active_release_id") != snapshot_id:
            if network_mode != "intranet":
                return False
            snapshot = self._store.get_release(self._scope, snapshot_id)
            if snapshot is None or snapshot.get("search_service"):
                return False
            bindings = snapshot.get("purpose_bindings", ())
            if len(bindings) != 1 or (
                bindings[0].get("purpose_id"),
                bindings[0].get("network_mode"),
            ) != ("embedding", "intranet"):
                return False
        resolved = self.resolve(snapshot_id, network_mode)
        return resolved.connection.connection_id not in state.get("disabled_connection_ids", ())

    def resolve(
        self,
        snapshot_id: str,
        network_mode: str,
    ) -> FrozenEmbeddingSnapshotRuntime:
        snapshot = self._store.get_release(self._scope, snapshot_id)
        if snapshot is None:
            raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
        bindings = [
            item
            for item in snapshot.get("purpose_bindings", ())
            if item.get("purpose_id") == "embedding" and item.get("network_mode") == network_mode
        ]
        if len(bindings) != 1:
            raise ModelAccessError("MODEL_NOT_CONFIGURED")
        binding_payload = bindings[0]
        models = [
            item
            for item in snapshot.get("models", ())
            if item.get("model_entry_id") == binding_payload.get("model_entry_id")
        ]
        if len(models) != 1:
            raise ModelAccessError("MODEL_CAPABILITY_MISSING")
        model_payload = models[0]
        connections = [
            item
            for item in snapshot.get("connections", ())
            if item.get("connection_id") == model_payload.get("connection_id")
        ]
        if len(connections) != 1:
            raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
        connection_payload = connections[0]
        destination = self._destinations.get(connection_payload.get("destination_id"))
        if destination is None or destination.destination_revision != connection_payload.get(
            "destination_revision"
        ):
            raise ModelAccessError("network_permission_denied", 403)
        public_connection = {
            key: value
            for key, value in connection_payload.items()
            if key not in {"credential_ref", "credential_revision"}
        }
        try:
            connection = ConnectionDraftV1.model_validate(public_connection)
            model = ModelEntryV1.model_validate(model_payload)
            purpose_binding = PurposeBindingV1.model_validate(binding_payload)
            probe = PublishedEmbeddingProvider(
                connection,
                model,
                purpose_binding,
                destination,
                secret=lambda: None,
                authorize=_deny_unscoped_embedding_call,
            )
        except Exception as exc:
            raise ModelAccessError("MODEL_CAPABILITY_MISSING") from exc
        binding = ModelAccessEmbeddingSnapshotBindingV1(
            model_access_snapshot_id=snapshot_id,
            network_mode=network_mode,
            model_entry_id=model.model_entry_id,
            model_revision=model.revision,
            embedding_fingerprint=probe.fingerprint,
        )
        credential_ref = connection_payload.get("credential_ref")
        return FrozenEmbeddingSnapshotRuntime(
            binding=binding,
            connection=connection,
            model=model,
            purpose_binding=purpose_binding,
            destination=destination,
            policy_binding=PurposeDestinationBindingV1(
                model_access_release_id=snapshot_id,
                purpose="embedding",
                network_mode=network_mode,
                connection_id=connection.connection_id,
                connection_revision=connection.revision,
                credential_revision=connection_payload.get("credential_revision"),
                model_entry_id=model.model_entry_id,
                model_revision=model.revision,
                destination_id=connection.destination_id,
                destination_revision=connection.destination_revision,
            ),
            secret=lambda: (
                ModelAccessSecretProvider(
                    self._store,
                    self._scope,
                    connection.connection_id,
                ).get(credential_ref)
                if credential_ref
                else None
            ),
        )


def _deny_unscoped_embedding_call(_prompt: str) -> None:
    raise ModelAccessError("network_permission_denied", 403)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _probe_purpose(purpose: str | None) -> str | None:
    """Share only identical synthetic protocol checks, never model metadata."""
    if purpose in STRUCTURED_PURPOSES:
        return "query_understanding"
    if purpose is not None and PURPOSE_KINDS.get(purpose, "chat") == "chat":
        return "answer"
    return purpose


def _recipient(connection: dict) -> tuple:
    return tuple(
        connection.get(key)
        for key in (
            "provider_key",
            "adapter_id",
            "service_kind",
            "base_url",
            "destination_id",
            "destination_revision",
        )
    )


def _public_snapshot(value: dict, *, release: bool = False) -> dict:
    result = deepcopy(value)
    for connection in result.get("connections", []):
        connection.pop("credential_ref", None)
        connection.pop("credential_revision", None)
    dto = ModelAccessReleaseV1 if release else ModelAccessDraftV1
    return dto.model_validate(result).model_dump(mode="json")


class ModelAccessService:
    def __init__(
        self,
        store: SQLiteModelAccessStore,
        scope: ModelAccessScope,
        destinations: tuple[DestinationPolicy, ...],
        *,
        signature_key: str,
        probe: ModelAccessProbe | None = None,
        current_actor: Callable[[str], AuthorizationContext],
        required_purposes: tuple[str, ...] = ("answer",),
        embedding_snapshot_readiness: EmbeddingSnapshotReadiness | None = None,
        embedding_target_authorizer: EmbeddingTargetAuthorizer | None = None,
        environment_configuration: Callable[[], EnvironmentModelConfigurationV1] | None = None,
    ) -> None:
        self.store, self.scope = store, scope
        self.destinations = {item.destination_id: item for item in destinations}
        if len(self.destinations) != len(destinations):
            raise ModelAccessError("MODEL_CONFIG_INVALID")
        self.probe = probe or ModelAccessProbe()
        self.current_actor = current_actor
        self.required_purposes = required_purposes
        self.embedding_snapshot_readiness = embedding_snapshot_readiness
        self.embedding_target_authorizer = embedding_target_authorizer
        self._environment_configuration = environment_configuration
        try:
            self._signature_key = (
                base64.b64decode(signature_key, validate=True) if signature_key else None
            )
            if self._signature_key is not None and len(self._signature_key) != 32:
                raise ValueError()
        except ValueError:
            raise ModelAccessSecretUnavailable() from None

    def _require(self, actor: AuthorizationContext, *capabilities: str) -> None:
        fresh = self.current_actor(actor.actor_id)
        if (
            actor.credential_kind != "auth_session"
            or fresh.user_status.value != "ACTIVE"
            or fresh.authorization_revision != actor.authorization_revision
            or not all(fresh.has_capability(capability) for capability in capabilities)
        ):
            raise ModelAccessError("network_permission_denied", 403)

    @staticmethod
    def _audit_args(actor: AuthorizationContext, request_id: str) -> dict:
        return {"actor_id": actor.actor_id, "request_id": request_id, "trace_id": request_id}

    def _raw_draft(self) -> dict:
        return self.store.get_draft(self.scope) or {
            "draft_id": "unpublished",
            "revision": 0,
            "base_release_id": None,
            "connections": [],
            "models": [],
            "purpose_bindings": [],
            "search_service": None,
            "validation_state": "draft",
            "updated_at": _now(),
        }

    def draft(self, actor: AuthorizationContext) -> dict:
        self._require(actor, "model_access.read")
        return _public_snapshot(self._raw_draft())

    def environment(self, actor: AuthorizationContext) -> EnvironmentModelConfigurationV1:
        self._require(actor, "model_access.read")
        return (
            self._environment_configuration()
            if self._environment_configuration
            else EnvironmentModelConfigurationV1()
        )

    def destination(self, connection: dict) -> DestinationPolicy:
        policy = self.destinations.get(connection["destination_id"])
        if policy is None or policy.destination_revision != connection["destination_revision"]:
            raise DestinationDenied()
        policy.check_url(connection["base_url"])
        provider = provider_for(connection["provider_key"])
        if connection["adapter_id"] not in provider.adapter_ids:
            raise ModelAccessError("MODEL_CONFIG_INVALID")
        search = connection["adapter_id"] in {"brave_search", "bing_browser", "so_browser"}
        if search != (connection["service_kind"] == "search"):
            raise ModelAccessError("MODEL_CONFIG_INVALID")
        parsed = urlsplit(connection["base_url"])
        host = parsed.hostname
        if connection["adapter_id"] == "brave_search" and (
            host != "api.search.brave.com" or urlsplit(connection["base_url"]).path not in {"", "/"}
        ):
            raise DestinationDenied()
        if connection["adapter_id"] == "bing_browser" and (
            host != "www.bing.com" or parsed.path not in {"", "/"}
        ):
            raise DestinationDenied()
        if connection["adapter_id"] == "so_browser" and (
            host != "www.so.com" or parsed.path not in {"", "/"}
        ):
            raise DestinationDenied()
        if connection["provider_key"] == "openai" and host != "api.openai.com":
            raise ModelAccessError("MODEL_CONFIG_INVALID")
        return policy

    def _secret(self, connection: dict) -> str | None:
        ref = connection.get("credential_ref")
        if ref:
            return ModelAccessSecretProvider(
                self.store, self.scope, connection["connection_id"]
            ).get(ref)
        return None

    def _fingerprint(
        self, connection: dict, secret: str | None, model: str | None, purpose: str | None
    ) -> str:
        if self._signature_key is None:
            raise ModelAccessSecretUnavailable()
        config = ConnectionInputV1.model_validate(
            {key: connection[key] for key in ConnectionInputV1.model_fields if key in connection}
        ).model_dump(mode="json")
        config.pop("display_name", None)
        config.pop("logo_asset_id", None)
        material = json.dumps(
            [
                self.scope.workspace_id,
                self.scope.data_profile_id,
                connection.get("connection_id"),
                connection.get("credential_revision"),
                config,
                secret,
                model,
                _probe_purpose(purpose),
            ],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
        return hmac.new(self._signature_key, material, hashlib.sha256).hexdigest()

    def _connection(self, draft: dict, connection_id: str) -> dict:
        for connection in draft["connections"]:
            if connection["connection_id"] == connection_id:
                return connection
        raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)

    def save(
        self, payload: ModelAccessDraftWriteV1, actor: AuthorizationContext, request_id: str
    ) -> dict:
        self._require(actor, "model_access.manage")
        previous = self._raw_draft()
        if previous["revision"] != payload.expected_revision:
            raise ModelAccessError("MODEL_DRAFT_CONFLICT", 409)
        previous_models = {item["model_entry_id"]: item for item in previous["models"]}
        connections, models, credentials = [], [], {}
        connection_ids, model_ids = set(), set()
        for write in payload.connections:
            old = self._connection(previous, write.connection_id) if write.connection_id else None
            connection_id = write.connection_id or uuid4().hex
            if connection_id in connection_ids:
                raise ModelAccessError("MODEL_CONFIG_INVALID")
            connection_ids.add(connection_id)
            connection = write.input.model_dump(mode="json")
            self.destination(connection)
            if (
                old
                and write.credential.action == "retain"
                and old.get("credential_configured")
                and _recipient(old) != _recipient(connection)
            ):
                raise ModelAccessError("MODEL_CREDENTIAL_REENTRY_REQUIRED")
            changed = (
                not old
                or write.credential.action != "retain"
                or any(old.get(key) != value for key, value in connection.items())
            )
            connection.update(
                connection_id=connection_id,
                revision=(old["revision"] + int(changed) if old else 1),
                credential_ref=None,
                credential_revision=None,
                credential_configured=False,
                credential_source="none",
                state="draft",
                updated_at=_now(),
            )
            if write.credential.action == "retain" and old:
                for key in (
                    "credential_ref",
                    "credential_revision",
                    "credential_configured",
                    "credential_source",
                ):
                    connection[key] = old.get(key)
            elif write.credential.action == "replace":
                credentials[connection_id] = write.credential.value.get_secret_value()
                connection.update(credential_configured=True, credential_source="encrypted")
            connections.append(connection)
            listed_versions = None
            for model in write.models:
                existing = (
                    previous_models.get(model.model_entry_id) if model.model_entry_id else None
                )
                if model.model_entry_id and (
                    not existing or existing["connection_id"] != connection_id
                ):
                    raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
                model_entry_id = model.model_entry_id or uuid4().hex
                if model_entry_id in model_ids:
                    raise ModelAccessError("MODEL_CONFIG_INVALID")
                model_ids.add(model_entry_id)
                from app.domain.model_access.reasoning import validate_reasoning

                try:
                    validate_reasoning(
                        connection["provider_key"], model.model_id, model.reasoning_effort
                    )
                    if model.model_kind != "chat" and model.reasoning_effort is not None:
                        raise ValueError()
                except ValueError:
                    raise ModelAccessError("MODEL_REASONING_UNSUPPORTED") from None
                item = model.model_dump(mode="json")
                same_model = (
                    existing
                    and existing["model_id"] == model.model_id
                    and old
                    and _recipient(old) == _recipient(connection)
                    and write.credential.action == "retain"
                )
                recorded = existing.get("recorded_version") if same_model else None
                if "recorded_version" not in model.model_fields_set or (
                    existing and not same_model
                ):
                    item["recorded_version"] = recorded
                elif model.recorded_version and model.recorded_version != recorded:
                    if changed:
                        raise ModelAccessError("MODEL_DRAFT_CONFLICT", 409)
                    if listed_versions is None:
                        snapshot = self.store.get_catalog(
                            self.scope, connection["provider_key"], self._catalog_key(connection)
                        )
                        if not snapshot or snapshot["refresh_state"] != "fresh":
                            raise ModelAccessError("MODEL_DRAFT_CONFLICT", 409)
                        listed_versions = {
                            e["model_id"]: e.get("model_version")
                            for e in snapshot["entries"]
                            if e["account_listed"]
                            and e.get("version_source") in ("account", "deepseek_official")
                        }
                    if listed_versions.get(model.model_id) != model.recorded_version:
                        raise ModelAccessError("MODEL_DRAFT_CONFLICT", 409)
                unchanged = (
                    existing
                    and all(
                        existing.get(key) == item[key]
                        for key in (
                            "model_id",
                            "display_name",
                            "model_kind",
                            "capabilities",
                            "reasoning_effort",
                            "recorded_version",
                        )
                    )
                    and existing["metadata_provenance"].get("source_ref")
                    == model.metadata_provenance.source_ref
                )
                # Client-declared provenance can never label metadata official.
                item["metadata_provenance"] = {
                    "source": "admin_confirmed",
                    "source_ref": model.metadata_provenance.source_ref,
                    "confirmed_by": actor.actor_id,
                    "confirmed_at": _now(),
                    "catalog_version": None,
                }
                if unchanged:
                    item["metadata_provenance"] = existing["metadata_provenance"]
                item.update(
                    model_entry_id=model_entry_id,
                    connection_id=connection_id,
                    revision=(existing["revision"] + int(not unchanged) if existing else 1),
                    catalog_presence="manual",
                    validation_state="draft",
                )
                models.append(item)
        model_map = {item["model_entry_id"]: item for item in models}
        bindings, binding_keys = [], set()
        for binding in payload.purpose_bindings:
            key = (binding.network_mode, binding.purpose_id)
            if key in binding_keys or binding.model_entry_id not in model_map:
                raise ModelAccessError("MODEL_CONFIG_INVALID")
            binding_keys.add(key)
            bindings.append(
                {
                    **binding.model_dump(mode="json"),
                    "model_revision": model_map[binding.model_entry_id]["revision"],
                    "required_capabilities": ["structured_output"]
                    if binding.purpose_id in STRUCTURED_PURPOSES
                    else [],
                }
            )
        search = None
        if payload.search_service:
            search_connection = self._connection(
                {"connections": connections}, payload.search_service.connection_id
            )
            if (
                search_connection["service_kind"] != "search"
                or payload.search_service.adapter_id != search_connection["adapter_id"]
            ):
                raise ModelAccessError("MODEL_CONFIG_INVALID")
            search = {
                **payload.search_service.model_dump(mode="json"),
                "connection_revision": search_connection["revision"],
            }
        saved = self.store.save_draft(
            self.scope,
            payload.expected_revision,
            {
                "draft_id": previous["draft_id"] if payload.expected_revision else uuid4().hex,
                "base_release_id": self.store.get_state(self.scope)["active_release_id"],
                "connections": connections,
                "models": models,
                "purpose_bindings": bindings,
                "search_service": search,
                "validation_state": "draft",
            },
            credentials=credentials,
            **self._audit_args(actor, request_id),
        )
        return _public_snapshot(saved)

    def _operation_input(self, payload: ConnectionOperationRequestV1) -> tuple[dict, str | None]:
        draft = self._raw_draft()
        if payload.connection_id:
            connection = self._connection(draft, payload.connection_id)
            if connection["revision"] != payload.connection_revision:
                raise ModelAccessError("MODEL_DRAFT_CONFLICT", 409)
            secret = self._secret(connection)
        else:
            connection = payload.connection_input.model_dump(mode="json")
            secret = None
            if payload.credential_connection_id:
                source = self._connection(draft, payload.credential_connection_id)
                if _recipient(source) != _recipient(connection):
                    raise ModelAccessError("MODEL_CREDENTIAL_REENTRY_REQUIRED")
                secret = self._secret(source)
        if payload.credential and payload.credential.action == "replace":
            secret = payload.credential.value.get_secret_value()
        elif payload.credential and payload.credential.action == "remove":
            secret = None
        self.destination(connection)
        if connection["adapter_id"] not in {"ollama", "bing_browser", "so_browser"} and not secret:
            raise ModelAccessError("MODEL_SECRET_UNAVAILABLE", 503)
        return connection, secret

    def _authorize_call(
        self, connection: dict, actor: AuthorizationContext, *, restoring: bool = False
    ) -> None:
        policy = self.destination(connection)
        capabilities = ["model_access.manage"]
        if restoring:
            capabilities.extend(["model_access.read", "model_access.publish"])
        if policy.network_mode == "connected":
            capabilities.append(
                "network.web_search.use"
                if connection["service_kind"] == "search"
                else "network.external_model.use"
            )
        self._require(actor, *capabilities)
        if (
            not restoring
            and connection.get("connection_id")
            in self.store.get_state(self.scope)["disabled_connection_ids"]
        ):
            raise ModelAccessError("MODEL_CONNECTION_DISABLED", 503)

    def test(
        self, payload: ConnectionTestRequestV1, actor: AuthorizationContext, request_id: str
    ) -> dict:
        self._require(actor, "model_access.manage")
        connection, secret = self._operation_input(payload)
        purpose = payload.purpose_id or (
            "answer" if connection["service_kind"] == "model" else None
        )
        return self._test_connection(
            connection, secret, payload.model_id, purpose, actor, request_id
        )

    def _test_connection(
        self,
        connection: dict,
        secret: str | None,
        model_id: str | None,
        purpose: str | None,
        actor: AuthorizationContext,
        request_id: str,
        *,
        restoring: bool = False,
    ) -> dict:
        fingerprint = self._fingerprint(connection, secret, model_id, purpose)
        self._authorize_call(connection, actor, restoring=restoring)
        self.store.record_operation(
            self.scope,
            "connection_test",
            connection.get("connection_id", "unsaved"),
            "started",
            **self._audit_args(actor, request_id),
        )
        started, checked = time.monotonic(), datetime.now(UTC)
        code = None
        try:
            self.probe.test(
                connection,
                self.destination(connection),
                secret,
                model_id,
                _probe_purpose(purpose),
                lambda: self._authorize_call(connection, actor, restoring=restoring),
            )
        except ProviderRequestFailed as exc:
            code = exc.code
        result = {
            "test_id": uuid4().hex,
            "status": "failed" if code else "passed",
            "checked_at": checked.isoformat(),
            "expires_at": (checked + timedelta(minutes=15)).isoformat(),
            "connection_fingerprint": uuid4().hex,
            "model_id": model_id,
            "purpose_id": purpose,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "error_code": code,
        }
        self.store.record_connection_test(
            self.scope, fingerprint, result, **self._audit_args(actor, request_id)
        )
        return result

    def catalog(
        self, provider_key: str, connection_id: str | None, actor: AuthorizationContext
    ) -> dict:
        self._require(actor, "model_access.read")
        if connection_id:
            connection = self._connection(self._raw_draft(), connection_id)
            if connection["provider_key"] != provider_key:
                raise ModelAccessError("MODEL_CONFIG_INVALID")
            cached = self.store.get_catalog(self.scope, provider_key, self._catalog_key(connection))
            if cached:
                return cached
        return builtin_catalog(provider_key)

    @staticmethod
    def _catalog_key(connection: dict) -> str | None:
        identifier = connection.get("connection_id")
        return f"{identifier}:{connection['revision']}" if identifier else None

    def refresh(
        self, payload: CatalogRefreshRequestV1, actor: AuthorizationContext, request_id: str
    ) -> dict:
        self._require(actor, "model_access.manage")
        connection, secret = self._operation_input(payload)
        key = self._catalog_key(connection)
        previous = (
            self.store.get_catalog(self.scope, connection["provider_key"], key) if key else None
        ) or builtin_catalog(connection["provider_key"])
        if (
            payload.expected_catalog_version
            and payload.expected_catalog_version != previous["catalog_version"]
        ):
            raise ModelAccessError("MODEL_DRAFT_CONFLICT", 409)
        if not supports_catalog(provider_for(connection["provider_key"]), connection["adapter_id"]):
            return {**previous, "refresh_state": "unsupported"}
        self._authorize_call(connection, actor)
        self.store.record_operation(
            self.scope,
            "catalog_refresh",
            key or "unsaved",
            "started",
            **self._audit_args(actor, request_id),
        )
        try:
            discovered = self.probe.discover(
                connection,
                self.destination(connection),
                secret,
                lambda: self._authorize_call(connection, actor),
            )
            now = _now()
            entries = [
                {
                    **entry.model_dump(mode="json"),
                    "last_seen_at": now,
                }
                for entry in discovered or []
            ]
            by_id = {entry["model_id"]: entry for entry in entries}
            for old in previous["entries"]:
                current = by_id.get(old["model_id"])
                if current is None and old["source"] != "official":
                    entries.append({**old, "account_listed": False, "needs_review": True})
                elif current and old["account_listed"] and current["account_listed"]:
                    if (
                        current["documentation_unavailable"]
                        and not current["model_version"]
                        and old.get("version_source") in ("deepseek_official", "reference")
                        and old.get("model_version")
                        and old.get("last_seen_at")
                    ):
                        current.update(
                            model_version=old["model_version"],
                            version_source="reference",
                            reference_date=old.get("reference_date")
                            or str(old["last_seen_at"])[:10],
                        )
                    if old["display_name"] != current["display_name"]:
                        current["previous_display_name"] = old["display_name"]
                    if (
                        current["model_version"]
                        and old.get("model_version")
                        and current["version_source"] == old.get("version_source")
                        and current["model_version"] != old["model_version"]
                    ):
                        current["previous_version"] = old["model_version"]
            if len(entries) > 1000:
                raise ProviderRequestFailed("MODEL_RESPONSE_TOO_LARGE")
            result = {
                "catalog_version": uuid4().hex,
                "entries": entries,
                "updated_at": now,
                "refresh_state": "fresh",
                "last_success_at": now,
                "error_code": None,
            }
        except ProviderRequestFailed as exc:
            result = {
                **previous,
                "refresh_state": "stale" if previous["last_success_at"] else "failed",
                "error_code": exc.code,
            }
        if key:
            self.store.save_catalog(
                self.scope,
                connection["provider_key"],
                key,
                result,
                **self._audit_args(actor, request_id),
            )
        return result

    def validation(
        self,
        snapshot: dict,
        *,
        required_purposes: tuple[str, ...] | None = None,
    ) -> dict:
        issues = []

        def issue(code: str, field: str) -> None:
            issues.append({"code": code, "field_path": field})

        models = {item["model_entry_id"]: item for item in snapshot["models"]}
        modes = {item["network_mode"] for item in snapshot["purpose_bindings"]}
        if not modes:
            issue("MODEL_NOT_CONFIGURED", "purpose_bindings")
        for mode in modes:
            bound = {
                item["purpose_id"]
                for item in snapshot["purpose_bindings"]
                if item["network_mode"] == mode
            }
            required = self.required_purposes if required_purposes is None else required_purposes
            for purpose in set(required) - bound:
                issue("MODEL_NOT_CONFIGURED", f"purpose_bindings.{mode}.{purpose}")
        for index, binding in enumerate(snapshot["purpose_bindings"]):
            field = f"purpose_bindings.{index}"
            model = models.get(binding["model_entry_id"])
            if not model or model["model_kind"] != PURPOSE_KINDS.get(binding["purpose_id"], "chat"):
                issue("MODEL_CAPABILITY_MISSING", field)
                continue
            connection = self._connection(snapshot, model["connection_id"])
            try:
                policy = self.destination(connection)
                if binding["network_mode"] == "intranet" and policy.network_mode != "intranet":
                    raise DestinationDenied()
                if (
                    connection["connection_id"]
                    in self.store.get_state(self.scope)["disabled_connection_ids"]
                ):
                    raise ModelAccessError("MODEL_CONNECTION_DISABLED")
                caps = model["capabilities"]
                if model["model_kind"] == "chat":
                    if (
                        not caps.get("context_tokens")
                        or not caps.get("max_output_tokens")
                        or caps["max_output_tokens"] >= caps["context_tokens"]
                    ):
                        issue("MODEL_CAPABILITY_MISSING", field)
                    if binding.get("max_output_tokens") and binding["max_output_tokens"] > (
                        caps.get("max_output_tokens") or 0
                    ):
                        issue("MODEL_CAPABILITY_MISSING", field)
                if any(
                    caps.get(capability) is not True
                    for capability in binding["required_capabilities"]
                ):
                    issue("MODEL_CAPABILITY_MISSING", field)
                if model["model_kind"] == "embedding" and not self._embedding_matches_active(
                    snapshot, binding["network_mode"]
                ):
                    # A new vector space must use freeze -> rebuild -> activate.
                    issue("MODEL_INDEX_INCOMPATIBLE", field)
                if model["model_kind"] == "rerank" and (
                    connection["adapter_id"] != "jina_rerank" or not caps.get("context_tokens")
                ):
                    issue("MODEL_CAPABILITY_MISSING", field)
                if connection["adapter_id"] == "jina_rerank" and model["model_kind"] != "rerank":
                    issue("MODEL_CAPABILITY_MISSING", field)
                if model["model_kind"] == "ocr" and (
                    connection["provider_key"] != "glm" or connection["adapter_id"] != "glm"
                ):
                    issue("MODEL_CAPABILITY_MISSING", field)
                fingerprint = self._fingerprint(
                    connection, self._secret(connection), model["model_id"], binding["purpose_id"]
                )
                test = self.store.find_connection_test(self.scope, fingerprint)
                if (
                    not test
                    or test["status"] != "passed"
                    or datetime.fromisoformat(test["expires_at"]) <= datetime.now(UTC)
                ):
                    issue("MODEL_TEST_REQUIRED", field)
            except (
                DestinationDenied,
                ModelAccessError,
                ModelAccessSecretUnavailable,
                ModelAccessStoreError,
            ) as exc:
                issue(getattr(exc, "code", "egress_destination_denied"), field)
        if snapshot.get("search_service"):
            connection = self._connection(snapshot, snapshot["search_service"]["connection_id"])
            try:
                self.destination(connection)
                if (
                    connection["connection_id"]
                    in self.store.get_state(self.scope)["disabled_connection_ids"]
                ):
                    raise ModelAccessError("MODEL_CONNECTION_DISABLED")
                test = self.store.find_connection_test(
                    self.scope, self._fingerprint(connection, self._secret(connection), None, None)
                )
                if (
                    not test
                    or test["status"] != "passed"
                    or datetime.fromisoformat(test["expires_at"]) <= datetime.now(UTC)
                ):
                    issue("MODEL_TEST_REQUIRED", "search_service")
            except (
                DestinationDenied,
                ModelAccessError,
                ModelAccessSecretUnavailable,
                ModelAccessStoreError,
            ) as exc:
                issue(getattr(exc, "code", "egress_destination_denied"), "search_service")
        return {
            "draft_revision": snapshot.get("revision", snapshot.get("source_draft_revision", 0)),
            "status": "validation_failed" if issues else "ready",
            "issues": issues,
        }

    def validate(self, revision: int, actor: AuthorizationContext) -> dict:
        self._require(actor, "model_access.manage")
        draft = self._raw_draft()
        if draft["revision"] != revision:
            raise ModelAccessError("MODEL_DRAFT_CONFLICT", 409)
        return self.validation(draft)

    def freeze_embedding_snapshot(
        self,
        *,
        expected_draft_revision: int,
        network_mode: str,
        change_reason: str,
        actor: AuthorizationContext,
        request_id: str,
    ) -> FrozenEmbeddingSnapshot:
        """Freeze a provider-validated embedding draft without activating it."""

        self._require(actor, "model_access.read", "model_access.manage", "model_access.publish")
        draft = self._raw_draft()
        if draft["revision"] != expected_draft_revision:
            raise ModelAccessError("MODEL_DRAFT_CONFLICT", 409)
        self._embedding_snapshot_binding(draft, network_mode=network_mode, snapshot_id="draft")
        intranet_only = network_mode == "intranet"
        candidate = intranet_embedding_candidate(draft) if intranet_only else draft
        issues = [
            issue
            for issue in self.validation(
                candidate,
                required_purposes=("embedding",) if intranet_only else None,
            )["issues"]
            if issue["code"] != "MODEL_INDEX_INCOMPATIBLE"
        ]
        if issues:
            raise ModelAccessError("MODEL_TEST_REQUIRED")
        release = self.store.freeze_draft(
            self.scope,
            expected_draft_revision,
            change_reason=change_reason,
            intranet_embedding_only=intranet_only,
            **self._audit_args(actor, request_id),
        )
        public = ModelAccessReleaseV1.model_validate(_public_snapshot(release, release=True))
        return FrozenEmbeddingSnapshot(
            release=public,
            binding=self._embedding_snapshot_binding(
                release,
                network_mode=network_mode,
                snapshot_id=public.release_id,
            ),
        )

    def activate_frozen_embedding_snapshot(
        self,
        *,
        snapshot_id: str,
        network_mode: str,
        targets: tuple[EmbeddingSnapshotActivationTargetV1, ...],
        expected_activation_revision: int,
        change_reason: str,
        actor: AuthorizationContext,
        request_id: str,
    ) -> dict:
        """Activate only after every declared KB candidate binds the frozen snapshot."""

        self._require(actor, "model_access.read", "model_access.manage", "model_access.publish")
        release = self.store.get_release(self.scope, snapshot_id)
        if release is None:
            raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
        binding = self._embedding_snapshot_binding(
            release, network_mode=network_mode, snapshot_id=snapshot_id
        )
        readiness = self.embedding_snapshot_readiness
        target_authorizer = self.embedding_target_authorizer
        if readiness is None or target_authorizer is None:
            raise ModelAccessError("MODEL_INDEX_READINESS_UNAVAILABLE", 503)
        try:
            for target in targets:
                target_authorizer.assert_can_operate(
                    authorization=actor,
                    kb_id=target.kb_id,
                    required_capability="knowledge.release.manage",
                )
        except Exception as exc:
            raise ModelAccessError("network_permission_denied", 403) from exc
        try:
            readiness.require_ready(binding, targets)
        except EmbeddingSnapshotReadinessError as exc:
            raise ModelAccessError(exc.code) from exc
        # Candidate rebuilds can outlive the short connection-test TTL. Re-test
        # the immutable release at the last safe point before changing pointers.
        self._retest_snapshot(release, actor, request_id)
        issues = [
            issue
            for issue in self.validation(release)["issues"]
            if issue["code"] != "MODEL_INDEX_INCOMPATIBLE"
        ]
        if issues:
            raise ModelAccessError("MODEL_TEST_REQUIRED")
        activated, state = self.store.activate_frozen_release(
            self.scope,
            snapshot_id,
            expected_activation_revision,
            change_reason=change_reason,
            **self._audit_args(actor, request_id),
        )
        return {"release": _public_snapshot(activated, release=True), "state": state}

    def _embedding_snapshot_binding(
        self,
        snapshot: dict,
        *,
        network_mode: str,
        snapshot_id: str,
    ) -> ModelAccessEmbeddingSnapshotBindingV1:
        if network_mode not in {"intranet", "connected"}:
            raise ModelAccessError("MODEL_CONFIG_INVALID")
        bindings = [
            item
            for item in snapshot["purpose_bindings"]
            if item["purpose_id"] == "embedding" and item["network_mode"] == network_mode
        ]
        if len(bindings) != 1:
            raise ModelAccessError("MODEL_NOT_CONFIGURED")
        binding = bindings[0]
        model = next(
            (
                item
                for item in snapshot["models"]
                if item["model_entry_id"] == binding["model_entry_id"]
            ),
            None,
        )
        if model is None:
            raise ModelAccessError("MODEL_CAPABILITY_MISSING")
        connection = self._connection(snapshot, model["connection_id"])
        try:
            public_connection = {
                key: value
                for key, value in connection.items()
                if key not in {"credential_ref", "credential_revision"}
            }
            provider = PublishedEmbeddingProvider(
                ConnectionDraftV1.model_validate(public_connection),
                ModelEntryV1.model_validate(model),
                PurposeBindingV1.model_validate(binding),
                self.destination(connection),
                secret=lambda: None,
                authorize=lambda _prompt: None,
            )
        except Exception as exc:
            raise ModelAccessError("MODEL_CAPABILITY_MISSING") from exc
        return ModelAccessEmbeddingSnapshotBindingV1(
            model_access_snapshot_id=snapshot_id,
            network_mode=network_mode,
            model_entry_id=model["model_entry_id"],
            model_revision=model["revision"],
            embedding_fingerprint=provider.fingerprint,
        )

    def _embedding_matches_active(self, snapshot: dict, network_mode: str) -> bool:
        state = self.store.get_state(self.scope)
        release_id = state.get("active_release_id")
        active = self.store.get_release(self.scope, release_id) if release_id else None
        if active is None:
            return False
        try:
            candidate = self._embedding_snapshot_binding(
                snapshot, network_mode=network_mode, snapshot_id="candidate"
            )
            current = self._embedding_snapshot_binding(
                active, network_mode=network_mode, snapshot_id=release_id
            )
        except ModelAccessError:
            return False
        return candidate.embedding_fingerprint == current.embedding_fingerprint

    def activate(
        self, payload, actor: AuthorizationContext, request_id: str, *, rollback: bool = False
    ) -> dict:
        self._require(actor, "model_access.read", "model_access.manage", "model_access.publish")
        snapshot = (
            self.store.get_release(self.scope, payload.target_release_id)
            if rollback
            else self._raw_draft()
        )
        if snapshot is None:
            raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
        if not rollback and snapshot["revision"] != payload.expected_draft_revision:
            raise ModelAccessError("MODEL_DRAFT_CONFLICT", 409)
        if rollback:
            if (
                self.store.get_state(self.scope)["activation_revision"]
                != payload.expected_activation_revision
            ):
                raise ModelAccessError("MODEL_RELEASE_CONFLICT", 409)
            self._retest_snapshot(snapshot, actor, request_id)
        if self.validation(snapshot)["issues"]:
            raise ModelAccessError("MODEL_TEST_REQUIRED")
        args = self._audit_args(actor, request_id)
        if rollback:
            release, state = self.store.rollback(
                self.scope,
                payload.target_release_id,
                payload.expected_activation_revision,
                change_reason=payload.change_reason,
                **args,
            )
        else:
            release, state = self.store.publish(
                self.scope,
                payload.expected_draft_revision,
                payload.expected_activation_revision,
                change_reason=payload.change_reason,
                **args,
            )
        return {"release": _public_snapshot(release, release=True), "state": state}

    def _retest_snapshot(
        self,
        snapshot: dict,
        actor: AuthorizationContext,
        request_id: str,
        *,
        restoring_id: str | None = None,
    ) -> None:
        models = {model["model_entry_id"]: model for model in snapshot["models"]}
        probes = set()
        for binding in snapshot["purpose_bindings"]:
            model = models[binding["model_entry_id"]]
            probes.add(
                (model["connection_id"], model["model_id"], _probe_purpose(binding["purpose_id"]))
            )
        if snapshot.get("search_service"):
            probes.add((snapshot["search_service"]["connection_id"], None, None))
        if restoring_id and not any(item[0] == restoring_id for item in probes):
            for model in snapshot["models"]:
                if model["connection_id"] == restoring_id:
                    probes.add((restoring_id, model["model_id"], "answer"))
            connection = self._connection(snapshot, restoring_id)
            if connection["service_kind"] == "search":
                probes.add((restoring_id, None, None))
        if restoring_id and not any(item[0] == restoring_id for item in probes):
            raise ModelAccessError("MODEL_TEST_REQUIRED")
        for connection_id, model_id, purpose in probes:
            if restoring_id and connection_id != restoring_id:
                continue
            connection = self._connection(snapshot, connection_id)
            self._authorize_call(connection, actor, restoring=bool(restoring_id))
            secret = (
                (
                    self.store.read_secret_for_administration(
                        self.scope, connection_id, connection["credential_ref"]
                    )
                    if connection.get("credential_ref")
                    else None
                )
                if restoring_id
                else self._secret(connection)
            )
            result = self._test_connection(
                connection,
                secret,
                model_id,
                purpose,
                actor,
                request_id,
                restoring=bool(restoring_id),
            )
            if result["status"] != "passed":
                raise ModelAccessError("MODEL_TEST_REQUIRED")

    def connection_state(
        self,
        connection_id: str,
        operation: str,
        payload,
        actor: AuthorizationContext,
        request_id: str,
    ) -> dict:
        self._require(actor, "model_access.read", "model_access.manage", "model_access.publish")
        if operation not in {"disable", "restore"}:
            raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
        state = self.store.get_state(self.scope)
        if state["activation_revision"] != payload.expected_activation_revision:
            raise ModelAccessError("MODEL_RELEASE_CONFLICT", 409)
        if operation == "restore":
            snapshots = [self._raw_draft()]
            if state["active_release_id"]:
                snapshots.append(self.store.get_release(self.scope, state["active_release_id"]))
            matching = [
                snapshot
                for snapshot in snapshots
                if snapshot
                and any(
                    connection["connection_id"] == connection_id
                    for connection in snapshot["connections"]
                )
            ]
            if not matching:
                raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
            for snapshot in matching:
                self._retest_snapshot(snapshot, actor, request_id, restoring_id=connection_id)
        return self.store.set_connection_disabled(
            self.scope,
            connection_id,
            operation == "disable",
            payload.expected_activation_revision,
            reason=payload.reason,
            **self._audit_args(actor, request_id),
        )
