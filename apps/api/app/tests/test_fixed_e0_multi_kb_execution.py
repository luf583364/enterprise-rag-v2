"""Request-level knowledge Tool regressions under the approved sealed plan."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from app.application.execution.agent_tools import KnowledgeSearchTool, ToolExecutionContext
from app.application.execution.execution_control_context import build_execution_control_context
from app.application.execution.fixed_e0_skill_plan_compiler import FixedE0SkillPlanCompiler
from app.application.orchestration.fixed_e0_primary_runtime import FixedE0PrimaryRuntimeError
from app.application.execution.plan_executor import _to_canonical_result
from app.domain.skill_runtime.fixed_e0_primary import FixedE0PrimaryContextPacketV1
from app.application.skills.skill_catalog_provider import get_builtin_skill_catalog_provider
from app.domain.retrieval.evidence import EvidencePack
from app.domain.retrieval.request_context import RetrievalRequestContext, normalize_retrieval_query
from app.tests.test_fixed_e0_primary_contract import NOW
from app.tests.test_knowledge_skill_selected_scope import (
    _Membership,
    _Retrieval,
    _SpanSink,
    _Sources,
    _selected_packet,
    _runtime,
    _deliver,
)


def _request_level(strategy="per_resource", selected=("kb-default", "kb-hr")):
    request = _selected_packet(selected=selected).compile_request
    plan = (
        FixedE0SkillPlanCompiler(
            get_builtin_skill_catalog_provider(),
            _Sources(),
            True,
            clock=lambda: NOW,
            multi_kb_connection_enabled=True,
            multi_kb_rerank_strategy=strategy,
        )
        .compile(request)
        .execution_plan
    )
    context = ToolExecutionContext(
        control=build_execution_control_context(plan, validated_at=NOW),
        effective_query="leave policy",
        knowledge_scope=request.knowledge_scope,
    )
    return request, plan, context


def _request_level_packet(strategy="per_resource", *, shared_source=False):
    base = _selected_packet(shared_source=shared_source)
    compilation = FixedE0SkillPlanCompiler(
        get_builtin_skill_catalog_provider(),
        _Sources(),
        True,
        clock=lambda: NOW,
        multi_kb_connection_enabled=True,
        multi_kb_rerank_strategy=strategy,
    ).compile(base.compile_request)
    return FixedE0PrimaryContextPacketV1.build(
        **base.model_dump(
            exclude={"schema_version", "content_hash", "compile_request", "compilation"}
        ),
        compile_request=base.compile_request,
        compilation=compilation,
    )


class _MultiRetrieval(_Retrieval):
    def __init__(
        self, *, strategy="per_resource", fail=None, delay_first=False, wrong_release=False
    ):
        super().__init__(fail=fail, wrong_release=wrong_release)
        self.multi_kb_rerank_strategy = strategy
        self.prepare_calls = 0
        self.finalize_calls = []
        self.delay_first = delay_first

    def prepare_request_context(self, query):
        self.prepare_calls += 1
        return RetrievalRequestContext(
            normalized_query=normalize_retrieval_query(query),
            query_vector=(0.1, 0.2),
            embedding_fingerprint="embedding-v1",
            embedding_call_count=1,
            embedding_latency_ms=7,
        )

    def retrieve(self, query, kb, **kwargs):
        if self.delay_first and kb == "kb-default":
            time.sleep(0.03)
        return super().retrieve(query, kb, **kwargs)

    def retrieve_raw(self, query, kb, **kwargs):
        pack = self.retrieve(query, kb, **kwargs)
        return SimpleNamespace(kb_id=kb, pack=pack)

    def finalize_multi_kb(self, query, raw_results, **kwargs):
        self.finalize_calls.append((raw_results, kwargs))
        return EvidencePack(
            query=query,
            items=[item for raw in raw_results for item in raw.pack.items],
            embedding_fingerprint="embedding-v1",
            rerank_strategy="global",
            rerank_invocation_count=1,
            searched_resource_ids=list(kwargs["searched_resource_ids"]),
        )


def test_request_level_context_authorizes_exact_two_kb_node() -> None:
    request, plan, context = _request_level()
    node = plan.nodes[0]

    scoped = context.for_node(node)
    assert scoped.knowledge_base_id is None
    assert scoped.source_ids == ("kb-default", "source-hr")
    assert scoped.knowledge_scope == request.knowledge_scope
    scoped.assert_node_authorized(node, at=NOW)


def test_per_resource_request_reuses_one_embedding_and_preserves_route_order() -> None:
    _, plan, context = _request_level()
    service = _MultiRetrieval(delay_first=True)
    tool = KnowledgeSearchTool(service, membership_verifier=_Membership(), clock=lambda: NOW)

    result = asyncio.run(tool.execute(plan.nodes[0], context.for_node(plan.nodes[0])))

    assert result.status == "ok"
    assert service.prepare_calls == 1
    assert len(service.calls) == 2
    assert service.calls[0][1]["request_context"] is service.calls[1][1]["request_context"]
    assert [item.knowledge_base_id for item in result.typed_payload.excerpts] == [
        "kb-default",
        "kb-hr",
    ]
    assert not service.finalize_calls


def test_failed_selected_kb_cannot_return_a_partial_multi_kb_result() -> None:
    _, plan, context = _request_level()
    service = _MultiRetrieval(fail="kb-hr")
    tool = KnowledgeSearchTool(service, membership_verifier=_Membership(), clock=lambda: NOW)

    with pytest.raises(TimeoutError):
        asyncio.run(tool.execute(plan.nodes[0], context.for_node(plan.nodes[0])))
    assert service.prepare_calls == 1
    assert not service.finalize_calls


def test_global_request_runs_raw_recall_then_one_finalize() -> None:
    _, plan, context = _request_level("global")
    service = _MultiRetrieval(strategy="global")
    tool = KnowledgeSearchTool(service, membership_verifier=_Membership(), clock=lambda: NOW)

    result = asyncio.run(tool.execute(plan.nodes[0], context.for_node(plan.nodes[0])))

    assert result.status == "ok"
    assert service.prepare_calls == 1
    assert len(service.finalize_calls) == 1
    assert [raw.kb_id for raw in service.finalize_calls[0][0]] == ["kb-default", "kb-hr"]
    assert service.finalize_calls[0][1]["failed_resource_ids"] == ()


@pytest.mark.parametrize("strategy", ["per_resource", "global"])
def test_realtime_guard_gets_canonical_bindings_without_reordering_recall(
    strategy: str,
) -> None:
    class CanonicalGuard(_MultiRetrieval):
        def revalidate_snapshot_access(self, **kwargs):
            keys = tuple(
                (item.source_id, item.kb_id, item.document_ids)
                for item in kwargs["source_bindings"]
            )
            assert keys == tuple(sorted(set(keys)))
            super().revalidate_snapshot_access(**kwargs)

    _, plan, context = _request_level(strategy, selected=("kb-hr", "kb-default", "kb-third"))
    service = CanonicalGuard(strategy=strategy)
    tool = KnowledgeSearchTool(service, membership_verifier=_Membership(), clock=lambda: NOW)

    result = asyncio.run(tool.execute(plan.nodes[0], context.for_node(plan.nodes[0])))

    assert result.status == "ok"
    assert [item.knowledge_base_id for item in result.typed_payload.excerpts] == [
        "kb-hr",
        "kb-default",
        "kb-third",
    ]
    assert len(service.checks) >= 2


def test_sealed_strategy_drift_refuses_before_any_backend_read() -> None:
    _, plan, context = _request_level("global")
    service = _MultiRetrieval(strategy="per_resource")
    tool = KnowledgeSearchTool(service, membership_verifier=_Membership(), clock=lambda: NOW)

    with pytest.raises(ValueError, match="MULTI_KB_RERANK_STRATEGY_MISMATCH"):
        asyncio.run(tool.execute(plan.nodes[0], context.for_node(plan.nodes[0])))
    assert service.prepare_calls == 0
    assert service.calls == []


@pytest.mark.parametrize("empty", [False, True])
def test_canonical_result_preserves_each_selected_source_and_release(empty: bool) -> None:
    _, plan, context = _request_level()
    service = _MultiRetrieval()
    service.empty = empty
    tool = KnowledgeSearchTool(service, membership_verifier=_Membership(), clock=lambda: NOW)
    scoped = context.for_node(plan.nodes[0])
    legacy = asyncio.run(tool.execute(plan.nodes[0], scoped))

    result = _to_canonical_result(
        legacy,
        node=plan.nodes[0],
        plan=plan,
        context=scoped,
        batch_idempotency_key="multi-kb-test",
        execution_round=1,
        superstep=1,
        batch_started_at=NOW,
        batch_completed_at=NOW,
    )

    assert result.status == ("empty" if empty else "ok")
    assert {item.source_id for item in result.provenance} == {"kb-default", "source-hr"}
    assert {item.index_version for item in result.provenance} == {
        ref.document_index_version_id
        for ref in scoped.knowledge_scope.snapshot.knowledge_bases
        if ref.kb_id in {"kb-default", "kb-hr"}
    }
    assert result.knowledge_base_ids == ("kb-default", "kb-hr")


@pytest.mark.parametrize("strategy", ["per_resource", "global"])
def test_real_runtime_delivers_request_level_multi_kb_without_second_fusion(
    strategy: str, monkeypatch
) -> None:
    if strategy == "global":

        def _unexpected_fusion(*_args, **_kwargs):
            raise AssertionError("global ranking must not be fused again")

        monkeypatch.setattr(
            "app.application.orchestration.fixed_e0_primary_runtime.fuse_knowledge_candidates",
            _unexpected_fusion,
        )
    service = _MultiRetrieval(strategy=strategy)
    sink = _SpanSink()
    primary, membership = _runtime(service, sink=sink)

    delivered = _deliver(primary, _request_level_packet(strategy))

    assert delivered.state.lifecycle == "delivery_ready"
    assert service.prepare_calls == 1
    assert len(service.calls) == 2
    assert len(membership.seen) == 2
    assert len(delivered.delivery_artifact.answer_view.citations) == 2
    spans = [span for span in sink.spans if span.name.startswith("retrieval.")]
    assert len([span for span in spans if span.name == "retrieval.resource"]) == 2
    assert len([span for span in spans if span.name == "retrieval.request_embedding"]) == 1
    assert (
        next(span for span in spans if span.name == "retrieval.request_embedding").attributes[
            "embedding_calls"
        ]
        == 1
    )
    assert len([span for span in spans if span.name == "retrieval.request"]) == 1
    assert len([span for span in spans if span.name == "retrieval.global_rerank"]) == (
        1 if strategy == "global" else 0
    )
    assert len([span for span in spans if span.name == "retrieval.evidence_fusion"]) == (
        0 if strategy == "global" else 1
    )


@pytest.mark.parametrize("strategy", ["per_resource", "global"])
@pytest.mark.parametrize("failure", ["backend", "wrong_release"])
def test_request_level_failure_refuses_entire_answer(strategy: str, failure: str) -> None:
    service = _MultiRetrieval(
        strategy=strategy,
        fail="kb-hr" if failure == "backend" else None,
        wrong_release=failure == "wrong_release",
    )
    primary, _ = _runtime(service)

    with pytest.raises(FixedE0PrimaryRuntimeError, match="KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE"):
        _deliver(primary, _request_level_packet(strategy))

    assert len(service.calls) == 2
    assert not service.finalize_calls


@pytest.mark.parametrize("strategy", ["per_resource", "global"])
def test_two_kbs_may_share_one_authorized_source_without_merging_release_identity(
    strategy: str,
) -> None:
    primary, membership = _runtime(_MultiRetrieval(strategy=strategy))

    delivered = _deliver(primary, _request_level_packet(strategy, shared_source=True))

    assert delivered.state.lifecycle == "delivery_ready"
    assert {item.kb_id for item in membership.seen} == {"kb-default", "kb-hr"}
    assert {item.kb_release_id for item in membership.seen} == {
        "release-kb-default",
        "release-kb-hr",
    }
