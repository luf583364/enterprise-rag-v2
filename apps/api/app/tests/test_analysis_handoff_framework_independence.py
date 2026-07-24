import ast
from pathlib import Path

from app.domain.agent_run.analysis_ports import AnalysisHandoffPort
from app.tests.test_analysis_handoff_contract_v1 import _request

DOMAIN_DIR = Path(__file__).parents[1] / "domain" / "agent_run"
AUDITED_CONTRACTS = (
    DOMAIN_DIR / "analysis.py",
    DOMAIN_DIR / "analysis_handoff.py",
    DOMAIN_DIR / "analysis_ports.py",
    DOMAIN_DIR / "claims.py",
)
FORBIDDEN_IMPORT_PREFIXES = (
    "langgraph",
    "langchain",
    "fastapi",
    "sqlalchemy",
    "app.application",
    "app.infrastructure",
)


def test_analysis_boundary_has_no_framework_or_outer_layer_imports() -> None:
    violations: list[str] = []
    for path in AUDITED_CONTRACTS:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: tuple[str, ...] = ()
            if isinstance(node, ast.Import):
                modules = tuple(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                modules = (node.module,)
            for module in modules:
                if module.startswith(FORBIDDEN_IMPORT_PREFIXES):
                    violations.append(f"{path.name}:{node.lineno}:{module}")

    assert violations == []


def test_handoff_port_is_replaceable_by_a_framework_adapter_fake() -> None:
    class FakeHandoff:
        def prepare(self, request):
            return request

    fake = FakeHandoff()
    request = _request()

    assert isinstance(fake, AnalysisHandoffPort)
    assert fake.prepare(request) == request
