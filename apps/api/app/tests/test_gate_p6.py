"""P6 gate — reproducibility spine (platform_vision_p6plus.md §7 updated scope).

What P6 must hold:
1. The release manifest carries git_commit / prompt_version / model / index_map
   and its manifest_hash covers them (tampering any of them invalidates it).
2. The live chat path stamps the pinned release_id onto QueryLogRecord.
3. The governed-DB path stamps it onto AuditRecord.
4. No-release environments degrade to release_id=None — never an error.
5. The Container pins the active release at init time.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

from app.application.observability.release_service import compute_manifest_hash, current_release_id


def _load_snapshot_module():
    path = Path(__file__).resolve().parents[4] / "scripts" / "release" / "snapshot.py"
    spec = importlib.util.spec_from_file_location("release_snapshot_p6_gate", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_p6_manifest_carries_versions_and_hash_covers_them(tmp_path: Path) -> None:
    snapshot = _load_snapshot_module()
    manifest = snapshot.build_manifest(notes="p6 gate")

    assert manifest["git_commit"] == "" or len(manifest["git_commit"]) == 40
    assert manifest["prompt_version"]  # config-driven label, never empty
    assert set(manifest["model"]) == {"llm", "embedding", "reranker"}
    assert isinstance(manifest["index_map"], dict)
    assert manifest["manifest_hash"] == compute_manifest_hash(manifest)

    # hash must cover the P6 fields: tampering git_commit breaks verification
    path = snapshot.write_manifest(manifest, tmp_path)
    tampered = json.loads(path.read_text(encoding="utf-8"))
    tampered["git_commit"] = "f" * 40
    path.write_text(json.dumps(tampered), encoding="utf-8")
    assert current_release_id(tmp_path) is None

    # restore intact → active release resolves
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    assert current_release_id(tmp_path) == manifest["release_id"]


def test_p6_chat_query_log_carries_release_id(tmp_path: Path) -> None:
    from app.application.conversation.chat_service import run_chat
    from app.infrastructure.observability.jsonl_sink import JsonlSink
    from app.schemas.chat import ChatRequest

    sink = JsonlSink(tmp_path)
    asyncio.run(
        run_chat(
            ChatRequest(message="今天天气怎么样", session_id="p6", stream=False),
            observability_sink=sink,
            release_id="rel-p6-gate",
        )
    )
    records = sink.read_queries()
    assert len(records) == 1
    assert records[0].release_id == "rel-p6-gate"


def test_p6_db_audit_carries_release_id(tmp_path: Path) -> None:
    from app.application.data_services.db_service import DbService
    from app.domain.db.executor import InMemorySqlExecutor
    from app.infrastructure.observability.jsonl_sink import JsonlSink

    sink = JsonlSink(tmp_path)
    service = DbService(
        InMemorySqlExecutor({}),
        observability_sink=sink,
        release_id="rel-p6-gate",
    )
    service.query("订单详情")  # no slots → denied path, still audited + stamped

    audit = sink.read_audit()
    assert len(audit) == 1
    assert audit[0].outcome == "denied"
    assert audit[0].release_id == "rel-p6-gate"


def test_p6_no_release_environment_degrades_to_none(tmp_path: Path) -> None:
    from app.application.conversation.chat_service import run_chat
    from app.infrastructure.observability.jsonl_sink import JsonlSink
    from app.schemas.chat import ChatRequest

    assert current_release_id(tmp_path / "empty") is None  # missing dir → None

    sink = JsonlSink(tmp_path)
    asyncio.run(
        run_chat(
            ChatRequest(message="hello", session_id="p6", stream=False),
            observability_sink=sink,
        )
    )
    assert sink.read_queries()[0].release_id is None


def test_p6_container_pins_active_release_at_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = _load_snapshot_module()
    snapshot.write_manifest(snapshot.build_manifest(notes="pin me"), tmp_path)
    active_id = current_release_id(tmp_path)
    assert active_id is not None

    monkeypatch.setenv("RELEASE_MANIFEST_DIR", str(tmp_path))
    from app.core import config

    config.get_settings.cache_clear()
    try:
        from app.application.bootstrap.container import Container

        assert Container().release_id == active_id
    finally:
        config.get_settings.cache_clear()
