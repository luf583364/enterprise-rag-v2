"""Bounded, read-only delivery of an offline observation artifact."""

import hashlib
import json
from pathlib import Path
import re

from app.schemas.foreign_trade import ForeignTradeSnapshot


def read_foreign_trade_snapshot(data_root: Path) -> ForeignTradeSnapshot:
    root = (data_root / "data" / "foreign_trade").resolve(strict=True)
    pointer = root / "current"
    if pointer.stat().st_size > 1024:
        raise ValueError("Invalid publication manifest")
    manifest = json.loads(pointer.read_text(encoding="ascii"))
    version = manifest["snapshot_id"]
    if not re.fullmatch(r"[a-f0-9]{64}", version):
        raise ValueError("Invalid snapshot version")
    path = (root / version / "dashboard.json").resolve(strict=True)
    if not path.is_relative_to(root) or path.stat().st_size > 8_000_000:
        raise ValueError("Invalid snapshot path or size")
    with path.open("rb") as stream:
        payload = stream.read(8_000_001)
    if len(payload) > 8_000_000:
        raise ValueError("Snapshot exceeds read budget")
    if hashlib.sha256(payload).hexdigest() != manifest["sha256"]:
        raise ValueError("Snapshot integrity mismatch")
    result = ForeignTradeSnapshot.model_validate_json(payload)
    if result.snapshot_id != version:
        raise ValueError("Snapshot version mismatch")
    return result
