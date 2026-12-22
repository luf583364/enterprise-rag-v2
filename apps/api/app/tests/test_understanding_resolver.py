from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest

from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.resolver import (
    DeterministicResolver,
    EntityReference,
    SourceBindingReference,
)
from app.domain.agent_run.understanding import (
    DeliverableSpec,
    GoalUnderstandingCandidate,
    GoalUnderstandingCandidateV2,
    RequirementSpanV1,
    SemanticUnderstanding,
    SlotCandidate,
    UnderstandingCandidate,
    UnderstandingCandidateV2,
)
from app.domain.context.query_plan import QueryPlan
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.query_routing.goal_registry import GoalRegistry


@pytest.mark.parametrize("version", ["v1", "v2"])
@pytest.mark.parametrize(
    ("query", "expected_basis"),
    [
        ("对比2025年上半年和下半年的销售额。", True),
        ("比较2025年下半年与上半年的订单数量", True),
        ("对比上半年和下半年的销售额", False),
        ("2024年上半年和2025年下半年销售额", False),
        ("对比2025年上半年的销售额", False),
        ("对比2024年和2025年的销售额", True),
        ("2025年销售额同比", True),
        ("2025年10月销售额环比", True),
    ],
)
def test_calendar_half_comparison_basis_uses_deterministic_query(
    version: str, query: str, expected_basis: bool
) -> None:
    resolver = DeterministicResolver(
        source_binding_registry=_Bindings(), reference_date=date(2025, 12, 31)
    )
    fields = dict(
        candidate_id="comparison",
        ordinal=1,
        goal_type="business.comparison",
        objective="Compare sales",
        standalone_query=query,
        slot_candidates=(SlotCandidate(slot_type="comparison_basis", value="model proposal"),),
        confidence=0.95,
    )
    delivery = DeliverableSpec(response_mode="inline_analysis")
    if version == "v1":
        candidate = UnderstandingCandidate(
            workspace_candidate="business",
            task_candidate="comparison",
            goal_candidates=(GoalUnderstandingCandidate(**fields),),
            desired_output="analysis",
            deliverable_spec=delivery,
            confidence=0.95,
        )
        result = resolver.resolve(candidate, _packet(query))
        scope = result.time_range
        refs = result.resolved_slot_refs
        comparison_range = result.comparison_time_range
    else:
        candidate = UnderstandingCandidateV2(
            workspace_candidate="business",
            task_candidate="comparison",
            goal_candidates=(
                GoalUnderstandingCandidateV2(
                    **fields,
                    requirement_span=RequirementSpanV1(
                        start=0, end=len(query), text_sha256=sha256(query.encode()).hexdigest()
                    ),
                    output_intent="comparison",
                ),
            ),
            desired_output="analysis",
            deliverable_spec=delivery,
            confidence=0.95,
        )
        registry = GoalRegistry.from_yaml(
            Path(__file__).resolve().parents[2] / "config/goal_registry.example.yaml"
        )
        result = resolver.resolve_goals(candidate, _packet(query), goal_registry=registry)
        local = result.goal_resolutions[0]
        scope = local.time_scope
        refs = local.resolved_slot_refs
        comparison_range = None
        assert ("comparison_basis" not in local.missing_requirements) is expected_basis
    assert any(ref.startswith("slot:comparison_basis:") for ref in refs) is expected_basis
    if (
        query.startswith(("对比2025年上半年", "比较2025年下半年"))
        and "上半年" in query
        and "下半年" in query
    ):
        assert scope is not None
        assert (scope.start, scope.end) == (date(2025, 1, 1), date(2025, 12, 31))
        assert comparison_range is None


class _Understander:
    def __init__(self, response: str | Exception) -> None:
        self.response = response

    def generate(self, _query: str, _memory) -> str:
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class _Entities:
    def resolve(self, mentions: list[str]) -> list[EntityReference]:
        return [
            EntityReference(
                entity_id="company-toray", display_name="日本东丽", entity_type="company"
            )
            for mention in mentions
            if mention == "东丽"
        ]


class _Bindings:
    def resolve(self, workspace: str) -> SourceBindingReference | None:
        if workspace == "business":
            return SourceBindingReference(binding_id="sales-smoke", status="enabled")
        return None


def _packet(query: str) -> ContextPacket:
    return ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="request-1",
            session_id="session-1",
            workspace_mode="business",
            raw_query=query,
            release_id="release-1",
            model_version=None,
        ),
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            action="pass_through",
            relation_type="standalone",
            effective_query=query,
            history_scope="none",
        ),
    )


def test_semantic_understanding_rejects_bad_json_with_empty_candidate() -> None:
    candidate = SemanticUnderstanding(_Understander("not json")).understand(
        _packet("东丽卖得怎么样")
    )

    assert candidate.workspace_candidate == "clarify"
    assert candidate.confidence == 0.0
    assert candidate.capability_candidates == []


def test_semantic_understanding_preserves_policy_denial() -> None:
    error = EgressPolicyDenied("egress_source_denied")
    with pytest.raises(EgressPolicyDenied) as caught:
        SemanticUnderstanding(_Understander(error)).understand(_packet("东丽卖得怎么样"))
    assert caught.value is error


def test_semantic_understanding_keeps_provider_failure_fallback() -> None:
    candidate = SemanticUnderstanding(_Understander(TimeoutError("timeout"))).understand(
        _packet("东丽卖得怎么样")
    )
    assert candidate == UnderstandingCandidate.empty()


def test_semantic_understanding_rejects_extra_executable_fields() -> None:
    candidate = SemanticUnderstanding(
        _Understander(
            """{"workspace_candidate":"business","task_candidate":"sales_analysis","""
            """"capability_candidates":[],"entity_mentions":[],"time_expression":null,"""
            """"desired_output":"analysis","deliverable_spec":{"response_mode":"inline_analysis"},"""
            """"missing_information":[],"confidence":0.91,"sql":"select * from orders"}"""
        )
    ).understand(_packet("销售额"))

    assert candidate == UnderstandingCandidate.empty()


def test_semantic_understanding_accepts_only_schema_and_never_tool_parameters() -> None:
    candidate = SemanticUnderstanding(
        _Understander(
            """{"workspace_candidate":"business","task_candidate":"sales_analysis","""
            """"capability_candidates":["descriptive_analytics"],"entity_mentions":["东丽"],"""
            """"time_expression":"2020年第三季度","desired_output":"analysis","""
            """"deliverable_spec":{"response_mode":"inline_analysis","inline_components":["summary","kpi"],"""
            """"report_mode":"none","export_formats":[]},"missing_information":[],"confidence":0.91}"""
        )
    ).understand(_packet("东丽 2020年第三季度卖得怎么样"))

    assert candidate.workspace_candidate == "business"
    assert candidate.deliverable_spec.response_mode == "inline_analysis"
    assert not hasattr(candidate, "sql")


def test_semantic_understanding_accepts_bounded_multi_goal_candidates() -> None:
    candidate = SemanticUnderstanding(
        _Understander(
            """{"workspace_candidate":"business","task_candidate":"composite","""
            """"capability_candidates":[],"entity_mentions":[],"time_expression":null,"""
            """"goal_candidates":[{"candidate_id":"goal-1","ordinal":1,"""
            """"goal_type":"business.descriptive_analysis","objective":"分析销售额","""
            """"standalone_query":"分析东丽2020年销售额","entity_mentions":["东丽"],"""
            """"time_expression":"2020年","slot_candidates":[],"""
            """"depends_on_candidate_ids":[],"confidence":0.92}],"""
            """"desired_output":"analysis","deliverable_spec":{"response_mode":"inline_analysis"},"""
            """"missing_information":[],"confidence":0.92}"""
        )
    ).understand(_packet("换一种说法，帮我看看东丽2020年卖得怎么样"))

    assert candidate.goal_candidates[0].goal_type == "business.descriptive_analysis"
    assert candidate.goal_candidates[0].standalone_query == "分析东丽2020年销售额"


def test_deterministic_order_and_time_override_conflicting_model_slots() -> None:
    candidate = UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="order_and_analysis",
        capability_candidates=["business_lookup"],
        entity_mentions=[],
        time_expression="2021年",
        goal_candidates=[
            GoalUnderstandingCandidate(
                candidate_id="goal-1",
                ordinal=1,
                goal_type="business.order.lookup",
                objective="查询订单",
                standalone_query="查询订单",
                time_expression="2021年",
                slot_candidates=[
                    SlotCandidate(slot_type="business_identifier", value="EP99999999")
                ],
                confidence=0.95,
            )
        ],
        desired_output="answer",
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=0.95,
    )

    resolved = DeterministicResolver(
        entity_registry=_Entities(),
        source_binding_registry=_Bindings(),
        reference_date=date(2022, 12, 31),
    ).resolve(candidate, _packet("查询2020年订单 RD12345678"))

    assert resolved.time_range is not None
    assert resolved.time_range.start == date(2020, 1, 1)
    assert "TIME_CANDIDATE_OVERRIDDEN" in resolved.candidate_conflicts
    assert "BUSINESS_IDENTIFIER_CANDIDATE_OVERRIDDEN" in resolved.candidate_conflicts
    assert "BUSINESS_IDENTIFIER_DETERMINISTIC" in resolved.deterministic_rule_hits
    assert any(ref.startswith("slot:business_identifier:") for ref in resolved.resolved_slot_refs)
    assert all(
        "RD12345678" not in ref and "EP99999999" not in ref for ref in resolved.resolved_slot_refs
    )


@pytest.mark.parametrize(
    ("query", "mentions", "goal_types", "expects_entity"),
    [
        ("查询牌号 T03 的订单记录", ["T03"], ("business.order.lookup",), False),
        ("查询订单 RD12345678", [" rd12345678 "], ("business.order.lookup",), False),
        ("查询运单 EP12345678", ["EP12345678"], ("business.order.lookup",), False),
        ("查询牌号 T－03 的订单记录", ["T-03"], ("business.order.lookup",), False),
        ("查询司机张三的运输记录", ["张三"], ("business.order.lookup",), False),
        ("查询牌号 T03 的订单记录", ["T030"], ("business.order.lookup",), True),
        ("查询订单记录", ["T03"], ("business.order.lookup",), True),
        ("查询 T03 的订单记录", ["T03", "未知企业"], ("business.order.lookup",), True),
        ("查询 T03 的订单记录", ["未知企业"], ("business.order.lookup",), True),
        ("分析 T03 的订单记录", ["T03"], ("business.descriptive_analysis",), True),
        (
            "查询 T03 的订单记录并分析其销售趋势",
            ["T03"],
            ("business.order.lookup", "business.descriptive_analysis"),
            True,
        ),
        ("查询 T03 的订单记录", ["T03"], (), True),
    ],
)
def test_business_identifier_mentions_preserve_entity_scope_requirements(
    query: str,
    mentions: list[str],
    goal_types: tuple[str, ...],
    expects_entity: bool,
) -> None:
    candidate = UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="lookup",
        entity_mentions=mentions,
        goal_candidates=tuple(
            GoalUnderstandingCandidate(
                candidate_id=f"goal-{ordinal}",
                ordinal=ordinal,
                goal_type=goal_type,
                objective="处理明确请求",
                standalone_query=query,
                entity_mentions=tuple(mentions),
                confidence=0.95,
            )
            for ordinal, goal_type in enumerate(goal_types, start=1)
        ),
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=0.95,
    )

    resolved = DeterministicResolver(
        entity_registry=_Entities(),
        source_binding_registry=_Bindings(),
        reference_date=date(2022, 12, 31),
    ).resolve(candidate, _packet(query))

    assert ("entity" in resolved.missing_slots) is expects_entity
    assert resolved.entity_refs == []
    assert resolved.candidate == candidate
    if not expects_entity:
        assert any(
            ref.startswith("slot:business_identifier:") for ref in resolved.resolved_slot_refs
        )
        assert "BUSINESS_IDENTIFIER_ENTITY_DISAMBIGUATED" in resolved.deterministic_rule_hits


class _ConflictingEntities:
    def resolve(self, mentions: list[str]) -> list[EntityReference]:
        resolved: list[EntityReference] = []
        for mention in mentions:
            if "东丽" in mention:
                resolved.append(
                    EntityReference(
                        entity_id="company-toray",
                        display_name="日本东丽",
                        entity_type="company",
                    )
                )
            if mention == "西丽":
                resolved.append(
                    EntityReference(
                        entity_id="company-west",
                        display_name="西丽",
                        entity_type="company",
                    )
                )
        return resolved


def test_registry_entity_from_query_overrides_conflicting_model_mention() -> None:
    candidate = UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="sales_analysis",
        entity_mentions=["西丽"],
        time_expression="2020年",
        desired_output="analysis",
        deliverable_spec=DeliverableSpec(response_mode="inline_analysis"),
        confidence=0.95,
    )

    resolved = DeterministicResolver(
        entity_registry=_ConflictingEntities(),
        source_binding_registry=_Bindings(),
        reference_date=date(2022, 12, 31),
    ).resolve(candidate, _packet("分析东丽2020年销售额"))

    assert [item.entity_id for item in resolved.entity_refs] == ["company-toray"]
    assert "ENTITY_CANDIDATE_OVERRIDDEN" in resolved.candidate_conflicts


@pytest.mark.parametrize(
    ("query", "proposal", "year"),
    [
        ("工龄达到12年可休几天？", "12年", None),
        ("工作年限12年，按2024年制度能休假几天？", "12年", 2024),
        ("工作年限12年，查2025年制度里12年的规定。", "12年", 2025),
        ("查《预算模板2020.xlsx》里的2026年金额。", "2020", 2026),
        ("按《采购年度计划2021》说明2023年预算。", "2021", 2023),
    ],
)
def test_legacy_knowledge_duration_and_title_do_not_replace_a_calendar_query(query, proposal, year):
    candidate = UnderstandingCandidate(
        workspace_candidate="knowledge",
        task_candidate="knowledge.question_answer",
        time_expression=proposal,
        desired_output="answer",
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=0.91,
    )
    resolved = DeterministicResolver(reference_date=date(2026, 1, 1)).resolve(
        candidate, _packet(query)
    )
    assert (resolved.time_range.start.year if resolved.time_range else None) == year


def test_deterministic_resolver_uses_only_approved_entity_time_and_binding() -> None:
    candidate = UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="sales_analysis",
        capability_candidates=["descriptive_analytics"],
        entity_mentions=["东丽"],
        time_expression="2020年第三季度",
        desired_output="analysis",
        deliverable_spec=DeliverableSpec(response_mode="inline_analysis"),
        confidence=0.91,
    )
    resolved = DeterministicResolver(
        entity_registry=_Entities(),
        source_binding_registry=_Bindings(),
        reference_date=date(2020, 12, 31),
    ).resolve(candidate, _packet("东丽 2020年第三季度卖得怎么样"))

    assert resolved.entity_refs == [
        EntityReference(entity_id="company-toray", display_name="日本东丽", entity_type="company")
    ]
    assert resolved.time_range is not None
    assert resolved.time_range.start == date(2020, 7, 1)
    assert resolved.source_binding == SourceBindingReference(
        binding_id="sales-smoke", status="enabled"
    )
    assert resolved.evaluation_frame is None
    assert resolved.missing_slots == ["evaluation_benchmark"]


def test_deterministic_resolver_requires_a_known_entity_and_benchmark_for_quality_judgment() -> (
    None
):
    candidate = UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="sales_analysis",
        capability_candidates=["descriptive_analytics"],
        entity_mentions=["未知企业"],
        time_expression=None,
        desired_output="analysis",
        deliverable_spec=DeliverableSpec(response_mode="inline_analysis"),
        confidence=0.91,
    )
    resolved = DeterministicResolver(
        entity_registry=_Entities(),
        source_binding_registry=_Bindings(),
        reference_date=date(2020, 12, 31),
    ).resolve(candidate, _packet("未知企业卖得好不好"))

    assert resolved.entity_refs == []
    assert resolved.evaluation_frame is None
    assert set(resolved.missing_slots) == {"entity", "time_range", "evaluation_benchmark"}
