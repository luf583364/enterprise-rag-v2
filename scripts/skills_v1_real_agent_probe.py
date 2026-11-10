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
from types import SimpleNamespace
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import create_engine, event, select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from app.application.model_access.model_access_runtime import ModelAccessRuntime  # noqa: E402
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


def observe_transport(patch, active_turn):
    """Opt-in probe timings only: never log bodies, headers, URLs or exceptions' text."""
    from app.infrastructure import governed_http

    def measured(original, stage):
        def call(*args, **kwargs):
            observation = getattr(active_turn, "observation", None)
            if observation is None:
                return original(*args, **kwargs)
            started = time.perf_counter()
            item = {"stage": stage, "started_at": datetime.now(UTC).isoformat()}
            observation.setdefault("transport", []).append(item)
            try:
                value = original(*args, **kwargs)
                item["status"] = "returned"
                return value
            except BaseException as error:
                item.update(status="failed", error_type=type(error).__name__)
                raise
            finally:
                item.update(finished_at=datetime.now(UTC).isoformat(),
                            elapsed_seconds=round(time.perf_counter() - started, 6))
        return call

    for owner, method, stage in (
        (governed_http, "_resolve", "dns"),
        (governed_http._PinnedHTTPConnection, "connect", "tcp_connect"),
        (governed_http._PinnedHTTPSConnection, "connect", "tcp_and_tls_connect"),
        (governed_http._PinnedHTTPConnection, "getresponse", "response_headers"),
    ):
        patch.setattr(owner, method, measured(getattr(owner, method), stage))
    original_read = governed_http.http.client.HTTPResponse.read1

    def read(response, *args, **kwargs):
        data = original_read(response, *args, **kwargs)
        observation = getattr(active_turn, "observation", None)
        if observation is not None and data:
            if observation.get("first_body_chunk_observed_at") is None:
                observation["first_body_chunk_observed_at"] = datetime.now(UTC).isoformat()
            observation["response_bytes_observed"] = observation.get("response_bytes_observed", 0) + len(data)
        return data

    patch.setattr(governed_http.http.client.HTTPResponse, "read1", read)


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


def generation_diagnostic_request(request):
    """One opt-in synthetic experiment: reduce output only, never expand scope/budget."""
    if request.tools or request.tool_choice != "none" or request.max_tokens is not None:
        raise RuntimeError("probe_generation_diagnostic_requires_first_plain_turn")
    return request.model_copy(update={"max_tokens": 1024})


def multipage_report_material():
    return (
        "资料甲：试点范围为华东仓库。\n责任部门为仓储部，负责人明确未定。",
        "资料乙：当前阶段为流程演练。\n不得将演练结果用于真实业务承诺。",
        "资料丙：下一步安排为核对原始台账。\n截止日期尚未确定；不得自行补充日期。",
    )


def pptx_geometry(data):
    import zipfile
    from xml.etree import ElementTree as ET
    ns = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
          "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    with zipfile.ZipFile(BytesIO(data)) as archive:
        size = ET.fromstring(archive.read("ppt/presentation.xml")).find("p:sldSz", ns)
        width, height = int(size.attrib["cx"]), int(size.attrib["cy"])
        slides = [name for name in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)]
        inside = True
        for name in slides:
            for transform in ET.fromstring(archive.read(name)).findall(".//a:xfrm", ns):
                offset, extent = transform.find("a:off", ns), transform.find("a:ext", ns)
                if offset is not None and extent is not None:
                    x, y = int(offset.attrib["x"]), int(offset.attrib["y"])
                    w, h = int(extent.attrib["cx"]), int(extent.attrib["cy"])
                    inside &= x >= 0 and y >= 0 and x + w <= width + 12700 and y + h <= height + 12700
        return {"slides": len(slides), "shape_bounds_inside": bool(inside)}


def synthetic_workbook(index, case="single"):
    if case == "baseline_copy":
        from openpyxl import Workbook
        from openpyxl.styles import Font
        book = Workbook()
        sheet = book.active
        sheet.title = "Data"
        for row in ((("ID", "Amount", "Unselected"), ("001", 0, "=B2*2"), ("002", 7, "SYNTHETIC_OUTSIDE_SELECTION"))
                    if index == 0 else (("ID", "Amount"), ("001", 12))):
            sheet.append(row)
        sheet["B2"].number_format = "000" if index == 0 else "0.00"
        sheet["B2"].font = Font(bold=True)
        sheet.column_dimensions["C"].width = 28
        stream = BytesIO()
        book.save(stream)
        book.close()
        return stream.getvalue()
    if case != "single":
        from skills_v1_table_fixtures import workbook
        return workbook(case, index)
    """Original inputs only; the candidate is still produced by the real Agent."""
    from openpyxl import Workbook

    rows = (("编号", "数量"), ("001", 0), ("002", 7), ("003", 9)) if index == 0 else (
        ("编号", "名称"), ("002", "Beta"), ("001", "Alpha"))
    book = Workbook()
    sheet = book.active
    sheet.title = "Data"
    for row in rows:
        sheet.append((*row, "SYNTHETIC_OUTSIDE_SELECTION"))
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    return buffer.getvalue()


def synthetic_workbook_plan(refs, case="single"):
    if case == "baseline_copy":
        from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
        return OfficeWorkbookPlanV1.model_validate({
            "operation": "enrich", "output_mode": "baseline_copy", "write_mode": "overwrite",
            "inputs": [{"source_id": ref, "role": "baseline" if i == 0 else "source", "sheet": "Data",
                        "header_row": 1, "first_row": 2, "last_row": 3 if i == 0 else 2,
                        "first_column": 1, "last_column": 2} for i, ref in enumerate(refs)],
            "keys": [{"baseline_column": "ID", "source_id": refs[1], "source_column": "ID"}],
            "columns": [{"source_id": refs[1], "source_column": "Amount", "output_column": "Amount"}],
        })
    if case != "single":
        from skills_v1_table_fixtures import plan
        return plan(case, refs)
    from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1

    baseline, source = refs
    return OfficeWorkbookPlanV1.model_validate({
        "operation": "enrich", "output_mode": "new_values", "write_mode": "append",
        "normalization": "none", "inputs": [
            {"source_id": baseline, "role": "baseline", "sheet": "Data", "header_row": 1,
             "first_row": 2, "last_row": 4, "first_column": 1, "last_column": 2},
            {"source_id": source, "role": "source", "sheet": "Data", "header_row": 1,
             "first_row": 2, "last_row": 3, "first_column": 1, "last_column": 2}],
        "keys": [{"baseline_column": "编号", "source_id": source, "source_column": "编号"}],
        "columns": [{"source_id": source, "source_column": "名称", "output_column": "名称"}],
    })


def check_workbook_summary(run, case="single"):
    if case == "baseline_copy":
        expected = {"input_rows": 3, "output_rows": 2, "matched_count": 1, "changed_count": 1, "unresolved_count": 1}
        if run.workbook_summary is None or run.workbook_summary.model_dump() != expected:
            raise RuntimeError("probe_workbook_summary_mismatch")
        return expected
    if case != "single":
        from skills_v1_table_fixtures import deterministic_check
        expected = deterministic_check(case)["summary"]
        if run.workbook_summary.model_dump() != expected:
            raise RuntimeError("probe_workbook_summary_mismatch")
        return expected
    expected = {"input_rows": 5, "output_rows": 3, "matched_count": 2,
                "changed_count": 2, "unresolved_count": 1}
    if run.workbook_summary is None or run.workbook_summary.model_dump() != expected:
        raise RuntimeError("probe_workbook_summary_mismatch")
    return expected


def check_workbook_download(book, plan, case="single"):
    if case == "baseline_copy":
        if (book.sheetnames != ["Data"] or tuple(book.active.values) != (
                ("ID", "Amount", "Unselected"), ("001", 12, "=B2*2"), ("002", 7, "SYNTHETIC_OUTSIDE_SELECTION"))
                or book.active["B2"].number_format != "000" or not book.active["B2"].font.bold
                or book.active["C2"].data_type != "f" or book.active.column_dimensions["C"].width != 28):
            raise RuntimeError("probe_copy_content_or_preservation_mismatch")
        return {"approved_write_B2": 12, "unmatched_row_retained": True, "target_number_format": "000",
                "formula_expression_preserved": True, "recalculated": False, "layout_preserved": True,
                "unselected_column_preserved_not_sent_to_agent": True}
    if case != "single":
        from skills_v1_table_fixtures import deterministic_check
        expected = deterministic_check(case, [i.source_id for i in plan.inputs])["tables"]
        if book.sheetnames != [t.sheet for t in expected]:
            raise RuntimeError("probe_workbook_sheet_mismatch")
        for table in expected:
            wanted = (table.columns,) + tuple(tuple(c.python_value() for c in r.cells) for r in table.rows)
            actual = tuple(book[table.sheet].values)
            if actual != wanted or not all(type(a) is type(b) for x,y in zip(actual,wanted,strict=True) for a,b in zip(x,y,strict=True)):
                raise RuntimeError("probe_workbook_cells_mismatch")
        return {"independent_business_oracle": True, "all_cells_types_issues_checked": True}
    from app.domain.skill_runtime.workbook import WORKBOOK_ISSUE_COLUMNS, WORKBOOK_ISSUE_SHEET

    expected = (("编号", "数量", "名称"), ("001", 0, "Alpha"),
                ("002", 7, "Beta"), ("003", 9, None))
    baseline = next(item.source_id for item in plan.inputs if item.role == "baseline")
    from app.domain.skill_runtime.workbook import workbook_issue_explanation
    old_columns = WORKBOOK_ISSUE_COLUMNS[:7]
    columns = tuple(cell.value for cell in book[WORKBOOK_ISSUE_SHEET][1])
    expected_issues = (columns,
        ("issue-0", "unmatched_key", "base", baseline, "Data", 4, None) +
        (workbook_issue_explanation("unmatched_key") if columns == WORKBOOK_ISSUE_COLUMNS else ()))
    if columns not in (old_columns, WORKBOOK_ISSUE_COLUMNS):
        raise RuntimeError("probe_workbook_issue_columns_invalid")
    if book.sheetnames != ["结果", "异常"]:
        raise RuntimeError("probe_workbook_sheet_mismatch")
    for name, expected_rows in (("结果", expected), ("异常", expected_issues)):
        sheet = book[name]
        actual = tuple(sheet.values)
        # Python equality alone treats 0 == False and 1 == 1.0 as equal.
        if (actual != expected_rows or any(type(a) is not type(e)
                for row, wanted in zip(actual, expected_rows, strict=True)
                for a, e in zip(row, wanted, strict=True))
                or any(cell.data_type == "f" for row in sheet for cell in row)):
            raise RuntimeError("probe_workbook_cells_mismatch")
    return {"exact_cells_and_types": True, "leading_zero_ids_preserved": True,
            "zero_preserved": True, "unmatched_row_retained": True,
            "unselected_column_excluded": True, "issues_checked": True}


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


def check_persisted_copy_trial_downloads(rig, trial, plan, output, report, actor):
    """Reuse a successful real trial after an employee provider timeout; zero generation."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import managed_skills as api
    from app.infrastructure.office_workbook_copy_check import check_workbook_copy, CopyCellChange
    from app.infrastructure.office_workbook_execution import inspect_workbook_candidate
    from app.tests.test_office_workbook_execution import sources_for, run as deterministic_run
    from app.infrastructure.persistence.tables import ChatAttachmentCatalogRow
    from openpyxl import load_workbook

    app = FastAPI()
    app.include_router(api.chat_router)
    app.dependency_overrides[api.get_container] = lambda: rig.container
    app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "admin")
    if len(trial.artifacts) != 2 or trial.artifacts[0].filename != "result-copy-unrecalculated.xlsx":
        raise RuntimeError("probe_copy_trial_artifacts_invalid")
    inputs = [rig.attachments.read_owned_original(i.source_id, actor_id=trial.actor_id, session_id=trial.session_id)[1]
              for i in plan.inputs]
    report.update(validation_kind="persisted_admin_copy_trial_downloads", model_calls=0, table_case="baseline_copy")
    report["outputs"], report["copy_preview_refusals"], report["download_denials"] = {}, {}, {}
    with TestClient(app) as client:
        path = f"/api/chat/managed-skills/runs/{trial.run_id}/artifacts/{trial.artifacts[0].artifact_id}"
        for artifact in trial.artifacts:
            current_path = f"/api/chat/managed-skills/runs/{trial.run_id}/artifacts/{artifact.artifact_id}"
            response = client.get(current_path, params={"sessionId": trial.session_id, "output": "original"})
            if response.status_code != 200 or sha256(response.content).hexdigest() != artifact.sha256:
                raise RuntimeError("probe_copy_trial_download_mismatch")
            (output / artifact.filename).write_bytes(response.content)
            report["outputs"][artifact.filename] = {"sha256": artifact.sha256, "bytes": len(response.content)}
        full = (output / trial.artifacts[0].filename).read_bytes()
        book = load_workbook(BytesIO(full))
        try:
            report["copy_business_check"] = check_workbook_download(book, plan, "baseline_copy")
        finally:
            book.close()
        report["copy_actual_diff"] = check_workbook_copy(inputs[0], full, original_sha256=sha256(inputs[0]).hexdigest(),
            changes=(CopyCellChange("Data", "B2", 0, 12),))
        _, expected, _, invocation = deterministic_run(plan, sources_for(plan.inputs, inputs))
        selected = (output / trial.artifacts[1].filename).read_bytes()
        if inspect_workbook_candidate(selected, invocation).tables != expected.tables:
            raise RuntimeError("probe_copy_selection_content_mismatch")
        report["copy_selection_download_verified"] = True
        for shape in ("pdf", "png"):
            response = client.get(path, params={"sessionId": trial.session_id, "output": shape})
            if response.status_code != 409 or response.json().get("detail", {}).get("code") != "skill_copy_preview_unavailable":
                raise RuntimeError("probe_copy_preview_not_refused")
            report["copy_preview_refusals"][shape] = 409

        def deny(reason, session):
            codes = [client.get(path, params={"sessionId": session, "output": shape}).status_code
                     for shape in ("original", "pdf", "png")]
            report["download_denials"][reason] = codes
            if codes != [404, 404, 404]:
                raise RuntimeError("probe_copy_trial_authorization_not_enforced")

        ref = plan.inputs[0].source_id
        record, _ = rig.attachments.read_owned_original(ref, actor_id=trial.actor_id, session_id=trial.session_id)
        name = "original" + Path(record.file_name).suffix.lower()
        with rig.container.state_sessions() as db:
            row = db.get(ChatAttachmentCatalogRow, ref)
            before = (row.state, row.revision, row.updated_at)
        try:
            rig.attachments.blobs.write(ref, name, inputs[0] + b"SYNTHETIC_VERSION_DRIFT")
            deny("original_version_drift", trial.session_id)
        finally:
            rig.attachments.blobs.write(ref, name, inputs[0])
            with rig.container.state_sessions() as db:
                row = db.get(ChatAttachmentCatalogRow, ref)
                row.state, row.revision, row.updated_at = before
                db.commit()
        restored = client.get(path, params={"sessionId": trial.session_id, "output": "original"})
        if restored.status_code != 200 or restored.content != full:
            raise RuntimeError("probe_original_restore_failed")
        report["original_version_drift_restored"] = True
        deny("cross_session", "chat-other")
        app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "other")
        deny("cross_actor", trial.session_id)
    report.update(status="succeeded", employee_flow_verified=False,
        limitation="Admin trial download evidence only; employee Agent attempt timed out and was not retried.")
    return report


async def execute(settings, models, snapshot, model, output, *, prepare_only=False,
                  output_format="docx", kind="meeting_minutes", resume=None, restore_synthetic_grant=False,
                  downloads_only=False, revoke_before_first_model=False, cancel_after_start=False, table_case="single",
                  structured_meeting=False, trial_downloads_only=False, meeting_semantic_only=False,
                  meeting_size_diagnostic=False, report_multipage=False, candidate_trial_only=False,
                  previous_image=None, workbook_prepare_only=False, workbook_prepare_trial=False):
    if candidate_trial_only and (resume is not None or kind != "table_processing"
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", previous_image or "")
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", settings.office_agent_image)
            or previous_image == settings.office_agent_image):
        raise RuntimeError("probe_candidate_requires_fresh_table_and_previous_image")
    if kind == "table_processing" and (output_format != "xlsx" or not settings.flags.office_table_processing_v1):
        raise RuntimeError("probe_table_requires_xlsx_and_enabled_flag")
    # Reuse the existing real identity/store/formal-issuer fixture, then replace
    # ONLY its explicitly fake Agent/model leaves with production components.
    from pytest import MonkeyPatch
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import managed_skills as api, office_trial_runtime
    from app.application.skills import managed_skill_setup as setup
    from app.application.model_access.model_purpose_requirements import required_model_publication_purposes
    from app.application.knowledge_base.knowledge_scope_registry_provider import StaticScopeRegistryProvider
    from app.application.access.network_policy_service import NetworkPolicyService
    from app.application.access.network_policy_service import NetworkPolicyError
    from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotProvider
    from app.application.orchestration.office_skill_primary import OfficeSkillPrimary
    from app.core.app_config import AppConfig
    from app.domain.network_policy.contracts import NetworkPreferenceV1
    from app.domain.context.session_store import SessionNotFound
    from app.infrastructure.office_dsh_executor import DshOfficeExecutor, DshOfficeRuntime
    from app.infrastructure.llm.model_access_generator import PublishedModelGenerator
    from app.infrastructure import governed_http
    from app.infrastructure.persistence.sqlite_knowledge_base_version_store import SqliteKnowledgeBaseVersionStore
    from app.infrastructure.persistence.sqlite_chat_attachment_catalog import SqliteChatAttachmentCatalog
    from app.infrastructure.storage.catalog_chat_attachment_store import CatalogChatAttachmentStore
    from app.application.query_routing.temporary_attachment_scope_resolver import TemporaryAttachmentScopeResolver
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
    from app.infrastructure.observability.jsonl_sink import JsonlSink
    rig.container.observability_sink = JsonlSink(workspace / "diagnostics", durable=True)
    with rig.container.state_sessions() as db:
        previous_audit_ids = set(db.scalars(select(NetworkPolicyAuditRow.event_id)).all())
    report = safe_preflight(settings, snapshot, model)
    report.update(started_at=datetime.now(UTC).isoformat(), validation_workspace=str(workspace),
                  phase="setup", kind=kind, output_format=output_format)
    report["host_source_sha256_at_start"] = {
        path: sha256((ROOT / path).read_bytes()).hexdigest()
        for path in (
            "apps/api/app/infrastructure/office_dsh_executor.py",
            "apps/api/app/infrastructure/office_meeting_execution.py",
            "apps/api/app/application/analysis/office_meeting_verification.py",
            "apps/api/app/application/skills/managed_skill_run_service.py",
            "apps/api/app/application/delivery/office_skill_delivery.py",
            "scripts/skills_v1_real_agent_probe.py",
        )
    }
    report["structured_meeting"] = structured_meeting
    if meeting_semantic_only:
        from app.infrastructure import office_meeting_execution
        from app.application.analysis.office_meeting_verification import verify_meeting
        from app.application.orchestration.office_skill_primary import OfficeSkillError
        from skills_v1_meeting_cases import build_cases

        async def semantic_probe(invocation, turn):
            candidate, expected = build_cases(invocation.sources)
            report["semantic_assay"] = {"candidate_origin": "standard_answer_fixture_not_model_generation",
                "expected_fields": expected, "candidate": candidate.model_dump(mode="json"),
                "artifact_generation_attempted": False}
            check = await office_meeting_execution.check_meeting_candidate(invocation, candidate, turn)
            actual = {item.item_id: item.fields.model_dump() for item in check.items}
            report["semantic_assay"].update(check=check.model_dump(mode="json"), actual_fields=actual)
            result = verify_meeting(candidate, check, invocation.sources)
            report["semantic_assay"].update(analysis=result,
                passed=actual == expected and check.coverage_verdict == "entailed")
            # Deliberately stop the diagnostic task before any Agent generation or publication.
            raise OfficeSkillError("OFFICE_SEMANTIC_PROBE_FINISHED")

        patch.setattr(office_meeting_execution, "prepare_meeting", semantic_probe)
    report["model_turns"] = []
    original_turn = PublishedModelGenerator.complete_tool_turn
    if meeting_size_diagnostic:
        original_response = PublishedModelGenerator._tool_turn_response

        def observe_generation_response(generator, response, turn, output_limit, usage_sink):
            choice = response.get("choices", [{}])[0]
            content = choice.get("message", {}).get("content") or ""
            report["generation_size_diagnostic"] = {
                "variable": "first_generation_max_tokens_32768_to_1024_only",
                "received_response": True, "finish_reason": choice.get("finish_reason"),
                "usage": {key: response.get("usage", {}).get(key)
                          for key in ("prompt_tokens", "completion_tokens", "total_tokens")},
                "response_content_sha256": sha256(content.encode()).hexdigest(),
                "response_content_chars": len(content), "output_limit": output_limit,
                "final_file_verified": False, "employee_flow_verified": False,
            }
            (output / "synthetic-generation-response.txt").write_text(content, encoding="utf-8")
            original_response(generator, response, turn, output_limit, usage_sink)
            # Even an unexpectedly complete response is diagnostic-only: no further calls or files.
            raise RuntimeError("probe_generation_diagnostic_finished")

        patch.setattr(PublishedModelGenerator, "_tool_turn_response", observe_generation_response)
    tool_failure_counts = {}
    seen_tool_results = set()
    active_turn = local()
    observe_transport(patch, active_turn)

    def observe_forward(original):
        def forward(connection, *args, **kwargs):
            observation = getattr(active_turn, "observation", None)
            if observation is not None:
                observation["invoked_provider"] = True
                observation["forward_started_at"] = datetime.now(UTC).isoformat()
                observation["http_attempts"] = observation.get("http_attempts", 0) + 1
                observation["application_http_retries"] = observation["http_attempts"] - 1
            return original(connection, *args, **kwargs)
        return forward

    # HTTPS inherits this method; observe each outbound request exactly once.
    patch.setattr(governed_http._PinnedHTTPConnection, "request",
                  observe_forward(governed_http._PinnedHTTPConnection.request))

    def measured_turn(generator, request, *, timeout, usage_sink=None):
        if meeting_size_diagnostic:
            if report["model_turns"]:
                raise RuntimeError("probe_generation_diagnostic_single_call_only")
            request = generation_diagnostic_request(request)
        started = time.monotonic()
        observation = {"phase": report["phase"], "status": "started", "invoked_provider": False,
            "started_at": datetime.now(UTC).isoformat(),
            "purpose": generator._binding.purpose_id,
            "model_id": generator._model.model_id,
            "model_release_id": snapshot.release.release_id,
            "timeout_requested_seconds": timeout,
            "binding_timeout_seconds": generator._binding.timeout_seconds,
            "effective_limit_before_prepare_seconds": min(timeout, generator._binding.timeout_seconds),
            "requested_max_tokens": request.max_tokens,
            "effective_output_limit": min(request.max_tokens or generator.office_binding_metadata()["max_output_tokens"],
                                          generator.office_binding_metadata()["max_output_tokens"]),
            "request_json_bytes": len(json.dumps(request.model_dump(mode="json", exclude_none=True), ensure_ascii=False).encode()),
            "message_count": len(request.messages), "tool_count": len(request.tools),
            "first_body_chunk_observed_at": None, "response_bytes_observed": 0,
            "application_http_retries": 0, "http_attempts": 0,
            "first_token_at": None}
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
            if structured_meeting and not request.tools:
                # This mode admits only the fixed synthetic cases; never persist production prompts.
                raw_content = choice["message"].get("content") or ""
                response_path = output / ("synthetic-verifier-response.txt" if meeting_semantic_only
                    else f"synthetic-structured-turn-{len(report['model_turns'])}.txt")
                response_path.write_text(raw_content, encoding="utf-8")
                observation["synthetic_response_path"] = str(response_path)
                try:
                    json.loads(raw_content)
                except json.JSONDecodeError as parse_error:
                    observation["json_error"] = {"position": parse_error.pos,
                        "line": parse_error.lineno, "column": parse_error.colno}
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
            observation["usage"] = {key: value for key, value in usage.items()
                if key in {"prompt_tokens", "completion_tokens", "total_tokens", "prompt_tokens_estimate"}}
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
            from app.domain.skill_runtime.office import OfficeWorkbookCandidatePayloadV1
            blocks = () if isinstance(candidate, OfficeWorkbookCandidatePayloadV1) else candidate.blocks
            sources = {source.source_id: source for source in invocation.sources}
            supports = []
            for block in blocks:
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
                # This probe creates only synthetic inputs; retain bounded mismatch
                # evidence even when the failed run correctly discards its blobs.
                "content_checks": [{
                    "format": item.format,
                    "normalized_file_text": re.sub(r"\s+", "", item.extracted_text)[:4000],
                    "normalized_block_text": re.sub(r"\s+", "", "\n".join(block.text for block in blocks))[:4000],
                    "file_text_chars": len(re.sub(r"\s+", "", item.extracted_text)),
                    "block_text_chars": len(re.sub(r"\s+", "", "\n".join(block.text for block in blocks))),
                } for item in candidate.artifacts],
                "support_checks": supports,
                "fact_checks": [{"fact_support_count": len(block.supports),
                    "fact_text_matches_quote": len(block.supports) == 1 and
                        re.sub(r"\s+", "", block.text) == re.sub(r"\s+", "", block.supports[0].quote)}
                    for block in blocks if block.kind == "fact"],
                **({"workbook_inspection": candidate.inspection.model_dump(mode="json")}
                   if isinstance(candidate, OfficeWorkbookCandidatePayloadV1) else {}),
                **({"meeting": candidate.meeting.model_dump(mode="json"),
                    "meeting_check": candidate.meeting_check.model_dump(mode="json")}
                   if getattr(candidate, "meeting", None) is not None else {})})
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
            "flags": settings.flags.model_copy(update={"office_structured_meeting_v1": structured_meeting}),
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
                allowed_purposes = {"answer", "query_understanding"} if workbook_prepare_only or workbook_prepare_trial else {"answer"}
                if (call.context.workspace_id != isolated.canonical_organization_id
                        or call.binding.purpose not in allowed_purposes):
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
            if candidate_trial_only:
                previous_runtime = DshOfficeRuntime(previous_image)
                with patch.context() as previous_patch:
                    previous_patch.setattr(rig.catalog, "_official_resources", previous_runtime.resources)
                    previous_patch.setattr(rig.catalog, "_official_skill_files", previous_runtime.official_skill_files)
                    previous_version = rig.catalog.register_official(admin, kind)
                report["previous_candidate"] = previous_version.model_dump(mode="json")
            version = rig.catalog.register_official(admin, kind)
            state = rig.catalog.check(admin, version.skill_pin, expected_revision=1)
            report["health_reasons"] = list(rig.catalog.health_reasons(version))
            if state.compatibility != "ready":
                raise RuntimeError("probe_office_image_not_ready")
        report["skill_pin"] = version.skill_pin.model_dump()
        report["registered_version"] = version.model_dump(mode="json")
        report["image_id"] = version.resource_hashes.get("dsh-image-sha256")
        if trial_downloads_only:
            from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
            if resume is None or resume.get("table_case") != "baseline_copy":
                raise RuntimeError("probe_copy_trial_resume_required")
            return check_persisted_copy_trial_downloads(rig, trial,
                OfficeWorkbookPlanV1.model_validate(resume["workbook_plans"]["admin"]), output, report, actor)
        if prepare_only:
            report["status"] = "runtime_prepared"
            return report
        message = "合成验收会议：负责人张测试。会议决定：本周完成验收。行动项：张测试在周五提交测试报告。"
        expected_texts = ("本周完成验收",)
        attachment_refs = {"admin": [], "employee": []}
        workbook_plans = {"admin": None, "employee": None}
        if kind in {"policy_comparison", "source_report", "table_processing"} or structured_meeting:
            from app.domain.context.attachment_analysis import project_attachment_manifest
            from app.domain.context.chat_attachment import ChatAttachmentRecord
            from app.domain.ingestion.parsers.text_parser import TextParser
            texts = ("报销上限为 100 元。提交时限为 5 日。", "报销上限为 200 元。提交时限为 5 日。")
            expected_texts = ("100", "200", "元", "5", "日")
            message = "对比两份合成制度的原文变化，保留金额、单位和原文出处。"
            if structured_meeting:
                texts = ("会议正式决定核对库存。该项由张三负责，2026-10-30完成。\n"
                         "另一事项为复审盘点差异。该项由李四负责，截止日期尚未确定。\n"
                         "王五建议增加5人，会议尚未决定，也未指定负责人。\n"
                         "会议正式决定本周不得增加预算。负责人和截止日期均尚未确定。",)
                expected_texts = ("张三", "2026-10-30", "李四", "不得增加预算")
                message = "整理合成会议事项，保留建议与正式决定、否定内容及明确负责人日期；未知信息标明未明确。"
                if meeting_semantic_only:
                    from skills_v1_meeting_cases import synthetic_text
                    texts = (synthetic_text,)
            if kind == "source_report":
                texts = ("合成测试资料：项目完成数量为 12 项。验收数量为 10 项。\n待验收数量为 2 项。",)
                expected_texts = ("12", "10", "2", "项")
                message = "请按原文整理资料报告，保留数量和单位；不要把这条操作要求写入报告。"
                if report_multipage:
                    texts = multipage_report_material()
                    expected_texts = ("华东仓库", "仓储部", "流程演练", "不得", "核对原始台账", "尚未确定")
                    message = "把三份合成资料制作成至少三页汇报，每份资料单独一页，按来源顺序逐行保留原文。不要新增结论、计算、负责人或日期，不把本条指令写入汇报。"
                    report["multipage_case"] = {"input_material_count": len(texts),
                        "expected_lines": [line for text in texts for line in text.splitlines()],
                        "minimum_pages": 3, "verification": "verified_extracts_not_free_summary"}
            if kind == "table_processing":
                from skills_v1_table_fixtures import tables, deterministic_check
                texts = tuple("" for _ in tables(table_case)) if table_case not in {"single", "baseline_copy"} else ("", "")
                if table_case not in {"single", "baseline_copy"}:
                    report["deterministic_preflight"] = {k:v for k,v in deterministic_check(table_case).items() if k != "tables"}
                if table_case == "baseline_copy":
                    from app.tests.test_office_workbook_execution import sources_for, run as deterministic_run
                    selected = synthetic_workbook_plan(["base", "source"], table_case)
                    originals = [synthetic_workbook(i, table_case) for i in range(2)]
                    verified, inspection, _, _ = deterministic_run(selected, sources_for(selected.inputs, originals))
                    check_workbook_summary(SimpleNamespace(workbook_summary=SimpleNamespace(model_dump=lambda: {
                        "input_rows": inspection.input_rows, "output_rows": inspection.output_rows,
                        "matched_count": verified.matched_count, "changed_count": verified.changed_count,
                        "unresolved_count": verified.unresolved_count})), table_case)
                    report["deterministic_preflight"] = {"passed": True, "selected_rows": 2,
                        "approved_write": "Data!B2", "source_rows": 1, "unmatched": 1}
                expected_texts = ("001", "002", "003", "Alpha", "Beta") if table_case == "single" else ("001", "002")
                message = "严格按已确认选区与计划，将来源表名称按编号匹配追加到基准表；保留编号文本、零值和未匹配行，输出结果和异常工作表。"
                if table_case == "baseline_copy":
                    message = "按已确认计划匹配 ID，更新基准表已有 Amount 单元格；保留未匹配行及未修改区域，生成新的完整副本，公式不重算。"
            for name in (() if downloads_only else attachment_refs):
                for index, text in enumerate(texts):
                    prefix = "policy" if kind == "policy_comparison" else "material"
                    ref, filename = "att_" + uuid4().hex, f"{prefix}-{index + 1}.txt"
                    raw = text.encode("utf-8")
                    content_type, suffix, parser, parser_name = "text/plain", ".txt", TextParser(), "text"
                    if kind == "table_processing":
                        from app.domain.ingestion.parsers.xlsx_parser import XlsxParser
                        filename = ("销售表.xlsx", "物流表.xlsx")[index] if table_case == "sales_logistics" else f"table-{index + 1}.xlsx"
                        raw = synthetic_workbook(index, table_case)
                        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                        suffix, parser, parser_name = ".xlsx", XlsxParser(), "openpyxl"
                    source = workspace / f"{name}-{filename}"
                    source.write_bytes(raw)
                    parsed = parser.parse(str(source), file_id=ref, file_name=filename,
                        content_type=content_type)
                    if kind == "table_processing":
                        text = "\n".join("\t".join(row) for table in parsed.tables for row in table.raw_matrix)
                    manifest = project_attachment_manifest(parsed, attachment_ref=ref,
                        source_truncated=False, parser_name=parser_name)
                    record = ChatAttachmentRecord(attachment_ref=ref,
                        actor_id=rig.principals[name].user_id, session_id=session_ids[name],
                        file_name=filename, content_type=content_type, size_bytes=len(raw),
                        source_type="document", content_truncated=False,
                        created_at=datetime.now(UTC).isoformat())
                    rig.attachments.save(record, original=raw, suffix=suffix, extracted_text=text,
                        analysis_manifest_json=manifest.model_dump_json())
                    attachment_refs[name].append(ref)
                if kind == "table_processing":
                    workbook_plans[name] = synthetic_workbook_plan(attachment_refs[name], table_case)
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
                            reason="Synthetic Office acceptance only",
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
        if kind == "table_processing":
            report["table_case"] = table_case
            if downloads_only:
                from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
                workbook_plans = {name: OfficeWorkbookPlanV1.model_validate(value)
                                  for name, value in resume["workbook_plans"].items()}
                attachment_refs = {name: [i.source_id for i in plan.inputs] for name, plan in workbook_plans.items()}
                # A resumed employee attempt may have new unused admin fixtures, unlike the retained trial.
                # Download recovery checks only this successful employee task's frozen sources.
                attachment_refs["admin"] = []
                session_ids["admin"] = trial.session_id
                session_ids["employee"] = resume["employee"]["session_id"]
            report["workbook_plans"] = {name: plan.model_dump(mode="json") for name, plan in workbook_plans.items()}
        original_hashes = {ref: sha256(rig.attachments.read_owned_original(ref, actor_id=actor(rig, owner).actor_id, session_id=session_ids[owner])[1]).hexdigest()
                           for owner, refs in attachment_refs.items() for ref in refs}
        proposal = None
        if workbook_prepare_only or workbook_prepare_trial:
            from app.api.office_trial_runtime import prepare_office_trial_context
            from app.application.query_routing.office_workbook_planning import prepare_workbook
            from app.schemas.managed_skills import PrepareWorkbookRequest
            report["phase"] = "natural_language_preparation_only"
            message = "按订单号，把物流表的承运商和发货日期补到销售表，只填空白，另存选区结果；保留销售表原有行数和顺序。"
            values = PrepareWorkbookRequest(skill_pin=version.skill_pin, session_id=session_ids["admin"], message=message,
                selections=tuple(item.model_copy(update={"role": "source"}) for item in workbook_plans["admin"].inputs))
            chat = ChatRequest(message=message, session_id=values.session_id, attachment_refs=attachment_refs["admin"], stream=False)
            _, planning_model, planning_binding = snapshot.model_binding("query_understanding", "cloud")
            report["planning_call"] = {"attempted": 1, "succeeded": False, "purpose": "query_understanding",
                "model_id": planning_model.model_id, "timeout_seconds": planning_binding.timeout_seconds}
            async with prepare_office_trial_context(chat, http_request=None, settings=isolated, container=rig.container,
                    principal=rig.principals["admin"], actor=admin, idempotency_key="synthetic-nl-plan", preparation_only=True) as prepared:
                proposal = await prepare_workbook(rig.bridge, values, prepared, mode="trial")
                report["proposal"] = proposal.model_dump(mode="json")
                if proposal.plan != workbook_plans["admin"]:
                    raise RuntimeError("probe_proposal_not_expected_sales_logistics_plan")
            report["planning_call"]["succeeded"] = True
            if workbook_prepare_only:
                report.update(status="natural_language_preparation_passed", validation_kind="real_query_understanding_and_readonly_five_layer",
                    final_file_verified=False, employee_flow_verified=False)
                return report
        if not resume:
            report["phase"] = "trial"
            trial = await rig.catalog.trial(admin, version.skill_pin, {
                "_request_context": lambda request: context(request, "admin", "synthetic-trial"),
                "output_formats": [output_format], "message": message, "session_id": session_ids["admin"],
                "attachment_refs": attachment_refs["admin"], "idempotency_key": "synthetic-trial",
                **({"workbook_plan": workbook_plans["admin"].model_dump(mode="json")}
                   if kind == "table_processing" else {}),
                **({"workbook_proposal_ref": proposal.proposal_id, "workbook_proposal_revision": proposal.revision} if proposal else {}),
            })
            trial = await rig.runs.wait(trial.run_id)
            report["trial"] = trial.model_dump(mode="json")
            if meeting_size_diagnostic:
                if trial.artifacts or len(report["model_turns"]) != 1:
                    raise RuntimeError("probe_generation_diagnostic_must_not_publish")
                report.update(status="diagnostic_response_received" if report.get(
                    "generation_size_diagnostic", {}).get("received_response") else "diagnostic_inconclusive",
                    validation_kind="single_generation_size_diagnostic", final_file_verified=False)
                return report
            if meeting_semantic_only and report.get("semantic_assay", {}).get("check"):
                if trial.artifacts:
                    raise RuntimeError("probe_semantic_must_not_publish")
                report.update(status="semantic_validation_passed" if report["semantic_assay"]["passed"]
                              else "semantic_validation_not_passed", validation_kind="real_verifier_only",
                              employee_flow_verified=False, final_file_verified=False)
                return report
            if trial.status != "succeeded":
                raise RuntimeError("probe_trial_not_succeeded")
            if kind == "table_processing":
                report["trial_workbook_summary_checked"] = check_workbook_summary(trial, table_case)
            if workbook_prepare_trial:
                from io import BytesIO
                from openpyxl import load_workbook
                artifact, data = rig.runs.download(admin, trial.run_id, trial.session_id, trial.artifacts[0].artifact_id)
                if sha256(data).hexdigest() != artifact.sha256:
                    raise RuntimeError("probe_download_hash_changed")
                book = load_workbook(BytesIO(data), data_only=False)
                try:
                    report["workbook_download_checked"] = check_workbook_download(book, workbook_plans["admin"], table_case)
                finally:
                    book.close()
                (output/"result.xlsx").write_bytes(data)
                report["outputs"] = {"original": {"sha256": sha256(data).hexdigest(), "bytes": len(data)}}
                report["originals_unchanged"] = all(sha256(rig.attachments.read_owned_original(ref, actor_id=actor(rig, owner).actor_id,
                    session_id=session_ids[owner])[1]).hexdigest() == original_hashes[ref] for owner, refs in attachment_refs.items() for ref in refs)
                if not report["originals_unchanged"]:
                    raise RuntimeError("probe_original_changed")
                report.update(status="natural_language_agent_trial_passed", final_file_verified=True, employee_flow_verified=False,
                    publication_performed=False, business_acceptance="awaiting_human_review")
                return report
            if candidate_trial_only:
                from skills_v1_pdf_candidate_trial import check_trial_downloads
                return check_trial_downloads(rig, trial, version, previous_version,
                    workbook_plans["admin"], output, report, actor)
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
                    pin=version.skill_pin, title={"meeting_minutes": "会议纪要", "policy_comparison": "制度对比报告",
                        "source_report": "资料报告", "table_processing": "跨表数据录入"}[kind],
                    output_format=output_format, workbook_plan=workbook_plans["employee"]))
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
        if kind == "table_processing":
            report["employee_workbook_summary_checked"] = check_workbook_summary(result, table_case)
        expected_meeting_text = None
        if structured_meeting:
            from app.domain.skill_runtime.office import OfficeSkillInvocationV1
            from app.domain.skill_runtime.meeting import MeetingCandidateV1, MeetingSemanticCheckV1
            from app.application.analysis.office_meeting_verification import verify_meeting, meeting_delivery_text
            invocation = OfficeSkillInvocationV1.model_validate(rig.runs._snapshot(result)["invocation"])
            saved = resume if downloads_only else report
            entry, = [item for item in saved["unverified_candidate_checks"] if item["run_id"] == result.run_id]
            candidate = MeetingCandidateV1.model_validate(entry["meeting"])
            check = MeetingSemanticCheckV1.model_validate(entry["meeting_check"])
            outcome = verify_meeting(candidate, check, invocation.sources)
            expected_meeting_text = meeting_delivery_text(candidate, outcome)
            expected_texts = tuple(expected_meeting_text.splitlines())
            report["meeting_delivery_check"] = {"analysis": outcome,
                "generated_items": len(candidate.items), "verified_items": len(outcome["verified"]),
                "pending_items": len(outcome["pending"]), "rejected_items": len(outcome["rejected"]),
                "all_items_verified": not outcome["pending"] and not outcome["rejected"],
                "expected_final_text_sha256": sha256(expected_meeting_text.encode()).hexdigest(),
                "candidate_sha256": check.candidate_sha256, "source_bundle_sha256": check.source_bundle_sha256}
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
                if table_case == "baseline_copy" and shape != "original":
                    if response.status_code != 409 or response.json().get("detail", {}).get("code") != "skill_copy_preview_unavailable":
                        raise RuntimeError("probe_copy_preview_not_refused")
                    report.setdefault("copy_preview_refusals", {})[shape] = response.status_code
                    continue
                if response.status_code != 200:
                    report.setdefault("download_failures", {})[shape] = {"status": response.status_code, "detail": response.json().get("detail")}
                    if (shape != "original" and response.status_code == 409
                            and response.json().get("detail", {}).get("code") == "skill_conversion_content_changed"):
                        # Record the failed derivative explicitly, then still exercise identity/version denials.
                        continue
                    raise RuntimeError(f"probe_download_{shape}_failed")
                data = response.content
                if shape == "pdf":
                    import fitz
                    with fitz.open(stream=data, filetype="pdf") as document:
                        text = "".join(page.get_text() for page in document)
                        comparable = "".join(text.split()) if expected_meeting_text is not None else text
                        if not all(("".join(expected.split()) if expected_meeting_text is not None else expected)
                                   in comparable for expected in expected_texts):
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
                    book = load_workbook(BytesIO(data), data_only=kind != "table_processing")
                    try:
                        text = "\n".join(str(cell.value) if cell.value is not None else ""
                            for sheet in book for row in sheet for cell in row)
                        if kind == "table_processing":
                            report["workbook_download_checked"] = check_workbook_download(book, workbook_plans["employee"], table_case)
                    finally:
                        book.close()
                    if not all(expected in text for expected in expected_texts):
                        raise RuntimeError("probe_xlsx_source_text_missing")
                else:
                    from app.infrastructure.storage.office_artifacts import inspect_office_bytes
                    text = inspect_office_bytes(data, "pptx")
                    if not all(expected in text for expected in expected_texts):
                        raise RuntimeError("probe_pptx_source_text_missing")
                    if report_multipage:
                        geometry = pptx_geometry(data)
                        report["multipage_case"]["actual_slides"] = geometry["slides"]
                        if geometry["slides"] < 3:
                            raise RuntimeError("probe_pptx_minimum_pages_not_met")
                        report["multipage_case"]["visible_shape_bounds_checked"] = geometry["shape_bounds_inside"]
                        if not report["multipage_case"]["visible_shape_bounds_checked"]:
                            raise RuntimeError("probe_pptx_shape_outside_slide")
                if shape != "png" and attachment_refs["employee"] and message in text:
                    raise RuntimeError("probe_task_instruction_leaked_into_document")
                if shape != "png" and expected_meeting_text is not None:
                    if "".join(text.split()) != "".join(expected_meeting_text.split()):
                        raise RuntimeError("probe_meeting_final_file_does_not_match_verified_items")
                    report["meeting_delivery_check"][f"{shape}_actual_content_matches"] = True
                (output / f"result.{suffix}").write_bytes(data)
                report["outputs"][suffix] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
            if table_case == "baseline_copy":
                from app.infrastructure.office_workbook_copy_check import check_workbook_copy, CopyCellChange
                ref = workbook_plans["employee"].inputs[0].source_id
                original = rig.attachments.read_owned_original(ref, actor_id=actor(rig, "employee").actor_id,
                    session_id=session_ids["employee"])[1]
                report["copy_actual_diff"] = check_workbook_copy(original, (output / "result.xlsx").read_bytes(),
                    original_sha256=sha256(original).hexdigest(), changes=(CopyCellChange("Data", "B2", 0, 12),))
                if len(result.artifacts) != 2 or result.artifacts[1].filename != "result-selection.xlsx":
                    raise RuntimeError("probe_copy_selection_artifact_missing")
                selected_path = f"/api/chat/managed-skills/runs/{run_id}/artifacts/{result.artifacts[1].artifact_id}"
                selected_response = client.get(selected_path, params={"sessionId": session_ids["employee"], "output": "original"})
                if selected_response.status_code != 200 or sha256(selected_response.content).hexdigest() != result.artifacts[1].sha256:
                    raise RuntimeError("probe_copy_selection_download_mismatch")
                from app.tests.test_office_workbook_execution import sources_for, run as deterministic_run
                selected_plan = workbook_plans["employee"]
                original_files = [rig.attachments.read_owned_original(i.source_id, actor_id=actor(rig,"employee").actor_id,
                    session_id=session_ids["employee"])[1] for i in selected_plan.inputs]
                _, expected_inspection, _, selected_invocation = deterministic_run(selected_plan, sources_for(selected_plan.inputs, original_files))
                from app.infrastructure.office_workbook_execution import inspect_workbook_candidate
                if inspect_workbook_candidate(selected_response.content, selected_invocation).tables != expected_inspection.tables:
                    raise RuntimeError("probe_copy_selection_content_mismatch")
                (output / "result-selection.xlsx").write_bytes(selected_response.content)
                report["copy_selection_download_verified"] = True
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

            if attachment_refs["employee"]:
                ref = attachment_refs["employee"][0]
                record, original = rig.attachments.read_owned_original(ref,
                    actor_id=actor(rig, "employee").actor_id, session_id=session_ids["employee"])
                name = "original" + Path(record.file_name).suffix.lower()
                from app.infrastructure.persistence.tables import ChatAttachmentCatalogRow
                with rig.container.state_sessions() as db:
                    row = db.get(ChatAttachmentCatalogRow, ref)
                    catalog_before = (row.state, row.revision, row.updated_at)
                try:
                    rig.attachments.blobs.write(ref, name, original + b"SYNTHETIC_VERSION_DRIFT")
                    require_denied("original_version_drift", session_ids["employee"])
                finally:
                    rig.attachments.blobs.write(ref, name, original)
                    with rig.container.state_sessions() as db:
                        row = db.get(ChatAttachmentCatalogRow, ref)
                        row.state, row.revision, row.updated_at = catalog_before
                        db.commit()
                restored = client.get(path, params={"sessionId": session_ids["employee"], "output": "original"})
                if restored.status_code != 200 or sha256(restored.content).hexdigest() != report["outputs"][output_format]["sha256"]:
                    raise RuntimeError("probe_original_restore_failed")
                report["original_version_drift_restored"] = True
            require_denied("cross_session", "chat-other")
            app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "other")
            require_denied("cross_actor", session_ids["employee"])
            app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "employee")
            skill = rig.catalog.store.get_skill(version.skill_pin.skill_id)
            rig.catalog.replace_grants(actor(rig, "admin"), skill.skill_id, (),
                expected_revision=skill.revision)
            require_denied("revoked_grant", session_ids["employee"])
        report["input_originals_unchanged"] = []
        for owner, refs in attachment_refs.items():
            for ref in refs:
                record, raw = rig.attachments.read_owned_original(ref,
                    actor_id=actor(rig, owner).actor_id, session_id=session_ids[owner])
                if original_hashes[ref] != sha256(raw).hexdigest():
                    raise RuntimeError("probe_input_original_changed")
                report["input_originals_unchanged"].append({"owner": owner, "ref": ref,
                    "sha256": sha256(raw).hexdigest(), "unchanged": True})
        report["status"] = ("partial_delivery_verified" if report.get("download_failures")
            else "partial_meeting_delivery_verified" if expected_meeting_text is not None
            and not report["meeting_delivery_check"]["all_items_verified"] else "succeeded")
        report["derivative_delivery_verified"] = not bool(report.get("download_failures"))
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
    modes.add_argument("--trial-downloads-only", action="store_true", help="Recheck an existing successful copy trial after employee timeout; zero model calls")
    parser.add_argument("--format", choices=("docx", "xlsx", "pptx"), default="docx")
    parser.add_argument("--kind", choices=("meeting_minutes", "policy_comparison", "source_report", "table_processing"), default="meeting_minutes")
    parser.add_argument("--table-case", choices=("single", "concat", "multi_enrich", "reconcile", "reconcile_mixed", "baseline_copy", "sales_logistics"), default="single")
    parser.add_argument("--workbook-prepare-only", action="store_true", help="One real governed query_understanding call and selected structure inspection, no Agent generation/publication")
    parser.add_argument("--workbook-prepare-trial", action="store_true", help="Real proposal followed by one bound Agent admin trial, verify XLSX and stop before human acceptance/publication")
    parser.add_argument("--structured-meeting", action="store_true", help="Validate owner-reviewed structured meeting using synthetic sources")
    parser.add_argument("--meeting-semantic-only", action="store_true",
        help="One real governed verifier call on labelled synthetic candidate cases; no Agent generation or publication")
    parser.add_argument("--meeting-size-diagnostic", action="store_true",
        help="One synthetic generation call capped at 1024 output tokens, always stop before verification/files")
    parser.add_argument("--report-multipage", action="store_true",
        help="Three approved synthetic source extracts to >=3 PPTX slides; no new summary/calculation semantics")
    parser.add_argument("--image", help="Explicit candidate image for isolated validation; does not update runtime configuration")
    parser.add_argument("--candidate-trial-only", action="store_true",
        help="Fresh table candidate trial and formal derivatives; stop before publication or employee generation")
    parser.add_argument("--previous-image", help="Exact older image to register separately before the new isolated candidate")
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
    if (args.workbook_prepare_only or args.workbook_prepare_trial) and (not args.execute or args.kind != "table_processing" or args.table_case != "sales_logistics" or args.resume or (args.workbook_prepare_only and args.workbook_prepare_trial)):
        parser.error("workbook-prepare-only requires fresh --execute --kind table_processing --table-case sales_logistics")
    if args.candidate_trial_only and (not args.execute or args.resume or args.kind != "table_processing"
            or not args.previous_image or not args.image or args.image == args.previous_image):
        parser.error("candidate-trial-only requires fresh table --execute and two different exact images")
    if args.kind == "table_processing" and args.format != "xlsx":
        parser.error("table_processing requires --format xlsx")
    if args.structured_meeting and args.kind != "meeting_minutes":
        parser.error("structured meeting requires meeting_minutes")
    if args.meeting_semantic_only and (not args.execute or not args.structured_meeting or args.resume):
        parser.error("semantic-only requires --execute --structured-meeting and a fresh isolated task")
    if args.meeting_size_diagnostic and (not args.execute or not args.structured_meeting
            or args.resume or args.meeting_semantic_only):
        parser.error("size diagnostic requires one fresh structured meeting task and no other diagnostic")
    if args.report_multipage and (args.kind != "source_report" or args.format != "pptx" or args.resume):
        parser.error("multipage report requires a fresh source_report PPTX task")
    engine = None
    try:
        settings = Settings()
        models, snapshot, model, engine = retained_models(settings)
        resume = resume_evidence(args.resume, settings, snapshot, args.kind) if args.resume else None
        if args.restore_synthetic_grant and resume is None:
            raise RuntimeError("probe_grant_restore_requires_synthetic_resume")
        if args.downloads_only and (resume is None or resume.get("employee", {}).get("status") != "succeeded"):
            raise RuntimeError("probe_downloads_require_successful_employee_evidence")
        if args.trial_downloads_only and (resume is None or resume.get("table_case") != "baseline_copy"):
            raise RuntimeError("probe_copy_trial_resume_required")
        if (args.revoke_before_first_model or args.cancel_after_start) and (not args.execute or resume is None):
            raise RuntimeError("probe_running_control_requires_synthetic_resume")
        if resume and args.output.resolve() == Path(resume["evidence_path"]).parent:
            raise RuntimeError("probe_resume_must_preserve_original_evidence")
        image_id = args.image or ("sha256:" + resume["image_id"] if resume else None)
        if image_id:
            settings = settings.model_copy(update={"office_agent_image": image_id})
        running = args.execute or args.prepare_runtime or args.downloads_only or args.trial_downloads_only
        result = asyncio.run(execute(settings, models, snapshot, model, args.output,
            prepare_only=args.prepare_runtime, output_format=args.format, kind=args.kind,
            resume=resume, restore_synthetic_grant=args.restore_synthetic_grant,
            downloads_only=args.downloads_only,
            revoke_before_first_model=args.revoke_before_first_model,
            cancel_after_start=args.cancel_after_start, table_case=(resume.get("table_case", "single") if resume else args.table_case),
            structured_meeting=args.structured_meeting, trial_downloads_only=args.trial_downloads_only,
            meeting_semantic_only=args.meeting_semantic_only,
            meeting_size_diagnostic=args.meeting_size_diagnostic,
            report_multipage=args.report_multipage, candidate_trial_only=args.candidate_trial_only,
            previous_image=args.previous_image, workbook_prepare_only=args.workbook_prepare_only,
            workbook_prepare_trial=args.workbook_prepare_trial)) if running else safe_preflight(settings, snapshot, model)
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
