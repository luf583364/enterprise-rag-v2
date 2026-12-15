import asyncio
from datetime import timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.application.delivery.attachment_delivery_access import revalidate_verified_sections
from app.application.conversation.chat_service import _primary_progress_events
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.execution.execution_progress import (
    ObservedResult,
    stream_execution_progress,
    VerifiedSectionReadyV1,
)
from app.application.delivery.verified_section_delivery import (
    verified_section_consumer,
    PendingVerifiedSection,
)
from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.core.config import FeatureFlags
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.verified_section import VerifiedAnalysisSectionV1
from app.schemas.chat import ChatRequest
from app.schemas.events import VerifiedSectionEvent, DoneEvent, ErrorEvent
from app.tests._analysis_v2_fixtures import attachment_input
from app.tests.test_claim_verifier_v2 import _candidate_set, _semantic_claim


def _case(monkeypatch):
    source = attachment_input()
    monkeypatch.setattr(
        "app.application.delivery.verified_section_delivery.datetime",
        SimpleNamespace(now=lambda _: source.handoff_at),
    )
    claims = tuple(
        _semantic_claim(source.evidence.items[0], claim_id=name)
        for name in ("slow", "fast", "rejected")
    )
    return source, _candidate_set(source, claims)


class Verifier:
    verifier_id, verifier_version = "test", "v1"

    def __init__(self, release=None):
        self.release = release

    def verify(self, claim, evidence, *, timeout_ms=None):
        if claim.claim_id == "slow" and self.release is not None:
            assert self.release.wait(4), (
                "a verified section must arrive before slow verification finishes"
            )
        return SemanticVerificationDecisionV1(
            outcome="unsupported" if claim.claim_id == "rejected" else "supported",
            evidence_ids=() if claim.claim_id == "rejected" else claim.evidence_ids,
            reason_code="ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
            verifier_id=self.verifier_id,
            verifier_version=self.verifier_version,
        )


@pytest.mark.parametrize("batch", [False, True])
def test_actual_sse_adapter_delivers_fast_fact_before_slow_verification_and_keeps_final_hash(
    monkeypatch,
    batch,
):
    source, candidates = _case(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(execution_progress_sse_v1=True, verified_section_sse_v1=True)
        ),
    )
    release = Event()

    class BatchVerifier(Verifier):
        def verify_many(self, claims, evidence, *, timeout_ms=None):
            return tuple(self.verify(claim, evidence) for claim in claims)

        def verify_many_iter(self, claims, evidence, *, timeout_ms=None):
            for index in (1, 0, 2):
                yield index, self.verify(claims[index], evidence)

    verifier = ClaimVerifierV2(
        semantic_verifier=(BatchVerifier if batch else Verifier)(release),
        max_semantic_concurrency=3,
    )
    request = ChatRequest(
        message="分析",
        session_id="session",
        stream=True,
        execution_progress_version="execution-task-progress.v2",
        verified_section_stream_version="verified-section-stream.v1",
    )

    async def run():
        async def analyze():
            return await asyncio.to_thread(
                verifier.verify,
                source,
                candidates,
                section_consumer=verified_section_consumer(source),
            )

        stream = _primary_progress_events(analyze, request, source.request_ref.request_id)
        seen = []
        try:
            async for event in stream:
                if isinstance(event, VerifiedSectionEvent):
                    if not seen:
                        assert event.section.finding.claim_id == "fast"
                        assert not release.is_set()
                    seen.append(event)
                    release.set()
                elif isinstance(event, ObservedResult):
                    assert event.error is None
                    baseline = ClaimVerifierV2(semantic_verifier=Verifier()).verify(
                        source, candidates
                    )
                    assert event.value == baseline
            assert [item.section.finding.claim_id for item in seen] == ["fast", "slow"]
            assert [item.sequence for item in seen] == [1, 2]
        finally:
            release.set()
            await stream.aclose()

    asyncio.run(run())


@pytest.mark.parametrize(
    "failure", ["missing", "duplicate", "unknown_index", "technical", "denied", "cancelled"]
)
def test_incremental_verifier_preserves_completed_facts_without_inventing_missing_results(
    monkeypatch, failure
):
    from app.domain.network_policy.errors import EgressPolicyDenied

    source, candidates = _case(monkeypatch)

    class IncompleteVerifier(Verifier):
        def verify_many(self, claims, evidence, *, timeout_ms=None):
            raise AssertionError("the incremental path should be used")

        def verify_many_iter(self, claims, evidence, *, timeout_ms=None):
            decision = self.verify(claims[1], evidence)
            yield 1, decision
            if failure == "duplicate":
                yield 1, decision
            elif failure == "unknown_index":
                yield len(claims), decision
            elif failure == "technical":
                raise RuntimeError("provider failed")
            elif failure == "denied":
                raise EgressPolicyDenied("egress_source_denied")
            elif failure == "cancelled":
                raise asyncio.CancelledError()

    sections = []
    verifier = ClaimVerifierV2(semantic_verifier=IncompleteVerifier())
    if failure in {"denied", "cancelled"}:
        with pytest.raises(EgressPolicyDenied if failure == "denied" else asyncio.CancelledError):
            verifier.verify(source, candidates, section_consumer=sections.append)
    else:
        result = verifier.verify(source, candidates, section_consumer=sections.append)
        assert [claim.claim_id for claim in result.verified_claims] == ["fast"]
        assert {claim.claim_id for claim in result.rejected_claims} == {"slow", "rejected"}
        assert {claim.reason_code for claim in result.rejected_claims} == {
            "ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE"
        }
    assert [section.claim.claim_id for section in sections] == ["fast"]


@pytest.mark.parametrize("enabled,negotiated", [(False, False), (False, True), (True, False)])
def test_disabled_or_unnegotiated_never_creates_partial_output(monkeypatch, enabled, negotiated):
    source, candidates = _case(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(execution_progress_sse_v1=True, verified_section_sse_v1=enabled)
        ),
    )
    request = ChatRequest(
        message="分析",
        session_id="session",
        stream=True,
        execution_progress_version="execution-task-progress.v2",
        verified_section_stream_version="verified-section-stream.v1" if negotiated else None,
    )

    async def run():
        async def analyze():
            assert verified_section_consumer(source) is None
            return ClaimVerifierV2(semantic_verifier=Verifier()).verify(source, candidates)

        events = [
            event
            async for event in _primary_progress_events(
                analyze, request, source.request_ref.request_id
            )
        ]
        assert not any(isinstance(event, VerifiedSectionEvent) for event in events)
        assert events[-1].error is None

    asyncio.run(run())


def _pending(monkeypatch, guard=None):
    source, candidates = _case(monkeypatch)
    verified = (
        ClaimVerifierV2(semantic_verifier=Verifier()).verify(source, candidates).verified_claims[0]
    )
    section = VerifiedAnalysisSectionV1(
        analysis_input_ref=candidates.analysis_input_ref, claim=verified
    )
    return PendingVerifiedSection(
        source,
        section,
        EvidenceCitationCatalogBuilderV1().build_server_catalog(source.evidence),
        guard,
    )


@pytest.mark.parametrize("failed", [False, True])
def test_sections_are_not_replayed_as_final_delivery_chunks(monkeypatch, failed):
    from app.application.delivery.delivery_view_stream_v1 import DeliveryViewCollectorV1
    from app.schemas.events import AnswerViewEvent, DeliveryChunkEvent
    from app.tests.test_chat_delivery_view_sse_v1 import _view

    view = _view()
    collector = DeliveryViewCollectorV1(view.request_id, incremental=True)
    collector.accept(view)
    section = _pending(monkeypatch).deliver()

    async def source():
        yield VerifiedSectionEvent(
            request_id=view.request_id, trace_id=view.trace_id, sequence=1, section=section
        )
        if failed:
            yield ErrorEvent(code="analysis_failed", message="分析失败")
        yield DoneEvent(request_id=view.request_id, latency_ms=1)

    async def run():
        return [event async for event in collector.wrap_stream(source())]

    events = asyncio.run(run())
    assert not any(isinstance(event, DeliveryChunkEvent) for event in events)
    assert [event.view_model for event in events if isinstance(event, AnswerViewEvent)] == (
        [] if failed else [view]
    )
    assert isinstance(events[-1], DoneEvent)


def test_delivery_checks_current_scope_evidence_hash_and_current_guard(monkeypatch):
    pending = _pending(monkeypatch)
    view = pending.deliver()
    assert view.finding.citation_ids == tuple(c.citation_id for c in view.citations)
    called = []

    def deny(view, catalog):
        called.append(view)
        raise PermissionError("revoked")

    with pytest.raises(PermissionError):
        _pending(monkeypatch, deny).deliver()
    assert called
    bad_ref = pending.section.claim.evidence_refs[0].model_copy(update={"evidence_hash": "0" * 64})
    bad = pending.section.model_copy(
        update={"claim": pending.section.claim.model_copy(update={"evidence_refs": (bad_ref,)})}
    )
    with pytest.raises(ValueError, match="evidence binding"):
        PendingVerifiedSection(pending.analysis_input, bad, pending.catalog, None).deliver()
    monkeypatch.setattr(
        "app.application.delivery.verified_section_delivery.datetime",
        SimpleNamespace(
            now=lambda _: pending.analysis_input.scope_grant_ref.expires_at + timedelta(seconds=1)
        ),
    )
    with pytest.raises(PermissionError):
        pending.deliver()


def test_attachment_api_rechecks_before_each_section_and_stops_on_revocation(monkeypatch):
    pending = _pending(monkeypatch)
    view = pending.deliver()
    request_id = pending.analysis_input.request_ref.request_id

    class Access:
        calls = 0

        def require_current(self, current):
            self.calls += 1
            if self.calls == 2:
                raise PermissionError("deleted attachment")

    access = Access()

    async def run():
        async def events():
            for seq in (1, 2):
                yield VerifiedSectionEvent(
                    request_id=request_id, trace_id=request_id, sequence=seq, section=view
                )
            yield DoneEvent(request_id=request_id, latency_ms=0)

        values = [
            event
            async for event in revalidate_verified_sections(
                events(), access=access, request_id=request_id
            )
        ]
        assert [type(value) for value in values] == [VerifiedSectionEvent, ErrorEvent, DoneEvent]
        assert access.calls == 2

    asyncio.run(run())


def test_cancel_disables_observer_for_late_thread_results(monkeypatch):
    source, candidates = _case(monkeypatch)
    captured = []

    async def run():
        async def analyze():
            captured.append(verified_section_consumer(source))
            await asyncio.Event().wait()

        stream = stream_execution_progress(
            analyze, request_id=source.request_ref.request_id, sections_enabled=True
        )
        await anext(stream)
        waiting = asyncio.create_task(anext(stream))
        while not captured:
            await asyncio.sleep(0)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await stream.aclose()
        # A thread retaining its request context cannot publish after cancellation.
        captured[0](_pending(monkeypatch).section)
        assert verified_section_consumer(source) is None

    asyncio.run(run())


def test_new_flag_default_off_dependencies_and_mirrors():
    assert not FeatureFlags().verified_section_sse_v1
    with pytest.raises(ValidationError):
        FeatureFlags(verified_section_sse_v1=True)
    assert FeatureFlags(
        verified_section_sse_v1=True,
        execution_progress_sse_v1=True,
        delivery_view_sse_v1=True,
        sales_logistics_analytics_v1=True,
    ).verified_section_sse_v1
    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_VERIFIED_SECTION_SSE_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    for filename in ("application.local.yaml", "application.example.yaml"):
        assert "verified_section_sse_v1: false" in configuration_surface_path(
            root, f"apps/api/config/{filename}"
        ).read_text(encoding="utf-8")


def test_normal_knowledge_chat_uses_real_five_layer_path_and_delivery_guard(monkeypatch):
    from app.tests.test_knowledge_skill_selected_scope import _cockpit, NOW

    cockpit, kwargs, retrieval = _cockpit(monkeypatch)
    cockpit._runtime._analysis_service._section_consumer_factory = verified_section_consumer
    monkeypatch.setattr(
        "app.application.delivery.verified_section_delivery.datetime",
        SimpleNamespace(now=lambda _: NOW),
    )
    request_id = kwargs["grant"].request_id

    async def run():
        sections = []
        async for event in stream_execution_progress(
            lambda: cockpit.run(**kwargs), request_id=request_id, sections_enabled=True
        ):
            if isinstance(event, VerifiedSectionReadyV1):
                before = len(retrieval.checks)
                sections.append(event.pending.deliver())
                assert len(retrieval.checks) == before + 1
                assert retrieval.checks[-1]["stage"] == "delivery"
            if isinstance(event, ObservedResult):
                assert event.error is None
                final = event.value.view_model
        assert len(sections) == 2
        assert {c.citation_id for section in sections for c in section.citations} == {
            c.citation_id for c in final.citations
        }

    asyncio.run(run())
