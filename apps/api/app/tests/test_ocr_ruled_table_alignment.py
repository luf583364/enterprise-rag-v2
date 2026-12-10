from copy import deepcopy
from html import escape
from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from app.domain.ingestion.parsers.base import NeedsOcrError
from app.infrastructure.ocr.glm_ocr_engine import GlmOcrEngine, _data_uri, _normalize_response


def sample(*, open_left=False, merged_header=False):
    rows = [
        ["Item", "Count", "Spare", "Total"],
        ["A", "", "", "42"],
        ["B", "4", "", "18"],
        ["C", "5", "", "30"],
    ]
    image = Image.new("RGB", (350, 190), "white")
    draw = ImageDraw.Draw(image)
    for y in [10, 50, 90, 130, 170]:
        draw.line((10, y, 330, y), fill="black", width=1)
    for x in [10, 90, 170, 250, 330][int(open_left) :]:
        draw.line((x, 10, x, 170), fill="black", width=1)
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            draw.text((20 + c * 80, 24 + r * 40), text, fill="black")
    if merged_header:
        draw.rectangle((168, 11, 172, 28), fill="white")
        draw.line((90, 29, 250, 29), fill="black")
    broken = deepcopy(rows)
    broken[1].insert(2, "")
    html = (
        "<table>"
        + "".join(
            "<tr>" + "".join(f"<td>{escape(s)}</td>" for s in row) + "</tr>" for row in broken
        )
        + "</table>"
    )
    if merged_header:
        html = html.replace(
            "<tr><td>Item</td><td>Count</td><td>Spare</td><td>Total</td></tr>",
            '<tr><td rowspan="2">Item</td><td colspan="2">Group</td><td rowspan="2">Total</td></tr><tr><td>Count</td><td>Spare</td></tr>',
        )
    element = {
        "label": "table",
        "content": html,
        "width": 350,
        "height": 190,
        "bbox_2d": [5, 5, 336, 176],
    }
    return image, {"layout_details": [[element]]}, rows


def image_bytes(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


@pytest.mark.parametrize("open_left", [False, True])
@pytest.mark.parametrize("merged_header", [False, True])
def test_source_grid_recovers_only_extra_empty_cells(open_left, merged_header, caplog):
    image, response, rows = sample(open_left=open_left, merged_header=merged_header)
    with caplog.at_level("INFO"):
        result = _normalize_response(
            response,
            requested_start_page=8,
            source_image=_data_uri(image_bytes(image), mime_type="image/png"),
        )
    table = result[0].tables[0]
    assert table.raw_matrix[-3:] == rows[1:]
    assert table.page == 8
    record = next(r for r in caplog.records if r.msg == "ocr_table_empty_cells_realigned")
    assert record.repaired_rows == [2 if merged_header else 1]
    assert "42" not in caplog.text
    if merged_header:
        assert table.raw_matrix[:2] == [["Item", "Group", "Group", "Total"], rows[0]]
        assert len(table.merged_ranges) == 3


@pytest.mark.parametrize(
    "change",
    [
        "missing_value",
        "extra_value",
        "missing_cell",
        "normal_row_disagrees",
        "missing_rule",
        "missing_row",
        "body_merge",
        "bad_dimensions",
        "bad_box",
        "no_image",
        "invalid_image",
        "multiple_pages",
    ],
)
def test_uncertain_grid_or_content_stays_rejected(change):
    image, response, _ = sample()
    element = response["layout_details"][0][0]
    draw = ImageDraw.Draw(image)
    if change == "missing_value":
        element["content"] = element["content"].replace("<td>42</td>", "<td></td>")
    elif change == "extra_value":
        element["content"] = element["content"].replace("<td>A</td>", "<td>A</td><td>99</td>")
    elif change == "missing_cell":
        element["content"] = element["content"].replace(
            "<td>B</td><td>4</td><td></td>", "<td>B</td><td>4</td>"
        )
    elif change == "normal_row_disagrees":
        draw.text((180, 104), "99", fill="black")
    elif change == "missing_rule":
        draw.line((170, 55, 170, 85), fill="white", width=5)
    elif change == "missing_row":
        element["content"] = element["content"].replace(
            "<tr><td>C</td><td>5</td><td></td><td>30</td></tr>", ""
        )
    elif change == "body_merge":
        element["content"] = element["content"].replace("<td>A</td>", '<td colspan="2">A</td>')
    elif change == "bad_dimensions":
        element["width"] = 351
    elif change == "bad_box":
        element["bbox_2d"] = [-1, 5, 336, 176]
    elif change == "multiple_pages":
        response["layout_details"].append([deepcopy(element)])
    uri = _data_uri(image_bytes(image), mime_type="image/png")
    if change == "no_image":
        uri = None
    elif change == "invalid_image":
        uri = "data:image/png;base64,invalid"
    with pytest.raises(NeedsOcrError, match="OCR_TABLE_GRID_INCONSISTENT") as error:
        _normalize_response(response, requested_start_page=8, source_image=uri)
    assert error.value.pages == (8,)


@pytest.mark.parametrize("published", [False, True])
def test_both_engines_bind_recovery_to_the_actual_authorized_image(tmp_path, published):
    from app.tests.test_model_access_generator import FakeClient
    from app.tests.test_model_access_ocr import engine

    image, response, rows = sample()
    path = tmp_path / "table.png"
    path.write_bytes(image_bytes(image))
    calls = []
    if published:
        client = FakeClient(response)
        holder = engine(path, client=client)
        ocr = holder.engine
    else:

        def transport(*args):
            calls.append(args)
            return response

        ocr = GlmOcrEngine(api_key="synthetic", transport=transport)
    result = ocr.recognize(str(path), content_type="image/png")
    assert result.pages[0].tables[0].raw_matrix == rows
    assert len(client.calls if published else calls) == 1
    if published:
        assert len(holder.calls) == 2
        assert holder.calls[0].image == path.read_bytes()


@pytest.mark.parametrize(
    "surrounding",
    [
        "",
        "Source note: provisional figures.",
        "<table><tr><td>Other source content</td></tr></table>",
    ],
)
def test_structured_table_is_not_duplicated_as_unrepaired_markdown(surrounding):
    image, response, rows = sample()
    response["md_results"] = surrounding + response["layout_details"][0][0]["content"]
    result = _normalize_response(
        response,
        requested_start_page=1,
        source_image=_data_uri(image_bytes(image), mime_type="image/png"),
    )
    assert result[0].text == surrounding
    assert result[0].tables[0].raw_matrix == rows
