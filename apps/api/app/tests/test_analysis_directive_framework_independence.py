from __future__ import annotations

from pathlib import Path


def test_analysis_directive_contract_and_projection_are_framework_neutral() -> None:
    root = Path(__file__).resolve().parents[1]
    sources = "\n".join(
        (root / relative).read_text(encoding="utf-8").lower()
        for relative in (
            "domain/query_routing/analysis_directive.py",
            "application/query_routing/analysis_directive_service.py",
            "application/analysis/analysis_directive_state_projector.py",
        )
    )

    for forbidden in (
        "langgraph",
        "langchain",
        "postgres",
        "sqlite",
        "sqlalchemy",
        "vectorstore",
        "retrievalservice",
        "dbservice",
        "llm",
    ):
        assert forbidden not in sources
