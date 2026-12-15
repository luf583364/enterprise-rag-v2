"""Pin immutable published bindings without exposing configuration stores to models."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.application.model_access.model_access_service import _public_snapshot
from app.domain.model_access.catalog import PURPOSE_KINDS, STRUCTURED_PURPOSES
from app.domain.model_access.contracts import (
    ConnectionDraftV1,
    ModelAccessReleaseV1,
    ModelEntryV1,
    PurposeBindingV1,
)
from app.domain.network_policy.contracts import (
    AnswerMethod,
    NetworkRecipientV1,
    PurposeDestinationBindingV1,
)
from app.domain.network_policy.targets import DestinationDenied, DestinationPolicy
from app.infrastructure.persistence.sqlite_model_access_store import (
    ModelAccessScope,
    SQLiteModelAccessStore,
)


class PurposeModelUnavailable(RuntimeError):
    code = "purpose_model_unavailable"

    def __init__(self) -> None:
        super().__init__(self.code)


@dataclass(frozen=True)
class PublishedModelSnapshot:
    release: ModelAccessReleaseV1
    activation_revision: int
    # References are server-internal; plaintext credentials are never cached.
    credential_refs: tuple[tuple[str, str], ...]
    credential_revisions: tuple[tuple[str, int], ...] = ()

    def model_binding(
        self,
        purpose: str,
        method: AnswerMethod,
        answer_model_entry_id: str | None = None,
    ) -> tuple[ConnectionDraftV1, ModelEntryV1, PurposeBindingV1]:
        mode = "intranet" if method == "intranet" else "connected"
        binding = next(
            (
                item
                for item in self.release.purpose_bindings
                if item.purpose_id == purpose and item.network_mode == mode
            ),
            None,
        )
        if purpose == "answer" and binding is not None and answer_model_entry_id is not None:
            default_model = next(
                (
                    item
                    for item in self.release.models
                    if item.model_entry_id == binding.model_entry_id
                ),
                None,
            )
            selected = next(
                (
                    item
                    for item in self.release.models
                    if item.model_entry_id == answer_model_entry_id
                ),
                None,
            )
            if selected is None or default_model is None:
                raise PurposeModelUnavailable()
            binding = binding.model_copy(
                update={
                    "model_entry_id": selected.model_entry_id,
                    "model_revision": selected.revision,
                }
            )
        model = next(
            (
                item
                for item in self.release.models
                if binding and item.model_entry_id == binding.model_entry_id
            ),
            None,
        )
        connection = next(
            (
                item
                for item in self.release.connections
                if model and item.connection_id == model.connection_id
            ),
            None,
        )
        if (
            binding is None
            or model is None
            or connection is None
            or model.revision != binding.model_revision
            or connection.service_kind != "model"
            or model.model_kind != PURPOSE_KINDS.get(purpose, "chat")
        ):
            raise PurposeModelUnavailable()
        caps = model.capabilities
        if model.model_kind == "chat" and (
            not caps.context_tokens
            or not caps.max_output_tokens
            or caps.max_output_tokens >= caps.context_tokens
            or (purpose in STRUCTURED_PURPOSES and caps.structured_output is not True)
            or (binding.max_output_tokens or 0) > caps.max_output_tokens
            or any(getattr(caps, name, None) is not True for name in binding.required_capabilities)
        ):
            raise PurposeModelUnavailable()
        return connection, model, binding

    def policy_bindings(
        self,
        method: AnswerMethod,
        answer_model_entry_id: str | None = None,
        *,
        include_document_topics: bool = False,
    ) -> tuple[PurposeDestinationBindingV1, ...]:
        mode = "intranet" if method == "intranet" else "connected"
        result = []
        for item in self.release.purpose_bindings:
            if item.network_mode != mode or (
                item.purpose_id == "document_topics" and not include_document_topics
            ):
                continue
            connection, model, binding = self.model_binding(
                item.purpose_id, method, answer_model_entry_id
            )
            result.append(
                PurposeDestinationBindingV1(
                    model_access_release_id=self.release.release_id,
                    purpose=binding.purpose_id,
                    network_mode=mode,
                    connection_id=connection.connection_id,
                    connection_revision=connection.revision,
                    credential_revision=dict(self.credential_revisions).get(
                        connection.connection_id
                    ),
                    model_entry_id=model.model_entry_id,
                    model_revision=model.revision,
                    destination_id=connection.destination_id,
                    destination_revision=connection.destination_revision,
                )
            )
        if method == "web_search":
            search = self.release.search_service
            connection = next(
                (
                    item
                    for item in self.release.connections
                    if search and item.connection_id == search.connection_id
                ),
                None,
            )
            if (
                search is None
                or connection is None
                or connection.service_kind != "search"
                or search.connection_revision != connection.revision
            ):
                raise PurposeModelUnavailable()
            result.append(
                PurposeDestinationBindingV1(
                    model_access_release_id=self.release.release_id,
                    purpose="web_search",
                    network_mode=mode,
                    connection_id=connection.connection_id,
                    connection_revision=connection.revision,
                    credential_revision=dict(self.credential_revisions).get(
                        connection.connection_id
                    ),
                    destination_id=connection.destination_id,
                    destination_revision=connection.destination_revision,
                )
            )
        if not result:
            raise PurposeModelUnavailable()
        return tuple(result)


class ModelAccessRuntime:
    def __init__(
        self,
        store: SQLiteModelAccessStore,
        scope: ModelAccessScope,
        destinations: tuple[DestinationPolicy, ...],
    ) -> None:
        self.store, self.scope = store, scope
        self.destinations = destinations

    def freeze(self) -> PublishedModelSnapshot:
        state = self.store.get_state(self.scope)
        identifier = state["active_release_id"]
        if not identifier:
            raise PurposeModelUnavailable()
        return self.load(identifier, activation_revision=state["activation_revision"])

    def load(self, release_id: str, *, activation_revision: int = 0) -> PublishedModelSnapshot:
        identifier = release_id
        raw = self.store.get_release(self.scope, identifier) if identifier else None
        if raw is None:
            raise PurposeModelUnavailable()
        return PublishedModelSnapshot(
            release=ModelAccessReleaseV1.model_validate(_public_snapshot(raw, release=True)),
            activation_revision=activation_revision,
            credential_refs=tuple(
                (item["connection_id"], item["credential_ref"])
                for item in raw["connections"]
                if item.get("credential_ref")
            ),
            credential_revisions=tuple(
                (item["connection_id"], item["credential_revision"])
                for item in raw["connections"]
                if item.get("credential_revision")
            ),
        )

    def destination(self, connection: ConnectionDraftV1) -> DestinationPolicy:
        matches = [
            item for item in self.destinations if item.destination_id == connection.destination_id
        ]
        if len(matches) != 1 or matches[0].destination_revision != connection.destination_revision:
            raise DestinationDenied()
        policy = matches[0]
        policy.check_url(connection.base_url)
        if connection.connection_id in self.store.get_state(self.scope)["disabled_connection_ids"]:
            raise PurposeModelUnavailable()
        return policy

    def secret(self, snapshot: PublishedModelSnapshot, connection: ConnectionDraftV1) -> str | None:
        self.destination(connection)
        reference = dict(snapshot.credential_refs).get(connection.connection_id)
        if connection.credential_configured and not reference:
            raise PurposeModelUnavailable()
        return (
            self.store.read_secret(self.scope, connection.connection_id, reference)
            if reference
            else None
        )

    def recipients(
        self,
        snapshot: PublishedModelSnapshot,
        method: AnswerMethod,
        answer_model_entry_id: str | None = None,
    ) -> tuple[tuple[NetworkRecipientV1, ...], str]:
        recipients: dict[str, dict] = {}
        identities = []
        for binding in snapshot.policy_bindings(method, answer_model_entry_id):
            connection = next(
                item
                for item in snapshot.release.connections
                if item.connection_id == binding.connection_id
            )
            policy = self.destination(connection)
            if method == "intranet" and policy.network_mode != "intranet":
                raise DestinationDenied()
            entry = recipients.setdefault(
                policy.destination_id,
                {
                    "destination_id": policy.destination_id,
                    "destination_revision": policy.destination_revision,
                    "display_name": policy.display_name,
                    "service_host": urlsplit(policy.base_url).hostname,
                    "purposes": [],
                },
            )
            entry["purposes"].append(binding.purpose)
            # Include normalized authority/path: changing an endpoint can never
            # reuse disclosure just because the display label stayed the same.
            parts = urlsplit(connection.base_url)
            identities.append(
                (
                    policy.destination_id,
                    policy.destination_revision,
                    parts.scheme,
                    parts.hostname,
                    parts.port,
                    parts.path.rstrip("/"),
                    binding.purpose,
                )
            )
        digest = hashlib.sha256(
            json.dumps(sorted(identities), separators=(",", ":")).encode()
        ).hexdigest()
        return tuple(
            NetworkRecipientV1.model_validate(value) for _, value in sorted(recipients.items())
        ), digest
