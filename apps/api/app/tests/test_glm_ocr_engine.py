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
