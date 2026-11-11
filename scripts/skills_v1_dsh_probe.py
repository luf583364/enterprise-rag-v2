"""Real, credential-free DSH Office deployment probe (synthetic inputs only).

Run with the isolated DSH interpreter. --prepare explicitly downloads official
resources; without it this script makes no network requests. Each attempt gets
a fresh directory. JSON records failures as failures, never simulated success.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "apps/api/.dsh-resources"
OUTPUTS = ROOT / "apps/api/.dsh-validation"


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def save(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def terminate_tree(process: subprocess.Popen) -> None:
    if os.name == "nt":
        taskkill = Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"
        subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, timeout=15, check=False)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()


def invoke(python: Path, stage: str, run: Path, timeout: int) -> dict:
    started = time.monotonic()
    env = {**os.environ, "DSH_RESOURCE_CACHE": str(CACHE),
           "DSH_RESOURCE_DOWNLOAD_TIMEOUT_MS": "120000", "PYTHONUTF8": "1",
           "DSH_RUNTIME_MODE": "exe"}
    env.pop("DSH_OFFICE_SIDECAR", None)
    # No model/agent operation is performed. Do not pass unrelated API credentials
    # into workers or record environment contents in the verification artifacts.
    for key in list(env):
        if any(part in key.upper() for part in ("API_KEY", "AUTH_TOKEN", "ACCESS_TOKEN")):
            env.pop(key)
    command = [str(python), str(Path(__file__).resolve()), "--worker", stage, "--run", str(run)]
    process = subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               start_new_session=os.name != "nt")
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        terminate_tree(process)
        stdout, stderr = process.communicate(timeout=15)
    result = {"stage": stage, "ok": process.returncode == 0 and not timed_out,
              "exit_code": process.returncode, "timed_out": timed_out,
              "elapsed_seconds": round(time.monotonic() - started, 3),
              "stdout": stdout.decode("utf-8", errors="replace"),
              "stderr": stderr.decode("utf-8", errors="replace")}
    save(run / f"{stage}.process.json", result)
    print(f"{stage}: {'PASS' if result['ok'] else 'FAIL'} ({result['elapsed_seconds']} s)", flush=True)
    return result


def record_installation(run: Path) -> dict:
    import deepseek_harness_runtime as runtime

    executable = runtime.bundled_runtime_path()
    # This probe currently targets the owner's Windows x64 verification machine.
    assert sys.platform == "win32", "Use the platform-specific deployment probe on other platforms"
    manifest_path = executable.parent / "win-x64/downloads.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    save(run / "downloads.manifest.json", manifest)
    root = runtime.bundled_package_dir()
    metadata = json.loads((root / "deepseek-harness-runtime.json").read_text(encoding="utf-8"))
    skills = executable.parent / "win-x64/office-skills"
    result = {
        "sdk_version": importlib.metadata.version("deepseek-harness-sdk"),
        "runtime_version": importlib.metadata.version("deepseek-harness-runtime-bin"),
        "runtime_package_metadata": metadata,
        "download_manifest_version": manifest["version"],
        "download_manifest_sha256": digest(manifest_path),
        "resource_identity": manifest["identity"],
        "runtime_executable_sha256": digest(executable),
        "official_skill_sha256": {str(p.relative_to(skills)): digest(p)
                                   for p in sorted(skills.rglob("SKILL.md"))},
        "cache": str(CACHE),
    }
    assert result["sdk_version"] == result["runtime_version"]
    save(run / "installation.json", result)
    return result


def make_fixtures(run: Path) -> None:
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Font, PatternFill
    from pptx import Presentation
    from pptx.util import Inches, Pt as SlidePt

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Microsoft YaHei"
    normal.font.size = Pt(12)
    normal.element.get_or_add_rPr().append(OxmlElement("w:rFonts"))
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    doc.add_heading("SYNTHETIC / 合成会议纪要", 0)
    doc.add_paragraph("仅用于本地功能验证，不包含客户资料。")
    doc.add_paragraph("Amount A: 120; Amount B: 80; Total: 200.")
    doc.add_paragraph("行动项：核对测试合计。负责人：测试员。截止日期：待确认。")
    doc.save(run / "synthetic.docx")
    reopened = Document(run / "synthetic.docx")
    text = "\n".join(p.text for p in reopened.paragraphs)
    assert "Total: 200" in text and "待确认" in text

    book = Workbook()
    sheet = book.active
    sheet.title = "Synthetic"
    for row in [("SYNTHETIC", "Amount"), ("A", 120), ("B", 80),
                ("Total", "=SUM(B2:B3)"), ("Rate", 0.13), ("Tax", "=B4*B5")]:
        sheet.append(row)
    sheet.column_dimensions["A"].width = 22
    sheet.column_dimensions["B"].width = 18
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="31594E")
    book.save(run / "synthetic.xlsx")
    assert load_workbook(run / "synthetic.xlsx", data_only=False).active["B4"].value == "=SUM(B2:B3)"
    assert load_workbook(run / "synthetic.xlsx", data_only=True).active["B4"].value is None

    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    for title, body in [
        ("SYNTHETIC / 合成演示", "Amount A: 120\nAmount B: 80\nTotal: 200"),
        ("Validation / 验证范围", "Editable slides\nFormula result: 200\nTax: 26\n截止日期：待确认"),
    ]:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
        for shape in slide.shapes:
            if shape.has_text_frame:
                for paragraph in shape.text_frame.paragraphs:
                    paragraph.font.name = "Microsoft YaHei"
                    paragraph.font.size = SlidePt(28)
    deck.save(run / "synthetic.pptx")
    reopened_deck = Presentation(run / "synthetic.pptx")
    assert len(reopened_deck.slides) == 2
    assert "Total: 200" in "\n".join(s.text for slide in reopened_deck.slides
                                      for s in slide.shapes if s.has_text_frame)
    save(run / "fixtures.json", {"authoring_interpreter": sys.executable,
        "libraries": {name: importlib.metadata.version(name)
                      for name in ("python-docx", "python-pptx", "openpyxl")},
        "files": {name: digest(run / name) for name in
                  ("synthetic.docx", "synthetic.xlsx", "synthetic.pptx")},
        "expected": {"total": 200, "tax": 26, "deadline": "待确认"}})


def office_operation(stage: str, run: Path) -> None:
    from deepseek_harness.office import OfficeOptions, convert, recalculate, render_images

    options = OfficeOptions(timeout_ms=60000, max_input_bytes=10_000_000,
                            max_output_bytes=30_000_000)
    if stage == "docx_pdf":
        result = convert(run / "synthetic.docx", run / "synthetic.docx.pdf", options=options)
    elif stage == "xlsx_recalculate":
        result = recalculate(run / "synthetic.xlsx", run / "recalculated.xlsx", options=options)
    elif stage == "pptx_pdf":
        result = convert(run / "synthetic.pptx", run / "synthetic.pptx.pdf", options=options)
    else:
        source = {"docx_images": "synthetic.docx", "xlsx_images": "recalculated.xlsx",
                  "pptx_images": "synthetic.pptx"}[stage]
        result = render_images(run / source, run / stage, dpi=96, max_pages=3,
                               max_pixels=5_000_000, max_dimension=2400, options=options)
    save(run / f"{stage}.result.json", result.model_dump(mode="json"))


def verify_outputs(run: Path) -> None:
    import fitz
    from openpyxl import load_workbook
    from PIL import Image

    checks = {}
    for name in ("docx", "pptx"):
        with fitz.open(run / f"synthetic.{name}.pdf") as pdf:
            extracted = "\n".join(page.get_text() for page in pdf)
            assert len(pdf) == (1 if name == "docx" else 2)
            assert all(token in extracted for token in ("SYNTHETIC", "120", "80", "200", "待确认")), extracted
            (run / f"{name}.extracted.txt").write_text(extracted, encoding="utf-8")
            checks[name] = {"page_count": len(pdf), "text_values_verified": True}
    values = load_workbook(run / "recalculated.xlsx", data_only=True).active
    formulas = load_workbook(run / "recalculated.xlsx", data_only=False).active
    assert values["B4"].value == 200, values["B4"].value
    assert values["B6"].value == 26, values["B6"].value
    assert formulas["B4"].value == "=SUM(B2:B3)"
    assert formulas["B6"].value == "=B4*B5"
    checks["xlsx"] = {"total": values["B4"].value, "tax": values["B6"].value,
                       "formulas_preserved": True}
    for stage in ("docx_images", "xlsx_images", "pptx_images"):
        result = json.loads((run / f"{stage}.result.json").read_text(encoding="utf-8"))
        assert result["source_sha256"] == digest(Path(result["input_path"]))
        assert result["images"]
        for rendered in result["images"]:
            path = Path(rendered["path"])
            assert path.resolve().is_relative_to(run.resolve())
            assert path.stat().st_size == rendered["byte_length"]
            with Image.open(path) as preview:
                preview.load()
                assert preview.format == "PNG"
                assert preview.size == (rendered["width"], rendered["height"])
                assert preview.width > 100 and preview.height > 100
        checks[stage] = {"openable_images": len(result["images"]), "source_hash_verified": True}
    save(run / "verification.json", checks)


def worker(stage: str, run: Path) -> None:
    if stage in ("primary", "office"):
        import deepseek_harness_runtime as runtime
        path = (runtime.download_primary_runtime() if stage == "primary"
                else runtime.download_office())
        assert path.resolve().is_relative_to(CACHE.resolve())
        save(run / f"{stage}.resource.json", {"path": str(path)})
        print(path)
    elif stage == "fixtures":
        make_fixtures(run)
    elif stage == "verify":
        verify_outputs(run)
    else:
        office_operation(stage, run)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="Explicitly download both official resource sets")
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--run", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--validator-python", type=Path,
                        default=ROOT / "apps/api/.venv/Scripts/python.exe")
    parser.add_argument("--authoring-python", type=Path,
                        help="Explicit alternative authoring interpreter; does not make primary runtime ready")
    args = parser.parse_args()
    if sys.flags.optimize:
        parser.error("Assertions are required: do not run with -O / PYTHONOPTIMIZE")
    if args.worker:
        assert args.run and args.run.resolve().is_relative_to(OUTPUTS.resolve())
        worker(args.worker, args.run)
        return 0
    os.environ["DSH_RESOURCE_CACHE"] = str(CACHE)
    os.environ.pop("DSH_OFFICE_SIDECAR", None)
    run = OUTPUTS / (time.strftime("office-probe-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8])
    run.mkdir(parents=True, exist_ok=False)
    print(f"Artifacts: {run}", flush=True)
    installation = record_installation(run)
    results = []
    if args.prepare:
        for stage in ("primary", "office"):
            results.append(invoke(Path(sys.executable), stage, run, 600))
    resource_root = CACHE / installation["resource_identity"]
    primary = resource_root / "primary/primary-runtime"
    if (run / "primary.resource.json").exists():
        primary = Path(json.loads((run / "primary.resource.json").read_text(encoding="utf-8"))["path"])
    official_authoring = primary / "dependencies/python/python.exe"
    primary_marker = primary.parent / "complete"
    primary_ready = (official_authoring.is_file() and (primary / "runtime.json").is_file()
                     and primary_marker.is_file()
                     and primary_marker.read_text(encoding="utf-8") == installation["resource_identity"])
    office_marker = resource_root / "office/complete"
    office_ready = (office_marker.is_file()
                    and office_marker.read_text(encoding="utf-8") == installation["resource_identity"])
    save(run / "resource-state.json", {
        "official_primary_ready": primary_ready, "office_ready": office_ready,
        "office_files_sha256": {str(path.relative_to(resource_root)): digest(path)
            for path in (resource_root / "office/node/bin/node.exe",
                         resource_root / "office/node_modules/@deepseek-ai/libreoffice-kit/lib/cli.js")
            if path.is_file()},
    })
    authoring = args.authoring_python.resolve() if args.authoring_python else official_authoring
    if authoring.is_file():
        fixtures = invoke(authoring, "fixtures", run, 60)
        results.append(fixtures)
        if fixtures["ok"]:
            for stage in ("docx_pdf", "xlsx_recalculate", "pptx_pdf", "docx_images", "xlsx_images", "pptx_images"):
                results.append(invoke(Path(sys.executable), stage, run, 90))
            if all(r["ok"] for r in results):
                results.append(invoke(args.validator_python.resolve(), "verify", run, 60))
    else:
        results.append({"stage": "fixtures", "ok": False,
                        "reason": f"Official authoring interpreter unavailable: {authoring}"})
    office_ok = office_ready and bool(results) and all(result["ok"] for result in results if result["stage"] != "primary")
    ok = office_ok and primary_ready
    save(run / "summary.json", {"ok": ok, "deterministic_office_ok": office_ok,
                                "official_primary_ready": primary_ready,
                                "authoring_mode": "explicit_alternative" if args.authoring_python else "official_primary",
                                "synthetic_only": True, "model_requests": 0,
                                "run": str(run), "stages": results})
    print(f"Overall: {'PASS' if ok else 'FAIL'}; {run / 'summary.json'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
