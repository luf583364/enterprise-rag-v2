"""P5 gray-release decision — sticky per-session cutover to V2.

Pure + deterministic: the same session always gets the same verdict, so a user
doesn't flip between V1 and V2 mid-conversation. Whitelist wins; otherwise a
stable hash of the session id decides against the rollout percentage.
`percentage=0` = shadow-only (nobody served by V2 via gray release; the chat
flag still gates the route separately).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class GrayReleaseConfig:
    percentage: int = 0  # 0..100
    whitelist: tuple[str, ...] = ()


def _bucket(session_id: str) -> int:
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 100


def route_to_v2(session_id: str, config: GrayReleaseConfig) -> bool:
    if not session_id:
        return False
    if session_id in config.whitelist:
        return True
    pct = max(0, min(100, config.percentage))
    if pct <= 0:
        return False
    if pct >= 100:
        return True
    return _bucket(session_id) < pct
