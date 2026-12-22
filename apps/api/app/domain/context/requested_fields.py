"""Shared pure query parsing; document presentation and SQL parameters use one grammar."""

import re
from typing import NamedTuple

from app.domain.db.slots import extract_brand_identifiers
from app.domain.query_routing.hashing import resolved_slot_ref
from app.domain.table_facts.alias_dict import (
    PRODUCT_MODEL_ALIASES,
    SPEC_GROUP_ALIASES,
    SPEC_VALUE_ALIASES,
)

NORMALIZE_FIELD_RE = re.compile(r"[^0-9a-z\u3400-\u9fff]+", re.IGNORECASE)
_OUTPUT_MARKERS = ("输出", "列出", "展示", "显示")
_OUTPUT_FIELD_SPLIT_RE = re.compile(r"[、,，/；;。]+")


def requested_output_fields(query: str) -> tuple[str, ...]:
    return tuple(
        normalized
        for part in _OUTPUT_FIELD_SPLIT_RE.split(output_clause(query) or "")
        if (normalized := NORMALIZE_FIELD_RE.sub("", part.casefold()))
    )


def output_clause(query: str) -> str | None:
    matches = (
        (position, marker) for marker in _OUTPUT_MARKERS if (position := query.find(marker)) >= 0
    )
    first = min(matches, default=None, key=lambda item: item[0])
    if first is None:
        return None
    position, marker = first
    return query[position + len(marker) :].split("。", 1)[0].split("\n", 1)[0]


class SpecificationLookup(NamedTuple):
    sheet: str
    model: str
    group: str
    metric: str
    title: str


def bound_specification_lookup(goal) -> SpecificationLookup | None:
    """A named workbook, one sheet and one formally resolved model, with two literal fields."""
    if (
        len(goal.subjects) != 1
        or len(goal.constraint_refs) != 1
        or goal.document_answer_purpose != "document_content"
    ):
        return None
    source = goal.subjects[0].display_label
    stem, _, extension = source.rpartition(".")
    if not stem or extension.lower() not in {"xlsx", "xls"}:
        return None
    lookup = specification_lookup(goal.standalone_query)
    if lookup is None or lookup.title not in {stem, source}:
        return None
    ref = goal.constraint_refs[0]
    if (
        ref.kind != "business_identifier"
        or ref.origin_requirement_id != goal.requirement_id
        or ref.resolved_ref != resolved_slot_ref("business_identifier", lookup.model)
    ):
        return None
    return lookup


def specification_lookup(query: str) -> SpecificationLookup | None:
    """Parse source, sheet, model and requested fields without granting access."""
    query = query.strip().rstrip("？?。")
    pattern = re.compile(r"《([^《》\r\n]+)》(?:中|的)?")
    titles = pattern.findall(query)
    if len(titles) != 1:
        return None
    query = pattern.sub("", query)
    identifiers = extract_brand_identifiers(query)
    if len(identifiers) != 1:
        return None
    model = identifiers[0]
    match = re.fullmatch(
        rf"(?:请)?(?:只|仅)?(?:查询|查看|查阅|查|按|根据)\s*(?P<sheet>[\w·-]{{1,31}}?)(?:工作表)?"
        rf"(?:{'|'.join(PRODUCT_MODEL_ALIASES)})\s*[:：]?\s*{re.escape(model)}\s*[，,：:]\s*"
        r"(?:请)?(?:列出|给出|展示|显示)(?:它的|该型号的|其)?(?:所有|全部|各)?"
        rf"(?P<group>{'|'.join(SPEC_GROUP_ALIASES)})(?:和|与|及|、)(?:各自|对应|相应)?(?:的)?"
        rf"(?P<metric>{'|'.join(SPEC_VALUE_ALIASES)})",
        query,
        re.I,
    )
    return (
        SpecificationLookup(match["sheet"], model, match["group"], match["metric"], titles[0])
        if match
        else None
    )
