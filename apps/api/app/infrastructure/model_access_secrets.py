"""Authenticated model credentials; no plaintext or environment-name fallback."""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

if TYPE_CHECKING:
    from app.infrastructure.persistence.sqlite_model_access_store import (
        ModelAccessScope,
        SQLiteModelAccessStore,
    )


class ModelAccessSecretUnavailable(RuntimeError):
    code = "MODEL_SECRET_UNAVAILABLE"

    def __init__(self) -> None:
        super().__init__(self.code)


class ModelAccessCipher:
    def __init__(self, key: str | None, key_id: str) -> None:
        self.key_id = key_id
        self._cipher = None
        if key and key_id:
            try:
                raw = base64.b64decode(key, validate=True)
                if len(raw) != 32:
                    raise ValueError
                self._cipher = AESGCM(raw)
            except (ValueError, TypeError):
                raise ModelAccessSecretUnavailable() from None

    @staticmethod
    def _aad(scope: ModelAccessScope, connection_id: str, revision: int) -> bytes:
        return json.dumps(
            ["model-access.v1", scope.workspace_id, scope.data_profile_id, connection_id, revision],
            separators=(",", ":"),
        ).encode("utf-8")

    def encrypt(
        self, scope: ModelAccessScope, connection_id: str, revision: int, value: str
    ) -> tuple[bytes, bytes]:
        if self._cipher is None:
            raise ModelAccessSecretUnavailable()
        nonce = os.urandom(12)
        return nonce, self._cipher.encrypt(
            nonce, value.encode("utf-8"), self._aad(scope, connection_id, revision)
        )

    def decrypt(
        self,
        scope: ModelAccessScope,
        connection_id: str,
        revision: int,
        key_id: str,
        nonce: bytes,
        ciphertext: bytes,
    ) -> str:
        if self._cipher is None or key_id != self.key_id:
            raise ModelAccessSecretUnavailable()
        try:
            return self._cipher.decrypt(
                nonce, ciphertext, self._aad(scope, connection_id, revision)
            ).decode("utf-8")
        except (InvalidTag, ValueError, UnicodeDecodeError):
            raise ModelAccessSecretUnavailable() from None


@dataclass(frozen=True, repr=False)
class ModelAccessSecretProvider:
    """SecretProvider.get bound to a server-authorized workspace and connection."""

    store: SQLiteModelAccessStore
    scope: ModelAccessScope
    connection_id: str

    def get(self, name: str) -> str | None:
        return self.store.read_secret(self.scope, self.connection_id, name)
