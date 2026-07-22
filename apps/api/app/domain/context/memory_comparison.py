"""Safe shadow comparison for client and server working-memory packets."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain.agent_run.models import ContextPacket
from app.schemas.chat import ChatTurn


class MemoryPacketProjection(BaseModel):
    """Content-free projection allowed in ordinary trace/log records."""

    model_config = ConfigDict(frozen=True)

    selected_hash: str
    recent_hash: str
    selected_turn_count: int
    recent_turn_count: int
    selected_round_count: int
    memory_tokens: int
    selection_mode: str
    relevance_reason: str


class MemoryPacketComparison(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["match", "mismatch"]
    reason_codes: list[str]
    client: MemoryPacketProjection
    server: MemoryPacketProjection


def compare_memory_packets(
    client_packet: ContextPacket,
    server_packet: ContextPacket,
) -> MemoryPacketComparison:
    """Compare only deterministic projections; never retain transcript text."""

    client = _project(client_packet)
    server = _project(server_packet)
    reasons: list[str] = []
    checks = (
        (
            client.selected_turn_count != server.selected_turn_count,
            "selected_count_mismatch",
        ),
        (client.selected_hash != server.selected_hash, "selected_hash_mismatch"),
        (client.recent_turn_count != server.recent_turn_count, "recent_count_mismatch"),
        (client.recent_hash != server.recent_hash, "recent_hash_mismatch"),
        (client.selection_mode != server.selection_mode, "selection_mode_mismatch"),
        (client.memory_tokens != server.memory_tokens, "memory_token_mismatch"),
    )
    reasons.extend(code for mismatched, code in checks if mismatched)
    return MemoryPacketComparison(
        status="mismatch" if reasons else "match",
        reason_codes=reasons,
        client=client,
        server=server,
    )


def _project(packet: ContextPacket) -> MemoryPacketProjection:
    return MemoryPacketProjection(
        selected_hash=_turns_hash(packet.selected_turns),
        recent_hash=_turns_hash(packet.recent_window),
        selected_turn_count=len(packet.selected_turns),
        recent_turn_count=len(packet.recent_window),
        selected_round_count=packet.selected_count,
        memory_tokens=packet.memory_tokens,
        selection_mode=packet.selection_mode,
        relevance_reason=packet.relevance_reason,
    )


def _turns_hash(turns: list[ChatTurn]) -> str:
    payload = [
        {"content": turn.content, "role": turn.role}
        for turn in turns
    ]
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()
