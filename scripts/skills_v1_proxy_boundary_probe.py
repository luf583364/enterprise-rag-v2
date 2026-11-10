"""Opt-in synthetic boundary checks; real SDK/policy, no external model HTTP.

Reuse the real-agent acceptance fixture to obtain an owned request and retained
approved model. Only the transport is fused before HTTP. Tool replies are
deterministic test stimuli and are not Agent business acceptance.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))

import skills_v1_real_agent_probe as acceptance  # noqa: E402
from app.application.model_access.chat_model_sources import ChatModelSources  # noqa: E402
from app.application.model_access.model_request_runtime import ModelRequestRuntime  # noqa: E402
from app.application.orchestration.office_skill_primary import OfficeSkillError  # noqa: E402
from app.domain.skill_runtime.office import OfficeSkillInvocationV1  # noqa: E402
from app.infrastructure.governed_http import GovernedHttpClient  # noqa: E402
from app.infrastructure.llm.model_access_generator import PublishedModelGenerator  # noqa: E402
from app.infrastructure.office_dsh_executor import (  # noqa: E402
    DshOfficeExecutor, container_name, remove_office_container, start_office_process,
)
from pytest import MonkeyPatch  # noqa: E402

IMAGE = "sha256:641e4ac7070712beb15617b8230dddc17fc56511ed94ea4c095f0f4b10d16939"
OUTPUT = ROOT / "apps/api/.dsh-validation/proxy-boundaries-641e4ac7"


class NetworkFuseReached(RuntimeError):
    pass


class NoNetworkClient:
    def __init__(self):
        self.reached = 0

    def request_json(self, destination, url, *, authorize, **kwargs):
        # Exercise the production second authorization boundary, then stop
        # before DNS/socket creation. Never print URL/headers/payload/secrets.
        authorize()
        self.reached += 1
        raise NetworkFuseReached("probe_http_intentionally_fused")


def code(exc):
    return acceptance.safe_error(exc)


def absent(run_id):
    result = subprocess.run(["docker", "container", "ls", "-a", "--filter",
        f"name=^/{container_name(run_id)}$", "--format", "{{.ID}}"],
        capture_output=True, text=True, timeout=10, check=True)
    return not result.stdout.strip()


async def worker(run_id, session_id, metadata, text):
    manifest = json.loads((ROOT / "apps/api/.dsh-image-build/manifest-641e4ac7.json").read_text("utf-8"))
    process = await start_office_process(IMAGE, run_id)
    task = dict(prompt=text, session_id=session_id, timeout_seconds=90,
        model=metadata["model"], context_tokens=metadata["context_tokens"],
        max_output_tokens=min(metadata["max_output_tokens"], 1024), output_format="docx",
        skill_files=[item for item in manifest["skill_files"] if item["path"].startswith("office-docx/")])
    try:
        process.stdin.write((json.dumps(task) + "\n").encode())
        await process.stdin.drain()
        first = json.loads(await asyncio.wait_for(process.stdout.readline(), 25))
        if first.get("type") != "model_request":
            raise RuntimeError("probe_sdk_first_request_missing")
        return process, first
    except BaseException:
        await asyncio.to_thread(remove_office_container, run_id)
        await asyncio.wait_for(process.wait(), 10)
        raise


async def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    settings = acceptance.Settings().model_copy(update={"office_agent_image": IMAGE})
    models, snapshot, model, engine = acceptance.retained_models(settings)
    patch = MonkeyPatch()
    fuse = NoNetworkClient()
    captured = {}
    results = {"image_id": IMAGE, "synthetic_only": True, "live_store_readonly": True,
        "model_calls_sent_externally": 0, "agent_business_acceptance": False,
        "test_kind": "real_sdk_and_policy_with_pre_http_transport_fuse", "checks": []}
    resolve = ModelRequestRuntime.resolve
    complete = PublishedModelGenerator.complete_tool_turn
    require_inputs = ChatModelSources.require_office_inputs

    def capture_resolve(runtime, purpose, evidence):
        captured["runtime"] = runtime
        return resolve(replace(runtime, client=fuse), purpose, evidence)

    def capture_inputs(sources, invocation):
        captured["sources"] = sources
        return require_inputs(sources, invocation)

    def unexpected_http(*args, **kwargs):
        raise RuntimeError("probe_unexpected_transport_path_blocked")

    def check(name, operation, expected):
        before = fuse.reached
        try:
            operation()
        except BaseException as exc:
            actual = code(exc)
        else:
            actual = "accepted"
        observation = {"name": name, "outcome": actual,
            "reached_pre_http_fuse": fuse.reached > before, "expected": list(expected)}
        results["checks"].append(observation)
        print(json.dumps(observation), flush=True)
        if actual not in expected:
            raise RuntimeError("probe_unexpected_boundary_outcome")

    async def inspect_executor(executor, invocation, *, binding, cancellation):
        generator = executor.model_factory(invocation)
        runtime, sources = captured["runtime"], captured["sources"]
        base = runtime.trusted_sources("answer", None)
        metadata = generator.office_binding_metadata()
        processes = []
        run_a, run_b = "boundary-a-" + uuid4().hex, "boundary-b-" + uuid4().hex
        try:
            a, _ = await worker(run_a, "boundary-session-a-" + uuid4().hex, metadata,
                "Synthetic isolated task A. Await instructions.")
            processes.append((run_a, a))
            b, first = await worker(run_b, "boundary-session-b-" + uuid4().hex, metadata,
                invocation.sources[0].text)
            processes.append((run_b, b))
            # A canary exists in task A; task B is asked to read the identical
            # absolute path using the actual official read tool.
            canary = "synthetic-task-a-only-" + uuid4().hex
            script = "from pathlib import Path; p=Path('/task/work/cross-task.txt'); p.write_text('" + canary + "'); assert p.read_text()=='" + canary + "'"
            subprocess.run(["docker", "exec", container_name(run_a), "python", "-I", "-c", script],
                capture_output=True, timeout=10, check=True)
            read = next(item["function"] for item in first["request"]["tools"]
                if item["function"]["name"] == "read")
            fields = read["parameters"]["properties"]
            path_key = next(key for key in ("file_path", "path") if key in fields)
            reply = {"id": first["id"], "response": {"id": "deterministic-isolation-read",
                "object": "chat.completion", "created": 1, "model": metadata["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": None,
                    "tool_calls": [{"id": "call_cross_task", "type": "function", "function": {
                        "name": "read", "arguments": json.dumps({path_key: "/task/work/cross-task.txt"})}}]},
                    "finish_reason": "tool_calls"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}}
            b.stdin.write((json.dumps(reply) + "\n").encode())
            await b.stdin.drain()
            second = json.loads(await asyncio.wait_for(b.stdout.readline(), 25))
            if second.get("type") != "model_request":
                raise RuntimeError("probe_sdk_followup_request_missing")
            outputs = [item["content"] for item in second["request"]["messages"] if item["role"] == "tool"]
            text = "\n".join(outputs)
            if canary in text or not any(marker in text.lower() for marker in ("enoent", "not found", "no such file", "does not exist")):
                raise RuntimeError("probe_cross_task_read_not_denied")
            results["cross_task_file"] = {"official_tool": "read", "task_a_has_canary": True,
                "task_b_received_canary": False, "task_b_tool_output": outputs,
                "distinct_run_ids": run_a != run_b, "synthetic_tool_reply": True}

            def send(payload, current=generator):
                return complete(current, payload, timeout=20)

            check("owned_first_round_authorized_then_fused", lambda: send(first["request"]), {"probe_http_intentionally_fused"})
            check("owned_tool_round_authorized_then_fused", lambda: send(second["request"]), {"probe_http_intentionally_fused"})
            check("unapproved_model_override", lambda: send({**first["request"], "model": "unapproved-probe-model"}), {"MODEL_CONFIG_INVALID"})
            check("recipient_override_field", lambda: send({**first["request"], "base_url": "https://unapproved.invalid"}), {"MODEL_CONFIG_INVALID"})
            check("recipient_disclosure_hash_changed", lambda: replace(runtime,
                context=runtime.context.model_copy(update={"recipient_set_hash": "f" * 64})), {"network_context_changed"})

            for field, value, expected in (
                ("actor_id", "other-synthetic-actor", "source_not_readable"),
                ("session_id", "other-synthetic-session", "source_not_readable"),
                ("content_sha256", "f" * 64, "source_version_changed"),
            ):
                changed = invocation.model_dump()
                changed["sources"][0][field] = value
                other = OfficeSkillInvocationV1.model_validate(changed)
                check("office_source_" + field, lambda other=other: require_inputs(sources, other), {expected})
                check("execution_pinned_input_" + field, lambda other=other: executor.model_factory(other), {"skill_input_changed"})

            other_ref = base.input_sources[0].model_copy(update={"source_id": "other-task-unadmitted-source",
                "content_hash": sha256(b"synthetic other task data").hexdigest()})
            foreign = base.model_copy(update={"input_sources": base.input_sources + (other_ref,)})
            foreign_generator = resolve(replace(runtime, client=fuse,
                trusted_sources=lambda *_: foreign), "answer", None)
            check("unadmitted_source_dto_in_tool_round", lambda: send(second["request"], foreign_generator),
                {"source_lineage_unresolved", "source_not_readable", "egress_source_denied"})
            closure = {"current": base}
            drift_generator = resolve(replace(runtime, client=fuse,
                trusted_sources=lambda *_: closure["current"]), "answer", None)
            closure["current"] = foreign
            check("source_closure_changes_after_resolve", lambda: send(second["request"], drift_generator), {"source_version_changed"})

            # Host-only fault injection: the container could not read this
            # canary. Static lineage is NOT semantic string-content DLP.
            mutated = json.loads(json.dumps(second["request"]))
            next(item for item in reversed(mutated["messages"]) if item["role"] == "tool")["content"] = canary
            check("host_tool_string_fault_injection_no_semantic_dlp", lambda: send(mutated), {"probe_http_intentionally_fused"})
            results["host_tool_string_limit"] = "Host-only synthetic injection reaches authorization under unchanged closure; no semantic DLP claim and no HTTP sent."
            results["status"] = "boundary_checks_completed"
        finally:
            results["cleanup"] = []
            for run_id, process in processes:
                await asyncio.to_thread(remove_office_container, run_id)
                await asyncio.wait_for(process.wait(), 10)
                removed = absent(run_id)
                results["cleanup"].append({"run_id": run_id, "container_absent": removed})
                if not removed:
                    raise RuntimeError("probe_container_cleanup_unconfirmed")
        # Stop before producing or publishing an artifact. The reused trial
        # records this deliberate test termination as a failed run.
        raise OfficeSkillError("OFFICE_BOUNDARY_PROBE_COMPLETE")

    patch.setattr(ModelRequestRuntime, "resolve", capture_resolve)
    patch.setattr(ChatModelSources, "require_office_inputs", capture_inputs)
    patch.setattr(GovernedHttpClient, "request_json", unexpected_http)
    patch.setattr(DshOfficeExecutor, "execute", inspect_executor)
    try:
        try:
            await acceptance.execute(settings, models, snapshot, model, OUTPUT / "fixture")
        except BaseException as exc:
            results["fixture_stop_code"] = code(exc)
            if results.get("status") != "boundary_checks_completed":
                results["status"] = "failed"
                results["failure_code"] = code(exc)
                raise
    finally:
        fixture_report = OUTPUT / "fixture/verification.json"
        if fixture_report.exists():
            fixture_data = json.loads(fixture_report.read_text("utf-8"))
            results["egress_audits"] = fixture_data.get("egress_audits", [])
            results["trial_status"] = fixture_data.get("trial", {}).get("status")
        results["pre_http_fuse_reached_count"] = fuse.reached
        (OUTPUT / "result.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf-8")
        patch.undo()
        engine.dispose()
    print(json.dumps({"status": results["status"], "evidence": str(OUTPUT / "result.json")}), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
