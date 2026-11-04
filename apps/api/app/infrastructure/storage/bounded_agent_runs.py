"""Single-process run journal; atomic manifests retain operations across restarts.

shortcut: in-process locking supports one API worker; distributed ownership needs
an approved shared lease store before enabling multiple workers.
"""
import hashlib
import json
import os
from pathlib import Path
import re
from threading import RLock
import time
from uuid import uuid4
from app.domain.context.chat_request_binding import chat_request_binding

LOCK = RLock()
ACTIVE = {"accepted", "running", "recovering"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


class AgentRunStore:
    def __init__(self, root: Path):
        self.root = root

    def path(self, run_id):
        if not re.fullmatch(r"[0-9a-f]{64}", run_id):
            raise ValueError("agent_run_not_found")
        return self.root / run_id

    def read(self, run_id):
        with LOCK:
            return json.loads((self.path(run_id)/"state.json").read_text(encoding="utf-8"))

    def _write(self, state):
        folder = self.path(state["run_id"])
        folder.mkdir(parents=True, exist_ok=True)
        temporary = folder / f"state-{uuid4().hex}.tmp"
        try:
            with temporary.open("w", encoding="utf-8") as handle:
                json.dump(state, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, folder / "state.json")
        finally:
            temporary.unlink(missing_ok=True)

    def change(self, run_id, function):
        with LOCK:
            state = self.read(run_id)
            function(state)
            state["updated_at"] = time.time()
            self._write(state)
            return state

    def update(self, run_id, **values):
        return self.change(run_id, lambda state: state.update(values))

    def append(self, run_id, event):
        return self.change(run_id, lambda state: state["events"].append(event))

    def list(self, actor_id, session_id):
        if not self.root.exists():return []
        with LOCK:
            records = [json.loads(p.read_text(encoding="utf-8")) for p in self.root.glob("*/state.json")]
            return sorted((s for s in records if s["actor_id"] == actor_id and s["session_id"] == session_id),
                          key=lambda s:s["created_at"])

    def bind(self, actor_id, request, lease):
        if not request.client_correlation_id or request.expected_session_revision is None:
            raise ValueError("agent_request_identity_required")
        payload = request.model_dump(mode="json")
        binding = digest(chat_request_binding(request))
        run_id = digest([actor_id, request.session_id, request.client_correlation_id])
        with LOCK:
            if (self.path(run_id)/"state.json").exists():
                state = self.read(run_id)
                original=type(request).model_validate(state['payload'])
                if digest(chat_request_binding(original)) != binding:raise ValueError("agent_request_input_conflict")
                return state, False
            if any(s["status"] in ACTIVE for s in self.list(actor_id,request.session_id)):
                raise ValueError("agent_session_run_in_progress")
            now=time.time()
            state = dict(schema_version="bounded-chat-run.v1", run_id=run_id, actor_id=actor_id,
                         session_id=request.session_id, correlation_id=request.client_correlation_id,
                         payload=payload, input_hash=binding, status="accepted", created_at=now, updated_at=now,
                         payload_fields=sorted(request.model_fields_set),
                         # Session ownership lease is not an Agent execution deadline.
                         deadline=None, events=[], attempt=0, attempt_start=0,
                         model_calls=0, model_measurements=[], tool_calls=[], operations={},
                         sources={}, rules={}, files=[], memory_revision=request.expected_session_revision,
                         error=None)
            self._write(state)
            return state, True

    def reserve_model(self, run_id):
        def reserve(state):
            self.require_live(state)
            state["model_calls"] += 1
        state=self.change(run_id,reserve)
        deadline=state.get("deadline")
        return None if deadline is None else max(.001,deadline-time.time())

    @staticmethod
    def require_live(state):
        if state["status"] == "cancelled":raise RuntimeError("AGENT_CANCELLED")
        deadline=state.get("deadline")
        if deadline is not None and time.time() >= deadline:raise TimeoutError("AGENT_DEADLINE_EXCEEDED")
