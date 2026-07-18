from datetime import UTC, date, datetime

from app.domain.agent_run.evidence import EvidenceBundle, EvidenceBundleItem
from app.domain.agent_run.sufficiency import EvidenceSufficiencyJudge, SufficiencyScope


def _item(*, requirement_id: str, value: int = 100, scope: str = "analyst", as_of=None):
    return EvidenceBundleItem(
        item_id=f"item-{requirement_id}-{value}",
        requirement_id=requirement_id,
        item_type="fact_payload",
        tool_call_id=f"call-{requirement_id}",
        node_id="analytics",
        source_versions={"analytics": "v1"},
        data_as_of=as_of or datetime(2020, 12, 31, tzinfo=UTC),
        permission_scope=scope,
        entity_refs=["customer-1"],
        period_start=date(2020, 1, 1),
        period_end=date(2020, 12, 31),
        content={"result": {"kpis": [{"id": "sales", "value": value}]}},
        content_hash=f"hash-{requirement_id}-{value}",
    )


def _bundle(*items: EvidenceBundleItem, coverage=None) -> EvidenceBundle:
    return EvidenceBundle(
        plan_id="plan-1",
        items=list(items),
        requirement_coverage=coverage or {"sales": "covered", "project": "covered"},
        tool_call_ids=[item.tool_call_id for item in items],
    )


def _scope() -> SufficiencyScope:
    return SufficiencyScope(
        permission_scope="analyst",
        entity_refs=["customer-1"],
        period_start=date(2020, 1, 1),
        period_end=date(2020, 12, 31),
        minimum_data_as_of=datetime(2020, 1, 1, tzinfo=UTC),
    )


def test_judge_returns_sufficient_only_when_all_requirements_are_compatible() -> None:
    result = EvidenceSufficiencyJudge().judge(
        _bundle(_item(requirement_id="sales"), _item(requirement_id="project")), _scope()
    )

    assert result.outcome == "sufficient"
    assert result.requirement_coverage == {"sales": "covered", "project": "covered"}


def test_judge_requeries_only_missing_requirement_and_stops_without_new_evidence() -> None:
    bundle = _bundle(
        _item(requirement_id="sales"), coverage={"sales": "covered", "project": "missing"}
    )

    requery = EvidenceSufficiencyJudge().judge(bundle, _scope(), new_evidence_available=True)
    stopped = EvidenceSufficiencyJudge().judge(bundle, _scope(), new_evidence_available=False)

    assert requery.outcome == "requery"
    assert requery.missing_requirement_ids == ["project"]
    assert stopped.outcome == "stop_with_limitations"


def test_judge_rejects_conflicting_or_wrong_scope_evidence() -> None:
    conflict = EvidenceSufficiencyJudge().judge(
        _bundle(_item(requirement_id="sales", value=100), _item(requirement_id="sales", value=120)),
        _scope(),
    )
    denied = EvidenceSufficiencyJudge().judge(
        _bundle(_item(requirement_id="sales", scope="viewer"), _item(requirement_id="project")),
        _scope(),
    )

    assert conflict.outcome == "conflict"
    assert denied.outcome == "clarify"
