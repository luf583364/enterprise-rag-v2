"""Architectural import-boundary ratchet for apps/api/app source packages.

Enforces clean dependency direction across source-code organization layers:
- `domain` must not import `app.api`, `app.application`, or `app.infrastructure` at runtime
  (except the explicit legacy allowlist shrinking toward zero).
- `application` must not import `app.api` at runtime (except legacy `app.api.citations`).
- No new `api` module may add direct `app.infrastructure` runtime imports.
"""

from __future__ import annotations

import ast
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]

_LEGACY_DOMAIN_OUTER_EDGES = frozenset(
    {
        ("domain/knowledge_base/index_registry.py", "app.infrastructure.persistence.db"),
        ("domain/knowledge_base/index_registry.py", "app.infrastructure.persistence.tables"),
        (
            "domain/reporting/goal_report_artifact.py",
            "app.application.delivery.goal_composite_delivery_projection",
        ),
    }
)

_LEGACY_APPLICATION_TO_API_EDGES = frozenset(
    {
        ("application/conversation/chat_service.py", "app.api.citations"),
        ("application/data_services/business_service.py", "app.api.citations"),
    }
)

_LEGACY_API_TO_INFRA_FILES = frozenset(
    {
        "api/admin.py",
        "api/attachment_model_runtime.py",
        "api/auth.py",
        "api/authorization_reviews.py",
        "api/bounded_agent.py",
        "api/chat.py",
        "api/chat_attachment_originals.py",
        "api/chat_attachments.py",
        "api/chat_model_runtime.py",
        "api/conversation_title_runtime.py",
        "api/database_access.py",
        "api/departments.py",
        "api/effective_access_explain.py",
        "api/entity_registry.py",
        "api/knowledge_base_access.py",
        "api/knowledge_base_retrieval_preview.py",
        "api/knowledge_bases.py",
        "api/model_access.py",
        "api/network_grants.py",
        "api/network_policy.py",
        "api/notifications.py",
        "api/reports.py",
        "api/resource_authorization.py",
        "api/roles.py",
        "api/sessions.py",
    }
)


def _is_type_checking_guard(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _runtime_imports_under(package: str, target_prefixes: tuple[str, ...]) -> set[tuple[str, str]]:
    edges: set[tuple[str, str]] = set()
    pkg_dir = APP_ROOT / package
    for py_file in sorted(pkg_dir.rglob("*.py")):
        rel = py_file.relative_to(APP_ROOT).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        for stmt in tree.body:
            if isinstance(stmt, ast.If) and _is_type_checking_guard(stmt.test):
                continue
            for node in ast.walk(stmt):
                if isinstance(node, ast.ImportFrom) and node.module:
                    if node.module.startswith(target_prefixes):
                        edges.add((rel, node.module))
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith(target_prefixes):
                            edges.add((rel, alias.name))
    return edges


def test_domain_does_not_add_outer_layer_runtime_imports() -> None:
    edges = _runtime_imports_under(
        "domain", ("app.api", "app.application", "app.infrastructure")
    )
    unexpected = sorted(edges - _LEGACY_DOMAIN_OUTER_EDGES)
    assert not unexpected, (
        "Domain modules must depend on domain ports/contracts rather than outer layers: "
        f"{unexpected}"
    )


def test_domain_retrieval_has_zero_outer_layer_imports() -> None:
    edges = {
        edge
        for edge in _runtime_imports_under(
            "domain", ("app.api", "app.application", "app.infrastructure")
        )
        if edge[0].startswith("domain/retrieval/")
    }
    assert edges == set()


def test_application_does_not_add_api_layer_runtime_imports() -> None:
    edges = _runtime_imports_under("application", ("app.api",))
    unexpected = sorted(edges - _LEGACY_APPLICATION_TO_API_EDGES)
    assert not unexpected, (
        f"Application modules must not import HTTP route modules from app.api: {unexpected}"
    )


def test_api_does_not_expand_direct_infrastructure_imports() -> None:
    edges = _runtime_imports_under("api", ("app.infrastructure",))
    files = {rel for rel, _ in edges}
    unexpected = sorted(files - _LEGACY_API_TO_INFRA_FILES)
    assert not unexpected, (
        "New API route modules must obtain persistence/adapters via application services "
        f"or bootstrap container rather than importing app.infrastructure directly: {unexpected}"
    )
