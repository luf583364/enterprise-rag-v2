"""Carry the existing Evidence handoff through synchronous model ports."""

from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Callable

from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.agent_run.evidence_v2 import GovernedEvidenceBundleV2

ModelEvidence = GovernedEvidenceBundle | GovernedEvidenceBundleV2


_evidence: ContextVar[ModelEvidence | None] = ContextVar("model_evidence", default=None)
_observer: ContextVar[Callable[[ModelEvidence], None] | None] = ContextVar(
    "model_evidence_observer",
    default=None,
)


@contextmanager
def model_evidence_observer(observe: Callable[[ModelEvidence], None]):
    token = _observer.set(observe)
    try:
        yield
    finally:
        _observer.reset(token)


def current_model_evidence() -> ModelEvidence | None:
    return _evidence.get()


@contextmanager
def model_evidence_scope(evidence: ModelEvidence):
    observer = _observer.get()
    if observer is not None:
        observer(evidence)
    token = _evidence.set(evidence)
    try:
        yield
    finally:
        _evidence.reset(token)
