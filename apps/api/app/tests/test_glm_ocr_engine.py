from __future__ import annotations

import base64
import json
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.error import HTTPError

import fitz
import pytest
import yaml

from app.infrastructure.ocr import glm_ocr_engine
from app.domain.ingestion.parsers.base import NeedsOcrError
from app.infrastructure.ocr.glm_ocr_engine import (
    GlmOcrEngine,
    GlmOcrError,
    _html_table_to_matrix,
    _normalize_response,
    _post_json,
)


@pytest.mark.parametrize(
    "label",
    [
        "abstract",
        "algorithm",
        "content",
        "doc_title",
        "figure_title",
        "paragraph_title",
        "reference_content",
        "vertical_text",
        "vision_footnote",
        "seal",
        "formula_number",
        "display_formula",
        "inline_formula",
    ],
)
def test_mixed_layout_preserves_provider_text_and_formula_labels(label):
    result = _normalize_response(
        {
            "md_results": "Project details\nOwner: Example; budget: 420",
            "layout_details": [
                [
                    {"label": "text", "content": "Project details"},
                    {"label": label, "content": "Owner: Example; budget: 420"},
                ]
            ],
        },
        requested_start_page=3,
    )

    assert result[0].page == 3
    assert result[0].text == "Project details\nOwner: Example; budget: 420"


def test_mixed_layout_keeps_tables_structured_and_image_links_out_of_text():
    result = _normalize_response(
        {
            "layout_details": [
                [
                    {"label": "doc_title", "content": "Totals"},
                    {"label": "text", "content": "Approved"},
                    {"label": "image", "content": "https://example.test/private-image.png"},
                    {"label": "chart", "content": "https://example.test/private-chart.png"},
                    {"label": "table", "content": "<table><tr><td>420</td></tr></table>"},
                ]
            ]
        },
        requested_start_page=1,
    )

    assert result[0].text == "Totals\nApproved"
    assert result[0].tables[0].raw_matrix == [["420"]]


@pytest.mark.parametrize("with_layout", [False, True])
def test_image_placeholder_only_is_not_recognized_text(with_layout):
    from app.domain.ingestion.parsers.advanced import AdvancedPdfParser, OcrResult

    response = {"md_results": "![](page=0,bbox=[3, 1, 1183, 664])"}
    if with_layout:
        response["layout_details"] = [[{"label": "image", "bbox_2d": [3, 1, 1183, 664]}]]
    pages = _normalize_response(response, requested_start_page=8)
    assert pages[0].text == ""

    class RecordedOcr:
        name = "recorded"

        def recognize(self, *args, **kwargs):
            return OcrResult(pages=pages)

    with pytest.raises(NeedsOcrError) as failure:
        AdvancedPdfParser(ocr_engine=RecordedOcr())._ocr_parse(
            "unused", "fixture", "fixture.pdf", "application/pdf", pages={8}
        )
    assert failure.value.pages == (8,)


def test_image_placeholder_removal_preserves_fallback_text_and_tables():
    table = "<table><tr><td>420</td></tr></table>"
    pages = _normalize_response(
        {
            "md_results": "Limit: 12 kW\n![](page=0,bbox=[0, 1, 22, 33])\n"
            + table
            + "\nNot measured",
            "layout_details": [[{"label": "table", "content": table}]],
        },
        requested_start_page=5,
    )
    assert pages[0].text == "Limit: 12 kW\n\n\nNot measured"
    assert pages[0].tables[0].raw_matrix == [["420"]]


def test_html_table_preserves_cells_and_merge_spans():
    matrix, merged = _html_table_to_matrix(
        """
        <table>
          <tr><th rowspan="2">model</th><th colspan="2">performance</th></tr>
          <tr><th>strength</th><th>modulus</th></tr>
          <tr><td>GQ35</td><td>3500~4499</td><td>230-260</td></tr>
        </table>
        """
    )

    assert matrix == [
        ["model", "performance", "performance"],
        ["model", "strength", "modulus"],
        ["GQ35", "3500~4499", "230-260"],
    ]
    assert [item.model_dump() for item in merged] == [
        {"row_start": 0, "row_end": 1, "col_start": 0, "col_end": 0},
        {"row_start": 0, "row_end": 0, "col_start": 1, "col_end": 2},
    ]


@pytest.mark.parametrize("row", ["<td>A</td><td></td><td>42</td>", "<td>A</td>"])
def test_ocr_inconsistent_columns_require_review_not_invented_fields(row):
    response = {
        "layout_details": [
            [
                {
                    "label": "table",
                    "content": (
                        "<table><tr><th>Group</th><th>Total</th></tr><tr>" + row + "</tr></table>"
                    ),
                }
            ]
        ]
    }
    with pytest.raises(NeedsOcrError, match="OCR_TABLE_GRID_INCONSISTENT") as error:
        _normalize_response(response, requested_start_page=7)
    assert error.value.pages == (7,)
    assert "42" not in str(error.value)


def test_ocr_binds_only_adjacent_table_caption_with_matching_position():
    caption = {
        "label": "text",
        "native_label": "figure_title",
        "content": '<div align="center">表 2-1 用电负荷（kW）</div>',
        "bbox_2d": [30, 10, 150, 30],
    }
    table = {
        "label": "table",
        "bbox_2d": [10, 40, 180, 120],
        "content": "<table><tr><td>A</td><td>42</td></tr></table>",
    }
    result = _normalize_response(
        {"layout_details": [[caption, table, table]]}, requested_start_page=4
    )
    assert result[0].tables[0].caption == "表 2-1 用电负荷（kW）"
    assert result[0].tables[1].caption is None
    assert result[0].tables[0].raw_matrix == [["A", "42"]]
    for other in (
        {**caption, "bbox_2d": [200, 10, 300, 30]},
        {**caption, "bbox_2d": [30, -200, 150, -180]},
        {**caption, "content": "图 2-1 用电负荷"},
    ):
        result = _normalize_response({"layout_details": [[other, table]]}, requested_start_page=4)
        assert result[0].tables[0].caption is None


def test_ocr_explicit_caption_and_page_boundary():
    caption = {"label": "table_caption", "content": "**Equipment summary**"}
    table = {"label": "table", "content": "<table><tr><td>42</td></tr></table>"}
    pages = _normalize_response(
        {"layout_details": [[caption, table], [table]]}, requested_start_page=1
    )
    assert pages[0].tables[0].caption == "Equipment summary"
    assert pages[1].tables[0].caption is None


def test_ocr_caption_reaches_final_table_input_with_unit_and_source():
    from app.domain.ingestion.parsers.advanced import _to_parsed_tables
    from app.domain.table_facts.preprocess import preprocess_table
    from app.domain.retrieval.table_text_renderer import render_table_text_records
    from app.domain.tokens.embedding_budget import zhipu_input_budget

    pages = _normalize_response(
        {
            "layout_details": [
                [
                    {"label": "table_caption", "content": "Table 3 Capacity (kW)"},
                    {
                        "label": "table",
                        "content": "<table><tr><th>Equipment</th><th>Capacity</th></tr><tr><td>Pump</td><td>42</td></tr></table>",
                    },
                ]
            ]
        },
        requested_start_page=8,
    )
    table = preprocess_table(_to_parsed_tables(pages[0].tables, "ocr", page=8)[0])
    budget = zhipu_input_budget("embedding-3")
    records = render_table_text_records(
        table, kb_id="test", file_id="synthetic", file_name="test.pdf", input_budget=budget
    )
    assert records and all("table_title: Table 3 Capacity (kW)" in r.text for r in records)
    assert any("42" in r.text and "Pump" in r.text for r in records)
    assert all(r.metadata["page"] == 8 and budget.fits(r.text) for r in records)


def test_html_table_rejects_overlapping_merge_ranges():
    with pytest.raises(GlmOcrError, match="OCR_TABLE_GRID_INCONSISTENT"):
        _html_table_to_matrix(
            '<table><tr><td>A</td><td rowspan="2">B</td></tr><tr><td colspan="2">C</td></tr></table>'
        )


def test_ocr_table_preserves_formula_scripts_through_final_input():
    from app.domain.ingestion.parsers.advanced import _to_parsed_tables
    from app.domain.table_facts.preprocess import preprocess_table
    from app.domain.retrieval.table_text_renderer import render_table_text_records
    from app.domain.tokens.embedding_budget import zhipu_input_budget

    pages = _normalize_response(
        {
            "layout_details": [
                [
                    {
                        "label": "table",
                        "content": "<table><tr><th>item</th><th>m<sup>3</sup></th></tr>"
                        "<tr><td>&alpha;<sub>m</sub>=1</td><td>42</td></tr></table>",
                    }
                ]
            ]
        },
        requested_start_page=2,
    )
    assert pages[0].tables[0].raw_matrix == [["item", "m^{3}"], ["α_{m}=1", "42"]]
    table = preprocess_table(_to_parsed_tables(pages[0].tables, "ocr", page=2)[0])
    budget = zhipu_input_budget("embedding-3")
    records = render_table_text_records(
        table, kb_id="test", file_id="synthetic", file_name="test.pdf", input_budget=budget
    )
    assert any("α_{m}=1" in row.text and "m^{3}" in row.text for row in records)
    assert all(budget.fits(row.text) for row in records)


@pytest.mark.parametrize("cell", ["x<sub>i", "x</sup>", "x<sub>i</sup>"])
def test_ocr_table_rejects_unbalanced_formula_script(cell):
    with pytest.raises(GlmOcrError, match="OCR_TABLE_GRID_INCONSISTENT"):
        _html_table_to_matrix(f"<table><tr><td>{cell}</td></tr></table>")


def test_glm_ocr_renders_only_requested_pdf_pages_as_png_data_uris(tmp_path):
    pdf = tmp_path / "scan.pdf"
    document = fitz.open()
    for page_number in range(1, 6):
        page = document.new_page(width=300, height=400)
        page.insert_text((30, 60), f"synthetic page {page_number}")
    document.save(pdf)
    document.close()

    calls: list[dict[str, Any]] = []
    requested_pages = [2, 3, 5]

    def transport(url, headers, payload, timeout):
        page_number = requested_pages[len(calls)]
        calls.append(
            {
                "url": url,
                "authorization": headers["Authorization"],
                "payload": payload,
                "timeout": timeout,
            }
        )
        return {
            "md_results": [f"page-{page_number}"],
            "layout_details": [
                [
                    {"label": "text", "content": f"body {page_number}"},
                    {
                        "label": "table",
                        "content": (
                            "<table><tr><th>model</th><th>spec</th></tr>"
                            "<tr><td>GQ35</td><td>12K</td></tr></table>"
                        ),
                    },
                ]
            ],
        }

    engine = GlmOcrEngine(
        api_key="private-test-key",
        transport=transport,
        timeout_seconds=30,
    )
    result = engine.recognize(
        str(pdf),
        content_type="application/pdf",
        pages={2, 3, 5},
    )

    assert len(calls) == 3
    assert calls[0]["payload"]["model"] == "glm-ocr"
    assert "start_page_id" not in calls[0]["payload"]
    assert "end_page_id" not in calls[0]["payload"]
    assert calls[0]["payload"]["file"].startswith("data:image/png;base64,")
    encoded_png = calls[0]["payload"]["file"].split(",", 1)[1]
    assert base64.b64decode(encoded_png).startswith(b"\x89PNG\r\n\x1a\n")
    assert [page.page for page in result.pages] == [2, 3, 5]
    assert result.pages[0].text == "body 2"
    assert result.pages[0].tables[0].raw_matrix == [
        ["model", "spec"],
        ["GQ35", "12K"],
    ]


def test_glm_ocr_http_error_keeps_provider_code_but_not_request_payload(monkeypatch):
    error_body = json.dumps(
        {"error": {"code": "1214", "message": "文件格式无法识别"}},
        ensure_ascii=False,
    ).encode("utf-8")

    def raise_http_error(*args, **kwargs):
        del args, kwargs
        raise HTTPError(
            url="https://example.test/ocr",
            code=400,
            msg="Bad Request",
            hdrs=None,
            fp=BytesIO(error_body),
        )

    monkeypatch.setattr(glm_ocr_engine, "urlopen", raise_http_error)

    with pytest.raises(GlmOcrError) as exc_info:
        _post_json(
            "https://example.test/ocr",
            {"Authorization": "Bearer private-test-key"},
            {"file": "private-document-payload"},
            30,
        )

    message = str(exc_info.value)
    assert "HTTP 400" in message
    assert "provider code 1214" in message
    assert "文件格式无法识别" in message
    assert "private-test-key" not in message
    assert "private-document-payload" not in message


def test_glm_ocr_safe_configuration_surfaces_are_default_off_and_secret_free():
    root = Path(__file__).resolve().parents[4]
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    yaml_example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert "FF_V2_GLM_OCR_INGESTION=false" in env_example
    assert "OCR_API_KEY=\n" in env_example
    assert yaml_example["feature_flags"]["glm_ocr_ingestion"] is False
