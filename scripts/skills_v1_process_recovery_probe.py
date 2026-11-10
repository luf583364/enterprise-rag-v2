"""Opt-in real-container restart control probe; never forwards a model request.

Reuses the real Agent probe's fresh synthetic trial setup, without publishing.
Only the dedicated child PID is terminated. A second process runs production
recovery before starting another trial. No live database writes or cloud calls.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

import skills_v1_real_agent_probe as helper

ROOT = helper.ROOT
REPORTS = ROOT / "docs/reports/skills-v1-synthetic"


def require(value, code):
    if not value:
        raise RuntimeError(code)


def write(path, value):
    temporary = path.with_suffix(".pending")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run_summary(run):
    value = run.model_dump(mode="json") if hasattr(run, "model_dump") else run
    return {key: value[key] for key in ("run_id", "status", "mode", "error_code")} | {
        "artifact_count": len(value["artifacts"]),
        "event_statuses": [event["status"] for event in value["events"]],
    }


def persisted(workspace, run_id):
    uri = (workspace / "application.db").as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as database:
        database.execute("PRAGMA query_only=ON")
        row = database.execute(
            "SELECT payload FROM managed_skill_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
    require(row is not None, "probe_persisted_run_missing")
    return run_summary(json.loads(row[0]))


def container(run_id):
    from app.infrastructure.office_dsh_executor import (
        _inspect_existing_container,
        container_name,
    )

    name = container_name(run_id)
    record = _inspect_existing_container(name, f"name=^/{name}$")
    if record is None:
        return {"name": name, "exists": False}
    require(
        record["Config"]["Labels"].get("enterprise-rag.office.run") == run_id,
        "probe_container_owner_mismatch",
    )
    return {
        "name": name,
        "exists": True,
        "running": record["State"]["Running"],
        "paused": record["State"]["Paused"],
        "network_mode": record["HostConfig"]["NetworkMode"],
        "image_id": record["Image"],
    }


def child(args):
    import httpx
    from app.application.skills.managed_skill_run_service import ManagedSkillRunService
    from app.infrastructure.llm.model_access_generator import PublishedModelGenerator
    from app.tests.test_office_skill_chat import rig

    output, workspace = args.output.resolve(), args.workspace.resolve()
    require(output.is_relative_to(REPORTS.resolve()), "probe_report_boundary")
    require(
        workspace.parent == (ROOT / "apps/api").resolve()
        and workspace.name.startswith(".oa-recovery-"),
        "probe_workspace_boundary",
    )
    state = {"pid": os.getpid(), "mode": args.child, "external_attempts_blocked": 0}
    old_start = ManagedSkillRunService.start
    fixture = rig.__wrapped__
    if args.child == "recover":
        rig.__wrapped__ = lambda path, patch, **_: fixture(
            path, patch, reuse_synthetic=True
        )
    helper.mkdtemp = lambda **_: str(workspace)

    def deny_http(*_, **__):
        state["external_attempts_blocked"] += 1
        raise RuntimeError("probe_network_forwarding_disabled")

    old_connect = socket.socket.connect

    def guarded_connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in {
            "127.0.0.1",
            "::1",
            "localhost",
        }:
            return deny_http()
        return old_connect(sock, address)

    httpx.Client.send = deny_http
    httpx.AsyncClient.send = deny_http
    socket.socket.connect = guarded_connect

    async def observed_start(service, actor, request, **kwargs):
        if args.child == "recover":
            interrupted = read(output / "first-boundary.json")["run"]["run_id"]
            require(not service._live, "probe_recovery_service_not_fresh")
            state["before_recovery"] = run_summary(service.store.get_run(interrupted))
            state["container_before_recovery"] = container(interrupted)
            if args.freeze_worker_before_crash:
                require(
                    state["container_before_recovery"].get("paused") is True,
                    "probe_frozen_orphan_not_present",
                )
            require(
                state["before_recovery"]["status"] == "running", "probe_not_interrupted"
            )
            state["recovered_count"] = await service.recover_interrupted()
            recovered = service.store.get_run(interrupted)
            state["recovered_run"] = run_summary(recovered)
            state["recovered_container"] = container(interrupted)
            require(
                state["recovered_count"] == 1
                and recovered.status == "failed"
                and recovered.error_code == "skill_worker_interrupted"
                and not recovered.artifacts
                and not state["recovered_container"]["exists"],
                "probe_recovery_contract_failed",
            )
            try:
                service.download(
                    actor, interrupted, recovered.session_id, "synthetic-missing"
                )
            except Exception as exc:
                state["download_denial"] = {
                    "code": getattr(exc, "code", None),
                    "status_code": getattr(exc, "status_code", None),
                }
            require(
                state.get("download_denial")
                == {"code": "skill_artifact_not_available", "status_code": 404},
                "probe_interrupted_artifact_downloadable",
            )
            state["second_recovery_count"] = await service.recover_interrupted()
            require(
                state["second_recovery_count"] == 0, "probe_recovery_not_idempotent"
            )
            write(output / "recovered.json", state)
        run = await old_start(service, actor, request, **kwargs)
        state["admitted_run"] = run_summary(run)
        state["service"] = service
        write(
            output / (args.child + "-admission.json"),
            {
                "pid": os.getpid(),
                "run": run_summary(run),
            },
        )
        return run

    def stop_at_model_boundary(_generator, _request, *, timeout, usage_sink=None):
        service = state["service"]
        run = service.store.get_run(state["admitted_run"]["run_id"])
        observed = container(run.run_id)
        require(run.status == "running", "probe_boundary_not_running")
        require(
            observed["exists"]
            and observed["running"]
            and observed["network_mode"] == "none",
            "probe_boundary_container_missing",
        )
        require(
            state["external_attempts_blocked"] == 0, "probe_unexpected_external_attempt"
        )
        write(
            output
            / (
                "first-boundary.json" if args.child == "first" else "next-boundary.json"
            ),
            {
                "pid": os.getpid(),
                "run": run_summary(run),
                "container": observed,
                "actual_sdk_model_request_received": True,
                "provider_calls": 0,
                "forwarding_method_replaced_before_helper_setup": True,
                "external_attempts_blocked": state["external_attempts_blocked"],
            },
        )
        if args.child == "first":
            threading.Event().wait(180)
            raise RuntimeError("probe_parent_did_not_terminate")
        # Re-admission is proven by an actual second container/model boundary.
        # No fabricated model response or successful document is returned.
        raise RuntimeError("probe_restarted_admission_boundary")

    ManagedSkillRunService.start = observed_start
    PublishedModelGenerator.complete_tool_turn = stop_at_model_boundary
    settings = helper.Settings().model_copy(update={"office_agent_image": args.image})
    models, snapshot, model, model_engine = helper.retained_models(settings)
    try:
        try:
            asyncio.run(
                helper.execute(
                    settings,
                    models,
                    snapshot,
                    model,
                    workspace / (args.child + "-helper-output"),
                )
            )
        except BaseException as exc:
            if args.child != "recover" or not (output / "next-boundary.json").exists():
                raise
            require(
                helper.safe_error(exc) == "probe_trial_not_succeeded",
                "probe_unexpected_trial_error",
            )
        require(args.child == "recover", "probe_first_process_not_terminated")
        next_run = persisted(workspace, state["admitted_run"]["run_id"])
        require(
            next_run["status"] == "failed" and next_run["artifact_count"] == 0,
            "probe_restarted_trial_not_closed",
        )
        require(
            not container(next_run["run_id"])["exists"],
            "probe_restarted_container_retained",
        )
        write(
            output / "recovery-process.json",
            {key: value for key, value in state.items() if key != "service"}
            | {"new_run_terminal": next_run, "provider_calls": 0},
        )
    finally:
        model_engine.dispose()


def parent(args):
    from app.infrastructure.office_dsh_executor import _docker, remove_office_container

    require(
        re.fullmatch(r"sha256:[0-9a-f]{64}", args.image), "probe_exact_image_required"
    )
    output = args.output.resolve()
    require(output.is_relative_to(REPORTS.resolve()), "probe_report_boundary")
    output.mkdir(parents=True, exist_ok=False)
    workspace = Path(tempfile.mkdtemp(prefix=".oa-recovery-", dir=ROOT / "apps/api"))
    report = {
        "validation_kind": "actual_process_restart_recovery",
        "synthetic_only": True,
        "live_store_readonly": True,
        "validation_workspace": str(workspace),
        "image_id": args.image,
        "provider_calls": 0,
        "execution_succeeded": False,
        "started_at": datetime.now(UTC).isoformat(),
        "parent_pid": os.getpid(),
        "fault_injection": "paused_worker_then_host_crash"
        if args.freeze_worker_before_crash
        else "host_process_crash",
    }
    processes = []

    def spawn(mode):
        log = (workspace / (mode + ".log")).open("w", encoding="utf-8")
        try:
            # Windows venv python.exe is a redirector and can create a second
            # PID. Spawn the real interpreter so Popen owns the worker exactly;
            # load only the repository's existing venv packages, not a new env.
            bootstrap = (
                "import runpy,site,sys; "
                "site.addsitedir(sys.argv.pop(1)); "
                "sys.path.insert(0,sys.argv.pop(1)); "
                "sys.argv=sys.argv[1:]; "
                "runpy.run_path(sys.argv[0],run_name='__main__')"
            )
            process = subprocess.Popen(
                [
                    getattr(sys, "_base_executable", sys.executable),
                    "-c",
                    bootstrap,
                    str(ROOT / "apps/api/.venv/Lib/site-packages"),
                    str(ROOT / "scripts"),
                    str(Path(__file__).resolve()),
                    "--child",
                    mode,
                    "--workspace",
                    str(workspace),
                    "--output",
                    str(output),
                    "--image",
                    args.image,
                    *(
                        ["--freeze-worker-before-crash"]
                        if args.freeze_worker_before_crash
                        else []
                    ),
                ],
                cwd=ROOT / "apps/api",
                stdout=log,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        finally:
            log.close()
        processes.append(process)
        return process

    try:
        initial = spawn("first")
        deadline = time.monotonic() + 150
        marker = output / "first-boundary.json"
        while not marker.exists():
            require(initial.poll() is None, "probe_first_child_exited_before_boundary")
            require(time.monotonic() < deadline, "probe_first_boundary_timeout")
            time.sleep(0.2)
        boundary = read(marker)
        require(boundary["pid"] == initial.pid, "probe_child_pid_mismatch")
        report["first_boundary"] = boundary
        run_id = boundary["run"]["run_id"]
        if args.freeze_worker_before_crash:
            owned = container(run_id)
            require(
                owned["exists"] and owned["running"],
                "probe_worker_not_available_to_freeze",
            )
            _docker(["container", "pause", owned["name"]])
            report["frozen_worker"] = container(run_id)
            require(report["frozen_worker"]["paused"], "probe_worker_freeze_failed")
        initial.terminate()  # Only the Popen-owned child, never a service/PID search.
        initial.wait(timeout=15)
        report["terminated_child_pid"] = initial.pid
        report["terminated_child_returncode"] = initial.returncode
        report["after_process_death"] = {
            "run": persisted(workspace, run_id),
            "container": container(run_id),
        }
        require(
            report["after_process_death"]["run"]["status"] == "running",
            "probe_no_persisted_interrupted_task",
        )
        require(
            report["after_process_death"]["container"]["exists"],
            "probe_container_exited_with_process",
        )
        restarted = spawn("recover")
        restarted.wait(timeout=180)
        require(restarted.returncode == 0, "probe_recovery_process_failed")
        report["recovery_process_pid"] = restarted.pid
        report["recovery"] = read(output / "recovery-process.json")
        report["next_boundary"] = read(output / "next-boundary.json")
        report["persisted_after_reopen"] = persisted(workspace, run_id)
        require(
            report["persisted_after_reopen"]["error_code"]
            == "skill_worker_interrupted",
            "probe_recovered_status_not_persistent",
        )
        report["status"] = "control_verified"
    except BaseException as exc:
        report.update(status="blocked", error_code=helper.safe_error(exc))
        raise
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=15)
        cleanups = []
        for mode in ("first", "recover"):
            admission = output / (mode + "-admission.json")
            if admission.exists():
                run_id = read(admission)["run"]["run_id"]
                remove_office_container(run_id)
                cleanups.append(
                    {
                        "run_id": run_id,
                        "container_absent": not container(run_id)["exists"],
                    }
                )
        report["finally_cleanup"] = cleanups
        report["finished_at"] = datetime.now(UTC).isoformat()
        write(output / "verification.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--child", choices=("first", "recover"))
    parser.add_argument(
        "--freeze-worker-before-crash",
        action="store_true",
        help="Pause only this trial container before terminating its host process",
    )
    parser.add_argument("--workspace", type=Path)
    args = parser.parse_args()
    try:
        require(args.execute or args.child, "probe_explicit_execution_required")
        if args.child:
            child(args)
        else:
            result = parent(args)
            print(
                json.dumps(
                    {
                        "status": result["status"],
                        "provider_calls": 0,
                        "evidence": str(args.output),
                    },
                    ensure_ascii=False,
                )
            )
        return 0
    except BaseException as exc:
        print(json.dumps({"status": "blocked", "error_code": helper.safe_error(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
