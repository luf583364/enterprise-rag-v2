import pytest
from pydantic import ValidationError

from app.domain.agent_run.resource_selection import (
    AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION,
    AuthorizedResourceRankSeed,
    AuthorizedResourceSelector,
    ResourceDescriptor,
    ResourceSelectionError,
    ResourceSelectionPlan,
    ResourceSelectionSignals,
)


def _descriptor(
    resource_id: str,
    *,
    name: str,
    description: str = "",
    business_domains: tuple[str, ...] = (),
    entity_types: tuple[str, ...] = (),
    routing_terms: tuple[str, ...] = (),
    priority: int = 0,
) -> ResourceDescriptor:
    return ResourceDescriptor(
        resource_id=resource_id,
        source_id="knowledge-catalog",
        name=name,
        description=description,
        business_domains=business_domains,
        entity_types=entity_types,
        routing_terms=routing_terms,
        retrieval_capabilities=("dense", "sparse"),
        priority=priority,
        release_id="release-1",
        index_version="index-v1",
    )


def _select(
    *,
    authorized_resource_ids: tuple[str, ...] = ("kb-contract", "kb-hr", "kb-procurement"),
    requested_resource_ids: tuple[str, ...] = (),
    hard_scope_applied: bool = False,
    descriptors: tuple[ResourceDescriptor, ...],
    signals: ResourceSelectionSignals | None = None,
    max_selected: int = 3,
    selector_version: str | None = None,
    ranked_candidates: tuple[AuthorizedResourceRankSeed, ...] | None = None,
) -> ResourceSelectionPlan:
    values = dict(
        request_id="req-1",
        trace_id="req-1",
        route_plan_id="route-1",
        route_plan_revision=1,
        scope_grant_id="grant-1",
        scope_grant_hash="a" * 64,
        authorized_resource_ids=authorized_resource_ids,
        requested_resource_ids=requested_resource_ids,
        hard_scope_applied=hard_scope_applied,
        descriptors=descriptors,
        signals=signals or ResourceSelectionSignals(),
        max_selected=max_selected,
    )
    if selector_version is not None:
        values["selector_version"] = selector_version
    if ranked_candidates is not None:
        values["ranked_candidates"] = ranked_candidates
    return AuthorizedResourceSelector().select(**values)


def test_contracts_are_frozen_and_reject_unknown_fields() -> None:
    descriptor = _descriptor("kb-hr", name="人力资源制度")

    with pytest.raises(ValidationError):
        descriptor.name = "changed"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        ResourceDescriptor.model_validate(
            {
                **descriptor.model_dump(),
                "physical_connection": "must-not-enter-contract",
            }
        )
    with pytest.raises(ValidationError, match="sorted and unique"):
        _descriptor(
            "kb-duplicate",
            name="重复字段",
            routing_terms=("制度", "制度"),
        )


def test_selector_rejects_any_descriptor_outside_authorized_scope() -> None:
    with pytest.raises(
        ResourceSelectionError,
        match="RESOURCE_DESCRIPTOR_OUTSIDE_AUTHORIZED_SCOPE",
    ):
        _select(
            authorized_resource_ids=("kb-allowed",),
            descriptors=(
                _descriptor("kb-allowed", name="允许资源"),
                _descriptor("kb-hidden", name="隐藏资源"),
            ),
        )


def test_explicit_scope_is_a_hard_upper_bound() -> None:
    plan = _select(
        requested_resource_ids=("kb-contract",),
        hard_scope_applied=True,
        descriptors=(
            _descriptor(
                "kb-contract",
                name="合同管理",
                routing_terms=("合同",),
            ),
            _descriptor(
                "kb-procurement",
                name="采购管理",
                routing_terms=("采购",),
                priority=100,
            ),
        ),
        signals=ResourceSelectionSignals(routing_terms=("采购",)),
    )

    assert plan.strategy == "explicit_scope_ranked"
    assert plan.hard_scope_applied is True
    assert plan.eligible_resource_ids == ("kb-contract",)
    assert plan.selected_resource_ids == ("kb-contract",)
    assert "kb-procurement" not in plan.model_dump_json()


def test_ranked_selection_is_deterministic_and_bounded() -> None:
    descriptors = (
        _descriptor(
            "kb-hr",
            name="员工人事制度",
            business_domains=("human_resources",),
            routing_terms=("请假", "福利"),
        ),
        _descriptor(
            "kb-contract",
            name="合同管理制度",
            business_domains=("legal",),
            routing_terms=("合同",),
        ),
        _descriptor(
            "kb-procurement",
            name="采购操作手册",
            business_domains=("procurement",),
            routing_terms=("供应商", "采购"),
        ),
    )
    signals = ResourceSelectionSignals(
        business_domains=("procurement",),
        routing_terms=("供应商",),
    )

    first = _select(descriptors=descriptors, signals=signals, max_selected=2)
    second = _select(
        descriptors=tuple(reversed(descriptors)),
        signals=ResourceSelectionSignals(
            routing_terms=("供应商",),
            business_domains=("procurement",),
        ),
        max_selected=2,
    )

    assert first.strategy == "deterministic_ranked"
    assert first.selected_resource_ids[0] == "kb-procurement"
    assert len(first.selected_resource_ids) <= 2
    assert first.model_dump() == second.model_dump()
    assert first.plan_hash == second.plan_hash


def test_zero_signal_uses_priority_bounded_authorized_fanout() -> None:
    plan = _select(
        descriptors=(
            _descriptor("kb-contract", name="合同", priority=20),
            _descriptor("kb-hr", name="人事", priority=10),
            _descriptor("kb-procurement", name="采购", priority=30),
        ),
        max_selected=2,
    )

    assert plan.strategy == "bounded_authorized_fanout"
    assert plan.selected_resource_ids == ("kb-procurement", "kb-contract")
    assert plan.reason_codes == ("RESOURCE_SELECTION_BOUNDED_FANOUT",)


def test_missing_descriptor_returns_typed_no_candidate_without_global_fallback() -> None:
    plan = _select(
        authorized_resource_ids=("kb-authorized-but-not-described",),
        descriptors=(),
    )

    assert plan.outcome == "no_candidate"
    assert plan.strategy == "no_candidate"
    assert plan.selected_resource_ids == ()
    assert plan.reason_codes == ("RESOURCE_SELECTION_NO_CANDIDATE",)


def test_requested_scope_must_already_be_authorized() -> None:
    with pytest.raises(
        ResourceSelectionError,
        match="REQUESTED_RESOURCE_OUTSIDE_AUTHORIZED_SCOPE",
    ):
        _select(
            authorized_resource_ids=("kb-allowed",),
            requested_resource_ids=("kb-hidden",),
            hard_scope_applied=True,
            descriptors=(_descriptor("kb-allowed", name="允许资源"),),
        )


def test_semantic_rank_seeds_still_use_the_authorized_selector_as_plan_authority() -> None:
    plan = _select(
        authorized_resource_ids=("kb-hr", "kb-procurement"),
        descriptors=(
            _descriptor("kb-hr", name="人事"),
            _descriptor("kb-procurement", name="采购"),
        ),
        selector_version=AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION,
        ranked_candidates=(
            AuthorizedResourceRankSeed(
                resource_id="kb-procurement",
                score=900_000,
                reason_codes=("SEMANTIC_PRIMARY",),
            ),
            AuthorizedResourceRankSeed(
                resource_id="kb-hr",
                score=600_000,
                reason_codes=("SEMANTIC_RELATED",),
            ),
        ),
    )

    assert plan.selector_version == AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION
    assert plan.selected_resource_ids == ("kb-procurement", "kb-hr")
    assert plan.selection_plan_id.startswith("resource-selection-")


def test_semantic_rank_seed_cannot_escape_the_authorized_scope() -> None:
    with pytest.raises(ResourceSelectionError, match="RESOURCE_SELECTION_RANK_OUT_OF_BOUNDS"):
        _select(
            authorized_resource_ids=("kb-hr", "kb-procurement"),
            descriptors=(
                _descriptor("kb-hr", name="人事"),
                _descriptor("kb-procurement", name="采购"),
            ),
            selector_version=AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION,
            ranked_candidates=(
                AuthorizedResourceRankSeed(
                    resource_id="kb-hidden",
                    score=1_000_000,
                    reason_codes=("SEMANTIC_PRIMARY",),
                ),
            ),
        )


def test_semantic_selector_version_and_rank_seed_are_bound_into_plan_identity() -> None:
    descriptors = (_descriptor("kb-hr", name="人事"),)
    common = {
        "authorized_resource_ids": ("kb-hr",),
        "descriptors": descriptors,
        "selector_version": AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION,
    }

    first = _select(
        **common,
        ranked_candidates=(
            AuthorizedResourceRankSeed(
                resource_id="kb-hr",
                score=900_000,
                reason_codes=("SEMANTIC_PRIMARY",),
            ),
        ),
    )
    second = _select(
        **common,
        ranked_candidates=(
            AuthorizedResourceRankSeed(
                resource_id="kb-hr",
                score=800_000,
                reason_codes=("SEMANTIC_PRIMARY",),
            ),
        ),
    )

    assert first.selection_plan_id != second.selection_plan_id
    assert first.plan_hash != second.plan_hash
