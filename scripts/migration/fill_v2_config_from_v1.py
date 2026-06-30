"""Fill V2 unified config from the frozen V1 config tree.

This script copies non-secret defaults and keeps DB/API/model credentials as
environment placeholders. Runtime does not read V1; this is a migration helper.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
DEFAULT_TARGET = API_ROOT / "config" / "application.local.yaml"
DEFAULT_V1_ROOT = Path(r"E:\TraeWorkStation\AICustomerService\demo")

sys.path.insert(0, str(API_ROOT))

from app.core.config_autofill import build_v1_compatible_defaults, merge_missing_config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v1-root", type=Path, default=DEFAULT_V1_ROOT)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    current = _read_yaml(args.target)
    defaults = build_v1_compatible_defaults(args.v1_root)
    merged = merge_missing_config(current, defaults)
    rendered = yaml.safe_dump(merged, allow_unicode=True, sort_keys=False)

    if args.dry_run:
        print(rendered)
        return 0

    args.target.parent.mkdir(parents=True, exist_ok=True)
    args.target.write_text(rendered, encoding="utf-8")
    print(f"filled config: {args.target}")
    return 0


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"config root must be a mapping: {path}")
    return data


if __name__ == "__main__":
    raise SystemExit(main())
