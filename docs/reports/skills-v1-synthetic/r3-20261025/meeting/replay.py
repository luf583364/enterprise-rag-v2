"""Zero-model comparison of retained synthetic wire, frozen input, and final disposition."""
import json
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "apps/api"))
from app.infrastructure.office_meeting_execution import expand_generation, parse_meeting_turn
from app.application.office_meeting_verification import verify_meeting, meeting_delivery_text
from app.domain.skill_runtime.office import OfficeSkillInvocationV1
from app.domain.skill_runtime.meeting import MeetingCandidateV1, MeetingSemanticCheckV1

old = ROOT / "docs/reports/skills-v1-synthetic/r2-targeted-20261024/meeting-literal-generation"
report = json.loads((old / "verification.json").read_text(encoding="utf-8"))
snapshots = {}
for path in (Path(report["validation_workspace"]) / "office/.inputs_r").rglob("*"):
    if path.is_file():
        value = json.loads(path.read_text(encoding="utf-8"))
        snapshots[value["run_id"]] = (path, value)
rows = []
for index, captured in enumerate(report["unverified_candidate_checks"]):
    path, snapshot = snapshots[captured["run_id"]]
    invocation = OfficeSkillInvocationV1.model_validate(snapshot["snapshot"]["invocation"])
    raw_path = old / f"synthetic-structured-turn-{1 if index == 0 else 13}.txt"
    wire = parse_meeting_turn(raw_path.read_text(encoding="utf-8"))
    restored = expand_generation(wire, invocation.sources)
    stored = MeetingCandidateV1.model_validate(captured["meeting"])
    assert restored == stored
    check = MeetingSemanticCheckV1.model_validate(captured["meeting_check"])
    result = verify_meeting(restored, check, invocation.sources)
    item = restored.items[1]
    assert item.item_id == "2"
    rows.append({"run_id": captured["run_id"], "wire_sha256": sha256(raw_path.read_bytes()).hexdigest(),
        "input_snapshot_sha256": sha256(path.read_bytes()).hexdigest(),
        "sources": [s.model_dump(mode="json") for s in invocation.sources],
        "wire_item": wire["items"][1], "restored_item": item.model_dump(mode="json"),
        "restore_identical_to_original": True, "stored_check": check.items[1].model_dump(mode="json"),
        "model_reason": None, "reason_note": "Original schema records field verdicts, not narrative reasons.",
        "actual_disposition": result, "actual_expected_file_text": meeting_delivery_text(restored, result),
        "independent_expected": {"task": "复审盘点差异", "owner": "李四", "deadline": None,
            "deadline_reason": "explicitly_undetermined", "kind": "action", "decision_state": "unknown"},
        "standard_basis": "Existing M01 action/unknown and M09 explicitly_undetermined; complete source line 2.",
        "errors": ["generated_decided_without_resolution", "generated_null_reason_not_stated_despite_explicit_undetermined"]
            + (["verifier_rejected_supported_action_and_accepted_unsupported_decided"] if index else [])})
(Path(__file__).parent / "old-item2-comparison.json").write_text(json.dumps(
    {"synthetic_only": True, "model_calls": 0, "cases": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"restored_cases": len(rows), "model_calls": 0}))
