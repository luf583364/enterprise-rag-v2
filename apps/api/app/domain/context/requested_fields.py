"""Shared pure query parsing; document presentation and SQL parameters use one grammar."""

import re
from typing import NamedTuple

from app.domain.db.slots import extract_brand_identifiers, extract_order_identifiers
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


# Only a bound single-order question can supply these display requirements.
# They never select a catalog entry, a SQL column or a wider permission.
_ORDER_FIELDS = re.compile(r"[、/]|以及|和|与|及")
_ORDER_QUESTION = re.compile(r"(?:是否|有没有|有无)(?:已经|已)?(.+)")
_ORDER_GENERIC = re.compile(
    r"(?:订单|该单|这单)?(?:相关|详细|全部|所有|基本)?(?:详情|明细|信息|记录|情况|数据|内容|资料)?"
)
_ORDER_SUFFIX = re.compile(r"(?:是什么|是多少|是谁|多少|如何|怎么样|吗|呢|吧)$")
_ORDER_NEGATED = re.compile(r"(?:请)?(?:先)?(?:不要|无需|不用|别|不查|不需要|不显示|不列出)")


def _order_field(part: str) -> str | None:
    # Only strip the selector's possessive. A qualifier inside an attribute
    # must not turn it into a different, available field.
    name = part.strip(" ：:").removeprefix("的").strip()
    if _ORDER_NEGATED.match(name):
        return None
    name = _ORDER_SUFFIX.sub("", name)
    if match := _ORDER_QUESTION.fullmatch(name):
        name = match[1].removesuffix("了").removesuffix("状态") + "状态"
    if _ORDER_GENERIC.fullmatch(name) or not re.fullmatch(
        r"[\u3400-\u9fffA-Za-z][\u3400-\u9fffA-Za-z0-9_]{1,23}", name
    ):
        return None
    return name


def requested_order_fields(query: str) -> tuple[str, ...]:
    """Read explicit lists, attributes and yes/no questions from one goal's own text."""
    identifiers = extract_order_identifiers(query)
    if len(identifiers) != 1 or not identifiers[0].startswith("RD"):
        return ()
    before, tail = re.split(identifiers[0], query, maxsplit=1, flags=re.IGNORECASE)
    # A list may precede the selector. Do not use other lead-in text as a field.
    prefix = output_clause(before)
    fields: dict[str, None] = {}
    sentences = re.split(r"[。！？!?；;\n]", tail.strip(" ，,"))
    selections = [(position == 0, text) for position, text in enumerate(sentences)]
    if prefix and not _ORDER_NEGATED.match(before.strip()):
        selections.insert(0, (True, re.sub(r"[，,：:]\s*(?:订单号?|单号)?\s*$", "", prefix)))
    for in_list, sentence in selections:
        for clause in re.split("[，,]", sentence):
            clause = clause.strip().removeprefix("请问").strip()
            explicit = output_clause(clause)
            if _ORDER_NEGATED.match(clause) or (explicit is None and clause.startswith("请")):
                in_list = False
                continue
            clause = re.sub(
                r"^(?:这|该|这个|这张)?(?:订单|单)(?=的|是否|有无|有没有|$)", "", clause
            )
            if explicit is None and not in_list and not _ORDER_QUESTION.match(clause):
                continue
            in_list = False
            for part in _ORDER_FIELDS.split(explicit if explicit is not None else clause):
                if name := _order_field(part):
                    fields[name] = None
                    in_list = True
    return tuple(fields)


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
