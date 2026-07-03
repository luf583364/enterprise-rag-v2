"""P9-1: SecretProvider seam (WORKING default implementation).

The seam exists so the owner can swap in a real vault later without touching
call sites; which vault is an owner-only decision (platform doc §6.5), so the
only implementation shipped is env-backed. Consumers (P9 db factory password
resolution, P11 HMAC key) must treat a None return as "secret absent" and
degrade per their own contract — never fall back to a hardcoded value.
"""

from __future__ import annotations

import os
from typing import Protocol, runtime_checkable


@runtime_checkable
class SecretProvider(Protocol):
    def get(self, name: str) -> str | None: ...


class EnvSecretProvider:
    """Reads process environment. Empty string counts as absent — an empty
    secret is a misconfiguration, not a value anyone should HMAC with."""

    def get(self, name: str) -> str | None:
        value = os.environ.get(name, "").strip()
        return value or None
