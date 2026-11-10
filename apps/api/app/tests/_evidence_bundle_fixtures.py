from __future__ import annotations

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.agent_run.execution_result import ToolResultEnvelope
from app.domain.evidence.decisions import EvidenceAdmissionResult, default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.tests._evidence_ingress_fixtures import NOW, batch, ingress_context


def assembler() -> EvidenceAssembler:
    return EvidenceAssembler(default_normalizer_registry())


def admit(*envelopes: ToolResultEnvelope) -> EvidenceAdmissionResult:
    execution = batch(*envelopes)
    processing = assembler().ingest(execution, ingress_context(execution))
    return EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=processing.runtime_ref.policy_snapshot_version
        )
    ).admit(processing, assessed_at=NOW)
