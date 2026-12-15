import pytest

from app.domain.retrieval.chunker import split_records_for_embedding
from app.domain.tokens.embedding_budget import zhipu_input_budget
from app.infrastructure.embedding.base import EmbeddingError
from app.infrastructure.vector.base import VectorRecord
from app.domain.ingestion.parsers.base import ParsedTable, ParsedTableRow
from app.domain.retrieval.table_text_renderer import render_table_text_records
from app.infrastructure.embedding.providers import (
    ZhipuEmbeddingProvider,
    ZhipuEmbeddingConfig,
    FallbackEmbeddingProvider,
)
from app.infrastructure.llm.model_runtime_scope import PurposeEmbeddingProxy, published_model_scope
from app.tests.test_published_embedding import provider


def test_final_input_counts_repeated_heading_and_preserves_source():
    budget = zhipu_input_budget("embedding-3", 3072)
    prefix = "章节：设备维护 > 温度限制\n\n"
    body = "最高温度120℃，连续运行不得超过8小时。" * 180
    record = VectorRecord(id="r", text=prefix + body, metadata={"source_span": "p:2"})
    parts = split_records_for_embedding([record], input_budget=budget)
    assert len(parts) > 1
    assert all(p.text.startswith(prefix) and budget.fits(p.text) for p in parts)
    assert "".join(p.text[len(prefix) :] for p in parts) == body
    assert all(p.metadata["source_span"] == "p:2" for p in parts)


def test_table_children_keep_title_headers_and_complete_body():
    budget = zhipu_input_budget("embedding-3", 3072)
    prefix = "table_title: 设备参数\nheaders: 型号 / 温度（℃） / 说明\nrow: "
    body = "型号=X; 温度（℃）=120; 说明=" + "不可用于易燃环境。" * 250
    record = VectorRecord(
        id="t", text=prefix + body, metadata={"chunk_type": "table_text", "row_id": "r1"}
    )
    parts = split_records_for_embedding([record], input_budget=budget)
    assert len(parts) > 1
    assert all(p.text.startswith(prefix) and budget.fits(p.text) for p in parts)
    assert "".join(p.text[len(prefix) :] for p in parts) == body
    assert all(p.metadata["row_id"] == "r1" for p in parts)


def test_oversized_context_fails_without_silent_truncation():
    record = VectorRecord(id="r", text="章节：" + "标题" * 1600 + "\n\n正文", metadata={})
    with pytest.raises(ValueError, match="EMBEDDING_CONTEXT_TOO_LARGE"):
        split_records_for_embedding([record], input_budget=zhipu_input_budget("embedding-3", 3072))


def test_published_guard_rejects_complete_input_before_network():
    model = provider(context=8192)
    model._model = model._model.model_copy(update={"model_id": "embedding-3"})
    with pytest.raises(EmbeddingError, match="MODEL_INPUT_TOO_LARGE"):
        model.embed_documents(["正常输入", "甲" * 2000])
    with pytest.raises(EmbeddingError, match="MODEL_INPUT_TOO_LARGE"):
        model.authorize_cached_query("甲" * 2000)


def test_budget_uses_published_model_and_lower_configured_limit():
    assert zhipu_input_budget("embedding-3", 512).max_bytes == 480
    assert zhipu_input_budget("embedding-3", 8192).max_bytes == 3040
    assert zhipu_input_budget("embedding-2", 8192).max_bytes == 480
    assert zhipu_input_budget("unknown", 8192) is None


def test_table_cell_split_keeps_key_units_and_values():
    from app.domain.retrieval.quality import filter_low_quality

    value = "温度不得超过120℃；工作压力≤1.5MPa。" * 200
    table = ParsedTable(
        table_id="t",
        headers=["型号", "约束", "数量（吨）"],
        rows=[ParsedTableRow(row_id="r", cells={"型号": "X-1", "约束": value, "数量（吨）": "0"})],
    )
    budget = zhipu_input_budget("embedding-3", 3072)
    records = render_table_text_records(
        table, kb_id="k", file_id="f", file_name="test.docx", input_budget=budget
    )
    kept, _ = filter_low_quality(records)
    assert len(kept) == len(records)
    assert all(budget.fits(r.text) for r in records)
    assert all("headers: 型号 / 约束 / 数量（吨）" in r.text for r in records)
    assert all(r.metadata["row_id"] == "r" for r in records)
    assert (
        "".join(r.text.split("\nrow: 约束=", 1)[1] for r in records if "\nrow: 约束=" in r.text)
        == value
    )
    assert any("数量（吨）=0" in r.text for r in records)


def test_published_scope_resolves_budget_for_each_operation():
    proxy = PurposeEmbeddingProxy()
    for limit in (512, 3072):
        model = provider(context=limit)
        model._model = model._model.model_copy(update={"model_id": "embedding-3"})
        with published_model_scope(lambda *_: model):
            assert proxy.input_budget.max_bytes == limit - 32


def test_legacy_budget_rejection_cannot_trigger_local_fallback():
    class UnexpectedFallback:
        def embed_documents(self, texts):
            pytest.fail("invalid input must not change model")

        def embed_query(self, text):
            pytest.fail("invalid input must not change model")

    model = ZhipuEmbeddingProvider(ZhipuEmbeddingConfig(api_key="synthetic"))
    with pytest.raises(EmbeddingError, match="MODEL_INPUT_TOO_LARGE"):
        model.embed_documents(["甲" * 2000])
    wrapped = FallbackEmbeddingProvider(model, UnexpectedFallback())
    with pytest.raises(EmbeddingError, match="MODEL_INPUT_TOO_LARGE"):
        wrapped.embed_query("甲" * 2000)


def test_multibyte_input_is_not_cut_inside_unicode_character():
    text = "合成🧪样本 e\u0301，温度120℃。" * 200
    budget = zhipu_input_budget("embedding-3", 512)
    parts = split_records_for_embedding(
        [VectorRecord(id="r", text=text, metadata={})], input_budget=budget
    )
    assert "".join(p.text for p in parts) == text
    assert all(budget.fits(p.text) for p in parts)


def test_ingestion_publishes_the_exact_budgeted_records_and_counts():
    from app.application.ingestion.ingestion_service import IngestionService
    from app.domain.ingestion.parsers.router import ParserRouter
    from app.domain.table_facts.repository import InMemoryTableFactRepository
    from app.infrastructure.vector.memory_store import InMemoryVectorStore
    from app.tests.test_ingestion_pipeline_modules import _RawTableParser, _job

    class Parser(_RawTableParser):
        def parse(self, *args, **kwargs):
            doc = super().parse(*args, **kwargs)
            doc.tables[0].raw_matrix = [
                ["型号", "限制（℃）"],
                ["X-1", "最高120℃，禁止超温。" * 200],
            ]
            return doc

    class Model:
        input_budget = zhipu_input_budget("embedding-3", 3072)
        fingerprint = "synthetic-budgeted"
        received = []

        def embed_documents(self, texts):
            assert all(self.input_budget.fits(t) for t in texts)
            self.received.extend(texts)
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    model = Model()
    store = InMemoryVectorStore(embedder=model)
    service = IngestionService(
        ParserRouter([Parser()]),
        store,
        InMemoryTableFactRepository(),
        collection="budget-test",
        embedding_input_budget=lambda: model.input_budget,
    )
    result = service.ingest(_job(), "synthetic")
    records = store.list_by_file("budget-test", "file-1")
    assert result.job.status.value == "ready", result.job
    assert result.chunk_count == len(records) == len(model.received) > 1
    assert sorted(r.text for r in records) == sorted(model.received)
    assert all(r.metadata["raw_content_hash"] == "sha256:fixture" for r in records)


def test_long_heading_is_not_silently_shortened_before_budget_check():
    from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
    from app.domain.retrieval.chunker import chunk_document

    heading = "适用环境与边界条件" * 30
    doc = ParsedDocument(
        file_id="f",
        file_name="synthetic.docx",
        content_type="application/docx",
        blocks=[
            ParsedBlock(
                block_id="b",
                text="仅限温度不超过120℃的环境。" * 50,
                heading_path=["设备说明", heading],
            )
        ],
    )
    budget = zhipu_input_budget("embedding-3", 3072)
    records = split_records_for_embedding(
        chunk_document(doc, "kb", structure_aware=True), input_budget=budget
    )
    assert records and all(heading in r.text and "设备说明" in r.text for r in records)
    assert all(budget.fits(r.text) for r in records)
