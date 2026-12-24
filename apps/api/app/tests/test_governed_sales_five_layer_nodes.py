"""Keep the frozen sales gate's node ID on the current Analysis → Delivery boundary."""

from datetime import date

import pytest

from app.domain.agent_run.delivery_v2 import DeliveryContentInventoryV2
from app.tests.test_governed_monthly_sales_execution import _compiled
from app.tests.test_governed_sales_analysis import _coordinator
from app.tests.test_governed_sales_delivery import _deliver
from app.tests.test_governed_sales_evidence_pipeline import _batch, _run


@pytest.mark.parametrize("end_month", [8, 7])
def test_analysis_citation_mismatch_fails_before_delivery(end_month: int) -> None:
    # Retain the original two-month vs July case and also swap two equally sized catalogs.
    first = _run(*_batch(compiled=_compiled(period_end_exclusive=date(2022, end_month, 1))))
    other = _run(*_batch(compiled=_compiled(period_start=date(2022, 7, 1))))
    coordinator, _ = _coordinator()
    output = coordinator.analyze(first.analysis_input, produced_at=first.analysis_input.handoff_at)
    snapshot = output.verified_snapshot
    assert snapshot is not None
    assert snapshot.evidence_bundle_ref == first.citation_catalog.bundle_ref
    assert snapshot.evidence_bundle_ref != other.citation_catalog.bundle_ref
    if end_month == 7:
        assert len(first.citation_catalog.citations) == len(other.citation_catalog.citations)

    valid, answer, report = _deliver(output, catalog=first.citation_catalog)
    assert valid.plan is not None and answer is not None and report is not None
    with pytest.raises(ValueError, match="Citation Catalog lineage mismatch"):
        DeliveryContentInventoryV2.from_sources(
            snapshot=snapshot, analysis_output=output, citation_catalog=other.citation_catalog
        )
    refused, answer, report = _deliver(output, catalog=other.citation_catalog)
    assert refused.outcome == "refused"
    assert refused.reason_codes == ("DELIVERY_INPUT_CLOSURE_REFUSED",)
    assert refused.plan is None and answer is None and report is None
