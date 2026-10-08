"""Recognize bounded, multi-topic requests for indexed document inventory."""

from __future__ import annotations

import re

_INVENTORY_RE = re.compile(r"已收录.{0,8}(?:资料|文档|文件)|(?:资料|文档|文件).{0,8}已收录")
_FACETS_RE = re.compile(r"(?:在|关于)(?P<facets>[^。！？?]{2,120}?)方面")
_SEPARATOR_RE = re.compile(r"\s*(?:、|，|,|以及|和|与)\s*")
INVENTORY_MISSING_PREFIX = "KNOWLEDGE_INVENTORY_FACET_MISSING:"


def document_inventory_facets(query: str) -> tuple[str, ...]:
    """Return ordered topic labels only for an unambiguous 2-5 topic inventory query."""
    if not _INVENTORY_RE.search(query):
        return ()
    match = _FACETS_RE.search(query)
    if match is None:
        return ()
    facets = tuple(part.strip() for part in _SEPARATOR_RE.split(match.group("facets")))
    if not 2 <= len(facets) <= 5 or any(not part or len(part) > 40 for part in facets):
        return ()
    if len(set(facets)) != len(facets):
        return ()
    return facets
