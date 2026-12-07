import ast
from pathlib import Path

from app.domain.agent_run.analysis_strategy_ports import AnalysisStrategyPort
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy

DOMAIN_DIR = Path(__file__).parents[1] / "domain" / "agent_run"
AUDITED = (
    DOMAIN_DIR / "analysis_candidates.py",
    DOMAIN_DIR / "analysis_verification.py",
    DOMAIN_DIR / "analysis_strategy_ports.py",
    DOMAIN_DIR / "claims.py",
)
FORBIDDEN = (
    "langgraph",
    "langchain",
    "fastapi",
    "sqlalchemy",
    "app.application",
    "app.infrastructure",
)


def test_analysis_v2_contracts_do_not_import_framework_or_outer_layers() -> None:
    violations: list[str] = []
    for path in AUDITED:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: tuple[str, ...] = ()
            if isinstance(node, ast.Import):
                modules = tuple(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = (node.module,)
            for module in modules:
                if module.startswith(FORBIDDEN):
                    violations.append(f"{path.name}:{node.lineno}:{module}")
    assert violations == []


def test_structural_strategy_satisfies_replaceable_strategy_port() -> None:
    assert isinstance(StructuralAnalysisStrategy(), AnalysisStrategyPort)
