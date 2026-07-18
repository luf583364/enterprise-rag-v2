from datetime import date

from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.resolver import (
    DeterministicResolver,
    EntityReference,
    SourceBindingReference,
)
from app.domain.agent_run.understanding import (
    DeliverableSpec,
    SemanticUnderstanding,
    UnderstandingCandidate,
)
from app.domain.context.query_plan import QueryPlan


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
