import pytest
from pydantic import ValidationError

from app.schemas.events import CitationItem, CitationsEvent


def test_legacy_public_web_citation_requires_safe_https_locator() -> None:
    citation = CitationItem(
        citation_id="web-1",
        source_type="public_web",
        file_name="Python 官方文档",
        source_span="https://docs.python.org/3/",
        preview_text="Python documentation.",
    )

    assert CitationsEvent(items=[citation]).model_dump(mode="json")["items"][0] == {
        "citation_id": "web-1",
        "source_type": "public_web",
        "file_id": None,
        "file_name": "Python 官方文档",
        "page": None,
        "table_id": None,
        "score": None,
        "source_span": "https://docs.python.org/3/",
        "shipment_number": None,
        "preview_text": "Python documentation.",
    }


@pytest.mark.parametrize(
    ("file_name", "source_span"),
    [
        ("", "https://example.com"),
        ("Example", "http://example.com"),
        ("Example", "https://user:secret@example.com"),
        ("Example", "https://example.com/a b"),
    ],
)
def test_legacy_public_web_citation_rejects_unsafe_locator(
    file_name: str,
    source_span: str,
) -> None:
    with pytest.raises(ValidationError):
        CitationItem(
            citation_id="web-1",
            source_type="public_web",
            file_name=file_name,
            source_span=source_span,
        )
