from __future__ import annotations

import importlib.util
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]


def _module():
    script = REPO_ROOT / "scripts" / "maintenance" / "archive_accounts.py"
    spec = importlib.util.spec_from_file_location("archive_accounts", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_account_archive_tool_defaults_to_dry_run_and_requires_explicit_scope() -> None:
    module = _module()
    parser = module.build_parser()

    arguments = parser.parse_args(["--prefix", "showcase_", "--environment", "local"])

    assert arguments.apply is False
    assert arguments.prefix == "showcase_"
    assert arguments.statuses is None
    assert "--apply" in parser.format_help()
    assert "--allow-production" in parser.format_help()
