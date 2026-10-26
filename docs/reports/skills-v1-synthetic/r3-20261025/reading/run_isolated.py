"""Capture only the frozen synthetic reading case in an isolated real API."""
from pathlib import Path
from datetime import UTC, datetime
from functools import wraps
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT / "scripts")]
STATE = ROOT / "artifacts/r3-reading-20261025"
OUT = Path(__file__).resolve().parent
REF = "att_e11b4f7cbf6e4e7ca1e22a6256bbf7ed"
EXPECTED = "9226716b165fbf979ae560aecd997500de9eb75e8f9b6fc5a9b06751bf1a368c"


def save(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def instrument(cls, method, before=None, after=None):
    original = getattr(cls, method)

    @wraps(original)
    def observed(self, *args, **kwargs):
        if before:
            before(*args, **kwargs)
        result = original(self, *args, **kwargs)
        if after:
            after(result)
        return result

    setattr(cls, method, observed)


if __name__ == "__main__":
    source = STATE / "attachments" / REF / "original.txt"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == EXPECTED
    assert "--port" in sys.argv and sys.argv[sys.argv.index("--port") + 1] == "5197"
    assert "--workspace" in sys.argv and Path(sys.argv[sys.argv.index("--workspace") + 1]).resolve() == STATE
    from app.application.attachment_targeted_analysis import AttachmentTargetedAnalysisCoordinator
    from app.application.claim_verifier_v2 import ClaimVerifierV2

    def handoff(request, **_):
        refs = set(request.directive.subject_refs)
        assert refs == {REF}, "diagnostic scope is the single frozen synthetic attachment"
        save("actual-handoff.json", request.model_dump(mode="json"))

    def verification_input(analysis_input, candidates, **_):
        save("actual-analysis-input.json", analysis_input.model_dump(mode="json"))
        save("actual-candidates.json", candidates.model_dump(mode="json"))

    instrument(AttachmentTargetedAnalysisCoordinator, "analyze", before=handoff,
               after=lambda r: save("actual-disposition.json", {"outcome": r.outcome,
                   "reason_codes": r.reason_codes,
                   "artifact": r.artifact.model_dump(mode="json") if r.artifact else None,
                   "analysis_output": r.analysis_output.model_dump(mode="json") if r.analysis_output else None}))
    instrument(ClaimVerifierV2, "verify", before=verification_input,
               after=lambda r: save("actual-verification.json", r.model_dump(mode="json")))
    save("experiment.json", {"started_at": datetime.now(UTC).isoformat(), "synthetic_only": True,
        "question": "这份资料的负责人是谁？", "expected_answer": "张三", "source_sha256": EXPECTED,
        "goal": "Verify the corrected targeted content/scope binding, with strict semantic verification",
        "stopping_condition": "one formal request, retain any refusal; no identical retry",
        "production_body_logging_changed": False, "shared_operations": False})
    import skills_v1_employee_server
    skills_v1_employee_server.main()
