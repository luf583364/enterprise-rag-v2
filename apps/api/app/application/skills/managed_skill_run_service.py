"""Persist task lifecycle around the existing Office five-layer primary.

This service owns neither document generation nor evidence verification. Input
guards must recheck the real auth session and every source in the stored snapshot.
Worker implementations must stop/reap their subprocesses before run() returns.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from threading import RLock
from typing import Literal

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.skills.managed_skill_catalog_service import ManagedSkillCatalogService
from app.application.orchestration.office_skill_primary import (
    OfficePrimaryRequestV1,
    OfficeSkillPrimary,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.query_routing.hashing import canonical_json, canonical_sha256
from app.domain.skill_runtime.managed import (
    TERMINAL_SKILL_RUN_STATUSES,
    ManagedSkillArtifactV1,
    ManagedSkillError,
    ManagedSkillRunV1,
    SkillRunStatus,
)
from app.domain.skill_runtime.office import OFFICE_MEDIA_TYPES, OfficeDeliveryV1
from app.infrastructure.persistence.sqlite_managed_skill_store import SqliteManagedSkillStore
from app.infrastructure.storage.file_store import FileStore
from app.infrastructure.storage.office_artifacts import (
    OfficeArtifactRejected,
    OfficeArtifactStore,
    inspect_office_bytes,
)


@dataclass
class _LiveRun:
    cancellation: ExecutionCancellation
    task: asyncio.Task[None]


class ManagedSkillRunService:
    def __init__(
        self,
        store: SqliteManagedSkillStore,
        catalog: ManagedSkillCatalogService,
        artifacts: OfficeArtifactStore,
        inputs: FileStore,
        *,
        enabled: Callable[[], bool],
        require_inputs: Callable[[AuthorizationContext, dict], None],
        cleanup_interrupted: Callable[[ManagedSkillRunV1], Awaitable[None]] | None = None,
    ) -> None:
        self.store, self.catalog = store, catalog
        self.artifacts, self.inputs = artifacts, inputs
        self._enabled, self._require_inputs = enabled, require_inputs
        self._cleanup_interrupted = cleanup_interrupted
        self._live: dict[str, _LiveRun] = {}
        self._transition_lock = RLock()

    async def start(
        self,
        actor: AuthorizationContext,
        request: OfficePrimaryRequestV1,
        *,
        mode: Literal["trial", "employee"],
        idempotency_key: str,
        input_snapshot: dict,
        primary_factory: Callable[[Callable[[], None]], OfficeSkillPrimary],
    ) -> ManagedSkillRunV1:
        if not self._enabled():
            raise ManagedSkillError("managed_skills_disabled", status_code=404)
        request = OfficePrimaryRequestV1.model_validate(request.model_dump())
        if actor.actor_id != request.request_ref.actor_id or any(
            source.actor_id != actor.actor_id or source.session_id != request.session_id
            for source in request.invocation.sources
        ):
            raise ManagedSkillError("skill_input_owner_mismatch", status_code=403)
        # Copy semantic input immediately: caller mutation must not change a job.
        snapshot = json.loads(canonical_json(input_snapshot))
        self._authorize(actor, request, mode, starting=True)
        self._require_inputs(actor, snapshot)
        now = datetime.now(UTC)
        envelope = {
            "actor_id": actor.actor_id,
            "workspace_id": request.workspace_id,
            "session_id": request.session_id,
            "run_id": request.request_ref.agent_run_id,
            "skill_pin": request.invocation.pin.model_dump(mode="json"),
            "snapshot": snapshot,
        }
        content = canonical_json(envelope).encode("utf-8")
        if len(content) > 2 * 1024 * 1024:
            raise ManagedSkillError("skill_input_snapshot_too_large")
        record = ManagedSkillRunV1(
            run_id=request.request_ref.agent_run_id,
            actor_id=actor.actor_id,
            workspace_id=request.workspace_id,
            session_id=request.session_id,
            skill_pin=request.invocation.pin,
            idempotency_key=idempotency_key,
            # Generated request/trace/grant identities are deliberately excluded.
            payload_hash=canonical_sha256(
                {
                    "snapshot": snapshot,
                    "invocation": request.invocation.model_dump(mode="json"),
                    "mode": mode,
                }
            ),
            mode=mode,
            trace_id=request.request_ref.trace_id,
            input_ref=sha256(content).hexdigest(),
            created_at=now,
            updated_at=now,
        )
        stored, created = self.store.create_run(record)
        if not created:
            return stored
        try:
            if len(self._live) >= 32:
                raise ManagedSkillError("skill_run_capacity_exceeded", status_code=429)
            self.inputs.save_revision_blob(
                self._input_scope(record), content, expected_content_hash=record.input_ref
            )
        except Exception:
            self._transition(record.run_id, "failed", error_code="skill_run_admission_failed")
            raise
        cancellation = ExecutionCancellation()
        task = asyncio.create_task(
            self._execute(actor, request, record, primary_factory, cancellation),
            name=f"managed-office-{record.run_id}",
        )
        self._live[record.run_id] = _LiveRun(cancellation, task)
        task.add_done_callback(lambda _: self._live.pop(record.run_id, None))
        return stored

    def _authorize(self, actor, request, mode, *, starting=False) -> None:
        if not self._enabled():
            raise ManagedSkillError("managed_skills_disabled", status_code=404)
        pin = request.invocation.pin
        if mode == "trial":
            self.catalog._actor(actor, "system.platform.manage")
            version, state = self.store.get_version(pin.skill_id, pin.revision)
            if version.skill_pin != pin:
                raise ManagedSkillError("skill_pin_mismatch", status_code=409)
            if state.compatibility != "ready" or self.catalog.health_reasons(version):
                raise ManagedSkillError("skill_trial_unavailable", status_code=409)
        elif mode == "employee":
            version = self.catalog.authorize(actor, pin, require_active_version=starting)
        else:
            raise ManagedSkillError("skill_run_mode_invalid")
        if version.adapter_kind != request.invocation.kind:
            raise ManagedSkillError("skill_adapter_mismatch", status_code=409)

    async def _execute(self, actor, request, record, factory, cancellation) -> None:
        worker: asyncio.Task | None = None
        try:
            current = self.store.get_run(record.run_id)
            if current.status == "cancelling" or cancellation.is_cancelled:
                self._finish_cancel(record.run_id, cancellation)
                return
            self._transition(record.run_id, "running")
            self._authorize(actor, request, record.mode)
            self._require_inputs(actor, self._snapshot(record))

            def on_verifying() -> None:
                if cancellation.is_cancelled:
                    raise ManagedSkillError("skill_run_cancelled")
                self._transition(record.run_id, "verifying")

            primary = factory(on_verifying)
            worker = asyncio.create_task(primary.run(request, cancellation=cancellation))
            done, _ = await asyncio.wait({worker}, timeout=request.max_elapsed_ms / 1000)
            if not done:
                cancellation.cancel("TOOL_TIMEOUT")
                self._transition(record.run_id, "cancelling", error_code="skill_cleanup_required")
            # Never publish terminal status until the actual worker has stopped.
            result = await asyncio.shield(worker)
            if cancellation.is_cancelled:
                self._finish_cancel(record.run_id, cancellation)
                return
            current = self.store.get_run(record.run_id)
            if current.status == "cancelling":
                self._finish_cancel(record.run_id, cancellation)
                return
            if result.delivery is None or result.state.lifecycle != "delivery_ready":
                codes = tuple(getattr(result.state, "reason_codes", ()))
                code = (
                    "skill_primary_refused"
                    if "refused" == result.state.lifecycle
                    else "skill_primary_failed"
                )
                if any("TIMEOUT" in value for value in codes):
                    self._transition(record.run_id, "timed_out", error_code="skill_run_timeout")
                    return
                if "OFFICE_MODEL_CALL_BUDGET_EXCEEDED" in codes:
                    code = "skill_run_budget_exceeded"
                if "OFFICE_MEETING_REVIEW_REQUIRED" in codes:
                    code = "skill_meeting_review_required"
                raise ManagedSkillError(code)
            if current.status != "verifying":
                raise ManagedSkillError("skill_verification_phase_missing")
            delivery = OfficeDeliveryV1.model_validate(result.delivery.model_dump())
            if (
                delivery.run_id != record.run_id
                or delivery.request_id != request.request_ref.request_id
                or delivery.pin != record.skill_pin
                or delivery.publication_revision != request.invocation.publication_revision
                or sorted(delivery.source_ids)
                != sorted(s.source_id for s in request.invocation.sources)
            ):
                raise ManagedSkillError("skill_delivery_binding_mismatch")
            metadata = []
            for item in delivery.artifacts:
                if item.media_type != OFFICE_MEDIA_TYPES[item.format]:
                    raise ManagedSkillError("skill_artifact_type_mismatch")
                data = self._read_artifact(record, item.artifact_id, item.sha256)
                if len(data) != item.byte_size:
                    raise ManagedSkillError("skill_artifact_size_mismatch")
                metadata.append(
                    ManagedSkillArtifactV1(
                        artifact_id=item.artifact_id,
                        filename=(
                            f"result-copy-unrecalculated.{item.format}"
                            if item.artifact_id == delivery.artifacts[0].artifact_id
                            else f"result-selection.{item.format}"
                        )
                        if "OFFICE_WORKBOOK_COPY_UNRECALCULATED" in delivery.limitation_codes
                        else f"result.{item.format}",
                        media_type=item.media_type,
                        size_bytes=item.byte_size,
                        sha256=item.sha256,
                        verified_content_hash=item.extracted_text_sha256,
                    )
                )
            self._authorize(actor, request, record.mode)
            self._require_inputs(actor, self._snapshot(record))
            if cancellation.is_cancelled:
                self._finish_cancel(record.run_id, cancellation)
            else:
                self._transition(
                    record.run_id,
                    "succeeded",
                    artifacts=tuple(metadata),
                    workbook_summary=delivery.workbook_summary,
                )
        except asyncio.CancelledError:
            cancellation.cancel("OWNER_CANCELLED")
            if worker is not None and not worker.done():
                try:
                    await asyncio.shield(worker)
                except (Exception, asyncio.CancelledError):
                    pass
            # A worker task cancelled directly is not proof its subprocess died.
            if worker is not None and worker.cancelled():
                self._transition(record.run_id, "cancelling", error_code="skill_cleanup_required")
            else:
                self._finish_cancel(record.run_id, cancellation)
        except Exception as exc:
            if getattr(exc, "code", None) == "OFFICE_CLEANUP_UNCONFIRMED":
                self._transition(record.run_id, "cancelling", error_code="skill_cleanup_required")
            elif cancellation.is_cancelled:
                self._finish_cancel(record.run_id, cancellation)
            else:
                code = getattr(exc, "code", "skill_execution_failed")
                if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,128}", code):
                    code = "skill_execution_failed"
                self._transition(record.run_id, "failed", error_code=code)

    def _transition(self, run_id: str, status: SkillRunStatus, **kwargs) -> ManagedSkillRunV1:
        with self._transition_lock:
            for _ in range(3):
                current = self.store.get_run(run_id)
                if current.status in TERMINAL_SKILL_RUN_STATUSES or current.status == status:
                    return current
                if current.status == "cancelling" and status in {
                    "running",
                    "verifying",
                    "succeeded",
                }:
                    return current
                try:
                    return self.store.transition_run(
                        run_id,
                        expected_revision=current.revision,
                        status=status,
                        now=datetime.now(UTC),
                        **kwargs,
                    )
                except ManagedSkillError as exc:
                    if exc.code != "skill_run_revision_conflict":
                        raise
            raise ManagedSkillError("skill_run_revision_conflict", status_code=409)

    def _finish_cancel(self, run_id, cancellation) -> None:
        timeout = cancellation.reason_code == "TOOL_TIMEOUT"
        self._transition(run_id, "cancelling", error_code="skill_cleanup_required")
        self._transition(
            run_id,
            "timed_out" if timeout else "cancelled",
            error_code="skill_run_timeout" if timeout else "skill_run_cancelled",
        )

    async def cancel(self, run: ManagedSkillRunV1) -> None:
        """Internal callback; caller must use catalog.cancel_owned for authorization."""
        current = self.store.get_run(run.run_id)
        if current.status in TERMINAL_SKILL_RUN_STATUSES:
            return
        self._transition(run.run_id, "cancelling", error_code="skill_cleanup_required")
        live = self._live.get(run.run_id)
        if live is None:
            if self._cleanup_interrupted is None:
                raise ManagedSkillError("skill_cleanup_unavailable", status_code=503)
            await self._cleanup_interrupted(current)
            self._transition(run.run_id, "cancelled", error_code="skill_run_cancelled")
            return
        live.cancellation.cancel("OWNER_CANCELLED")
        try:
            await asyncio.wait_for(asyncio.shield(live.task), timeout=30)
        except TimeoutError:
            raise ManagedSkillError("skill_cancellation_pending", status_code=409) from None

    async def wait(self, run_id: str) -> ManagedSkillRunV1:
        """Internal join; API polling must still use catalog.owned_run."""
        live = self._live.get(run_id)
        if live is not None:
            await asyncio.shield(live.task)
        return self.store.get_run(run_id)

    async def recover_interrupted(self) -> int:
        """Call before admitting work; cleanup is a required proof of worker exit."""
        recovered = 0
        for run in self.store.list_interrupted_runs():
            if run.run_id in self._live:
                continue
            if self._cleanup_interrupted is None:
                raise ManagedSkillError("skill_cleanup_unavailable", status_code=503)
            await self._cleanup_interrupted(run)
            self._transition(run.run_id, "failed", error_code="skill_worker_interrupted")
            recovered += 1
        return recovered

    async def shutdown(self) -> None:
        """Signal all workers before joining; never cancel and abandon subprocesses."""
        live = tuple(self._live.items())
        for run_id, entry in live:
            self._transition(run_id, "cancelling", error_code="skill_cleanup_required")
            entry.cancellation.cancel("OWNER_CANCELLED")
        if not live:
            if self.store.list_interrupted_runs():
                raise ManagedSkillError("skill_shutdown_pending", status_code=503)
            return
        _, pending = await asyncio.wait({entry.task for _, entry in live}, timeout=30)
        if pending or any(
            self.store.get_run(run_id).status not in TERMINAL_SKILL_RUN_STATUSES
            for run_id, _ in live
        ):
            raise ManagedSkillError("skill_shutdown_pending", status_code=503)
        for _, entry in live:
            entry.task.result()

    def inspect_trial_review(self, actor: AuthorizationContext, run: ManagedSkillRunV1):
        from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1

        self.catalog.owned_run(actor, run.run_id, session_id=run.session_id)
        snapshot = self._snapshot(run)
        self._require_inputs(actor, snapshot)
        for artifact in run.artifacts:
            self.download(actor, run.run_id, run.session_id, artifact.artifact_id)
        plan = snapshot.get("invocation", {}).get("workbook_plan")
        return OfficeWorkbookPlanV1.model_validate(plan) if plan else None

    def download(
        self,
        actor: AuthorizationContext,
        run_id: str,
        session_id: str,
        artifact_id: str,
        *,
        derivative: bool = False,
    ) -> tuple[ManagedSkillArtifactV1, bytes]:
        if not self._enabled():
            raise ManagedSkillError("managed_skills_disabled", status_code=404)
        run = self.catalog.owned_run(actor, run_id, session_id=session_id)
        if run.status != "succeeded":
            raise ManagedSkillError("skill_artifact_not_available", status_code=404)
        metadata = next((item for item in run.artifacts if item.artifact_id == artifact_id), None)
        if metadata is None:
            raise ManagedSkillError("skill_artifact_not_available", status_code=404)
        snapshot = self._snapshot(run)
        self._require_inputs(actor, snapshot)
        if derivative:
            plan = snapshot.get("invocation", {}).get("workbook_plan") or {}
            full_copy = plan.get("output_mode") == "baseline_copy" and (
                metadata.artifact_id == run.artifacts[0].artifact_id
                or metadata.sha256 == run.artifacts[0].sha256
            )
            if full_copy or metadata.filename.startswith("result-copy-unrecalculated."):
                # Native render/conversion could evaluate formulas outside the frozen selected scope.
                raise ManagedSkillError("skill_copy_preview_unavailable", status_code=409)
        data = self._read_artifact(run, artifact_id, metadata.sha256)
        if len(data) != metadata.size_bytes:
            raise ManagedSkillError("skill_artifact_size_mismatch")
        output_format = next(
            (
                kind
                for kind, media_type in OFFICE_MEDIA_TYPES.items()
                if media_type == metadata.media_type
            ),
            None,
        )
        if output_format is None:
            raise ManagedSkillError("skill_artifact_type_mismatch")
        try:
            inspect_office_bytes(data, output_format)
        except OfficeArtifactRejected as exc:
            raise ManagedSkillError(exc.code) from exc
        self.catalog.owned_run(actor, run_id, session_id=session_id)
        self._require_inputs(actor, self._snapshot(run))
        return metadata, data

    def _read_artifact(self, run, artifact_id, digest):
        return self.artifacts.read(
            artifact_id,
            expected_sha256=digest,
            workspace_id=run.workspace_id,
            actor_id=run.actor_id,
            run_id=run.run_id,
        )

    @staticmethod
    def _input_scope(run: ManagedSkillRunV1) -> str:
        return sha256(
            canonical_json([run.workspace_id, run.actor_id, run.run_id]).encode()
        ).hexdigest()

    def _snapshot(self, run: ManagedSkillRunV1) -> dict:
        content = self.inputs.read_revision_blob(
            self._input_scope(run),
            f"sha256/{run.input_ref[:2]}/{run.input_ref}",
            expected_content_hash=run.input_ref,
        )
        envelope = json.loads(content)
        expected = {
            "actor_id": run.actor_id,
            "workspace_id": run.workspace_id,
            "session_id": run.session_id,
            "run_id": run.run_id,
            "skill_pin": run.skill_pin.model_dump(mode="json"),
        }
        if any(envelope.get(key) != value for key, value in expected.items()) or not isinstance(
            envelope.get("snapshot"), dict
        ):
            raise ManagedSkillError("skill_input_binding_mismatch")
        return envelope["snapshot"]
