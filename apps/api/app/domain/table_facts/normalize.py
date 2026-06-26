"""Text/header normalization (TM-1).

Deterministic and side-effect free. Used by preprocess + inference so the alias
dictionary matches against a stable form. Always keep the original text
elsewhere (ParsedTable.raw_matrix) — this only produces the matching/display
form, never destroys provenance.
"""

from __future__ import annotations

import re
import unicodedata

_WS_RE = re.compile(r"\s+")
# leading序号/decoration like "1." "(2)" "①" "1、" before a header word
_LEADING_ORDINAL_RE = re.compile(r"^[\s\d①-⑩()（）.、:：]+(?=[^\d\s])")
# a unit token trailing a header name, e.g. 拉伸强度MPa / 线密度 g/km
_UNIT_TOKEN_RE = re.compile(
    r"(?P<name>.+?)[\s/]*"
    r"(?P<unit>MPa|GPa|kPa|g/km|g/cm3|g/cm³|kg/m3|mm|cm|μm|um|%|℃|N|kN)\s*$",
    re.IGNORECASE,
)


def normalize_text(text: str) -> str:
    """NFKC (full→half width), collapse whitespace, strip. Newlines inside a
    header become a single space so `拉伸强度\\nMPa` → `拉伸强度 MPa`."""
    if not text:
        return ""
    value = unicodedata.normalize("NFKC", str(text))
    value = value.replace("\r", " ").replace("\n", " ")
    return _WS_RE.sub(" ", value).strip()


def normalize_header(text: str) -> str:
    """Normalized header for alias matching: drop leading序号/decoration."""
    value = normalize_text(text)
    return _LEADING_ORDINAL_RE.sub("", value).strip()


def split_header_name_and_unit(text: str) -> tuple[str, str | None]:
    """`拉伸强度 MPa` → (`拉伸强度`, `MPa`); `规格` → (`规格`, None)."""
    value = normalize_header(text)
    match = _UNIT_TOKEN_RE.match(value)
    if not match:
        return value, None
    name = match.group("name").strip(" /")
    unit = match.group("unit")
    return (name or value), unit
