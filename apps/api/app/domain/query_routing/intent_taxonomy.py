"""Owner-approved semantic intent taxonomy for Query Routing.

The taxonomy describes user outcomes only.  It contains no capability IDs,
tools, physical sources, authorization decisions, or execution parameters.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType


class IntentFamily(StrEnum):
    """The six first-stage semantic families plus an understood open class."""

    GENERAL_CONVERSATION = "general_conversation"
    ENTERPRISE_KNOWLEDGE = "enterprise_knowledge"
    BUSINESS_LOOKUP = "business_lookup"
    DESCRIPTIVE_ANALYSIS = "descriptive_analysis"
    COMPARATIVE_ANALYSIS = "comparative_analysis"
    ANALYTICAL_DELIVERY = "analytical_delivery"
    OTHER = "other"


class IntentSubtype(StrEnum):
    """Semantic split required by the analytical/delivery family."""

    CAUSAL_EXPLANATION = "causal_explanation"
    REPORT_DELIVERY = "report_delivery"


DIRECT_GOAL_BY_INTENT_FAMILY: Mapping[IntentFamily, str] = MappingProxyType(
    {
        IntentFamily.GENERAL_CONVERSATION: "conversation.social_reply",
        IntentFamily.ENTERPRISE_KNOWLEDGE: "knowledge.question_answer",
    }
)

GOAL_BY_INTENT_SUBTYPE: Mapping[IntentSubtype, str] = MappingProxyType({})

UNSUPPORTED_INTENT_SUBTYPES = frozenset(IntentSubtype)
UNSUPPORTED_INTENT_FAMILIES = frozenset(
    family for family in IntentFamily if family not in DIRECT_GOAL_BY_INTENT_FAMILY
)


def mapped_goal_types(
    intent_families: Iterable[IntentFamily],
    intent_subtypes: Iterable[IntentSubtype] = (),
) -> tuple[str, ...]:
    """Return stable, deduplicated registered-Goal candidates.

    Absence from these maps is intentional: ``other`` and unsupported
    subtypes remain understood semantic outcomes but are never executable.
    """

    mapped = (
        *(
            DIRECT_GOAL_BY_INTENT_FAMILY[family]
            for family in intent_families
            if family in DIRECT_GOAL_BY_INTENT_FAMILY
        ),
        *(
            GOAL_BY_INTENT_SUBTYPE[subtype]
            for subtype in intent_subtypes
            if subtype in GOAL_BY_INTENT_SUBTYPE
        ),
    )
    return tuple(dict.fromkeys(mapped))
