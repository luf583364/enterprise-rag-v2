"""Stable synthetic known-answer cases; semantic verdict fixtures are not model evidence."""

from hashlib import sha256
from io import BytesIO

import pytest
from docx import Document

from app.application.analysis.office_meeting_verification import (
    verify_meeting,
    meeting_source_hash,
    meeting_delivery_text,
)
from app.application.orchestration.office_skill_runtime import (
    admit_office_candidate,
    verify_office_evidence,
)
from app.application.orchestration.office_skill_primary import OfficeSkillError
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.meeting import MeetingCandidateV1, MeetingSemanticCheckV1
from app.domain.skill_runtime.office import OfficeArtifactCandidateV1
from app.infrastructure.storage.office_artifacts import inspect_office_bytes
from app.tests.test_office_skill_runtime import request, source, candidate as office_candidate


def fixture(
    text="张三周五核对库存。李四复审。",
    *,
    task="核对库存",
    owner="张三",
    deadline="周五",
    mode="exact_extract",
    kind="action",
    decision_state="unknown",
):
    src = source(text)
    scope = [
        dict(
            source_id=src.source_id,
            text_sha256=src.text_sha256,
            first_line=1,
            last_line=len(text.splitlines()),
        )
    ]

    def span(value):
        for number, line in enumerate(text.splitlines(), 1):
            if value in line:
                start = line.index(value)
                return dict(
                    source_id=src.source_id,
                    text_sha256=src.text_sha256,
                    locator=f"{src.locator}#line={number}",
                    quote=line,
                    start=start,
                    end=start + len(value),
                )
        raise AssertionError(value)

    def nullable(value):
        return dict(
            value=dict(value=value, spans=[span(value)]) if value else None,
            reason=None if value else "not_stated",
            checked_scope=scope,
        )

    spans = [span(task)] if mode == "exact_extract" else [span(line) for line in text.splitlines()]
    raw = dict(
        outcome="items",
        checked_scope=scope,
        items=[
            dict(
                item_id="item-1",
                task=dict(value=task, mode=mode, spans=spans),
                owner=nullable(owner),
                deadline=nullable(deadline),
                kind=dict(value=kind, spans=spans),
                decision_state=dict(value=decision_state, spans=spans),
            )
        ],
    )
    c = MeetingCandidateV1.model_validate(raw)
    return (src,), c, semantic(c, (src,))


def semantic(
    c, sources, *, field=None, verdict="entailed", coverage="entailed", no_items="unknown"
):
    fields = {
        k: verdict if k == field else "entailed"
        for k in ("task", "owner", "deadline", "kind", "decision_state")
    }
    return MeetingSemanticCheckV1(
        candidate_sha256=canonical_sha256(c),
        source_bundle_sha256=meeting_source_hash(sources),
        verifier_pin="structured-meeting-verifier.v1",
        checked_scope=c.checked_scope,
        coverage_verdict=coverage,
        no_items_verdict=no_items,
        items=[dict(item_id=i.item_id, fields=fields) for i in c.items],
    )


@pytest.mark.parametrize(
    "text,task,owner,deadline,mode,kind,state",
    [
        pytest.param(
            "张三周五核对库存。李四复审。",
            "核对库存",
            "张三",
            "周五",
            "exact_extract",
            "action",
            "unknown",
            id="M01-multi-sentence-line",
        ),
        pytest.param(
            "决定由张三核对库存，2026-10-30完成。",
            "核对库存",
            "张三",
            "2026-10-30",
            "exact_extract",
            "action",
            "decided",
            id="M02-explicit-owner-date",
        ),
        pytest.param(
            "会议决定核对库存。\n该项由张三负责，周五完成。",
            "张三周五完成库存核对",
            "张三",
            "周五",
            "grounded_rephrase",
            "action",
            "decided",
            id="M03-multi-fragment-action",
        ),
        pytest.param(
            "讨论核对库存，信息不足。",
            "核对库存",
            None,
            None,
            "exact_extract",
            "discussion",
            "unknown",
            id="M04-null-full-scope",
        ),
    ],
)
def test_known_answer_positive(text, task, owner, deadline, mode, kind, state):
    sources, c, check = fixture(
        text, task=task, owner=owner, deadline=deadline, mode=mode, kind=kind, decision_state=state
    )
    result = verify_meeting(c, check, sources)
    assert result["verified"] == ("item-1",)
    assert result["status"] == "verified"
    assert c.items[0].task.value == task
    assert (c.items[0].owner.value.value if c.items[0].owner.value else None) == owner
    assert (c.items[0].deadline.value.value if c.items[0].deadline.value else None) == deadline
    assert c.items[0].kind.value == kind and c.items[0].decision_state.value == state


@pytest.mark.parametrize(
    "field,value",
    [
        pytest.param("owner", "王五", id="M05-invented-owner"),
        pytest.param("deadline", "下周", id="M06-invented-date"),
        pytest.param("task", "增加5人", id="M07-negation-lost"),
        pytest.param("task", "不得增加6人", id="M08-number-changed"),
    ],
)
def test_exact_extraction_rejects_invention_even_with_entailed_fixture(field, value):
    sources, c, _ = fixture("张三周五核对库存，不得增加5人。", task="不得增加5人")
    raw = c.model_dump()
    target = raw["items"][0][field]
    if field in {"owner", "deadline"}:
        target = target["value"]
    target["value"] = value
    c = MeetingCandidateV1.model_validate(raw)
    assert verify_meeting(c, semantic(c, sources), sources)["rejected"] == ("item-1",)


@pytest.mark.parametrize("field", ["kind", "decision_state", "task"])
def test_semantic_contradiction_does_not_publish_proposal_as_decision(field):
    sources, c, _ = fixture(
        "李四建议下周上线，会议尚未决定。", task="下周上线", owner=None, deadline=None
    )
    result = verify_meeting(c, semantic(c, sources, field=field, verdict="contradicted"), sources)
    assert result["verified"] == () and result["rejected"] == ("item-1",)


def test_unknown_is_pending_and_not_a_no_items_finding():
    sources, c, _ = fixture()
    result = verify_meeting(c, semantic(c, sources, field="owner", verdict="unknown"), sources)
    assert result["pending"] == ("item-1",) and result["no_items"] is False
    assert "核对库存" not in meeting_delivery_text(c, result)


def test_M09_explicitly_undetermined_is_supported_but_value_remains_unknown():
    sources, c, _ = fixture(
        "决定核对库存，负责人尚未确定，截止日期尚未确定。", owner=None, deadline=None
    )
    raw = c.model_dump()
    for name, phrase in (("owner", "负责人尚未确定"), ("deadline", "截止日期尚未确定")):
        start = sources[0].text.index(phrase)
        raw["items"][0][name].update(
            reason="explicitly_undetermined",
            reason_spans=[
                dict(
                    source_id=sources[0].source_id,
                    text_sha256=sources[0].text_sha256,
                    locator=sources[0].locator + "#line=1",
                    quote=sources[0].text,
                    start=start,
                    end=start + len(phrase),
                )
            ],
        )
    c = MeetingCandidateV1.model_validate(raw)
    result = verify_meeting(c, semantic(c, sources), sources)
    assert result["verified"] == ("item-1",)
    assert "负责人：未明确" in meeting_delivery_text(c, result)
    assert "截止日期：未明确" in meeting_delivery_text(c, result)


def test_M12_assigned_action_does_not_assert_formal_decision():
    sources, c, _ = fixture(
        "另一事项为复审盘点差异。该项由李四负责，截止日期尚未确定。",
        task="复审盘点差异",
        owner="李四",
        deadline=None,
        kind="action",
        decision_state="unknown",
    )
    raw = c.model_dump()
    line = sources[0].text
    start = line.index("截止日期尚未确定")
    raw["items"][0]["deadline"].update(
        reason="explicitly_undetermined",
        reason_spans=[
            dict(
                source_id=sources[0].source_id,
                text_sha256=sources[0].text_sha256,
                locator=sources[0].locator + "#line=1",
                quote=line,
                start=start,
                end=len(line) - 1,
            )
        ],
    )
    corrected = MeetingCandidateV1.model_validate(raw)
    result = verify_meeting(corrected, semantic(corrected, sources), sources)
    text = meeting_delivery_text(corrected, result)
    assert result["verified"] == ("item-1",)
    assert "行动项：复审盘点差异" in text and "决定状态未明确" in text
    assert "负责人：李四" in text and "截止日期：未明确" in text
    raw["items"][0]["decision_state"]["value"] = "decided"
    invented = MeetingCandidateV1.model_validate(raw)
    rejected = verify_meeting(
        invented,
        semantic(invented, sources, field="decision_state", verdict="contradicted"),
        sources,
    )
    assert rejected["rejected"] == ("item-1",)
    assert "复审盘点差异" not in meeting_delivery_text(invented, rejected)


def test_null_requires_complete_all_source_scope():
    sources, c, _ = fixture(owner=None)
    raw = c.model_dump()
    raw["items"][0]["owner"]["checked_scope"][0]["last_line"] = 2
    c = MeetingCandidateV1.model_validate(raw)
    with pytest.raises(ValueError, match="MEETING_NULL_SCOPE_INCOMPLETE"):
        verify_meeting(c, semantic(c, sources), sources)


@pytest.mark.parametrize(
    "coverage,verdict,expected",
    [
        ("entailed", "entailed", True),
        ("unknown", "entailed", False),
        ("entailed", "unknown", False),
    ],
)
def test_no_items_requires_positive_full_scope_check(coverage, verdict, expected):
    sources, c, _ = fixture()
    c = MeetingCandidateV1(outcome="no_items", checked_scope=c.checked_scope)
    assert (
        verify_meeting(c, semantic(c, sources, coverage=coverage, no_items=verdict), sources)[
            "no_items"
        ]
        is expected
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("candidate_sha256", "0" * 64),
        ("source_bundle_sha256", "0" * 64),
        ("verifier_pin", "unknown-verifier"),
    ],
)
def test_wrong_version_or_pin_rejected(field, value):
    sources, c, check = fixture()
    with pytest.raises(ValueError, match="MEETING_"):
        verify_meeting(c, check.model_copy(update={field: value}), sources)


@pytest.mark.parametrize("altered", [False, True])
def test_actual_final_docx_text_must_equal_verified_meeting(altered):
    sources, c, check = fixture()
    invocation = request(sources=sources).invocation.model_copy(
        update={"parameters": {"verification": "structured_meeting.v1"}}
    )
    content = meeting_delivery_text(c, verify_meeting(c, check, sources)) + (
        "\n追加无依据结论" if altered else ""
    )
    doc = Document()
    for line in content.splitlines():
        doc.add_paragraph(line)
    stream = BytesIO()
    doc.save(stream)
    raw = stream.getvalue()
    extracted = inspect_office_bytes(raw, "docx")
    artifact = OfficeArtifactCandidateV1(
        artifact_id="meeting-doc",
        format="docx",
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        byte_size=len(raw),
        sha256=sha256(raw).hexdigest(),
        extracted_text=extracted,
        extracted_text_sha256=sha256(extracted.encode()).hexdigest(),
    )
    payload = office_candidate(invocation).model_copy(
        update={"meeting": c, "meeting_check": check, "artifacts": (artifact,)}
    )
    evidence = admit_office_candidate(invocation, payload)
    if altered:
        with pytest.raises(OfficeSkillError, match="OFFICE_DOCUMENT_CONTENT_UNCOVERED"):
            verify_office_evidence(invocation, evidence)
    else:
        assert (
            verify_office_evidence(invocation, evidence).verification
            == "verified_structured_meeting"
        )
