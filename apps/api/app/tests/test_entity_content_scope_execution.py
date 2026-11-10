"""Published document scopes stay exact through retrieval and global finalization."""

import pytest

from app.application.execution.agent_tools import KnowledgeSearchTool
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.domain.analytics.product_identity import ProductIdentity, ProductContentScope
from app.tests.test_fixed_e0_multi_kb_execution import _MultiRetrieval, _request_level
from app.tests.test_fixed_e0_primary_contract import NOW
from app.tests.test_knowledge_skill_selected_scope import _Membership


def case(strategy="per_resource"):
    _, _, context = _request_level(strategy)
    ref = context.knowledge_scope.snapshot.knowledge_bases[0]
    scopes = tuple(
        ProductContentScope(
            kb_id=ref.kb_id,
            document_id=doc,
            revision_id=f"revision-{doc}",
            content_hash="d" * 64,
            release_id=ref.release_id,
            source_spans=("row:1",),
        )
        for doc in ("manual", "bulletin")
    )
    identity = ProductIdentity(
        product_master_id="product",
        source_product_ids=["P-1"],
        canonical_name="产品一",
        kb_id=ref.kb_id,
        version="1",
        status="enabled",
        content_scopes=scopes,
    )
    return context, identity


class Retrieval(_MultiRetrieval):
    wrong_document = False
    failure = False
    leak_after_rerank = False

    def retrieve(self, query, kb, **kwargs):
        selection = kwargs["metadata_filter"]
        if self.failure and selection["file_id"] == "bulletin":
            raise TimeoutError("document read unavailable")
        pack = super().retrieve(query, kb, **kwargs)
        document = "other-product" if self.wrong_document else selection["file_id"]
        item = pack.items[0]
        return pack.model_copy(
            update={
                "items": [
                    item.model_copy(
                        update={
                            "file_id": document,
                            "source_span": "row:1",
                            "knowledge_base_lineage": item.knowledge_base_lineage.model_copy(
                                update={
                                    "document_id": document,
                                    "document_revision_id": selection["revision_id"],
                                    "chunk_id": f"chunk-{document}",
                                }
                            ),
                        }
                    )
                ]
            }
        )

    def finalize_multi_kb(self, *args, **kwargs):
        pack = super().finalize_multi_kb(*args, **kwargs)
        if self.leak_after_rerank:
            pack.items.append(pack.items[0].model_copy(update={"source_span": "other-section"}))
        return pack


async def run(retrieval, context, identity):
    tool = KnowledgeSearchTool(retrieval, membership_verifier=_Membership(), clock=lambda: NOW)
    return await tool.retrieve_scoped(
        scope=context.knowledge_scope,
        query="说明产品性能",
        period_start=None,
        period_end=None,
        trace_id="trace",
        release_id="release",
        product_identity=identity,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("strategy", ["global", "per_resource"])
async def test_multiple_documents_remain_separate_but_use_one_embedding(strategy):
    context, identity = case(strategy)
    retrieval = Retrieval(strategy=strategy)
    pack = await run(retrieval, context, identity)
    assert {item.file_id for item in pack.items} == {"manual", "bulletin"}
    assert retrieval.prepare_calls == 1
    assert len(retrieval.calls) == 2
    assert all(
        call[1]["metadata_filter"]["source_span_in"] == ("row:1",) for call in retrieval.calls
    )
    assert {call[1]["metadata_filter"]["file_id"] for call in retrieval.calls} == {
        "manual",
        "bulletin",
    }


@pytest.mark.anyio
@pytest.mark.parametrize("fault", ["permission", "version", "raw_leak", "final_leak", "failure"])
async def test_scope_failures_are_not_empty_results(fault):
    context, identity = case("global")
    retrieval = Retrieval(strategy="global")
    expected = ExecutionScopeViolation
    if fault in {"permission", "version"}:
        values = (
            {"kb_id": "not-granted"} if fault == "permission" else {"release_id": "old-version"}
        )
        identity = identity.model_copy(
            update={"content_scopes": (identity.content_scopes[0].model_copy(update=values),)}
        )
    elif fault == "raw_leak":
        retrieval.wrong_document = True
        expected = (ExecutionScopeViolation, ExceptionGroup)
    elif fault == "final_leak":
        retrieval.leak_after_rerank = True
    else:
        retrieval.failure = True
        expected = TimeoutError
    with pytest.raises(expected) as caught:
        await run(retrieval, context, identity)
    if isinstance(caught.value, ExceptionGroup):
        assert caught.value.subgroup(ExecutionScopeViolation) is not None
        assert caught.value.split(ExecutionScopeViolation)[1] is None
    if fault in {"permission", "version"}:
        assert retrieval.prepare_calls == 0 and retrieval.calls == []


def test_real_global_fusion_groups_scoped_reads_by_kb_without_dropping_documents():
    from app.tests.test_multi_kb_global_rerank import _services

    _, retrieval, embedding, reranker = _services()
    query = "介绍一下东华能源"
    request = retrieval.prepare_request_context(query)
    raw = tuple(
        retrieval.retrieve_raw(
            query,
            "kb-a",
            request_context=request,
            metadata_filter={"file_id": f"kb-a-file-{index}"},
        )
        for index in (0, 1)
    )
    pack = retrieval.finalize_multi_kb(query, raw, searched_resource_ids=("kb-a",))
    assert {item.file_id for item in pack.items} == {"kb-a-file-0", "kb-a-file-1"}
    assert embedding.query_calls == 1 and reranker.calls == 1
    assert pack.searched_resource_ids == ["kb-a"]
    assert len(pack.resource_traces) == 1
    assert pack.resource_traces[0].candidate_count == sum(len(item.pack.items) for item in raw)
