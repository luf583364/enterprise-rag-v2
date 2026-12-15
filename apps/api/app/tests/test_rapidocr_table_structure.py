from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.infrastructure.ocr.rapidocr_engine import RapidOcrEngine, _pixmap_to_array


@pytest.mark.parametrize("as_array", [False, True])
@pytest.mark.parametrize("structure", ["grid", "labels", "broken_grid", "wrong_cells"])
def test_text_alignment_alone_is_not_a_table(tmp_path, as_array, structure):
    image = Image.new("RGB", (170, 80), "white")
    draw = ImageDraw.Draw(image)
    if structure != "labels":
        for x in (10, 80, 150):
            draw.line((x, 10, x, 70), fill="black")
        for y in (10, 40, 70):
            draw.line((10, y, 150, y), fill="black")
    if structure == "broken_grid":
        draw.rectangle((79, 43, 81, 67), fill="white")
    raw = []
    for i, (x, y) in enumerate(((20, 20), (90, 20), (20, 50), (90, 50))):
        if structure == "wrong_cells" and i == 3:
            x = 50
        draw.text((x, y), str(i), fill="black")
        raw.append(([[x, y], [x + 15, y], [x + 15, y + 10], [x, y + 10]], str(i), 0.99))
    path = tmp_path / "diagram.png"
    image.save(path)
    source = np.asarray(image)[:, :, ::-1].copy() if as_array else str(path)
    result = RapidOcrEngine(ocr=lambda _: (raw, None))._recognize_image(source, page_number=7)
    assert result.text == "0 1\n2 3"
    assert len(result.tables) == (1 if structure == "grid" else 0)
    if result.tables:
        assert result.tables[0].raw_matrix == [["0", "1"], ["2", "3"]]
        assert result.tables[0].page == 7


def test_unreadable_image_does_not_fabricate_a_table(tmp_path):
    image = Path(tmp_path) / "bad.png"
    image.write_bytes(b"invalid")
    raw = [
        ([[x, y], [x + 10, y], [x + 10, y + 10], [x, y + 10]], "text", 0.9)
        for y in (20, 60)
        for x in (20, 90)
    ]
    result = RapidOcrEngine(ocr=lambda _: (raw, None)).recognize(
        str(image), content_type="image/png"
    )
    assert not result.pages[0].tables
    assert result.pages[0].text == "text text\ntext text"


def test_pdf_rgb_pixels_reach_rapidocr_in_bgr_order(tmp_path):
    import fitz

    path = tmp_path / "color.pdf"
    with fitz.open() as doc:
        page = doc.new_page(width=40, height=40)
        page.draw_rect(page.rect, color=(1, 0, 0), fill=(1, 0, 0))
        pix = page.get_pixmap(alpha=False)
        assert _pixmap_to_array(pix)[20, 20].tolist() == [0, 0, 255]
        doc.save(path)
    seen = []

    def ocr(image):
        seen.append(image[20, 20].tolist())
        return [], None

    RapidOcrEngine(ocr=ocr, dpi=72).recognize(str(path), content_type="application/pdf")
    assert seen == [[0, 0, 255]]
