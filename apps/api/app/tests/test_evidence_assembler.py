from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.ports import EvidenceIngressPort


def test_evidence_assembler_exposes_only_the_typed_ingress_entrypoint() -> None:
    assembler = EvidenceAssembler(default_normalizer_registry())

    assert isinstance(assembler, EvidenceIngressPort)
    assert callable(assembler.ingest)
    assert not hasattr(assembler, "assemble")
