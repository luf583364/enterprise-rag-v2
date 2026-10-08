"""Shared fail-closed checks for temporary public search browsers."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit, urlunsplit


class BrowserSearchBlocked(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def safe_public_result_url(value: str) -> str | None:
    if not value or len(value) > 2048 or any(ord(char) < 32 for char in value):
        return None
    try:
        parts = urlsplit(value)
        hostname = (parts.hostname or "").lower().rstrip(".")
        _ = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not hostname or parts.username or parts.password:
        return None
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(
        (".localhost", ".local", ".internal")
    ):
        return None
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if not address.is_global:
            return None
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))


def clean_search_text(value: str, limit: int) -> str:
    return " ".join(value.split())[:limit]
