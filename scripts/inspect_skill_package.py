"""Inspect an explicitly supplied Skill directory; never publish or install it."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/api"))

from app.application.skills.skill_package_inspection import inspect_skill_package
from app.core.config import get_settings
from app.domain.skill_runtime.ingress import SkillIngressError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source-repository")
    parser.add_argument("--source-commit")
    args = parser.parse_args()
    try:
        package = inspect_skill_package(
            args.directory,
            enabled=get_settings().flags.skill_package_ingress_v1,
            source_repository=args.source_repository,
            source_commit=args.source_commit,
        )
    except SkillIngressError as exc:
        print(exc.code)
        return 2
    print(package.inspection.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
