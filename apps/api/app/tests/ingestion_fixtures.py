from app.domain.ingestion.parsers.base import (
    ParsedBlock,
    ParsedDocument,
    ParsedTable,
    ParsedTableRow,
)


class FakeParser:
    def __init__(self, document: ParsedDocument) -> None:
        self._document = document

    def supports(self, content_type: str, file_name: str) -> bool:
        return True

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        return self._document.model_copy(
            update={"file_id": file_id, "file_name": file_name, "content_type": content_type}
        )


def multi_company_quality_document() -> ParsedDocument:
    return ParsedDocument(
        file_id="fixture-file",
        file_name="fixture.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        blocks=[
            ParsedBlock(
                block_id="b1",
                text="This prose chunk is long enough to survive the quality gate.",
            ),
            ParsedBlock(block_id="b2", text=""),
        ],
        tables=[
            ParsedTable(
                table_id="t_multi",
                page=7,
                headers=["company", "model", "spec"],
                rows=[
                    ParsedTableRow(
                        row_id="r1",
                        cells={"company": "新创碳谷", "model": "XC-12", "spec": "12K"},
                        source_span="p7:r1",
                    ),
                    ParsedTableRow(
                        row_id="r2",
                        cells={"company": "新创碳谷", "model": "XC-12", "spec": "12K"},
                        source_span="p7:r2",
                    ),
                    ParsedTableRow(
                        row_id="r3",
                        cells={"company": "宝武碳业", "model": "BW-24", "spec": "24K"},
                        source_span="p7:r3",
                    ),
                    ParsedTableRow(
                        row_id="r4",
                        cells={"c": "", "m": "!"},
                        source_span="p7:r4",
                    ),
                ],
            )
        ],
    )


def single_company_document() -> ParsedDocument:
    return ParsedDocument(
        file_id="single-company",
        file_name="single.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        tables=[
            ParsedTable(
                table_id="t_single",
                headers=["model"],
                rows=[
                    ParsedTableRow(row_id="r1", cells={"model": "XC-9"}, source_span="p1:r1"),
                ],
            )
        ],
    )
