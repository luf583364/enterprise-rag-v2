"""API-layer citation whitelist mapping.

Internal EvidenceItem can carry retrieval-only fields. The wire contract only
exposes CitationItem's safe fields and never leaks local paths or raw metadata.
"""

from __future__ import annotations

from app.domain.retrieval.evidence import EvidenceItem
from app.schemas.events import CitationItem

_PREVIEW_LIMIT = 160


def citation_items_from_evidence(items: list[EvidenceItem]) -> list[CitationItem]:
    return [_citation_from_evidence(index, item) for index, item in enumerate(items, start=1)]


def _citation_from_evidence(index: int, item: EvidenceItem) -> CitationItem:
    return CitationItem(
        citation_id=f"c{index}",
        source_type=item.source_type,
        file_id=item.file_id or None,
        file_name=item.file_name,
        page=item.page,
        table_id=item.table_id,
        source_span=item.source_span,
        score=round(item.score, 4) if item.score is not None else None,
        preview_text=_preview(item.text),
    )


def _preview(text: str) -> str:
    compact = " ".join(str(text or "").split())
    return compact[:_PREVIEW_LIMIT]
