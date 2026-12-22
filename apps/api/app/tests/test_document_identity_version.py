"""Named-file identity is distinct from selecting a latest/effective version."""

import pytest
from app.tests.test_multi_goal_slot_isolation import _goal, _candidate, _resolve


def test_named_sources_cover_all_upload_formats():
    from app.api.upload_security import ALLOWED_UPLOAD_SUFFIXES
    from app.domain.query_routing.intent_taxonomy import NAMED_FILE_REFERENCE_RE

    for suffix in ALLOWED_UPLOAD_SUFFIXES:
        name = "原始资料2020" + suffix.upper()
        match = NAMED_FILE_REFERENCE_RE.fullmatch(f"《{name}》")
        assert match and match["name"] == name
    assert not NAMED_FILE_REFERENCE_RE.search("《原始资料.png.bak》")


def candidate(query, name, output, *, outside=None, unspanned=False):
    start = query.index(name)
    year = name.index("2020") + start
    goal = _goal(query, query, 1, "knowledge.question_answer")
    goal.update(
        output_intent=output,
        document_answer_purpose="document_content",
        subject_mentions=[
            {
                "subject_id": "source",
                "label": name,
                "span": {"start": start, "end": start + len(name)},
            }
        ],
        per_goal_constraints=[
            {
                "kind": "version",
                "value_candidate": "2020",
                **({} if unspanned else {"span": {"start": year, "end": year + 4}}),
            }
        ],
    )
    if outside:
        i = query.index(outside)
        goal["per_goal_constraints"].append(
            {
                "kind": "version",
                "value_candidate": outside,
                "span": {"start": i, "end": i + len(outside)},
            }
        )
    return _candidate(query, [goal])


@pytest.mark.parametrize("name", ["GBT 26752-2020 聚丙烯腈基碳纤维.pdf", "2020版操作说明.docx"])
@pytest.mark.parametrize("output", ["answer", "summary", "comparison"])
def test_literal_filename_year_does_not_create_a_version_selection(name, output):
    query = f"根据《{name}》解释灰分要求。"
    result = _resolve(query, candidate(query, name, output)).goal_resolutions[0]
    assert "version_basis" not in result.missing_requirements
    assert result.version_intent is None


@pytest.mark.parametrize("outside", ["最新版本", "旧版", "2025年版"])
def test_version_selection_outside_filename_still_clarifies(outside):
    name = "GBT 26752-2020 聚丙烯腈基碳纤维.pdf"
    query = f"查找{outside}《{name}》并解释灰分要求。"
    result = _resolve(query, candidate(query, name, "answer", outside=outside)).goal_resolutions[0]
    assert "version_basis" in result.missing_requirements


def test_unlocated_model_version_condition_cannot_be_erased():
    name = "GBT 26752-2020 聚丙烯腈基碳纤维.pdf"
    query = f"根据《{name}》解释灰分要求。"
    result = _resolve(query, candidate(query, name, "answer", unspanned=True)).goal_resolutions[0]
    assert "version_basis" in result.missing_requirements


@pytest.mark.parametrize("suffix", ["pdf", "png"])
@pytest.mark.parametrize("label", ["聚丙烯腈基碳纤维", None])
def test_semantic_candidate_must_retain_the_explicit_file_identity(label, suffix):
    import json
    from app.domain.query_routing.semantic_task_context import adapt_task_candidate
    from app.domain.agent_run.understanding import MultiGoalUnderstandingError
    from app.tests.test_semantic_task_context import proposal

    name = f"GBT 26752-2020 聚丙烯腈基碳纤维.{suffix}"
    query = f"根据《{name}》解释灰分要求。"
    data = proposal(query, "knowledge.question_answer", output="answer")
    if label:
        i = query.index(label)
        data["requirements"][0]["subjects"] = [
            {"subject_id": "source", "label": label, "span": {"start": i, "end": i + len(label)}}
        ]
    with pytest.raises(MultiGoalUnderstandingError, match="NAMED_DOCUMENT_IDENTITY_REQUIRED"):
        adapt_task_candidate(json.dumps(data), query, ("knowledge.question_answer",))


def test_semantic_candidate_with_exact_named_source_can_resolve():
    import json
    from app.domain.query_routing.semantic_task_context import adapt_task_candidate
    from app.tests.test_semantic_task_context import proposal

    name = "GBT 26752-2020 聚丙烯腈基碳纤维.pdf"
    query = f"根据《{name}》解释灰分要求。"
    data = proposal(query, "knowledge.question_answer", output="answer")
    i = query.index(name)
    year = query.index("2020")
    data["requirements"][0].update(
        subjects=[
            {"subject_id": "source", "label": name, "span": {"start": i, "end": i + len(name)}}
        ],
        constraints=[
            {"kind": "version", "value_candidate": "2020", "span": {"start": year, "end": year + 4}}
        ],
    )
    value = adapt_task_candidate(json.dumps(data), query, ("knowledge.question_answer",))
    assert not _resolve(query, value).goal_resolutions[0].missing_requirements
