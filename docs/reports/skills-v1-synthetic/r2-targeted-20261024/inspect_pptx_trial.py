"""Zero-model inspection of the successful synthetic trial, never employee acceptance."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT / "scripts")]
from app.domain.agent_run.budget import ExecutionCancellation
from app.infrastructure.office_dsh_executor import DshOfficeRuntime
from app.infrastructure.storage.office_artifacts import inspect_office_bytes
from skills_v1_real_agent_probe import pptx_geometry
import fitz


async def main():
    evidence = Path(__file__).parent / "multipage-source-report/verification.json"
    report = json.loads(evidence.read_text(encoding="utf-8"))
    assert report["synthetic_only"] and report["trial"]["status"] == "succeeded"
    trial = report["trial"]
    artifact, = trial["artifacts"]
    workspace = Path(report["validation_workspace"]).resolve()
    assert workspace.parent == ROOT / "apps/api" and workspace.name.startswith(".oa-")
    source, = (workspace / "office/.artifacts_r").rglob(artifact["sha256"])
    data = source.read_bytes()
    assert sha256(data).hexdigest() == artifact["sha256"]
    text = inspect_office_bytes(data, "pptx")
    assert sha256(text.encode()).hexdigest() == artifact["verified_content_hash"]
    geometry = pptx_geometry(data)
    assert geometry["slides"] >= 3
    bounds = geometry["shape_bounds_inside"]
    out = evidence.parent / "admin-trial-inspection"
    out.mkdir(exist_ok=True)
    (out / "result.pptx").write_bytes(data)
    runtime = DshOfficeRuntime(report["office_image"])
    manifest = runtime.manifest()
    operations = runtime.operations(SimpleNamespace(resource_hashes=manifest["resource_hashes"]))
    converted = await operations.convert(data, "pptx", cancellation=ExecutionCancellation())
    pdf, = converted.files
    assert converted.source_sha256 == artifact["sha256"]
    (out / "result.pdf").write_bytes(pdf.data)
    with fitz.open(stream=pdf.data, filetype="pdf") as document:
        pages = [page.get_text() for page in document]
        assert len(document) == geometry["slides"]
        coverage = "".join("".join(pages).split()) == "".join(text.split())
        for number, page in enumerate(document, 1):
            page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5)).save(out / f"page-{number}.png")
    result = {"model_calls": 0, "run_id": trial["run_id"], "mode": "trial_not_employee",
        "pptx_sha256": artifact["sha256"], "pdf_sha256": sha256(pdf.data).hexdigest(),
        "image": report["office_image"], "slides": geometry["slides"], "pdf_pages": len(pages),
        "all_page_content_exact": coverage, "all_shape_bounds_inside": bounds,
        "quality_status": "passed" if bounds and coverage else "rejected",
        "input_material_count": report["multipage_case"]["input_material_count"],
        "employee_status": report["employee"]["status"], "employee_error": report["employee"]["error_code"],
        "employee_flow_verified": False, "artifact_inspection_not_authorized_http_download": True}
    (out / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    asyncio.run(main())
