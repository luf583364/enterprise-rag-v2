"""Opt-in synthetic Office Agent acceptance using the retained approved publication.

Default is read-only preflight. --execute calls the published GLM 5.1 through
the real ModelRequestRuntime/NetworkPolicyService. All identity, session,
grant, task and audit writes use a fresh validation SQLite database. The live
model store is opened with SQLite mode=ro and PRAGMA query_only; credentials
stay in the existing host-side encrypted-store/SecretProvider path.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
import json
import re
from pathlib import Path
import sqlite3
import sys
import time
import traceback
from tempfile import mkdtemp
from threading import local
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import create_engine, event, select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from app.application.model_access_runtime import ModelAccessRuntime  # noqa: E402
from app.core.app_config import get_app_config  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.infrastructure.model_access_secrets import ModelAccessCipher  # noqa: E402
from app.infrastructure.persistence.db import make_session_factory  # noqa: E402
from app.infrastructure.persistence.sqlite_model_access_store import (  # noqa: E402
    ModelAccessScope, SQLiteModelAccessStore,
)


def retained_models(settings):
    url = make_url(settings.database_url)
    if url.drivername != "sqlite" or not url.database or url.database == ":memory:":
        raise RuntimeError("probe_requires_existing_sqlite_publication")
    path = Path(url.database).resolve(strict=True)
    uri = path.as_uri() + "?mode=ro"
    engine = create_engine("sqlite://", creator=lambda: sqlite3.connect(uri, uri=True, check_same_thread=False))

    @event.listens_for(engine, "connect")
    def readonly(connection, _):
        connection.execute("PRAGMA query_only=ON")

    store = SQLiteModelAccessStore(make_session_factory(engine), ModelAccessCipher(
        settings.model_access_encryption_key.get_secret_value(),
        settings.model_access_encryption_key_id,
    ))
    profile = str(get_app_config().analytics.get("source_profile") or "smoke")
    scope = ModelAccessScope(settings.canonical_organization_id, profile)
    models = ModelAccessRuntime(store, scope, settings.model_access_destinations)
    snapshot = models.freeze()
    choices = []
    for item in snapshot.release.models:
        if item.model_id.lower() in {"glm-5.1", "glm5.1"}:
            try:
                connection, model, _ = snapshot.model_binding("answer", "cloud", item.model_entry_id)
                models.destination(connection)
            except Exception:
                continue
            if connection.adapter_id == "glm":
                choices.append(model)
    if len(choices) != 1 or choices[0].capabilities.tool_calls is not True:
        engine.dispose()
        raise RuntimeError("probe_approved_glm51_tool_binding_unavailable")
    return models, snapshot, choices[0], engine


def safe_preflight(settings, snapshot, model):
    return {
        "synthetic_only": True,
        "live_store_readonly": True,
        "model_release_id": snapshot.release.release_id,
        "activation_revision": snapshot.activation_revision,
        "model_id": model.model_id,
        "tool_calls": model.capabilities.tool_calls,
        "office_image": settings.office_agent_image,
        "flags": {name: getattr(settings.flags, name) for name in (
            "managed_skills_v1", "office_skill_execution_v1", "network_modes_v1",
            "model_access_v1", "server_session_memory", "shared_context_tool",
            "conversation_memory_actions", "conversation_model_selection",
        )},
    }


def safe_error(exc):
    code = getattr(exc, "code", None)
    if code is None and exc.args and isinstance(exc.args[0], str):
        value = exc.args[0]
        if value.startswith(("probe_", "MODEL_", "OFFICE_")) and len(value) < 128 and value.replace("_", "").isalnum():
            code = value
    return code or type(exc).__name__


def resume_evidence(path, settings, snapshot, kind):
    evidence = path.resolve(strict=True)
    if not evidence.is_relative_to((ROOT / "docs/reports/skills-v1-synthetic").resolve()):
        raise RuntimeError("probe_resume_evidence_outside_synthetic_reports")
    report = json.loads(evidence.read_text(encoding="utf-8"))
    workspace = Path(report["validation_workspace"]).resolve(strict=True)
    database = (workspace / "application.db").resolve(strict=True)
    live_database = Path(make_url(settings.database_url).database).resolve(strict=True)
    if (report.get("synthetic_only") is not True or report.get("live_store_readonly") is not True
            or workspace.parent != (ROOT / "apps/api").resolve() or not workspace.name.startswith(".oa-")
            or database.parent != workspace or database == live_database
            or report.get("kind") != kind or report.get("trial", {}).get("status") != "succeeded"
            or report.get("model_release_id") != snapshot.release.release_id
            or report.get("activation_revision") != snapshot.activation_revision):
        raise RuntimeError("probe_resume_evidence_invalid")
    report["validation_workspace"] = str(workspace)
    report["evidence_path"] = str(evidence)
    return report


async def execute(settings, models, snapshot, model, output, *, prepare_only=False,
                  output_format="docx", kind="meeting_minutes", resume=None, restore_synthetic_grant=False,
                  downloads_only=False, revoke_before_first_model=False, cancel_after_start=False):
    # Reuse the existing real identity/store/formal-issuer fixture, then replace
    # ONLY its explicitly fake Agent/model leaves with production components.
    from pytest import MonkeyPatch
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import managed_skills as api, office_trial_runtime
    from app.application import managed_skill_setup as setup
    from app.application.model_purpose_requirements import required_model_publication_purposes
    from app.application.knowledge_scope_registry_provider import StaticScopeRegistryProvider
    from app.application.network_policy_service import NetworkPolicyService
    from app.application.network_policy_service import NetworkPolicyError
    from app.application.runtime_snapshot_provider import RuntimeSnapshotProvider
    from app.application.office_skill_primary import OfficeSkillPrimary
    from app.core.app_config import AppConfig
    from app.domain.network_policy.contracts import NetworkPreferenceV1
    from app.domain.context.session_store import SessionNotFound
    from app.infrastructure.office_dsh_executor import DshOfficeExecutor, DshOfficeRuntime
    from app.infrastructure.llm.model_access_generator import PublishedModelGenerator
    from app.infrastructure import governed_http
    from app.infrastructure.persistence.sqlite_knowledge_base_version_store import SqliteKnowledgeBaseVersionStore
    from app.infrastructure.persistence.sqlite_chat_attachment_catalog import SqliteChatAttachmentCatalog
    from app.infrastructure.storage.catalog_chat_attachment_store import CatalogChatAttachmentStore
    from app.application.temporary_attachment_scope_resolver import TemporaryAttachmentScopeResolver
    from app.infrastructure.persistence.sqlite_network_policy_store import SQLiteNetworkPolicyStore
    from app.infrastructure.persistence.tables import ModelAccessWorkspaceRow, NetworkPolicyAuditRow
    from app.schemas.chat import ChatRequest, OfficeSkillSelectionV1
    from app.domain.skill_runtime.manifest import SkillPinV1
    from app.tests.test_office_skill_chat import rig as fixture, actor, start_context

    if not all(safe_preflight(settings, snapshot, model)["flags"].values()):
        raise RuntimeError("probe_required_runtime_flags_disabled")
    output.mkdir(parents=True, exist_ok=True)
    workspace = Path(resume["validation_workspace"]) if resume else Path(mkdtemp(prefix=".oa-", dir=ROOT / "apps" / "api"))
    patch = MonkeyPatch()
    fixture_generator = fixture.__wrapped__(workspace, patch, reuse_synthetic=resume is not None)
    rig = next(fixture_generator)
    with rig.container.state_sessions() as db:
        previous_audit_ids = set(db.scalars(select(NetworkPolicyAuditRow.event_id)).all())
    report = safe_preflight(settings, snapshot, model)
    report.update(started_at=datetime.now(UTC).isoformat(), validation_workspace=str(workspace),
                  phase="setup", kind=kind, output_format=output_format)
    report["model_turns"] = []
    original_turn = PublishedModelGenerator.complete_tool_turn
    tool_failure_counts = {}
    seen_tool_results = set()
    active_turn = local()

    def observe_forward(original):
        def forward(connection, *args, **kwargs):
            observation = getattr(active_turn, "observation", None)
            if observation is not None:
                observation["invoked_provider"] = True
                observation["forward_started_at"] = datetime.now(UTC).isoformat()
            return original(connection, *args, **kwargs)
        return forward

    # HTTPS inherits this method; observe each outbound request exactly once.
    patch.setattr(governed_http._PinnedHTTPConnection, "request",
                  observe_forward(governed_http._PinnedHTTPConnection.request))

    def measured_turn(generator, request, *, timeout, usage_sink=None):
        started = time.monotonic()
        observation = {"phase": report["phase"], "status": "started", "invoked_provider": False,
            "started_at": datetime.now(UTC).isoformat()}
        recent_tools = []
        for item in request.messages:
            key = (report["phase"], item.tool_call_id)
            if item.role == "tool" and key not in seen_tool_results:
                seen_tool_results.add(key)
                recent_tools.append(item.content or "")
        tool_text = "\n".join(recent_tools)
        public_error_names = ("ModuleNotFoundError", "ImportError", "FileNotFoundError",
            "PermissionError", "SyntaxError", "TypeError", "ValueError", "AttributeError",
            "RuntimeError", "AssertionError", "KeyError", "NameError", "IndexError",
            "ReferenceError", "ERR_MODULE_NOT_FOUND")
        markers = [name for name in public_error_names if name in tool_text]
        markers += [name for name in ("permission denied", "command not found", "operation not permitted")
            if name in tool_text.lower()]
        if markers:
            observation["tool_error_types"] = markers
        exit_codes = re.findall(r"(?:exit_code|exit code|returncode)[\"'\s:=]*(-?\d{1,3})", tool_text, re.IGNORECASE)
        if exit_codes:
            observation["tool_exit_codes"] = [int(value) for value in exit_codes]
        details = {}
        for category, pattern in (
            ("missing_modules", r"No module named ['\"]([A-Za-z0-9_.-]{1,80})['\"]"),
            ("missing_attributes", r"has no attribute ['\"]([A-Za-z0-9_]{1,80})['\"]"),
            ("unexpected_keywords", r"unexpected keyword argument ['\"]([A-Za-z0-9_]{1,80})['\"]"),
        ):
            matches = re.findall(pattern, tool_text)
            if matches:
                details[category] = sorted(set(matches))
        missing_commands = re.findall(r"(?:line \d+:\s*)?([A-Za-z0-9_.-]+): command not found", tool_text)
        public_commands = {"python", "python3", "node", "npm", "bash", "soffice", "libreoffice", "convert", "pandoc"}
        unavailable_commands = sorted(set(missing_commands) & public_commands)
        if unavailable_commands:
            details["missing_executables"] = unavailable_commands
        if details:
            observation["public_tool_error_details"] = details
        report["model_turns"].append(observation)
        usage = usage_sink if usage_sink is not None else {}
        previous_observation = getattr(active_turn, "observation", None)
        active_turn.observation = observation
        try:
            if markers:
                signature = (report["phase"], tuple(markers), json.dumps(details, sort_keys=True))
                tool_failure_counts[signature] = tool_failure_counts.get(signature, 0) + 1
                print(json.dumps({"event": "tool_diagnostic", "types": markers,
                    "public_details": details, "occurrences": tool_failure_counts[signature]},
                    ensure_ascii=False), flush=True)
                unavailable_dependency = bool(details.get("missing_modules") or details.get("missing_executables"))
                if unavailable_dependency and tool_failure_counts[signature] >= 2:
                    raise RuntimeError("probe_repeated_tool_failure")
            response = original_turn(generator, request, timeout=timeout, usage_sink=usage)
            observation.update(status="succeeded", usage={key: value for key, value in usage.items()
                if key in {"prompt_tokens", "completion_tokens", "total_tokens", "prompt_tokens_estimate"}})
            choice = response["choices"][0]
            observation["finish_reason"] = choice["finish_reason"]
            observation["tool_names"] = [call["function"]["name"]
                for call in choice["message"].get("tool_calls", ())]
            public_skill_names = {"office", "office-docx", "office-export-pdf", "office-pptx",
                "office-recalculate", "office-render", "office-xlsx"}
            loaded = []
            for call in choice["message"].get("tool_calls", ()):
                if call["function"]["name"] == "skill":
                    arguments = json.loads(call["function"]["arguments"])
                    loaded.extend(value for key, value in arguments.items()
                        if key in {"name", "skill_id"} and isinstance(value, str)
                        and value in public_skill_names)
            if loaded:
                observation["public_skills"] = loaded
            return response
        except BaseException as exc:
            # Both governed HTTP authorization checks precede connect/request.
            # A denied turn is not an actual provider invocation.
            if isinstance(exc, NetworkPolicyError):
                observation["invoked_provider"] = False
            observation.update(status="failed", error_code=safe_error(exc))
            from pydantic import ValidationError
            cause, seen = exc, set()
            while cause is not None and id(cause) not in seen:
                seen.add(id(cause))
                if isinstance(cause, ValidationError):
                    observation["validation_errors"] = [
                        {"loc": error["loc"], "type": error["type"]}
                        for error in cause.errors(include_url=False, include_input=False, include_context=False)
                    ]
                    break
                cause = cause.__cause__ or cause.__context__
            raise
        finally:
            active_turn.observation = previous_observation
            observation["elapsed_seconds"] = round(time.monotonic() - started, 3)
            observation["finished_at"] = datetime.now(UTC).isoformat()
            print(json.dumps({"event": "model_turn", "number": len(report["model_turns"]),
                **observation}, ensure_ascii=False), flush=True)

    patch.setattr(PublishedModelGenerator, "complete_tool_turn", measured_turn)
    report["primary_results"] = []
    original_primary = OfficeSkillPrimary.run

    async def observed_primary(primary, request, *, cancellation=None):
        result = await original_primary(primary, request, cancellation=cancellation)
        report["primary_results"].append({
            "run_id": request.request_ref.agent_run_id,
            "lifecycle": result.state.lifecycle,
            "reason_codes": list(result.state.reason_codes),
        })
        return result

    patch.setattr(OfficeSkillPrimary, "run", observed_primary)
    original_execute = DshOfficeExecutor.execute
    report["executor_failures"] = []
    report["executor_cleanup"] = []
    report["unverified_candidate_checks"] = []
    control_tasks = []

    async def observed_execute(executor, invocation, *, binding, cancellation):
        original_factory = executor.model_factory
        factory_calls = 0
        finished = asyncio.Event()
        def observed_cancel_signal():
            report.setdefault("running_api_cancellation", {})["signalled_at"] = datetime.now(UTC).isoformat()
        unregister_signal = cancellation.register_cancel_callback(observed_cancel_signal) if cancel_after_start else lambda: None

        async def cancel_started_task():
            import httpx
            until = time.monotonic() + 60
            while not executor._started:
                if finished.is_set() or time.monotonic() >= until:
                    raise RuntimeError("probe_cancel_worker_not_started")
                await asyncio.sleep(0.05)
            current = rig.catalog.store.get_run(binding.run_id)
            report["running_api_cancellation"] = {
                "worker_started": True, "run_id": current.run_id, "initial_status": current.status,
            }
            app = FastAPI()
            app.include_router(api.chat_router)
            app.dependency_overrides[api.get_container] = lambda: rig.container
            app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "employee")
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                    base_url="http://testserver") as client:
                report["running_api_cancellation"]["requested_at"] = datetime.now(UTC).isoformat()
                response = await client.post(f"/api/chat/managed-skills/runs/{current.run_id}/cancel",
                    params={"sessionId": current.session_id})
            report["running_api_cancellation"].update(http_status=response.status_code,
                response_status=response.json().get("status"), completed_at=datetime.now(UTC).isoformat())

        if cancel_after_start:
            control_tasks.append(asyncio.create_task(cancel_started_task()))

        def checked_factory(current_invocation):
            nonlocal factory_calls
            factory_calls += 1
            if factory_calls == 2:
                # The real worker has emitted its first model_request. Revoke
                # through the normal control plane, then let the real factory
                # recheck authorization; no provider response is fabricated.
                if not executor._started:
                    raise RuntimeError("probe_revocation_worker_not_started")
                skill = rig.catalog.store.get_skill(invocation.pin.skill_id)
                rig.catalog.replace_grants(actor(rig, "admin"), skill.skill_id, (),
                    expected_revision=skill.revision)
                report["running_grant_revocation"] = {
                    "worker_started": True, "factory_call": factory_calls,
                    "grant_revoked": True, "run_id": binding.run_id,
                }
            try:
                return original_factory(current_invocation)
            except BaseException as exc:
                if factory_calls == 2:
                    report["running_grant_revocation"]["factory_error_code"] = safe_error(exc)
                raise

        if revoke_before_first_model:
            executor.model_factory = checked_factory
        try:
            candidate = await original_execute(executor, invocation, binding=binding, cancellation=cancellation)
            sources = {source.source_id: source for source in invocation.sources}
            supports = []
            for block in candidate.blocks:
                values = block.policy_diff.before + block.policy_diff.after if block.policy_diff else block.supports
                for support in values:
                    source = sources.get(support.source_id)
                    prefix_matches = source is not None and support.locator.startswith(source.locator + "#line=")
                    suffix = support.locator[len(source.locator + "#line="):] if prefix_matches else ""
                    lines = source.text.splitlines() if source is not None else []
                    line_valid = suffix.isdecimal() and 1 <= int(suffix) <= len(lines)
                    supports.append({"block_kind": block.kind, "source_exists": source is not None,
                        "source_hash_matches": source is not None and support.source_text_sha256 == source.text_sha256,
                        "locator_prefix_matches": prefix_matches, "line_number_valid": line_valid,
                        "whole_line_quote_matches": bool(line_valid and
                            re.sub(r"\s+", "", support.quote) == re.sub(r"\s+", "", lines[int(suffix) - 1]))})
            report["unverified_candidate_checks"].append({"run_id": binding.run_id,
                "artifacts": [{"format": item.format, "bytes": item.byte_size} for item in candidate.artifacts],
                "support_checks": supports,
                "fact_checks": [{"fact_support_count": len(block.supports),
                    "fact_text_matches_quote": len(block.supports) == 1 and
                        re.sub(r"\s+", "", block.text) == re.sub(r"\s+", "", block.supports[0].quote)}
                    for block in candidate.blocks if block.kind == "fact"]})
            return candidate
        except BaseException as exc:
            report["executor_failures"].append({"run_id": binding.run_id, "code": safe_error(exc)})
            raise
        finally:
            finished.set()
            unregister_signal()
            executor.model_factory = original_factory
            try:
                executor.require_stopped()
            except BaseException as exc:
                report["executor_cleanup"].append({"run_id": binding.run_id,
                    "confirmed": False, "code": safe_error(exc)})
            else:
                report["executor_cleanup"].append({"run_id": binding.run_id, "confirmed": True})

    patch.setattr(DshOfficeExecutor, "execute", observed_execute)
    try:
        patch.setattr(setup, "DshOfficeRuntime", DshOfficeRuntime)
        patch.setattr("app.infrastructure.office_dsh_executor.DshOfficeExecutor", DshOfficeExecutor)
        isolated = settings.model_copy(update={
            "database_url": f"sqlite:///{(workspace / 'application.db').as_posix()}",
            "office_artifact_root": workspace / "office",
        })
        app_config = AppConfig(analytics={"source_profile": models.scope.data_profile_id})
        rig.settings = isolated
        rig.container.chat_attachment_catalog = SqliteChatAttachmentCatalog(rig.container.state_sessions)
        rig.attachments = CatalogChatAttachmentStore(
            rig.container.chat_attachment_catalog, workspace / "attachments"
        )
        rig.container.chat_attachment_store = rig.attachments
        rig.container.temporary_attachment_scope_resolver = TemporaryAttachmentScopeResolver(rig.attachments)
        rig.container.knowledge_base_version_store = SqliteKnowledgeBaseVersionStore(rig.container.state_sessions)
        rig.container.scope_registry_provider = StaticScopeRegistryProvider(rig.container.agent_run_registry)
        rig.container.runtime_snapshot_provider = RuntimeSnapshotProvider(
            release_id="office-synthetic-validation-v1", registry=rig.container.agent_run_registry,
            registry_provider=rig.container.scope_registry_provider, app_config=app_config,
        )
        patch.setattr(setup, "get_settings", lambda: isolated)
        setup.configure_managed_skills(rig.container, isolated, app_config)
        rig.catalog = rig.container.managed_skill_catalog_service
        rig.bridge = rig.container.office_skill_chat
        rig.runs = rig.container.managed_skill_run_service
        # The synthetic administrator's frozen admin role deliberately does not
        # include cloud use. Assign the existing viewer role in this isolated
        # database through the normal audited role store, never by faking caps.
        viewer = rig.identity.store.roles.get_role_by_key("viewer")
        if not actor(rig, "admin").has_capability("network.external_model.use"):
            rig.identity.store.roles.assign_role(
                user_id=rig.principals["admin"].user_id, role_id=viewer.role_id,
                valid_from=None, valid_until=None, expected_role_version=viewer.version,
                actor_user_id=rig.principals["admin"].user_id,
                reason="Synthetic validation: authorize approved external model use",
            )
        # This nonsecret mirror only satisfies the isolated session-CAS check.
        # All release/destination/secret reads continue using the live read-only store.
        with rig.container.state_sessions.begin() as db:
            mirrored = db.get(ModelAccessWorkspaceRow, (models.scope.workspace_id, models.scope.data_profile_id))
            if mirrored is None:
                db.add(ModelAccessWorkspaceRow(
                    workspace_id=models.scope.workspace_id, data_profile_id=models.scope.data_profile_id,
                    draft_revision=0, activation_revision=snapshot.activation_revision,
                    state_payload=models.store.get_state(models.scope), draft_payload=None,
                ))
            elif mirrored.activation_revision != snapshot.activation_revision:
                raise RuntimeError("probe_resume_model_publication_changed")

        def network_factory(_request=None, _settings=None, _container=None,
                            *, original_purpose_authorized=None):
            def original_scope(call, current):
                if original_purpose_authorized is None:
                    return False
                if (call.context.workspace_id != isolated.canonical_organization_id
                        or call.binding.purpose != "answer"):
                    return False
                try:
                    rig.bridge.sessions(current.actor_id).current_revision(call.context.conversation_session_id)
                except SessionNotFound:
                    return False
                return original_purpose_authorized(call, current)

            return NetworkPolicyService(
                SQLiteNetworkPolicyStore(rig.container.state_sessions), models,
                current_actor=rig.identity.authorization.resolve_actor,
                current_auth_session=rig.identity.store.get_session,
                source_authorizations=lambda _: (),  # Deny unless request runtime supplies real closure.
                original_purpose_authorized=original_scope,
                required_purposes=required_model_publication_purposes(isolated, app_config),
                network_modes_enabled=lambda: isolated.flags.network_modes_v1,
                model_access_enabled=lambda: isolated.flags.model_access_v1,
                conversation_model_selection_enabled=lambda: isolated.flags.conversation_model_selection,
            )

        patch.setattr(office_trial_runtime, "network_control_service", network_factory)
        network = network_factory()
        report["phase"] = "network_sessions"
        session_ids = {}
        for name in ("admin", "employee"):
            current = actor(rig, name)
            runtime = rig.container.runtime_snapshot_provider.freeze()
            availability = network.availability(current, rig.principals[name].session_id, runtime)
            conversation, _ = network.create_session(NetworkPreferenceV1(
                contract_version="network-policy.v1", answer_method="cloud",
                answer_model_entry_id=model.model_entry_id,
                expected_availability_revision=availability.availability_revision,
            ), current, rig.principals[name].session_id, runtime, session_type="dialogue",
                title="Synthetic Office Agent acceptance", request_id=uuid4().hex, trace_id=uuid4().hex)
            session_ids[name] = conversation.session_id

        def context(request, name, key):
            return office_trial_runtime.prepare_office_trial_context(
                request, http_request=None, settings=isolated, container=rig.container,
                principal=rig.principals[name], actor=actor(rig, name), idempotency_key=key,
            )

        admin = actor(rig, "admin")
        report["phase"] = "register_and_check"
        if resume:
            pin = SkillPinV1.model_validate(resume["skill_pin"])
            version, state = rig.catalog.store.get_version(pin.skill_id, pin.revision)
            trial = rig.catalog.store.get_run(resume["trial"]["run_id"])
            skill = rig.catalog.store.get_skill(pin.skill_id)
            if (version.skill_pin != pin or version.adapter_kind != kind or trial.skill_pin != pin
                    or trial.status != "succeeded" or trial.mode != "trial"
                    or trial.actor_id != admin.actor_id or not trial.artifacts
                    or not skill.enabled or skill.active_revision != pin.revision):
                raise RuntimeError("probe_resume_publication_invalid")
            report["resumed_trial_evidence"] = resume["evidence_path"]
            report["trial"] = trial.model_dump(mode="json")
            if restore_synthetic_grant:
                rig.catalog.replace_grants(admin, skill.skill_id, ({"subject_type": "USER",
                    "subject_id": rig.principals["employee"].user_id},), expected_revision=skill.revision)
                report["synthetic_grant_restored"] = True
            rig.catalog.authorize(actor(rig, "employee"), pin)
            report["health_reasons"] = list(rig.catalog.health_reasons(version))
            if report["health_reasons"]:
                raise RuntimeError("probe_office_image_not_ready")
        else:
            version = rig.catalog.register_official(admin, kind)
            state = rig.catalog.check(admin, version.skill_pin, expected_revision=1)
            report["health_reasons"] = list(rig.catalog.health_reasons(version))
            if state.compatibility != "ready":
                raise RuntimeError("probe_office_image_not_ready")
        report["skill_pin"] = version.skill_pin.model_dump()
        report["image_id"] = version.resource_hashes.get("dsh-image-sha256")
        if prepare_only:
            report["status"] = "runtime_prepared"
            return report
        message = "合成验收会议：负责人张测试。会议决定：本周完成验收。行动项：张测试在周五提交测试报告。"
        expected_texts = ("本周完成验收",)
        attachment_refs = {"admin": [], "employee": []}
        if kind == "policy_comparison":
            from app.domain.context.attachment_analysis import project_attachment_manifest
            from app.domain.context.chat_attachment import ChatAttachmentRecord
            from app.domain.ingestion.parsers.text_parser import TextParser
            texts = ("报销上限为 100 元。提交时限为 5 日。", "报销上限为 200 元。提交时限为 5 日。")
            expected_texts = ("100", "200", "元", "5", "日")
            message = "对比两份合成制度的原文变化，保留金额、单位和原文出处。"
            for name in attachment_refs:
                for index, text in enumerate(texts):
                    ref, filename = "att_" + uuid4().hex, f"policy-{index + 1}.txt"
                    raw = text.encode("utf-8")
                    source = workspace / f"{name}-{filename}"
                    source.write_bytes(raw)
                    parsed = TextParser().parse(str(source), file_id=ref, file_name=filename,
                        content_type="text/plain")
                    manifest = project_attachment_manifest(parsed, attachment_ref=ref,
                        source_truncated=False, parser_name="text")
                    record = ChatAttachmentRecord(attachment_ref=ref,
                        actor_id=rig.principals[name].user_id, session_id=session_ids[name],
                        file_name=filename, content_type="text/plain", size_bytes=len(raw),
                        source_type="document", content_truncated=False,
                        created_at=datetime.now(UTC).isoformat())
                    rig.attachments.save(record, original=raw, suffix=".txt", extracted_text=text,
                        analysis_manifest_json=manifest.model_dump_json())
                    attachment_refs[name].append(ref)
            # Model publication does not approve file egress. Use the existing
            # exact source/version/destination grant service, with real RBAC,
            # solely for these synthetic originals in the isolated database.
            from app.api.network_grants import build_network_source_service
            from app.domain.authorization.roles import RoleType
            from app.domain.network_policy.contracts import EgressGrantCreateV1, original_attachment_source_id
            from app.infrastructure.persistence.sqlite_network_policy_store import NetworkPolicyScope

            source_service = build_network_source_service(rig.container, isolated, models,
                rig.identity.authorization.resolve_actor, original_scope_contains=lambda *_: False,
                snapshot=snapshot)
            answer_binding, = tuple(item for item in snapshot.policy_bindings("cloud", model.model_entry_id)
                                   if item.purpose == "answer")
            scope = NetworkPolicyScope(isolated.canonical_organization_id,
                rig.container.runtime_snapshot_provider.freeze().data_profile_version)
            roles = rig.identity.store.roles
            approval_role = None
            report["synthetic_attachment_egress_grants"] = []
            for name, refs in attachment_refs.items():
                assignment = None
                owner = actor(rig, name)
                if not owner.has_capability("network.egress_grant.manage"):
                    if approval_role is None:
                        approval_role = roles.create_role(key="synthetic-egress-" + uuid4().hex[:12],
                            name="Synthetic source approval", description="Isolated acceptance only",
                            role_type=RoleType.CUSTOM, protected=False, actor_user_id=admin.actor_id,
                            reason="Synthetic validation: approve exact owned source egress")
                        approval_role, _ = roles.replace_role_capabilities(role_id=approval_role.role_id,
                            capability_keys=("network.egress_grant.manage",), expected_version=approval_role.version,
                            actor_user_id=admin.actor_id, reason="Synthetic validation: least privilege source approval")
                    assignment = roles.assign_role(user_id=owner.actor_id, role_id=approval_role.role_id,
                        valid_from=None, valid_until=datetime.now(UTC) + timedelta(minutes=10),
                        expected_role_version=approval_role.version, actor_user_id=admin.actor_id,
                        reason="Synthetic validation: temporary approval of owned files")
                try:
                    for ref in refs:
                        source = source_service.resolve_grant_source(actor_id=owner.actor_id,
                            source_kind="attachment", source_id=original_attachment_source_id(ref))
                        grant = source_service.create_grant(scope, EgressGrantCreateV1(
                            source_kind="attachment", source_id=source.source_id,
                            source_version=source.version, content_hash=source.content_hash,
                            destination_id=answer_binding.destination_id,
                            destination_revision=answer_binding.destination_revision, purpose="answer",
                            reason="Synthetic policy comparison acceptance only",
                            expires_at=datetime.now(UTC) + timedelta(minutes=30)),
                            actor_id=owner.actor_id, session_id=session_ids[name], request_id=uuid4().hex,
                            trace_id=uuid4().hex)
                        report["synthetic_attachment_egress_grants"].append({"owner": name,
                            "grant_id": grant.grant_id, "purpose": grant.purpose,
                            "source_version_pinned": grant.source_version == source.version,
                            "content_hash_pinned": grant.content_hash == source.content_hash})
                finally:
                    if assignment is not None:
                        roles.revoke_role_assignment(assignment_id=assignment.assignment_id,
                            expected_role_version=approval_role.version, actor_user_id=admin.actor_id,
                            reason="Synthetic validation: source approval completed")
            if actor(rig, "employee").has_capability("network.egress_grant.manage"):
                raise RuntimeError("probe_temporary_source_approval_not_revoked")
            admin = actor(rig, "admin")
        if not resume:
            report["phase"] = "trial"
            trial = await rig.catalog.trial(admin, version.skill_pin, {
                "_request_context": lambda request: context(request, "admin", "synthetic-trial"),
                "output_formats": [output_format], "message": message, "session_id": session_ids["admin"],
                "attachment_refs": attachment_refs["admin"], "idempotency_key": "synthetic-trial",
            })
            trial = await rig.runs.wait(trial.run_id)
            report["trial"] = trial.model_dump(mode="json")
            if trial.status != "succeeded":
                raise RuntimeError("probe_trial_not_succeeded")
            report["phase"] = "publish_and_grant"
            state = rig.catalog.store.get_version(version.skill_pin.skill_id, version.skill_pin.revision)[1]
            skill = rig.catalog.publish(admin, version.skill_pin,
                expected_revision=rig.catalog.store.get_skill(version.skill_pin.skill_id).revision,
                expected_state_revision=state.revision)
            rig.catalog.replace_grants(admin, skill.skill_id, ({"subject_type": "USER",
                "subject_id": rig.principals["employee"].user_id},), expected_revision=skill.revision)
        if downloads_only:
            result = rig.catalog.store.get_run(resume["employee"]["run_id"])
            if (result.mode != "employee" or result.actor_id != actor(rig, "employee").actor_id
                    or result.skill_pin != version.skill_pin or result.status != "succeeded"
                    or result.model_dump(mode="json") != resume["employee"]
                    or resume.get("output_format") != output_format):
                raise RuntimeError("probe_download_evidence_invalid")
            run_id = result.run_id
            session_ids["employee"] = result.session_id
            report["reused_employee_evidence"] = resume["evidence_path"]
        else:
            request = ChatRequest(message=message, session_id=session_ids["employee"], workspace_mode="auto",
                attachment_refs=attachment_refs["employee"], skill_selection=OfficeSkillSelectionV1(
                    pin=version.skill_pin, title="会议纪要" if kind == "meeting_minutes" else "制度对比报告",
                    output_format=output_format))
            report["phase"] = "employee"
            async with context(request, "employee", "synthetic-employee") as prepared:
                prepared.run = await start_context(rig, prepared)
                run_id = prepared.run.run_id
            result = await rig.runs.wait(run_id)
        if control_tasks:
            await asyncio.gather(*control_tasks)
        report["employee"] = result.model_dump(mode="json")
        from app.infrastructure.persistence.sqlite_managed_skill_store import SqliteManagedSkillStore
        reopened_engine = create_engine(isolated.database_url)
        try:
            reopened_store = SqliteManagedSkillStore(make_session_factory(reopened_engine))
            if reopened_store.get_run(run_id) != result:
                raise RuntimeError("probe_persisted_run_changed_on_reopen")
            report["history_reopened"] = True
        finally:
            reopened_engine.dispose()
        if cancel_after_start:
            cancelled = report.get("running_api_cancellation", {})
            cleanups = [item for item in report["executor_cleanup"] if item["run_id"] == result.run_id]
            signal = cancelled.get("signalled_at")
            forwards = [item["forward_started_at"] for item in report["model_turns"]
                        if item.get("invoked_provider") and item.get("forward_started_at")]
            cancelled["forwards_before_signal"] = sum(value <= signal for value in forwards) if signal else None
            cancelled["forwards_after_signal"] = sum(value > signal for value in forwards) if signal else None
            if (cancelled.get("http_status") != 200 or cancelled.get("response_status") != "cancelled"
                    or cancelled.get("initial_status") != "running" or result.status != "cancelled"
                    or result.artifacts or signal is None or cancelled["forwards_after_signal"] != 0
                    or len(cleanups) != 1
                    or cleanups[0].get("confirmed") is not True):
                raise RuntimeError("probe_running_cancellation_not_enforced")
            report.update(status="control_verified", validation_kind="running_api_cancellation",
                execution_succeeded=False)
            return report
        if revoke_before_first_model:
            revoked = report.get("running_grant_revocation", {})
            cleanups = [item for item in report["executor_cleanup"] if item["run_id"] == result.run_id]
            if (revoked.get("factory_error_code") != "skill_not_available"
                    or result.status != "failed" or result.artifacts or report["model_turns"]
                    or len(cleanups) != 1 or cleanups[0].get("confirmed") is not True):
                raise RuntimeError("probe_running_revocation_not_enforced")
            report.update(status="control_verified", validation_kind="running_grant_revocation",
                execution_succeeded=False)
            return report
        if result.status != "succeeded":
            raise RuntimeError("probe_employee_not_succeeded")
        app = FastAPI()
        app.include_router(api.chat_router)
        app.dependency_overrides[api.get_container] = lambda: rig.container
        app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "employee")
        path = f"/api/chat/managed-skills/runs/{run_id}/artifacts/{result.artifacts[0].artifact_id}"
        report["outputs"] = {}
        report["phase"] = "download"
        with TestClient(app) as client:
            for shape, suffix in (("original", output_format), ("pdf", "pdf"), ("png", "png")):
                response = client.get(path, params={"sessionId": session_ids["employee"], "output": shape})
                if response.status_code != 200:
                    raise RuntimeError(f"probe_download_{shape}_failed")
                data = response.content
                if shape == "pdf":
                    import fitz
                    with fitz.open(stream=data, filetype="pdf") as document:
                        text = "".join(page.get_text() for page in document)
                        if not all(expected in text for expected in expected_texts):
                            raise RuntimeError("probe_pdf_chinese_text_missing")
                elif shape == "png":
                    from PIL import Image
                    with Image.open(BytesIO(data)) as picture:
                        picture.verify()
                elif output_format == "docx":
                    from docx import Document
                    document = Document(BytesIO(data))
                    text = "\n".join(p.text for p in document.paragraphs)
                    text += "\n".join(cell.text for table in document.tables for row in table.rows for cell in row.cells)
                    if not all(expected in text for expected in expected_texts):
                        raise RuntimeError("probe_docx_source_text_missing")
                elif output_format == "xlsx":
                    from openpyxl import load_workbook
                    book = load_workbook(BytesIO(data), data_only=True)
                    text = "\n".join(str(cell.value or "") for sheet in book for row in sheet for cell in row)
                    book.close()
                    if not all(expected in text for expected in expected_texts):
                        raise RuntimeError("probe_xlsx_source_text_missing")
                else:
                    from app.infrastructure.storage.office_artifacts import inspect_office_bytes
                    text = inspect_office_bytes(data, "pptx")
                    if not all(expected in text for expected in expected_texts):
                        raise RuntimeError("probe_pptx_source_text_missing")
                (output / f"result.{suffix}").write_bytes(data)
                report["outputs"][suffix] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
            report["download_denials"] = {}
            report["download_denials_by_shape"] = {}

            def require_denied(reason, session_id):
                outcomes = {}
                for shape in ("original", "pdf", "png"):
                    response = client.get(path, params={"sessionId": session_id, "output": shape})
                    outcomes[shape] = response.status_code
                    report["download_denials_by_shape"][reason] = dict(outcomes)
                    if response.status_code != 404:
                        raise RuntimeError(f"probe_{reason}_download_not_denied")
                report["download_denials"][reason] = outcomes["original"]

            require_denied("cross_session", "chat-other")
            app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "other")
            require_denied("cross_actor", session_ids["employee"])
            app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "employee")
            skill = rig.catalog.store.get_skill(version.skill_pin.skill_id)
            rig.catalog.replace_grants(actor(rig, "admin"), skill.skill_id, (),
                expected_revision=skill.revision)
            require_denied("revoked_grant", session_ids["employee"])
        report["status"] = "succeeded"
    except BaseException as exc:
        report["status"] = "failed"
        report["error_code"] = safe_error(exc)
        report["error_locations"] = [
            {"file": str(Path(frame.filename).resolve().relative_to(ROOT)),
             "line": frame.lineno, "function": frame.name}
            for frame in traceback.extract_tb(exc.__traceback__)
            if Path(frame.filename).resolve().is_relative_to(ROOT)
        ]
        raise
    finally:
        with rig.container.state_sessions() as db:
            rows = db.scalars(select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.operation == "egress_decision")).all()
            report["egress_audits"] = [
                {"request_id": row.request_id, "outcome": row.outcome}
                for row in rows if row.event_id not in previous_audit_ids
            ]
        report["model_turn_summary"] = {
            "attempted": sum(turn["invoked_provider"] for turn in report["model_turns"]),
            "succeeded": sum(turn["status"] == "succeeded" for turn in report["model_turns"]),
            "elapsed_seconds": round(sum(turn.get("elapsed_seconds", 0) for turn in report["model_turns"]), 3),
        }
        try:
            await rig.runs.shutdown()
            rig.bridge.agent_runtime.cleanup_derivatives()
        finally:
            report["finished_at"] = datetime.now(UTC).isoformat()
            (output / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                next(fixture_generator)
            except StopIteration:
                pass
            patch.undo()
    return report


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--execute", action="store_true", help="Explicitly call the approved model with synthetic data")
    modes.add_argument("--prepare-runtime", action="store_true", help="Prepare isolated identities and runtime without a model call")
    modes.add_argument("--downloads-only", action="store_true",
        help="Recheck a persisted successful synthetic employee artifact and all download denials without a model call; requires --resume")
    parser.add_argument("--format", choices=("docx", "xlsx", "pptx"), default="docx")
    parser.add_argument("--kind", choices=("meeting_minutes", "policy_comparison"), default="meeting_minutes")
    parser.add_argument("--image", help="Explicit candidate image for isolated validation; does not update runtime configuration")
    parser.add_argument("--resume", type=Path, help="Reuse a proven synthetic publication from its verification.json; always start a new employee task")
    parser.add_argument("--restore-synthetic-grant", action="store_true",
        help="Explicitly restore the synthetic employee USER grant after the previous revocation test; requires --resume")
    controls = parser.add_mutually_exclusive_group()
    controls.add_argument("--revoke-before-first-model", action="store_true",
        help="Revoke the synthetic USER grant after real worker startup and before the first provider call; requires --execute and --resume")
    controls.add_argument("--cancel-after-start", action="store_true",
        help="Cancel the actual running synthetic task through its HTTP API after worker startup; requires --execute and --resume")
    parser.add_argument("--output", type=Path,
        default=ROOT / "docs/reports/skills-v1-synthetic/managed-real-agent-flow")
    args = parser.parse_args()
    engine = None
    try:
        settings = Settings()
        models, snapshot, model, engine = retained_models(settings)
        resume = resume_evidence(args.resume, settings, snapshot, args.kind) if args.resume else None
        if args.restore_synthetic_grant and resume is None:
            raise RuntimeError("probe_grant_restore_requires_synthetic_resume")
        if args.downloads_only and (resume is None or resume.get("employee", {}).get("status") != "succeeded"):
            raise RuntimeError("probe_downloads_require_successful_employee_evidence")
        if (args.revoke_before_first_model or args.cancel_after_start) and (not args.execute or resume is None):
            raise RuntimeError("probe_running_control_requires_synthetic_resume")
        if resume and args.output.resolve() == Path(resume["evidence_path"]).parent:
            raise RuntimeError("probe_resume_must_preserve_original_evidence")
        image_id = args.image or ("sha256:" + resume["image_id"] if resume else None)
        if image_id:
            settings = settings.model_copy(update={"office_agent_image": image_id})
        running = args.execute or args.prepare_runtime or args.downloads_only
        result = asyncio.run(execute(settings, models, snapshot, model, args.output,
            prepare_only=args.prepare_runtime, output_format=args.format, kind=args.kind,
            resume=resume, restore_synthetic_grant=args.restore_synthetic_grant,
            downloads_only=args.downloads_only,
            revoke_before_first_model=args.revoke_before_first_model,
            cancel_after_start=args.cancel_after_start)) if running else safe_preflight(settings, snapshot, model)
        print(json.dumps({"status": result.get("status", "preflight"),
            "model_id": result["model_id"], "model_release_id": result["model_release_id"],
            "tool_calls": result["tool_calls"], "flags": result["flags"],
            "evidence": str(args.output) if running else None}, ensure_ascii=False))
        return 0
    except BaseException as exc:
        # Never print settings, release credential references, provider payloads or exception values.
        print(json.dumps({"status": "blocked", "error_type": type(exc).__name__,
                          "error_code": safe_error(exc)}, ensure_ascii=False))
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
