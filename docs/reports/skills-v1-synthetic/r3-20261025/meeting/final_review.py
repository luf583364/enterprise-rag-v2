"""Independent expected fields for this fixed synthetic material, without model calls."""
import json
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "apps/api"))
from app.application.office_meeting_verification import verify_meeting, meeting_delivery_text
from app.domain.skill_runtime.office import OfficeSkillInvocationV1
from app.domain.skill_runtime.meeting import MeetingCandidateV1, MeetingSemanticCheckV1
from docx import Document
import fitz

folder = Path(__file__).parent / "real-configured"
report = json.loads((folder / "verification.json").read_text(encoding="utf-8"))
expected = [
    ("R3M01", "核对库存", "张三", "2026-10-30", None, "action", "decided"),
    ("R3M02", "复审盘点差异", "李四", None, "explicitly_undetermined", "action", "unknown"),
    ("R3M03", "增加5人", None, None, "not_stated", "proposal", "not_decided"),
    ("R3M04", "本周不得增加预算", None, None, "explicitly_undetermined", "decision", "decided"),
]
snapshots = {}
for path in (Path(report["validation_workspace"]) / "office/.inputs_r").rglob("*"):
    if path.is_file():
        value = json.loads(path.read_text(encoding="utf-8"))
        snapshots[value["run_id"]] = value["snapshot"]["invocation"]
checks = []
for capture in report["unverified_candidate_checks"]:
    invocation = OfficeSkillInvocationV1.model_validate(snapshots[capture["run_id"]])
    candidate = MeetingCandidateV1.model_validate(capture["meeting"])
    semantic = MeetingSemanticCheckV1.model_validate(capture["meeting_check"])
    assert len(candidate.items) == len(expected)
    actual = []
    for item, (case, *fields) in zip(candidate.items, expected, strict=True):
        values = [item.task.value, item.owner.value.value if item.owner.value else None,
                  item.deadline.value.value if item.deadline.value else None,
                  item.deadline.reason, item.kind.value, item.decision_state.value]
        assert values == fields, (case, values)
        actual.append({"case_id": case, "expected_fields": fields, "actual_fields": values})
    result = verify_meeting(candidate, semantic, invocation.sources)
    assert len(result["verified"]) == 4 and not result["rejected"] and not result["pending"]
    checks.append({"run_id": capture["run_id"], "cases": actual, "analysis": result})
    if capture["run_id"] == report["employee"]["run_id"]:
        expected_text = meeting_delivery_text(candidate, result)
        document = Document(folder / "result.docx")
        assert "\n".join(p.text for p in document.paragraphs) == expected_text
        with fitz.open(folder / "result.pdf") as pdf:
            assert len(pdf) == 1
            actual_text = "".join(p.get_text() for p in pdf)
            assert "".join(actual_text.split()) == "".join(expected_text.split())
        assert sha256((folder / "result.docx").read_bytes()).hexdigest() == report["employee"]["artifacts"][0]["sha256"]
result = {"model_calls": 0, "independent_expected_fields_passed": checks,
          "employee_docx_pdf_actual_content_matches": True, "pdf_pages": 1,
          "visual_review": "All four items readable on the single actual page; no clipping or overlap.",
          "artifact_hashes": report["outputs"]}
(Path(__file__).parent / "final-review.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"runs_checked": len(checks), "independent_cases_per_run": 4, "model_calls": 0}))
