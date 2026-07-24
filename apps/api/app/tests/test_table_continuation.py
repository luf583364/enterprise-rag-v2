from app.domain.generation.evidence_table import render_evidence_table_answer
from app.domain.ingestion.parsers.base import ParsedBlock, ParsedTable
from app.domain.ingestion.table_continuation import link_continued_tables
from app.domain.retrieval.evidence import EvidenceItem
from app.domain.retrieval.table_text_renderer import render_table_text_records
from app.domain.table_facts.preprocess import preprocess_table


def _table(page: int, table_id: str, rows: list[list[str]]) -> ParsedTable:
    return preprocess_table(
        ParsedTable(
            table_id=table_id,
            page=page,
            parser_name="pymupdf",
            raw_matrix=[
                ["型号", "规格", "强度"],
                *rows,
            ],
        )
    )


def test_explicit_adjacent_continuation_uses_one_logical_table_with_page_provenance():
    linked = link_continued_tables(
        [
            _table(6, "pymupdf-p-0", [["GQ3522", "3K", "3500"]]),
            _table(7, "pymupdf-p-1", [["GM3035", "6K", "3000"]]),
        ],
        [
            ParsedBlock(block_id="p6", page=6, text="表2 性能指标"),
            ParsedBlock(block_id="p7", page=7, text="表2（续）"),
        ],
    )

    assert linked[0].table_id == linked[1].table_id == "pymupdf-p-0"
    assert linked[0].title_candidates == linked[1].title_candidates == ["表2"]
    assert linked[0].rows[0].row_id == "p6:r1"
    assert linked[1].rows[0].row_id == "p7:r1"
    assert linked[0].rows[0].page == 6
    assert linked[1].rows[0].page == 7

    records = [
        record
        for table in linked
        for record in render_table_text_records(
            table,
            kb_id="pdf",
            file_id="standard",
            file_name="standard.pdf",
        )
    ]
    assert [record.metadata["page"] for record in records] == [6, 7]
    items = [
        EvidenceItem(
            text=record.text,
            score=0.9,
            source_type="chunk",
            kb_id="pdf",
            file_id="standard",
            table_id=str(record.metadata["table_id"]),
            row_id=str(record.metadata["row_id"]),
            page=int(record.metadata["page"]),
        )
        for record in records
    ]
    answer = render_evidence_table_answer("把表2用表格展示", items)
    assert answer is not None
    assert "GQ3522" in answer
    assert "GM3035" in answer


def test_continuation_linker_fails_closed_without_marker_or_matching_schema():
    main = _table(6, "main", [["GQ3522", "3K", "3500"]])
    no_marker = _table(7, "next", [["GM3035", "6K", "3000"]])
    other_schema = preprocess_table(
        ParsedTable(
            table_id="other",
            page=7,
            parser_name="pymupdf",
            raw_matrix=[["型号", "密度"], ["GM3035", "1.81"]],
        )
    )

    unmarked = link_continued_tables(
        [main, no_marker],
        [ParsedBlock(block_id="p7", page=7, text="普通章节")],
    )
    mismatched = link_continued_tables(
        [main, other_schema],
        [
            ParsedBlock(block_id="p6", page=6, text="表2 性能指标"),
            ParsedBlock(block_id="p7", page=7, text="表2（续）"),
        ],
    )

    assert [table.table_id for table in unmarked] == ["main", "next"]
    assert [table.table_id for table in mismatched] == ["main", "other"]


def test_three_page_continuation_keeps_one_logical_table():
    linked = link_continued_tables(
        [
            _table(6, "main", [["A100", "1K", "3000"]]),
            _table(7, "continued-1", [["B200", "3K", "3200"]]),
            _table(8, "continued-2", [["C300", "6K", "3400"]]),
        ],
        [
            ParsedBlock(block_id="p6", page=6, text="表2 性能指标"),
            ParsedBlock(block_id="p7", page=7, text="表2（续）"),
            ParsedBlock(block_id="p8", page=8, text="表2（续）"),
        ],
    )

    assert [table.table_id for table in linked] == ["main", "main", "main"]
    assert [table.rows[0].page for table in linked] == [6, 7, 8]
    assert [table.rows[0].row_id for table in linked] == ["p6:r1", "p7:r1", "p8:r1"]
