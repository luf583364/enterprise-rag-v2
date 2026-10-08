"""Carry the existing Evidence handoff through synchronous model ports."""

from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Callable

from app.domain.agent_run.evidence import GovernedEvidenceBundle


_evidence: ContextVar[GovernedEvidenceBundle | None] = ContextVar("model_evidence", default=None)
_observer: ContextVar[Callable[[GovernedEvidenceBundle], None] | None] = ContextVar(
    "model_evidence_observer",
    default=None,
)


@contextmanager
def model_evidence_observer(observe: Callable[[GovernedEvidenceBundle], None]):
    token = _observer.set(observe)
    try:
        yield
    finally:
        _observer.reset(token)


def current_model_evidence() -> GovernedEvidenceBundle | None:
    return _evidence.get()


@contextmanager
def model_evidence_scope(evidence: GovernedEvidenceBundle):
    observer = _observer.get()
    if observer is not None:
        observer(evidence)
    token = _evidence.set(evidence)
    try:
        yield
    finally:
        _evidence.reset(token)
