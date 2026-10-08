from datetime import UTC, datetime

from app.domain.network_policy.contracts import (
    PurposeDestinationBindingV1,
    ScopedEgressGrantV1,
)
from scripts.activate_knowledge_analysis_egress import plan_knowledge_analysis_grants


def _binding() -> PurposeDestinationBindingV1:
    return PurposeDestinationBindingV1(
        model_access_release_id="release-1",
        purpose="knowledge_analysis",
        network_mode="connected",
        connection_id="connection-1",
        connection_revision=1,
        credential_revision=1,
        model_entry_id="model-1",
        model_revision=1,
        destination_id="glm-current",
        destination_revision=1,
    )


def _grant(*, source_id: str, purpose: str, destination: str = "glm-current"):
    return ScopedEgressGrantV1(
        grant_id=f"grant-{source_id}-{purpose}-{destination}",
        workspace_id="organization-default",
        data_profile_version="profile-1",
        source_kind="document",
        source_id=source_id,
        source_version=f"revision-{source_id}",
        content_hash=(source_id[0] * 64),
        destination_id=destination,
        destination_revision=1,
        purpose=purpose,
        reason="approved",
        status="ACTIVE",
        revision=1,
        approved_by="admin-1",
        approved_at=datetime(2026, 9, 21, tzinfo=UTC),
    )


def test_plan_mirrors_each_exact_embedding_source_once_and_is_idempotent():
    embedding = _grant(source_id="a-source", purpose="embedding")
    duplicate = embedding.model_copy(update={"grant_id": "duplicate"})
    already = _grant(source_id="b-source", purpose="knowledge_analysis")
    grants = (
        embedding,
        duplicate,
        _grant(source_id="b-source", purpose="embedding"),
        already,
        _grant(source_id="c-source", purpose="embedding", destination="other-cloud"),
    )

    plan = plan_knowledge_analysis_grants(grants, _binding())

    assert plan.source_count == 2
    assert plan.already_active_count == 1
    assert len(plan.payloads) == 1
    assert plan.payloads[0].source_id == "a-source"
    assert plan.payloads[0].source_version == embedding.source_version
    assert plan.payloads[0].content_hash == embedding.content_hash
    assert plan.payloads[0].purpose == "knowledge_analysis"
    assert plan.payloads[0].destination_id == "glm-current"


def test_plan_rejects_a_non_analysis_or_non_connected_binding():
    for change in (
        {"purpose": "answer"},
        {"network_mode": "intranet"},
    ):
        try:
            plan_knowledge_analysis_grants((), _binding().model_copy(update=change))
        except ValueError as exc:
            assert str(exc) == "a connected knowledge-analysis binding is required"
        else:
            raise AssertionError("unsafe binding was accepted")
