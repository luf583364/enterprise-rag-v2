import ast
import inspect
from pathlib import Path

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.ports import EvidenceIngressPort

_ROOT = Path(__file__).resolve().parents[1]
_FILES = (
    _ROOT / "domain" / "evidence" / "candidates.py",
    _ROOT / "domain" / "evidence" / "ports.py",
    _ROOT / "domain" / "evidence" / "normalizers.py",
    _ROOT / "domain" / "evidence" / "provenance.py",
    _ROOT / "domain" / "evidence" / "freshness.py",
    _ROOT / "domain" / "evidence" / "decisions.py",
    _ROOT / "domain" / "evidence" / "ingestion.py",
    _ROOT / "application" / "evidence" / "evidence_assembler.py",
)
_FORBIDDEN_IMPORTS = (
    "app.application.execution.agent_tools",
    "app.application.execution.plan_executor",
    "app.application.data_services.business_service",
    "app.application.data_services.db_service",
    "app.application.knowledge_base.retrieval_service",
    "app.infrastructure",
    "app.domain.db",
    "app.domain.retrieval",
    "langgraph",
)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_evidence_contract_and_ingress_import_no_executor_or_data_provider() -> None:
    violations = {
        str(path.relative_to(_ROOT)): sorted(
            name for name in _imports(path) if name.startswith(_FORBIDDEN_IMPORTS)
        )
        for path in _FILES
    }

    assert not {path: names for path, names in violations.items() if names}


def test_evidence_ingress_signature_has_no_query_memory_or_data_connector_inputs() -> None:
    parameters = set(inspect.signature(EvidenceIngressPort.ingest).parameters)

    assert parameters == {"self", "batch", "context"}
    assert not parameters & {
        "query",
        "history",
        "session",
        "memory",
        "database",
        "vector_store",
        "llm",
        "tool",
        "executor",
    }


def test_evidence_layer_is_constructible_with_contract_objects_only() -> None:
    ingress = EvidenceAssembler(default_normalizer_registry())
    admission = EvidenceAdmissionGate(default_admission_policy(policy_snapshot_version="policy-v1"))

    assert isinstance(ingress, EvidenceIngressPort)
    assert not hasattr(ingress, "database")
    assert not hasattr(ingress, "vector_store")
    assert not hasattr(ingress, "memory")
    assert not hasattr(ingress, "llm")
    assert not hasattr(admission, "database")
    assert not hasattr(admission, "vector_store")
    assert not hasattr(admission, "memory")
    assert not hasattr(admission, "llm")
