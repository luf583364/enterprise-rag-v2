"""Regression for real subject-resume, global-budget and diagnostic failures."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
from anyio import to_thread

from app.application.observability.query_log_stream import QueryLogStream
from app.domain.observability.sink import observe_stage
from app.domain.query.classifier import classify_query
from app.domain.retrieval.policy import RetrievalProfile
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest
from app.schemas.events import DoneEvent, StartEvent
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_slot_continuation import _reply
from app.tests.test_multi_kb_global_rerank import _services


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("样本企业的法人是谁？", "single_fact"),
        ("样本企业什么时候成立？", "single_fact"),
        ("介绍一下样本企业", "introduction"),
        ("列出样本企业全部子公司", "list"),
        ("列出样本企业所有产品", "table_aggregation"),
    ],
)
def test_subject_resume_preserves_original_query_intent(tmp_path, monkeypatch, query, expected):
    from app.tests.test_subject_clarification import _setup

    service, model, _, envelope, packet, handoff, proof = _setup(tmp_path, monkeypatch, query)
    packet = packet.model_copy(
        update={
            "query_plan": packet.query_plan.model_copy(
                update={"conversation_action": "continue_topic"}
            )
        }
    )
    clarification = service.open_subject_clarification(
        handoff=handoff, proof=proof, now=NOW + timedelta(seconds=2)
    )
    result = _reply(
        service,
        envelope,
        packet,
        SimpleNamespace(clarification=clarification),
        request_id="request:subject-budget",
        text="样本科技有限公司",
    )
    assert result.status == "planned", result.reason_codes
    goal = result.multi_goal_handoff.route.goals[0]
    assert query in goal.standalone_query
    assert goal.requirement_id == handoff.route.goals[0].requirement_id
    assert goal.subjects[0].display_label == "样本科技有限公司"
    assert classify_query(goal.standalone_query).query_type == expected
    assert len(model.calls) == 1  # No second semantic interpretation of the goal.


@pytest.mark.parametrize("resources", [("kb-a",), ("kb-a", "kb-b", "kb-c")])
def test_goal_style_global_retrieval_obeys_query_budget(resources):
    _, retrieval, _, reranker = _services()
    query = "东华能源的法人是谁？"
    context = retrieval.prepare_request_context(query)
    raw = tuple(retrieval.retrieve_raw(query, kb, request_context=context) for kb in resources)
    result = retrieval.finalize_multi_kb(query, raw, searched_resource_ids=resources)
    assert [r.pack.candidate_k for r in raw] == [15] * len(resources)
    assert [len(r.pack.items) for r in raw] == [15] * len(resources)
    assert result.candidate_k == 15 * len(resources)
    assert result.rerank_top_n == 8
    assert reranker.batch_sizes == [8]
    assert result.context_default_top_n == result.context_selected_count == 4


def test_profile_remains_a_ceiling_and_does_not_force_broad_queries_to_single_fact():
    _, retrieval, _, _ = _services()
    profile = RetrievalProfile(per_resource_recall_top_k=10, global_rerank_top_n=6)
    assert profile.effective_limits(retrieval._budget_for_query("法人是谁")) == (10, 6)
    assert RetrievalProfile().effective_limits(retrieval._budget_for_query("介绍一下公司")) == (
        20,
        20,
    )


def test_parallel_goal_metrics_are_aggregated_once_and_request_isolated(tmp_path):
    sink = JsonlSink(tmp_path)

    async def run(request_id, goal_count):
        observer = QueryLogStream(
            sink,
            request=ChatRequest(message="法人是谁"),
            principal=None,
            release_id="release-test",
            request_id=request_id,
        )

        async def events():
            yield StartEvent(
                request_id=request_id, session_id="test-session", timestamp=NOW.isoformat()
            )

            async def retrieve():
                _, retrieval, _, _ = _services()

                def work():
                    query = "法人是谁"
                    raw = tuple(retrieval.retrieve_raw(query, kb) for kb in ("kb-a", "kb-b"))
                    retrieval.finalize_multi_kb(query, raw, searched_resource_ids=("kb-a", "kb-b"))

                await to_thread.run_sync(work)

            await asyncio.gather(*(retrieve() for _ in range(goal_count)))
            yield DoneEvent(request_id=request_id, latency_ms=123)

        async for event in observer.wrap_stream(events(), progress_text=""):
            # Observation must not leak into the SSE consumer.
            with observe_stage("consumer.must_not_be_recorded"):
                pass

    async def main():
        await asyncio.gather(run("one", 1), run("two", 2))

    asyncio.run(main())
    for record in sink.read_queries():
        count = 1 if record.request_id == "one" else 2
        assert record.candidate_k == record.retrieved_count == 30 * count
        assert record.rerank_top_n == record.rerank_input_count == 8 * count
        assert record.context_selected_count == 4 * count
        assert record.semantic_query_type == "single_fact"
        assert record.retrieval_invoked
    assert not any(s.name == "consumer.must_not_be_recorded" for s in sink.read_spans())


def test_observation_records_model_attempts_and_failures_without_prompt_payload(tmp_path):
    from app.domain.observability.sink import observation_scope
    from app.domain.retrieval.evidence import EvidencePack
    from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy, published_model_scope

    class Model:
        def generate(self, *args, **kwargs):
            return "private answer"

        def complete(self, request):
            raise RuntimeError("private provider error")

    sink = JsonlSink(tmp_path)
    proxy = PurposeModelProxy("answer")
    with (
        observation_scope(sink, "model-request", "release-test"),
        published_model_scope(lambda purpose, evidence: Model()),
    ):
        assert (
            proxy.generate("private prompt", EvidencePack(query="private query"))
            == "private answer"
        )
        with pytest.raises(RuntimeError):
            proxy.complete(None)
    spans = sink.read_spans()
    assert [span.status for span in spans] == ["ok", "error"]
    assert all(span.name == "model.completion" for span in spans)
    assert all(span.attributes["purpose"] == "answer" for span in spans)
    assert "private" not in repr([span.model_dump() for span in spans])


def test_observation_failure_does_not_change_business_result():
    from app.domain.observability.sink import observation_scope, NullSink

    class BrokenSink(NullSink):
        def record_span(self, record):
            raise RuntimeError("sink unavailable")

    with observation_scope(BrokenSink(), "request", None):
        with observe_stage("test.stage"):
            result = 42
        with pytest.raises(ValueError, match="business failure"):
            with observe_stage("test.stage"):
                raise ValueError("business failure")
    assert result == 42
