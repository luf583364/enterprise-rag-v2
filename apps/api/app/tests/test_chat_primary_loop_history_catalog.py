"""History ingress consumes exact real Catalog artifacts; no chat Loop is activated."""

import asyncio
from types import SimpleNamespace

import pytest

from app.application.orchestration.artifact_resolver import ArtifactResolverError
from app.application.orchestration.governed_analytics_chat_primary import (
    _resolve_historical_citation_catalog,
)
from app.tests.test_execution_loop_evidence_pipeline_v3 import _source
from app.tests.test_governed_analytics_loop_handoff_v4 import (
    _advance,
    _checkpoint,
    _evidence_node,
)


def _ready(monkeypatch, *, handoff):
    h = _source(monkeypatch, windows=(((1, 13),),))
    state = _checkpoint(h, handoff=handoff, macro="root" if handoff else "child")

    async def run():
        processing = await _advance(h, _evidence_node(), state)
        return await _advance(h, _evidence_node(), processing)

    ready = asyncio.run(run())
    delivery = h.env.resolver.bind_v3(h.env.access.model_copy(update={"stage": "delivery"}))
    return h, ready, delivery


@pytest.mark.parametrize("handoff", [False, True])
def test_history_catalog_uses_exact_version_from_existing_state_marker(monkeypatch, handoff):
    _h, state, artifacts = _ready(monkeypatch, handoff=handoff)
    catalog = _resolve_historical_citation_catalog(state, artifacts)
    assert catalog.to_ref() == state.citation_catalog_ref
    assert catalog.schema_version == (
        "evidence-citation-catalog.v3" if handoff else "evidence-citation-catalog.v2"
    )
    assert len(catalog.bundle.items) == 12


def test_old_fake_state_without_marker_keeps_v2_catalog(monkeypatch):
    _h, state, artifacts = _ready(monkeypatch, handoff=False)
    fake = SimpleNamespace(citation_catalog_ref=state.citation_catalog_ref)
    assert (
        _resolve_historical_citation_catalog(fake, artifacts).schema_version
        == "evidence-citation-catalog.v2"
    )


@pytest.mark.parametrize("handoff", [False, True])
def test_cross_version_catalog_cannot_be_selected_by_its_own_schema(monkeypatch, handoff):
    _h, state, artifacts = _ready(monkeypatch, handoff=handoff)
    opposite = SimpleNamespace(
        citation_catalog_ref=state.citation_catalog_ref,
        execution_loop_evidence_input_ref=None if handoff else object(),
    )
    with pytest.raises(ArtifactResolverError):
        _resolve_historical_citation_catalog(opposite, artifacts)


@pytest.mark.parametrize("handoff", [False, True])
def test_original_resolver_still_rejects_wrong_catalog_hash(monkeypatch, handoff):
    _h, state, artifacts = _ready(monkeypatch, handoff=handoff)
    changed = SimpleNamespace(
        citation_catalog_ref=state.citation_catalog_ref.model_copy(
            update={"artifact_hash": "0" * 64}
        ),
        execution_loop_evidence_input_ref=state.execution_loop_evidence_input_ref,
    )
    with pytest.raises(ArtifactResolverError):
        _resolve_historical_citation_catalog(changed, artifacts)


def test_original_chat_primary_passes_resolved_catalog_to_existing_recorder(monkeypatch):
    from app.tests import test_governed_analytics_network_v3 as chat

    original = chat.GovernedAnalyticsChatPrimary
    recorded = []

    def with_recorder(**kwargs):
        return original(
            **kwargs,
            historical_analysis_recorder=SimpleNamespace(
                record=lambda **values: recorded.append(values)
            ),
        )

    monkeypatch.setattr(chat, "GovernedAnalyticsChatPrimary", with_recorder)
    chat.test_chat_reaches_verified_answer_with_original_network_binding(
        monkeypatch,
        network=False,
        query="统计2025年1月销售订单数",
        query_id="sales_order_count_by_month",
        months=1,
    )
    assert len(recorded) == 1
    saved = recorded[0]
    output, catalog, plan = (
        saved["analysis_output"],
        saved["citation_catalog"],
        saved["delivery_plan"],
    )
    assert catalog.bundle == output.verified_snapshot.analysis_input.evidence
    assert plan.analysis_output_ref == output.to_ref()
    assert saved["stored_at"] >= plan.created_at
