"""The synthetic history reader must not confuse partial verification with failure."""

import importlib.util
import json
from pathlib import Path
import sys

import pytest


@pytest.mark.parametrize(
    "status,employee,history,synthetic,location,accepted",
    (
        ("partial_meeting_delivery_verified", "succeeded", True, True, "valid", True),
        ("partial_delivery_verified", "succeeded", True, True, "valid", True),
        ("failed", "succeeded", True, True, "valid", False),
        ("partial_meeting_delivery_verified", "failed", True, True, "valid", False),
        ("partial_meeting_delivery_verified", "succeeded", False, True, "valid", False),
        ("partial_meeting_delivery_verified", "succeeded", True, False, "valid", False),
        ("partial_meeting_delivery_verified", "succeeded", True, True, "outside", False),
        ("partial_meeting_delivery_verified", "succeeded", True, True, "other-name", False),
    ),
)
def test_history_seed_checks_exact_status_employee_and_workspace(
    tmp_path,
    monkeypatch,
    status,
    employee,
    history,
    synthetic,
    location,
    accepted,
):
    root = Path(__file__).resolve().parents[4]
    spec = importlib.util.spec_from_file_location(
        "synthetic_history_seed_test", root / "scripts/skills_v1_employee_server.py"
    )
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    monkeypatch.setattr(helper, "ROOT", tmp_path)
    source = tmp_path / (
        "outside/.oa-case"
        if location == "outside"
        else "apps/api/other"
        if location == "other-name"
        else "apps/api/.oa-case"
    )
    source.mkdir(parents=True)
    evidence = tmp_path / "docs/reports/skills-v1-synthetic/case.json"
    evidence.parent.mkdir(parents=True)
    evidence.write_text(
        json.dumps(
            {
                "status": status,
                "synthetic_only": synthetic,
                "validation_workspace": str(source),
                "employee": {"status": employee},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "seed",
            "--workspace",
            str(tmp_path / "artifacts/clone"),
            "--seed-synthetic-evidence",
            str(evidence),
            *(["--history-owner", "employee"] if history else []),
        ],
    )

    class PassedGuard(Exception):
        pass

    def reached_backup(*_args, **_kwargs):
        raise PassedGuard()

    monkeypatch.setattr(helper.sqlite3, "connect", reached_backup)
    if accepted:
        with pytest.raises(PassedGuard):
            helper.main()
    else:
        with pytest.raises(RuntimeError, match="seed_synthetic_success_required"):
            helper.main()
