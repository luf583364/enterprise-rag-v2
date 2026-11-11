"""Narrow regression guard for Batch 2.5 converged security modules."""

from __future__ import annotations

from pathlib import Path
import re


_SECURITY_MODULES = (
    "app/application/access/department_membership_service.py",
    "app/application/access/knowledge_base_access_admin_service.py",
    "app/api/operations.py",
    "app/infrastructure/persistence/sqlite_knowledge_scope_authorization_reader.py",
)
_LEGACY_USER_ROLE_READ = re.compile(r"\b(?:user|target|actor)\.role\b|\bUserRole\.")


def test_converged_security_modules_do_not_read_legacy_user_role() -> None:
    root = Path(__file__).resolve().parents[2]
    offenders = {
        relative: [
            number
            for number, line in enumerate(
                (root / relative).read_text(encoding="utf-8").splitlines(), 1
            )
            if _LEGACY_USER_ROLE_READ.search(line)
        ]
        for relative in _SECURITY_MODULES
    }
    assert offenders == {relative: [] for relative in _SECURITY_MODULES}
