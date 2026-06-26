"""Field alias dictionary (TM-1) — the single source for header→canonical-field
matching. SEEDED by Claude Code from the engineering brief; the **owner must
confirm/extend** these entries (business vocabulary) before TM-1 is trusted on
real documents — they are the business-semantic call, not the AI's.

Matching is deterministic: a normalized header that contains an alias token maps
to that field. Hard negatives explicitly block look-alikes (客户名称 is NOT a
company; 设备型号 is NOT a product model) so confident-but-wrong matches are
avoided. No LLM here — fuzzy/unseen headers are TM-2's optional ranker.

`HARD_NEGATIVES` win over aliases. Order of specificity matters: check
product_model before spec_group before spec_value where ambiguous.
"""

from __future__ import annotations

# canonical field -> alias tokens (matched as substrings of a normalized header)
COMPANY_ALIASES: tuple[str, ...] = (
    "企业名称",
    "公司名称",
    "生产企业",
    "生产厂家",
    "生产厂商",
    "制造商",
    "制造企业",
    "供应商",
    "厂商",
    "公司",
    "企业",
    # english
    "company",
    "manufacturer",
    "supplier",
)
PRODUCT_MODEL_ALIASES: tuple[str, ...] = (
    "产品型号",
    "产品牌号",
    "产品代号",
    "型号等级",
    "牌号",
    "型号",
    "商标",
    "grade",
    "model",
)
SPEC_GROUP_ALIASES: tuple[str, ...] = (
    "规格",
    "束数",
    "纤维束数",
    "等级",
    "系列",
    # english
    "spec",
    "specification",
)
SPEC_VALUE_ALIASES: tuple[str, ...] = (
    "拉伸强度",
    "拉伸模量",
    "弹性模量",
    "线密度",
    "断裂伸长率",
    "伸度",
    "体密度",
    "密度",
    "模量",
    "强度",
    "含碳量",
    "直径",
)
NOTE_ALIASES: tuple[str, ...] = ("备注", "说明", "注释", "注")

# headers that look like a field but are NOT — block them before alias matching
HARD_NEGATIVES = {
    "company": ("客户名称", "客户", "使用单位", "项目名称", "收货单位", "经办人"),
    "product_model": ("设备型号", "仪器型号", "机型", "设备名称"),
}

CanonicalField = str  # "company" | "product_model" | "spec_group" | "spec_value" | "note"

_FIELD_ALIASES: dict[CanonicalField, tuple[str, ...]] = {
    "company": COMPANY_ALIASES,
    "product_model": PRODUCT_MODEL_ALIASES,
    "spec_group": SPEC_GROUP_ALIASES,
    "spec_value": SPEC_VALUE_ALIASES,
    "note": NOTE_ALIASES,
}

# specificity order: a header is tested against fields in this order, first hit wins
_FIELD_ORDER: tuple[CanonicalField, ...] = (
    "company",
    "product_model",
    "spec_group",
    "spec_value",
    "note",
)


def classify_header(normalized_header: str) -> CanonicalField | None:
    """Return the canonical field a normalized header maps to, or None.
    Hard negatives block a field even if a positive alias also matches."""
    if not normalized_header:
        return None
    for field in _FIELD_ORDER:
        negatives = HARD_NEGATIVES.get(field, ())
        if any(neg in normalized_header for neg in negatives):
            continue
        if any(alias in normalized_header for alias in _FIELD_ALIASES[field]):
            # a company hard-negative also forbids treating it as company even
            # when another field would accept it; re-check global negatives
            if _blocked_globally(field, normalized_header):
                continue
            return field
    return None


def _blocked_globally(field: CanonicalField, header: str) -> bool:
    if field == "company" and any(neg in header for neg in HARD_NEGATIVES["company"]):
        return True
    if field == "product_model" and any(neg in header for neg in HARD_NEGATIVES["product_model"]):
        return True
    return False
