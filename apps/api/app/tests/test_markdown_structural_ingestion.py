from __future__ import annotations

from codecs import BOM_UTF8, BOM_UTF16_BE, BOM_UTF32_LE
from pathlib import Path

import pytest
import yaml

from app.application.ingestion.ingestion_service import IngestionService
from app.core.config import FeatureFlags, Settings
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.markdown_parser import MarkdownParser, parse_markdown_blocks
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.ingestion.parsers.text_parser import TextDecodeError, TextParser, read_document_text
from app.domain.retrieval.chunker import chunk_document
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.ocr.factory import build_parser_router
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.tests._configuration_surface_fixtures import (
    environment_surfaces,
    local_application_config,
)

MARKDOWN_TYPE = "text/markdown"


@pytest.mark.parametrize(
    ("bom", "encoding"),
    [
        (BOM_UTF16_BE, "utf-16-be"),
        (BOM_UTF32_LE, "utf-32-le"),
        (b"", "gb18030"),
    ],
)
def test_shared_text_reader_preserves_legacy_characters(tmp_path, bom, encoding):
    path = tmp_path / "source.txt"
    source = "库存编号 𠀀 A-17"
    path.write_bytes(bom + source.encode(encoding))
    assert read_document_text(str(path)) == source


@pytest.mark.parametrize(
    "payload",
    [
        BOM_UTF8 + "库存编号".encode("gb18030"),
        "库存".encode("utf-8") + b"\x81@",
        b"Legacy caf\xe9X",
        b"Text with a NUL byte\x00",
    ],
)
def test_shared_text_reader_rejects_ambiguous_or_non_text_input(tmp_path, payload):
    path = tmp_path / "source.md"
    path.write_bytes(payload)
    with pytest.raises(TextDecodeError, match="另存为 UTF-8"):
        read_document_text(str(path))


def test_markdown_parser_preserves_headings_lists_code_tables_and_lines() -> None:
    blocks = parse_markdown_blocks(_representative_markdown())

    assert {block.kind for block in blocks} >= {
        "paragraph",
        "markdown_list",
        "markdown_code",
        "markdown_table",
        "markdown_blockquote",
    }
    goals = next(block for block in blocks if "SAPPHIRE-NEEDLE" in block.text)
    assert goals.heading_path == ["项目日报", "今日目标"]
    assert goals.source_span and goals.source_span.startswith("lines:")
    code = next(block for block in blocks if block.kind == "markdown_code")
    assert code.text.startswith("```python")
    assert code.text.endswith("```")
    table = next(block for block in blocks if block.kind == "markdown_table")
    assert "| 指标 | 结果 |" in table.text


def test_structural_chunker_repeats_heading_context_and_respects_budget(
    tmp_path: Path,
) -> None:
    path = tmp_path / "fixture.md"
    path.write_text(_representative_markdown(), encoding="utf-8")
    parser = MarkdownParser()
    document = parser.parse(
        str(path),
        file_id="file-md",
        file_name="report.md",
        content_type=MARKDOWN_TYPE,
    )

    records = chunk_document(
        document,
        "kb1",
        max_chars=160,
        structure_aware=True,
        overlap_chars=30,
    )

    assert len(records) >= 4
    assert all(len(record.text) <= 160 for record in records)
    target = next(record for record in records if "SAPPHIRE-NEEDLE" in record.text)
    assert target.text.startswith("章节：项目日报 > 今日目标")
    assert target.metadata["source_span"].startswith("lines:")
    table_records = [record for record in records if "| 指标 | 结果 |" in record.text]
    assert len(table_records) >= 2
    assert all("章节：项目日报 > 指标表" in record.text for record in table_records)


def test_enabled_ingestion_indexes_retrievable_markdown_sections(tmp_path: Path) -> None:
    path = tmp_path / "report.md"
    path.write_text(_representative_markdown(), encoding="utf-8")
    vector_store = InMemoryVectorStore()
    service = IngestionService(
        ParserRouter([MarkdownParser(), TextParser()]),
        vector_store,
        InMemoryTableFactRepository(),
        collection="kb_default",
        markdown_structural_ingestion=True,
        markdown_chunk_target_chars=260,
        markdown_chunk_overlap_chars=30,
    )
    job = IngestionJob(
        job_id="job-md",
        kb_id="kb1",
        file_id="file-md",
        file_name="report.md",
        content_type=MARKDOWN_TYPE,
    )

    result = service.ingest(job, str(path))
    hits = vector_store.query(
        "kb_default",
        "SAPPHIRE-NEEDLE",
        where={"kb_id": "kb1"},
        top_k=3,
    )

    assert result.job.status is IngestionStatus.ready
    assert result.chunk_count >= 4
    assert hits
    assert "今日目标" in hits[0].record.text


def test_flag_off_keeps_text_parser_and_flag_on_selects_markdown_parser(
    monkeypatch,
) -> None:
    monkeypatch.setenv("FF_V2_MARKDOWN_STRUCTURAL_INGESTION", "false")
    off_router = build_parser_router(Settings(_env_file=None))
    assert isinstance(off_router.select(MARKDOWN_TYPE, "report.md"), TextParser)

    monkeypatch.setenv("FF_V2_MARKDOWN_STRUCTURAL_INGESTION", "true")
    on_router = build_parser_router(Settings(_env_file=None))
    assert isinstance(on_router.select(MARKDOWN_TYPE, "report.md"), MarkdownParser)


def test_markdown_flag_defaults_off_and_config_mirrors_are_synchronized() -> None:
    root = Path(__file__).resolve().parents[4]
    assert FeatureFlags(_env_file=None).markdown_structural_ingestion is False
    assert "FF_V2_MARKDOWN_STRUCTURAL_INGESTION=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    local = local_application_config(root)
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert example["feature_flags"]["markdown_structural_ingestion"] is False
    assert local["feature_flags"]["markdown_structural_ingestion"] is True


def test_markdown_flag_has_immediate_chinese_control_comment() -> None:
    root = Path(__file__).resolve().parents[4]
    for path in environment_surfaces(root):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(
            i
            for i, line in enumerate(lines)
            if line.startswith("FF_V2_MARKDOWN_STRUCTURAL_INGESTION=")
        )
        comment = lines[index - 1]
        assert comment.startswith("#")
        assert "依赖" in comment
        assert "客户数据" in comment
        assert "关闭" in comment


def _representative_markdown() -> str:
    rows = "\n".join(f"| 指标{i} | 结果{i} |" for i in range(1, 10))
    return f"""# 项目日报

## 今日目标
- 完成结构化摄取验证，关键字 SAPPHIRE-NEEDLE 必须能被独立召回。
- 保持既有引用与权限边界不变。

这是一段用于验证标题上下文继承的说明文字。它不应和其他二级标题混在同一个切片中。

## 指标表
| 指标 | 结果 |
| --- | --- |
{rows}

## 执行代码
```python
def build_index(document):
    return document.splitlines()
```

## 风险
> 修改解析策略后，历史 Markdown 必须重新处理才能获得新的向量边界。

附加说明用于验证普通段落仍然可以检索。
"""
