"""Single-process run journal; atomic manifests retain operations across restarts.

shortcut: in-process locking supports one API worker; distributed ownership needs
an approved shared lease store before enabling multiple workers.
"""

import hashlib
import json
import logging
import os
from pathlib import Path
import re
from threading import RLock
import time
from uuid import uuid4
from app.domain.context.chat_request_binding import chat_request_binding

LOCK = RLock()
ACTIVE = {"accepted", "running", "recovering"}
STORAGE_VERSION = "bounded-agent-store.v2"
LEGACY_RUNNER = "bounded-create-agent.v1"
SUPERVISOR_RUNNER = "deep-agents-supervisor.v1"
logger = logging.getLogger(__name__)


def run_runner(state):
    runner_id = state.get("runner_id", LEGACY_RUNNER)
    if runner_id not in (LEGACY_RUNNER, SUPERVISOR_RUNNER):
        raise ValueError("agent_runner_version_unsupported")
    return runner_id


def _event_bytes(event):
    return (
        json.dumps(event, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")


def _atomic_json(path, value):
    temporary = path.with_name(f"{path.stem}-{uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _run_id(actor_id, session_id, correlation_id):
    return digest([actor_id, session_id, correlation_id])


class AgentRunStore:
    def __init__(self, root: Path):
        self.root = root

    def path(self, run_id):
        if not re.fullmatch(r"[0-9a-f]{64}", run_id):
            raise ValueError("agent_run_not_found")
        return self.root / run_id

    def event_journal_hint(self, run_id: str) -> int | None:
        """Wake readers on append. Only read() validates the committed journal."""
        with LOCK:
            try:
                return (self.path(run_id) / "events.jsonl").stat().st_size
            except (OSError, ValueError):
                # Legacy runs have no separate journal. Fall back to a full read.
                return None

    def read(self, run_id):
        with LOCK:
            stored = json.loads((self.path(run_id) / "state.json").read_text(encoding="utf-8"))
            if "storage_version" not in stored:
                return stored
            state, committed = self._unpack(stored)
            with (self.path(run_id) / "events.jsonl").open("rb") as handle:
                raw = handle.read(committed["bytes"])
            if (
                len(raw) != committed["bytes"]
                or hashlib.sha256(raw).hexdigest() != committed["sha256"]
            ):
                raise ValueError("agent_event_journal_changed")
            events = [json.loads(line) for line in raw.splitlines()]
            if len(events) != committed["count"]:
                raise ValueError("agent_event_journal_changed")
            return state | {"events": events}

    def find_for_turn(self, actor_id, session_id, correlation_id):
        try:
            state = self.read(_run_id(actor_id, session_id, correlation_id))
        except FileNotFoundError:
            return None
        if (state["actor_id"], state["session_id"], state["correlation_id"]) == (
            actor_id,
            session_id,
            correlation_id,
        ):
            return state
        return None

    @staticmethod
    def _unpack(stored):
        if stored.get("storage_version") != STORAGE_VERSION:
            raise ValueError("agent_store_version_unsupported")
        committed = stored["event_journal"]
        if (
            not isinstance(committed["count"], int)
            or committed["count"] < 0
            or not isinstance(committed["bytes"], int)
            or committed["bytes"] < 0
            or not re.fullmatch("[0-9a-f]{64}", committed["sha256"])
        ):
            raise ValueError("agent_event_journal_changed")
        return stored["state"], committed

    def _write(self, state):
        folder = self.path(state["run_id"])
        folder.mkdir(parents=True, exist_ok=True)
        manifest = folder / "state.json"
        prior = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else None
        migrating = prior is not None and "storage_version" not in prior
        if prior is not None and not migrating:
            _, committed = self._unpack(prior)
        else:
            old = b"".join(_event_bytes(event) for event in prior["events"]) if prior else b""
            committed = {
                "count": len(prior["events"]) if prior else 0,
                "bytes": len(old),
                "sha256": hashlib.sha256(old).hexdigest(),
            }
        events = state["events"]
        if len(events) < committed["count"]:
            raise ValueError("agent_event_history_rewrite_forbidden")
        hasher = hashlib.sha256()
        for event in events[: committed["count"]]:
            hasher.update(_event_bytes(event))
        if hasher.hexdigest() != committed["sha256"]:
            raise ValueError("agent_event_history_rewrite_forbidden")
        appended = b"".join(_event_bytes(event) for event in events[committed["count"] :])
        hasher.update(appended)
        journal = folder / "events.jsonl"
        if migrating:
            with journal.open("wb") as handle:
                handle.write(old + appended)
                handle.flush()
                os.fsync(handle.fileno())
        else:
            with journal.open("r+b" if journal.exists() else "w+b") as handle:
                # Only bytes referenced by the atomic manifest are committed.
                handle.truncate(committed["bytes"])
                if appended:
                    handle.seek(committed["bytes"])
                    handle.write(appended)
                    handle.flush()
                    os.fsync(handle.fileno())
        metadata = {key: value for key, value in state.items() if key != "events"}
        _atomic_json(
            manifest,
            {
                "storage_version": STORAGE_VERSION,
                "state": metadata,
                "event_journal": {
                    "count": len(events),
                    "bytes": committed["bytes"] + len(appended),
                    "sha256": hasher.hexdigest(),
                },
            },
        )
        self._refresh_summary(folder, metadata)

    @staticmethod
    def _write_summary(folder, state):
        stat = (folder / "state.json").stat()
        _atomic_json(
            folder / "summary.json",
            {key: state[key] for key in ("run_id", "actor_id", "session_id", "created_at")}
            | {"manifest_size": stat.st_size, "manifest_mtime_ns": stat.st_mtime_ns},
        )

    def _refresh_summary(self, folder, state):
        try:
            self._write_summary(folder, state)
        except OSError:
            # The derived index cannot turn a committed run or readable history into a failure.
            logger.warning("agent_run_summary_unavailable run_id=%s", folder.name)

    def change(self, run_id, function):
        with LOCK:
            state = self.read(run_id)
            runner_id = run_runner(state)
            function(state)
            if run_runner(state) != runner_id:
                raise ValueError("agent_runner_binding_changed")
            state["updated_at"] = time.time()
            self._write(state)
            return state

    def update(self, run_id, **values):
        return self.change(run_id, lambda state: state.update(values))

    def append(self, run_id, event):
        return self.change(run_id, lambda state: state["events"].append(event))

    def list(self, actor_id, session_id):
        if not self.root.exists():
            return []
        with LOCK:
            records = []
            for manifest in self.root.glob("*/state.json"):
                summary_path = manifest.with_name("summary.json")
                try:
                    summary = json.loads(summary_path.read_text(encoding="utf-8"))
                    stat = manifest.stat()
                    valid = (
                        (summary["manifest_size"], summary["manifest_mtime_ns"])
                        == (stat.st_size, stat.st_mtime_ns)
                        and summary.get("run_id") == manifest.parent.name
                        and all(
                            isinstance(summary.get(key), str) for key in ("actor_id", "session_id")
                        )
                    )
                except (OSError, ValueError, KeyError):
                    valid = False
                if not valid:
                    stored = json.loads(manifest.read_text(encoding="utf-8"))
                    summary = self._unpack(stored)[0] if "storage_version" in stored else stored
                    self._refresh_summary(manifest.parent, summary)
                if summary["actor_id"] != actor_id or summary["session_id"] != session_id:
                    continue
                state = self.read(manifest.parent.name)
                # The small summary is an index, never an authorization decision.
                if state["actor_id"] == actor_id and state["session_id"] == session_id:
                    records.append(state)
            return sorted(records, key=lambda s: s["created_at"])

    def materialize(self, run_id):
        """Offline rollback: restore the old single-file layout without deleting its journal."""
        with LOCK:
            state = self.read(run_id)
            folder = self.path(run_id)
            _atomic_json(folder / "state.json", state)
            self._refresh_summary(folder, state)
            return state

    def bind(
        self,
        actor_id,
        request,
        lease,
        *,
        runner_id=LEGACY_RUNNER,
        recover_active=None,
        require_new=None,
    ):
        """Run recovery outside LOCK. The new-run policy must be a read-only check."""

        def bind_locked(*, idle):
            run_id = _run_id(actor_id, request.session_id, request.client_correlation_id)
            existing = (self.path(run_id) / "state.json").exists()
            state = (
                self.find_for_turn(actor_id, request.session_id, request.client_correlation_id)
                if existing
                else None
            )
            if state is None and require_new is not None:
                require_new()
            run_runner({"runner_id": runner_id})
            if not request.client_correlation_id or request.expected_session_revision is None:
                raise ValueError("agent_request_identity_required")
            binding = digest(chat_request_binding(request))
            if existing:
                if state is None:
                    raise ValueError("agent_request_input_conflict")
                original = type(request).model_validate(state["payload"])
                if digest(chat_request_binding(original)) != binding:
                    raise ValueError("agent_request_input_conflict")
                return state, False
            if not idle and any(
                s["status"] in ACTIVE for s in self.list(actor_id, request.session_id)
            ):
                raise ValueError("agent_session_run_in_progress")
            now = time.time()
            state = dict(
                schema_version="bounded-chat-run.v1",
                run_id=run_id,
                actor_id=actor_id,
                runner_id=runner_id,
                session_id=request.session_id,
                correlation_id=request.client_correlation_id,
                payload=request.model_dump(mode="json"),
                input_hash=binding,
                status="accepted",
                created_at=now,
                updated_at=now,
                payload_fields=sorted(request.model_fields_set),
                # Session ownership lease is not an Agent execution deadline.
                deadline=None,
                events=[],
                attempt=0,
                attempt_start=0,
                model_calls=0,
                model_measurements=[],
                tool_calls=[],
                operations={},
                sources={},
                rules={},
                files=[],
                memory_revision=request.expected_session_revision,
                error=None,
            )
            self._write(state)
            return state, True

        if recover_active is not None:
            with LOCK:
                active = [
                    s for s in self.list(actor_id, request.session_id) if s["status"] in ACTIVE
                ]
                if not active:
                    # Only consume an idle scan while holding the lock that protected it.
                    return bind_locked(idle=True)
            # Recovery may touch the session database. Recheck admission after releasing LOCK.
            recover_active(active)
        with LOCK:
            return bind_locked(idle=False)

    def reserve_model(self, run_id, *, expected_attempt=None):
        def reserve(state):
            if expected_attempt is not None and state.get("attempt", 0) != expected_attempt:
                raise RuntimeError("AGENT_ATTEMPT_CHANGED")
            self.require_live(state)
            state["model_calls"] += 1

        state = self.change(run_id, reserve)
        deadline = state.get("deadline")
        return None if deadline is None else max(0.001, deadline - time.time())

    @staticmethod
    def require_live(state):
        if state["status"] == "cancelled":
            raise RuntimeError("AGENT_CANCELLED")
        deadline = state.get("deadline")
        if deadline is not None and time.time() >= deadline:
            raise TimeoutError("AGENT_DEADLINE_EXCEEDED")
