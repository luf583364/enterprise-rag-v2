"""Stable, framework-neutral Evidence-layer contracts and utilities."""

from app.domain.evidence.candidates import EvidenceCandidate
from app.domain.evidence.normalizers import (
    EvidenceNormalizationError,
    EvidenceNormalizerRegistry,
    default_normalizer_registry,
)
from app.domain.evidence.ports import (
    EvidenceIngressContext,
    EvidenceIngressPort,
    EvidenceProcessingResult,
)

__all__ = [
    "EvidenceCandidate",
    "EvidenceIngressContext",
    "EvidenceIngressPort",
    "EvidenceNormalizationError",
    "EvidenceNormalizerRegistry",
    "EvidenceProcessingResult",
    "default_normalizer_registry",
]
