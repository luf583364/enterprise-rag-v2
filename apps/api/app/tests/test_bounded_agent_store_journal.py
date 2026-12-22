import json
from pathlib import Path

import pytest

from app.cli.bounded_agent_store import main
from app.infrastructure.storage import bounded_agent_runs as storage
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, STORAGE_VERSION
from app.schemas.chat import ChatRequest


def bound(tmp_path, actor="owner", session="session", index=0):
    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind(
        actor,
        ChatRequest(
            message="synthetic",
            session_id=session,
            client_correlation_id=f"call-{index}",
            expected_session_revision=0,
        ),
        300,
    )
    return store, state["run_id"]


def test_append_only_journal_preserves_public_state_and_restart(tmp_path):
    store, run = bound(tmp_path)
    store.append(run, {"type": "start", "request_id": "request"})
    first = store.read(run)
    journal = store.path(run) / "events.jsonl"
    before = journal.read_bytes()
    store.update(run, status="running", sources={"source": {"content": "synthetic source"}})
    assert journal.read_bytes() == before
    store.append(run, {"type": "answer_delta", "content": "result"})
    assert journal.read_bytes().startswith(before)
    reopened = AgentRunStore(store.root).read(run)
    assert reopened["events"] == first["events"] + [{"type": "answer_delta", "content": "result"}]
    assert reopened["sources"]["source"]["content"] == "synthetic source"
    assert "storage_version" not in reopened and "event_journal" not in reopened
    manifest = json.loads((store.path(run) / "state.json").read_text(encoding="utf-8"))
    assert manifest["storage_version"] == STORAGE_VERSION and "events" not in manifest["state"]


def test_legacy_layout_reads_unchanged_then_migrates_on_next_write(tmp_path):
    store, run = bound(tmp_path)
    state = store.read(run)
    state["events"] = [{"type": "start", "request_id": "original"}]
    path = store.path(run) / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    old_bytes = path.read_bytes()
    assert store.read(run) == state and path.read_bytes() == old_bytes
    store.update(run, status="cancelled")
    restored = AgentRunStore(store.root).read(run)
    assert restored["events"] == state["events"] and restored["status"] == "cancelled"
    assert json.loads(path.read_text(encoding="utf-8"))["storage_version"] == STORAGE_VERSION


@pytest.mark.parametrize("mutation", ["truncate", "replace", "inplace"])
def test_existing_history_cannot_be_silently_rewritten(tmp_path, mutation):
    store, run = bound(tmp_path)
    store.append(run, {"type": "answer_delta", "content": "original"})
    original = store.read(run)

    def change(state):
        if mutation == "truncate":
            state["events"].clear()
        elif mutation == "replace":
            state["events"] = [{"type": "answer_delta", "content": "changed"}]
        else:
            state["events"][0]["content"] = "changed"

    with pytest.raises(ValueError, match="history_rewrite_forbidden"):
        store.change(run, change)
    assert store.read(run) == original


def test_uncommitted_tail_is_ignored_and_replaced_after_manifest_failure(tmp_path, monkeypatch):
    store, run = bound(tmp_path)
    store.append(run, {"type": "start", "request_id": "original"})
    original = store.read(run)
    atomic = storage._atomic_json

    def fail(path, value):
        if path.name == "state.json":
            raise OSError("synthetic manifest commit failure")
        return atomic(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "_atomic_json", fail)
        with pytest.raises(OSError):
            store.append(run, {"type": "answer_delta", "content": "not committed"})
    reopened = AgentRunStore(store.root)
    assert reopened.read(run) == original
    reopened.append(run, {"type": "done", "request_id": "original", "latency_ms": 1})
    assert [event["type"] for event in reopened.read(run)["events"]] == ["start", "done"]
    assert b"not committed" not in (store.path(run) / "events.jsonl").read_bytes()


def test_failed_first_migration_leaves_the_legacy_file_readable(tmp_path, monkeypatch):
    store, run = bound(tmp_path)
    original = store.read(run)
    original["events"] = [{"type": "start", "request_id": "original"}]
    manifest = store.path(run) / "state.json"
    manifest.write_text(json.dumps(original), encoding="utf-8")
    original_bytes = manifest.read_bytes()
    atomic = storage._atomic_json

    def fail(path, value):
        if path.name == "state.json":
            raise OSError("synthetic migration commit failure")
        return atomic(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "_atomic_json", fail)
        with pytest.raises(OSError):
            store.append(run, {"type": "answer_delta", "content": "uncommitted migration"})
    assert manifest.read_bytes() == original_bytes and store.read(run) == original
    store.append(run, {"type": "done", "request_id": "original", "latency_ms": 1})
    assert [event["type"] for event in store.read(run)["events"]] == ["start", "done"]


def test_summary_failure_after_state_commit_is_repaired_from_manifest(tmp_path, monkeypatch):
    store, run = bound(tmp_path)
    atomic = storage._atomic_json

    def fail(path, value):
        if path.name == "summary.json":
            raise OSError("synthetic index failure")
        return atomic(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "_atomic_json", fail)
        store.update(run, actor_id="new-owner", session_id="new-session")
    assert store.read(run)["actor_id"] == "new-owner"
    assert [state["run_id"] for state in store.list("new-owner", "new-session")] == [run]
    assert store.list("owner", "session") == []


@pytest.mark.parametrize("corruption", ["short", "changed", "version"])
def test_committed_corruption_or_unknown_version_fails_closed(tmp_path, corruption):
    store, run = bound(tmp_path)
    store.append(run, {"type": "answer_delta", "content": "original"})
    if corruption == "version":
        path = store.path(run) / "state.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        value["storage_version"] = "unknown-version"
        path.write_text(json.dumps(value), encoding="utf-8")
    else:
        path = store.path(run) / "events.jsonl"
        raw = path.read_bytes()
        path.write_bytes(
            raw[:-1] if corruption == "short" else raw.replace(b"original", b"changed!")
        )
    with pytest.raises(ValueError):
        store.read(run)


def test_listing_reads_small_foreign_summary_and_rechecks_selected_state_identity(
    tmp_path, monkeypatch
):
    store, own = bound(tmp_path)
    _, foreign = bound(tmp_path, actor="other", session="other-session")
    store.append(foreign, {"type": "answer_delta", "content": "synthetic " * 100_000})
    original = Path.read_text
    foreign_manifest = store.path(foreign) / "state.json"

    def read(path, *args, **kwargs):
        assert path != foreign_manifest, "unrelated full state must not be loaded"
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", read)
        assert [state["run_id"] for state in store.list("owner", "session")] == [own]
    summary_path = store.path(foreign) / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary.update(actor_id="owner", session_id="session")
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    assert [state["run_id"] for state in store.list("owner", "session")] == [own]


def test_legacy_summary_is_backfilled_once_without_migrating_events(tmp_path, monkeypatch):
    store, run = bound(tmp_path, actor="other", session="other-session")
    state = store.read(run)
    manifest = store.path(run) / "state.json"
    manifest.write_text(json.dumps(state), encoding="utf-8")
    (store.path(run) / "summary.json").unlink()
    assert store.list("owner", "session") == []
    assert "storage_version" not in json.loads(manifest.read_text(encoding="utf-8"))
    original = Path.read_text

    def read(path, *args, **kwargs):
        assert path != manifest
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    assert store.list("owner", "session") == []


def test_unwritable_derived_index_does_not_block_readable_history(tmp_path, monkeypatch, caplog):
    store, run = bound(tmp_path)
    (store.path(run) / "summary.json").unlink()

    def denied(*args):
        raise PermissionError("synthetic readonly index directory")

    monkeypatch.setattr(store, "_write_summary", denied)
    assert [state["run_id"] for state in store.list("owner", "session")] == [run]
    assert "agent_run_summary_unavailable" in caplog.text


def test_readonly_inspection_and_actual_offline_materialization(tmp_path, capsys):
    store, run = bound(tmp_path)
    store.append(run, {"type": "start", "request_id": "original"})
    before = {path: path.read_bytes() for path in store.path(run).iterdir() if path.is_file()}
    assert main(["--root", str(store.root)]) == 0
    inspect = json.loads(capsys.readouterr().out)
    assert inspect["runs"] == 1 and inspect["events"] == 1
    assert {
        path: path.read_bytes() for path in store.path(run).iterdir() if path.is_file()
    } == before
    with pytest.raises(SystemExit):
        main(["--root", str(store.root), "--materialize-run-id", run])
    assert main(["--root", str(store.root), "--materialize-run-id", run, "--offline"]) == 0
    materialized = json.loads((store.path(run) / "state.json").read_text(encoding="utf-8"))
    assert materialized == store.read(run) and materialized["events"][0]["request_id"] == "original"
    assert (store.path(run) / "events.jsonl").exists()
    store.append(run, {"type": "done", "request_id": "original", "latency_ms": 1})
    assert [event["type"] for event in store.read(run)["events"]] == ["start", "done"]
