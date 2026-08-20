import pytest

from app.domain.query_routing.intent_taxonomy import (
    DIRECT_GOAL_BY_INTENT_FAMILY,
    GOAL_BY_INTENT_SUBTYPE,
    UNSUPPORTED_INTENT_FAMILIES,
    UNSUPPORTED_INTENT_SUBTYPES,
    IntentFamily,
    IntentSubtype,
    mapped_goal_types,
)


def test_six_owner_approved_intent_families_are_the_single_taxonomy() -> None:
    assert tuple(item.value for item in IntentFamily) == (
        "general_conversation",
        "enterprise_knowledge",
        "business_lookup",
        "descriptive_analysis",
        "comparative_analysis",
        "analytical_delivery",
        "other",
    )


def test_executable_intents_map_only_to_existing_goal_types() -> None:
    assert DIRECT_GOAL_BY_INTENT_FAMILY == {
        IntentFamily.GENERAL_CONVERSATION: "conversation.social_reply",
        IntentFamily.ENTERPRISE_KNOWLEDGE: "knowledge.question_answer",
    }
    assert GOAL_BY_INTENT_SUBTYPE == {}
    assert UNSUPPORTED_INTENT_FAMILIES == {
        IntentFamily.BUSINESS_LOOKUP,
        IntentFamily.DESCRIPTIVE_ANALYSIS,
        IntentFamily.COMPARATIVE_ANALYSIS,
        IntentFamily.ANALYTICAL_DELIVERY,
        IntentFamily.OTHER,
    }
    assert UNSUPPORTED_INTENT_SUBTYPES == frozenset(IntentSubtype)


def test_mapped_goal_types_are_stable_and_deduplicated() -> None:
    assert mapped_goal_types(
        (
            IntentFamily.DESCRIPTIVE_ANALYSIS,
            IntentFamily.ANALYTICAL_DELIVERY,
            IntentFamily.DESCRIPTIVE_ANALYSIS,
        ),
        (IntentSubtype.REPORT_DELIVERY,),
    ) == ()


def test_taxonomy_does_not_map_unsupported_or_other_to_an_executable_goal() -> None:
    assert (
        mapped_goal_types(
            (IntentFamily.ANALYTICAL_DELIVERY, IntentFamily.OTHER),
            (IntentSubtype.CAUSAL_EXPLANATION,),
        )
        == ()
    )


def test_taxonomy_enums_reject_unregistered_values() -> None:
    with pytest.raises(ValueError):
        IntentFamily("database_query")
    with pytest.raises(ValueError):
        IntentSubtype("call_sql_tool")
