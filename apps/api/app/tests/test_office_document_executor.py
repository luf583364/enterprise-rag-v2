"""Fixed worker integration: synthetic files only, with no Agent or model calls."""

import asyncio
from datetime import UTC, datetime
import errno
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from openpyxl import Workbook, load_workbook
from PIL import Image

from app.application.orchestration.office_skill_primary import compile_office_request
from app.application.orchestration.office_skill_runtime import (
    admit_office_candidate,
    verify_office_evidence,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.infrastructure import office_document_executor
from app.infrastructure.office_document_executor import (
    OfficeDocumentError,
    OfficeDocumentExecutor,
    OfficeDocumentOperations,
    _minimal_environment,
    _process_identity,
    build_office_blocks,
)
from app.infrastructure.storage.office_artifacts import OfficeArtifactStore, inspect_office_bytes
from app.tests.test_office_skill_runtime import request, source

API_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = API_ROOT.parents[1]


@pytest.fixture
def real_operations(tmp_path):
    python = API_ROOT / ".venv-dsh" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    cache = API_ROOT / ".dsh-resources"
    if not python.is_file() or not cache.is_dir():
        pytest.skip("explicitly installed Office sidecar is absent; no automatic download")
    return OfficeDocumentOperations(
        python_executable=python, resource_cache=cache, workspace_root=tmp_path / "work"
    )


def test_fixed_worker_resources_and_official_skill_bytes_are_pinned(real_operations):
    hashes = real_operations.health()
    files = real_operations.official_skill_files()
    assert all(len(value) == 64 for value in hashes.values())
    assert all(hashes[name] == sha256(data).hexdigest() for name, data in files)
    assert {"office-docx/SKILL.md", "office-pptx/SKILL.md", "office-xlsx/SKILL.md"} <= dict(
        files
    ).keys()
    worker = real_operations.worker.read_text(encoding="utf-8")
    assert "DeepSeekHarness" not in worker and "download_office(" not in worker


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["docx", "pptx", "xlsx"])
async def test_three_real_primary_files_are_independently_inspected_and_verified(
    real_operations, tmp_path, kind
):
    req = request(sources=(source("会议讨论预算 120 元。\n本周不得新增采购。\n=1+1"),))
    invocation = req.invocation.model_copy(
        update={"output_format": kind, "title": "无依据标题称预算 999 元"}
    )
    req = req.model_copy(update={"invocation": invocation})
    packet = compile_office_request(req, now=datetime.now(UTC))
    callbacks = []
    executor = OfficeDocumentExecutor(
        operations=real_operations,
        artifacts=OfficeArtifactStore(tmp_path / "blobs"),
        require_access=lambda: callbacks.append("access"),
        on_verifying=lambda: callbacks.append("verifying"),
    )
    result = await executor.execute(
        invocation, binding=packet.binding, cancellation=ExecutionCancellation()
    )
    verified = verify_office_evidence(invocation, admit_office_candidate(invocation, result))
    assert verified.verification == "verified_extracts"
    assert "999" not in result.artifacts[0].extracted_text
    assert "=1+1" in result.artifacts[0].extracted_text
    assert callbacks[-1] == "verifying"
    assert not list(real_operations.workspace_root.iterdir())


@pytest.mark.anyio
async def test_real_docx_pdf_png_and_formula_cache_operations(real_operations):
    invocation = request(sources=(source("合成会议预算为 120 元。\n负责人：张三"),)).invocation
    docx = (
        (
            await real_operations.generate(
                "docx", build_office_blocks(invocation), cancellation=ExecutionCancellation()
            )
        )
        .files[0]
        .data
    )
    converted = await real_operations.convert(docx, "docx", cancellation=ExecutionCancellation())
    assert converted.files[0].data.startswith(b"%PDF-")
    assert converted.source_sha256 == sha256(docx).hexdigest()
    import fitz

    pdf = fitz.open(stream=converted.files[0].data, filetype="pdf")
    extracted = "".join(page.get_text() for page in pdf)
    pdf.close()
    assert "120" in extracted and "张三" in extracted
    rendered = await real_operations.render_images(
        docx, "docx", cancellation=ExecutionCancellation()
    )
    assert 1 <= len(rendered.files) <= 4
    image = Image.open(BytesIO(rendered.files[0].data))
    assert image.format == "PNG" and min(image.size) > 100
    workbook, content = Workbook(), BytesIO()
    workbook.active["A1"], workbook.active["A2"], workbook.active["A3"] = 120, 30, "=SUM(A1:A2)"
    workbook.save(content)
    workbook.close()
    recalculated = await real_operations.recalculate(
        content.getvalue(), cancellation=ExecutionCancellation()
    )
    cached = load_workbook(BytesIO(recalculated.files[0].data), data_only=True)
    assert cached.active["A3"].value == 150
    cached.close()
    formulas = load_workbook(BytesIO(recalculated.files[0].data), data_only=False)
    assert formulas.active["A3"].value == "=SUM(A1:A2)"
    formulas.close()
    assert (
        converted.verification_state
        == rendered.verification_state
        == recalculated.verification_state
        == "unverified_operation"
    )


@pytest.mark.anyio
async def test_policy_changes_and_verified_report_lines_remain_source_bound(real_operations):
    for invocation in (
        request(
            kind="policy_comparison",
            sources=(
                source("报销额度 100 元。\n旧条款。"),
                source("报销额度 120 元。\n新条款。", source_id="new"),
            ),
        ).invocation,
        request(
            kind="verified_report",
            sources=(source("已验证数量 128 件。\n均价 25 元。", kind="verified_analysis"),),
        ).invocation,
    ):
        generated = await real_operations.generate(
            "docx", build_office_blocks(invocation), cancellation=ExecutionCancellation()
        )
        text = inspect_office_bytes(generated.files[0].data, "docx")
        assert (
            ("修改前" in text and "修改后" in text)
            if invocation.kind == "policy_comparison"
            else ("128" in text and "25" in text)
        )


@pytest.mark.anyio
async def test_network_formula_is_rejected_before_office_process(real_operations, monkeypatch):
    workbook, content = Workbook(), BytesIO()
    workbook.active["A1"], workbook.active["A2"] = 1, '=WEBSERVICE("http://example.invalid")'
    workbook.save(content)
    workbook.close()

    async def forbidden(*args, **kwargs):
        pytest.fail("unsafe workbook reached native tools")

    monkeypatch.setattr(real_operations, "_call", forbidden)
    with pytest.raises(OfficeDocumentError, match="office_formula_not_allowed"):
        await real_operations.recalculate(content.getvalue(), cancellation=ExecutionCancellation())


def test_operation_formula_gate_preserves_error_and_safe_formula_without_native_tools():
    from app.infrastructure.office_document_executor import _validate_operation_input

    workbook = Workbook()
    workbook.active["A1"] = 1
    for formula, accepted in [
        ("=SUM(A1:A1)", True),
        ('=WEBSERVICE("https://example.invalid")', False),
    ]:
        workbook.active["A2"] = formula
        content = BytesIO()
        workbook.save(content)
        if accepted:
            _validate_operation_input(content.getvalue(), "xlsx")
        else:
            with pytest.raises(OfficeDocumentError, match="office_formula_not_allowed"):
                _validate_operation_input(content.getvalue(), "xlsx")
    workbook.close()


def test_minimal_environment_does_not_inherit_model_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-secret-never-forward")
    monkeypatch.setenv("PYTHONPATH", "untrusted-modules")
    environment = _minimal_environment(tmp_path, tmp_path, Path(sys.executable))
    assert "OPENAI_API_KEY" not in environment and "PYTHONPATH" not in environment
    assert "HTTP_PROXY" not in environment and "HTTPS_PROXY" not in environment
    assert environment["HOME"] == str(tmp_path / "home")


def slow_operations(tmp_path, *, timeout=10):
    worker, marker = tmp_path / "fixture_worker.py", tmp_path / "child.json"
    worker.write_text(
        "import json,os,subprocess,sys,time\n"
        "sys.stdin.buffer.read()\n"
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
        f"open({str(marker)!r},'w').write(json.dumps({{'parent':os.getpid(),'child':child.pid}}))\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    operations = OfficeDocumentOperations(
        python_executable=Path(sys.executable),
        resource_cache=tmp_path,
        workspace_root=tmp_path / "work",
        worker_script=worker,
        timeout_seconds=timeout,
    )
    return operations, marker


async def wait_marker(path):
    for _ in range(100):
        if path.is_file():
            return json.loads(path.read_text())
        await asyncio.sleep(0.025)
    pytest.fail("fixture process did not start")


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["cancel", "timeout", "recovery"])
async def test_actual_process_tree_is_terminated(mode, tmp_path):
    operations, marker = slow_operations(tmp_path, timeout=0.8 if mode == "timeout" else 10)
    cancellation = ExecutionCancellation()
    task = asyncio.create_task(operations._call({"fixture": True}, cancellation, "run-fixture"))
    pids = await wait_marker(marker)
    assert _process_identity(pids["child"]) is not None
    if mode == "cancel":
        cancellation.cancel("OWNER_CANCELLED")
    elif mode == "recovery":
        await operations.cleanup_interrupted(SimpleNamespace(run_id="run-fixture"))
    with pytest.raises(OfficeDocumentError):
        await task
    assert _process_identity(pids["parent"]) is None
    assert _process_identity(pids["child"]) is None
    assert not list(operations.workspace_root.iterdir())
    if mode == "timeout":
        assert cancellation.reason_code == "TOOL_TIMEOUT"


def test_process_identity_handles_exit_during_proc_stat_read(monkeypatch):
    def read_stat(path):
        assert path.as_posix() == "/proc/123/stat"
        raise ProcessLookupError(errno.ESRCH, "No such process")

    monkeypatch.setattr(office_document_executor, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(Path, "read_text", read_stat)

    assert _process_identity(123) is None


@pytest.mark.anyio
async def test_restart_cleanup_never_kills_reused_pid(tmp_path):
    operations, _ = slow_operations(tmp_path)
    workspace = operations.workspace_root / "office-fixture"
    workspace.mkdir()
    (workspace / ".office-process.json").write_text(
        json.dumps(
            {"run_id": "old", "pid": os.getpid(), "created": "not-this-process", "job": "invalid"}
        ),
        encoding="utf-8",
    )
    await operations.cleanup_interrupted(SimpleNamespace(run_id="old"))
    assert _process_identity(os.getpid()) is not None
    assert not workspace.exists()
