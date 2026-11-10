"""Lifecycle tests use real immutable storage; only the adjacent primary is fake."""

import asyncio
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import pytest
from docx import Document

from app.application.access.effective_capability_service import EffectiveCapabilityService
from app.application.skills.managed_skill_run_service import ManagedSkillRunService
from app.domain.identity.models import UserRole, UserStatus
from app.domain.skill_runtime.managed import ManagedSkillError
from app.domain.skill_runtime.office import OfficeDeliveryV1, OfficeVerifiedArtifactV1
from app.infrastructure.storage.file_store import FileStore, RevisionBlobStorageError
from app.infrastructure.storage.office_artifacts import OfficeArtifactStore
from app.tests.test_managed_skill_catalog import actor, grant, published, run_record, setup  # noqa: F401
from app.tests.test_office_skill_runtime import request


@pytest.fixture
def harness(setup, tmp_path):  # noqa: F811
    catalog, store, actors, _, _, settings = setup
    version, skill = published(setup)
    actors["user-1"] = actor("user-1", ("analyst",), ())
    skill = grant(catalog, actors, skill, kind="ROLE", subject="analyst")
    artifacts = OfficeArtifactStore(tmp_path / "artifacts")
    guards = {"allowed": True, "calls": []}

    def require_inputs(current, snapshot):
        guards["calls"].append((current.actor_id, snapshot))
        if not guards["allowed"]:
            raise ManagedSkillError("source_access_revoked", status_code=403)

    service = ManagedSkillRunService(
        store,
        catalog,
        artifacts,
        FileStore(tmp_path / "inputs"),
        enabled=lambda: settings["enabled"],
        require_inputs=require_inputs,
    )
    catalog._cancel_run = service.cancel
    req = request()
    req = req.model_copy(
        update={
            "invocation": req.invocation.model_copy(
                update={
                    "pin": version.skill_pin,
                    "publication_revision": skill.revision,
                }
            )
        }
    )
    return SimpleNamespace(
        service=service,
        catalog=catalog,
        store=store,
        actor=actors["user-1"],
        actors=actors,
        req=req,
        artifacts=artifacts,
        guards=guards,
        settings=settings,
        skill=skill,
        version=version,
    )


def factory(
    h,
    *,
    started=None,
    release=None,
    cancelled=None,
    stopped=None,
    verifying=True,
    modify=None,
    crash=False,
    cleanup_unconfirmed=False,
):
    def build(on_verifying):
        async def run(req, *, cancellation):
            unregister = cancellation.register_cancel_callback(
                cancelled.set if cancelled else lambda: None
            )
            try:
                if started:
                    started.set()
                if release:
                    await release.wait()
                if cleanup_unconfirmed:
                    raise ManagedSkillError("OFFICE_CLEANUP_UNCONFIRMED")
                if crash:
                    raise RuntimeError("secret connection string must never reach the DTO")
                if verifying and not cancellation.is_cancelled:
                    on_verifying()
                document = Document()
                document.add_paragraph(req.invocation.sources[0].text)
                buffer = BytesIO()
                document.save(buffer)
                artifact = h.artifacts.stage(
                    buffer.getvalue(),
                    "docx",
                    workspace_id=req.workspace_id,
                    actor_id=req.request_ref.actor_id,
                    run_id=req.request_ref.agent_run_id,
                )
                delivery = OfficeDeliveryV1(
                    request_id=req.request_ref.request_id,
                    run_id=req.request_ref.agent_run_id,
                    title=req.invocation.title,
                    pin=req.invocation.pin,
                    publication_revision=req.invocation.publication_revision,
                    source_ids=tuple(source.source_id for source in req.invocation.sources),
                    artifacts=(
                        OfficeVerifiedArtifactV1.model_validate(
                            artifact.model_dump(exclude={"extracted_text", "inspection_version"})
                        ),
                    ),
                )
                if modify:
                    delivery = modify(delivery)
                return SimpleNamespace(
                    state=SimpleNamespace(lifecycle="delivery_ready"), delivery=delivery
                )
            finally:
                unregister()
                if stopped:
                    stopped.set()

        return SimpleNamespace(run=run)

    return build


async def start(h, *, req=None, key="request-key", snapshot=None, primary=None, mode="employee"):
    return await h.service.start(
        h.actor,
        req or h.req,
        mode=mode,
        idempotency_key=key,
        input_snapshot=snapshot or {"message": "original", "sources": ["message-1"]},
        primary_factory=primary or factory(h),
    )


@pytest.mark.anyio
async def test_verified_workbook_summary_survives_history_reload(harness):
    from app.domain.skill_runtime.workbook import OfficeWorkbookSummaryV1
    from app.infrastructure.persistence.sqlite_managed_skill_store import SqliteManagedSkillStore

    h = harness
    summary = OfficeWorkbookSummaryV1(
        input_rows=7, output_rows=3, matched_count=2, changed_count=2, unresolved_count=1
    )
    queued = await start(
        h,
        primary=factory(
            h,
            modify=lambda value: value.model_copy(
                update={"workbook_summary": summary, "verification": "verified_workbook_operations"}
            ),
        ),
    )
    completed = await h.service.wait(queued.run_id)
    assert completed.status == "succeeded"
    reopened = SqliteManagedSkillStore(h.store._sessions)
    assert reopened.get_run(queued.run_id).workbook_summary == summary


@pytest.mark.anyio
@pytest.mark.parametrize(
    "reason,state_reason,status,public_code",
    [
        (
            "OFFICE_MODEL_CALL_BUDGET_EXCEEDED",
            "OFFICE_MODEL_CALL_BUDGET_EXCEEDED",
            "failed",
            "skill_run_budget_exceeded",
        ),
        ("TOOL_TIMEOUT", "TOOL_TIMEOUT", "timed_out", "skill_run_timeout"),
        (
            "OFFICE_MODEL_PROVIDER_TIMEOUT",
            "OFFICE_MODEL_PROVIDER_TIMEOUT",
            "timed_out",
            "skill_run_timeout",
        ),
        (
            "OFFICE_MEETING_REVIEW_REQUIRED",
            "OFFICE_MEETING_REVIEW_REQUIRED",
            "failed",
            "skill_meeting_review_required",
        ),
        ("OFFICE_FACT_NOT_VERIFIABLE", "TOOL_EXECUTION_FAILED", "failed", "skill_primary_refused"),
    ],
)
async def test_actual_primary_failure_reason_is_safely_persisted(
    harness, reason, state_reason, status, public_code
):
    from app.application.orchestration.office_skill_primary import (
        OfficeSkillError,
        OfficeSkillPrimary,
    )

    class FailingExecutor:
        async def execute(self, invocation, *, binding, cancellation):
            if reason == "TOOL_TIMEOUT":
                raise TimeoutError("private provider timeout must not be exposed")
            raise OfficeSkillError(reason)

    observed = []

    class ObservedPrimary(OfficeSkillPrimary):
        async def run(self, *args, **kwargs):
            result = await super().run(*args, **kwargs)
            observed.append(result)
            return result

    h = harness
    queued = await start(
        h,
        primary=lambda _: ObservedPrimary(
            FailingExecutor(),
            require_access=lambda *_: None,
            enabled=lambda: True,
        ),
    )
    completed = await h.service.wait(queued.run_id)
    assert observed[0].delivery is None
    assert state_reason in observed[0].state.reason_codes
    if reason != "TOOL_TIMEOUT":
        assert state_reason in {error.code for error in observed[0].state.safe_errors}
    assert completed.status == status and completed.error_code == public_code
    assert not completed.artifacts
    assert h.store.get_run(completed.run_id).error_code == public_code


@pytest.mark.anyio
async def test_success_is_persisted_scoped_and_download_rechecks_sources(harness):
    h = harness
    queued = await start(h)
    assert queued.status == "queued"
    completed = await h.service.wait(queued.run_id)
    assert completed.status == "succeeded"
    assert [event.status for event in completed.events] == [
        "queued",
        "running",
        "verifying",
        "succeeded",
    ]
    item = completed.artifacts[0]
    metadata, content = h.service.download(
        h.actor, completed.run_id, h.req.session_id, item.artifact_id
    )
    assert metadata.filename == "result.docx" and len(content) == item.size_bytes
    assert h.guards["calls"][-1][1] == {"message": "original", "sources": ["message-1"]}
    for current, session in [(h.actors["other"], h.req.session_id), (h.actor, "wrong-session")]:
        with pytest.raises(ManagedSkillError, match="skill_run_not_found"):
            h.service.download(current, completed.run_id, session, item.artifact_id)
    with pytest.raises(ManagedSkillError, match="skill_artifact_not_available"):
        h.service.download(h.actor, completed.run_id, h.req.session_id, "unknown")
    h.guards["allowed"] = False
    with pytest.raises(ManagedSkillError, match="source_access_revoked"):
        h.service.download(h.actor, completed.run_id, h.req.session_id, item.artifact_id)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "formula,allowed", [("=SUM(1,2)", True), ('=WEBSERVICE("https://example.invalid")', False)]
)
async def test_historical_workbook_download_rechecks_actual_formula_bytes(
    harness, monkeypatch, formula, allowed
):
    from openpyxl import Workbook
    from app.domain.skill_runtime.office import OFFICE_MEDIA_TYPES, OfficeArtifactCandidateV1

    h = harness
    workbook, content = Workbook(), BytesIO()
    workbook.active["A1"] = h.req.invocation.sources[0].text
    workbook.active["B1"] = formula
    workbook.save(content)
    workbook.close()
    data = content.getvalue()

    def historical_stage(_data, _format, **scope):
        # Simulate a persisted pre-fix artifact; bypass only historical staging.
        blob = h.artifacts._blobs.save_revision_blob(h.artifacts._scope(**scope), data)
        text = h.req.invocation.sources[0].text
        return OfficeArtifactCandidateV1(
            artifact_id=f"office-{blob.content_hash}",
            format="xlsx",
            media_type=OFFICE_MEDIA_TYPES["xlsx"],
            byte_size=len(data),
            sha256=blob.content_hash,
            extracted_text=text,
            extracted_text_sha256=sha256(text.encode()).hexdigest(),
        )

    monkeypatch.setattr(h.artifacts, "stage", historical_stage)
    queued = await start(h)
    completed = await h.service.wait(queued.run_id)
    assert completed.status == "succeeded"
    item = completed.artifacts[0]
    if allowed:
        assert (
            h.service.download(h.actor, completed.run_id, h.req.session_id, item.artifact_id)[1]
            == data
        )
    else:
        with pytest.raises(ManagedSkillError, match="office_formula_not_allowed"):
            h.service.download(h.actor, completed.run_id, h.req.session_id, item.artifact_id)


@pytest.mark.anyio
async def test_idempotency_ignores_new_transport_ids_but_binds_payload(harness):
    h = harness
    original = await start(h)
    req = h.req.model_copy(
        update={
            "request_ref": h.req.request_ref.model_copy(
                update={
                    "agent_run_id": "retry-run",
                    "trace_id": "retry-request",
                    "request_id": "retry-request",
                }
            )
        }
    )
    duplicate = await start(h, req=req, primary=lambda _: pytest.fail("duplicate executed"))
    assert duplicate.run_id == original.run_id
    with pytest.raises(ManagedSkillError, match="idempotency_conflict"):
        await start(h, req=req, snapshot={"message": "different"})
    assert (await h.service.wait(original.run_id)).status == "succeeded"


@pytest.mark.anyio
async def test_snapshot_is_immutable_and_fail_closed_before_execution(harness):
    h = harness
    snapshot = {"message": "original", "sources": ["message-1"]}
    queued = await start(h, snapshot=snapshot)
    snapshot["message"] = "changed"
    h.guards["allowed"] = False
    failed = await h.service.wait(queued.run_id)
    assert failed.status == "failed" and failed.error_code == "source_access_revoked"
    assert h.service._snapshot(failed)["message"] == "original"


@pytest.mark.anyio
async def test_cancel_waits_for_worker_cleanup_and_rejects_late_delivery(harness):
    h = harness
    started, release, cancelled, stopped = (asyncio.Event() for _ in range(4))
    queued = await start(
        h,
        primary=factory(h, started=started, release=release, cancelled=cancelled, stopped=stopped),
    )
    await asyncio.wait_for(started.wait(), 2)
    task = asyncio.create_task(
        h.catalog.cancel_owned(h.actor, queued.run_id, session_id=h.req.session_id)
    )
    await asyncio.wait_for(cancelled.wait(), 2)
    assert not task.done() and not stopped.is_set()
    assert h.store.get_run(queued.run_id).status == "cancelling"
    release.set()
    result = await asyncio.wait_for(task, 2)
    assert stopped.is_set() and result.status == "cancelled" and result.artifacts == ()


@pytest.mark.anyio
async def test_queued_cancel_never_constructs_primary(harness):
    h = harness
    queued = await start(h, primary=lambda _: pytest.fail("cancelled job executed"))
    await h.service.cancel(queued)
    assert (await h.service.wait(queued.run_id)).status == "cancelled"


@pytest.mark.anyio
async def test_timeout_stops_worker_before_terminal_status(harness):
    h = harness
    release, cancelled, stopped = (asyncio.Event() for _ in range(3))
    queued = await start(
        h,
        req=h.req.model_copy(update={"max_elapsed_ms": 100}),
        primary=factory(h, release=release, cancelled=cancelled, stopped=stopped),
    )
    await asyncio.wait_for(cancelled.wait(), 2)
    assert h.store.get_run(queued.run_id).status == "cancelling" and not stopped.is_set()
    release.set()
    result = await h.service.wait(queued.run_id)
    assert result.status == "timed_out" and stopped.is_set() and not result.artifacts


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["phase", "binding", "crash", "missing_blob"])
async def test_unverified_or_unbound_results_never_become_success(harness, failure, monkeypatch):
    h = harness
    if failure == "missing_blob":
        monkeypatch.setattr(
            h.artifacts, "read", lambda *a, **kw: (_ for _ in ()).throw(ValueError("missing"))
        )
    primary = factory(
        h,
        verifying=failure != "phase",
        crash=failure == "crash",
        modify=(lambda value: value.model_copy(update={"run_id": "wrong-run"}))
        if failure == "binding"
        else None,
    )
    queued = await start(h, primary=primary)
    result = await h.service.wait(queued.run_id)
    assert result.status == "failed" and not result.artifacts
    assert "secret" not in str(result.model_dump())


@pytest.mark.anyio
async def test_current_grant_rechecked_after_primary_and_download_read(harness, monkeypatch):
    h = harness
    queued = await start(h)
    result = await h.service.wait(queued.run_id)
    original = h.artifacts.read

    def revoke_during_read(*args, **kwargs):
        data = original(*args, **kwargs)
        h.catalog.replace_grants(
            h.actors["admin"], h.skill.skill_id, (), expected_revision=h.skill.revision
        )
        return data

    monkeypatch.setattr(h.artifacts, "read", revoke_during_read)
    with pytest.raises(ManagedSkillError, match="skill_not_available"):
        h.service.download(
            h.actor, result.run_id, h.req.session_id, result.artifacts[0].artifact_id
        )


@pytest.mark.anyio
async def test_revoke_while_running_denies_artifact_publication(harness):
    h = harness
    started, release = asyncio.Event(), asyncio.Event()
    queued = await start(h, primary=factory(h, started=started, release=release))
    await asyncio.wait_for(started.wait(), 2)
    h.catalog.replace_grants(
        h.actors["admin"], h.skill.skill_id, (), expected_revision=h.skill.revision
    )
    release.set()
    result = await h.service.wait(queued.run_id)
    assert result.status == "failed" and result.error_code == "skill_not_available"


@pytest.mark.anyio
async def test_recovery_requires_cleanup_before_reporting_failure(harness):
    h = harness
    orphan, _ = h.store.create_run(run_record(h.version.skill_pin, key="orphan"))
    with pytest.raises(ManagedSkillError, match="skill_cleanup_unavailable"):
        await h.service.recover_interrupted()
    assert h.store.get_run(orphan.run_id).status == "queued"
    cleaned = []

    async def cleanup(run):
        assert h.store.get_run(run.run_id).status == "queued"
        cleaned.append(run.run_id)

    h.service._cleanup_interrupted = cleanup
    assert await h.service.recover_interrupted() == 1
    assert cleaned == [orphan.run_id]
    assert h.store.get_run(orphan.run_id).error_code == "skill_worker_interrupted"


@pytest.mark.anyio
async def test_disabled_and_wrong_source_owner_do_not_admit_runs(harness):
    h = harness
    h.settings["enabled"] = False
    with pytest.raises(ManagedSkillError, match="managed_skills_disabled"):
        await start(h)
    h.settings["enabled"] = True
    h.actor = h.actors["other"]
    with pytest.raises(ManagedSkillError, match="skill_input_owner_mismatch"):
        await start(h)
    assert not h.store.list_runs(actor_id="other")


def test_catalog_refresh_preserves_request_credential_with_persisted_actor(harness):
    h = harness
    h.actors["user-1"] = replace(h.actor, credential_kind="persisted_actor")
    assert h.catalog.authorize(h.actor, h.version.skill_pin) == h.version
    assert h.catalog._actor(h.actor).credential_kind == "auth_session"
    with pytest.raises(ManagedSkillError, match="skill_session_required"):
        h.catalog.authorize(h.actors["user-1"], h.version.skill_pin)
    h.actors["user-1"] = replace(h.actor, actor_id="other")
    with pytest.raises(ManagedSkillError, match="skill_actor_unavailable"):
        h.catalog.authorize(h.actor, h.version.skill_pin)


def test_real_capability_resolver_refresh_is_accepted_without_fabricating_principal(harness):
    h = harness
    user = SimpleNamespace(
        user_id="user-1", username="user-1", status=UserStatus.ACTIVE, role=UserRole.ANALYST
    )
    identity = SimpleNamespace(get_user=lambda _: user, get_authorization_revision=lambda: 7)
    resolver = EffectiveCapabilityService(identity)
    h.catalog._resolve_actor = resolver.resolve_actor
    assert resolver.resolve_actor("user-1").credential_kind == "persisted_actor"
    assert h.catalog.authorize(h.actor, h.version.skill_pin) == h.version
    user.status = UserStatus.DISABLED
    with pytest.raises(ManagedSkillError, match="skill_actor_unavailable"):
        h.catalog.authorize(h.actor, h.version.skill_pin)


@pytest.mark.anyio
async def test_snapshot_permission_rechecked_after_artifact_read(harness, monkeypatch):
    h = harness
    run = await start(h)
    result = await h.service.wait(run.run_id)
    original = h.artifacts.read

    def revoke(*args, **kwargs):
        data = original(*args, **kwargs)
        h.guards["allowed"] = False
        return data

    monkeypatch.setattr(h.artifacts, "read", revoke)
    with pytest.raises(ManagedSkillError, match="source_access_revoked"):
        h.service.download(
            h.actor, result.run_id, h.req.session_id, result.artifacts[0].artifact_id
        )


@pytest.mark.anyio
async def test_parallel_runs_keep_input_and_artifact_scope(harness):
    h = harness
    first = await start(h, snapshot={"message": "first"})
    second_request = h.req.model_copy(
        update={
            "request_ref": h.req.request_ref.model_copy(update={"agent_run_id": "run-2"}),
            "session_id": "session-2",
            "invocation": h.req.invocation.model_copy(
                update={
                    "sources": tuple(
                        item.model_copy(
                            update={
                                "session_id": "session-2",
                                "text": "second session",
                                "text_sha256": sha256(b"second session").hexdigest(),
                                "content_sha256": sha256(b"second session").hexdigest(),
                            }
                        )
                        for item in h.req.invocation.sources
                    )
                }
            ),
        }
    )
    second = await start(h, req=second_request, snapshot={"message": "second"})
    a, b = await asyncio.gather(h.service.wait(first.run_id), h.service.wait(second.run_id))
    assert a.status == b.status == "succeeded"
    assert h.service._snapshot(a)["message"] == "first"
    assert h.service._snapshot(b)["message"] == "second"
    assert a.input_ref != b.input_ref
    with pytest.raises(ManagedSkillError, match="skill_artifact_not_available"):
        h.service.download(h.actor, a.run_id, a.session_id, b.artifacts[0].artifact_id)
    with pytest.raises(RevisionBlobStorageError, match="REVISION_BLOB"):
        h.artifacts.read(
            b.artifacts[0].artifact_id,
            expected_sha256=b.artifacts[0].sha256,
            workspace_id=b.workspace_id,
            actor_id=b.actor_id,
            run_id=a.run_id,
        )


@pytest.mark.anyio
async def test_trial_still_requires_manager_capability(harness):
    h = harness
    with pytest.raises(ManagedSkillError, match="skill_capability_denied"):
        await start(h, mode="trial")
    assert not h.store.list_runs(actor_id=h.actor.actor_id)


@pytest.mark.anyio
async def test_shutdown_signals_worker_and_joins_before_return(harness):
    h = harness
    started, release, cancelled = (asyncio.Event() for _ in range(3))
    run = await start(h, primary=factory(h, started=started, release=release, cancelled=cancelled))
    await asyncio.wait_for(started.wait(), 2)
    shutdown = asyncio.create_task(h.service.shutdown())
    await asyncio.wait_for(cancelled.wait(), 2)
    assert not shutdown.done() and h.store.get_run(run.run_id).status == "cancelling"
    release.set()
    await asyncio.wait_for(shutdown, 2)
    assert h.store.get_run(run.run_id).status == "cancelled"


@pytest.mark.anyio
@pytest.mark.parametrize("cancel", [False, True])
async def test_unconfirmed_process_cleanup_never_becomes_terminal(harness, cancel):
    h = harness
    started, release = asyncio.Event(), asyncio.Event()
    run = await start(
        h, primary=factory(h, started=started, release=release, cleanup_unconfirmed=True)
    )
    await asyncio.wait_for(started.wait(), 2)
    if cancel:
        cancellation = asyncio.create_task(
            h.catalog.cancel_owned(h.actor, run.run_id, session_id=h.req.session_id)
        )
        await asyncio.sleep(0)
    release.set()
    if cancel:
        await cancellation
    result = await h.service.wait(run.run_id)
    assert result.status == "cancelling" and result.error_code == "skill_cleanup_required"
    assert not result.artifacts
    with pytest.raises(ManagedSkillError, match="skill_shutdown_pending"):
        await h.service.shutdown()
