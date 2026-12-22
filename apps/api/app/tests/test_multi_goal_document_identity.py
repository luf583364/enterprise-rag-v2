"""Exact, grant-scoped active document identities for multi-Goal routing."""

from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.domain.agent_run.resolver import (
    resolve_goal_document_identities,
    resolve_goal_document_reply,
    resolve_goal_document_subjects,
    mask_bound_document_titles,
)
from app.domain.agent_run.understanding import (
    MultiGoalUnderstandingError,
    RequirementSpanV1,
    SubjectMentionV1,
)
from app.domain.knowledge_base.documents import ContentVersionManifestItem
from app.domain.knowledge_base.snapshots import AuthorizedDocumentIdentityV1
from app.tests.test_authorized_knowledge_base_snapshot import (
    NOW,
    FakeSnapshotSource,
    _grant,
    _record,
)
from app.tests.test_multi_goal_scope_issuance import _query_context


def _identity(kb_id: str, document_id: str, display_name: str) -> AuthorizedDocumentIdentityV1:
    return AuthorizedDocumentIdentityV1(
        kb_id=kb_id,
        release_id=f"release-{kb_id}-12",
        document_id=document_id,
        revision_id=f"revision-{document_id}",
        content_hash="a" * 64,
        display_name=display_name,
    )


def _record_with_documents(kb_id: str, documents: tuple[tuple[str, str, bool], ...]):
    record = _record(kb_id, 1)
    manifest = tuple(
        sorted(
            (
                ContentVersionManifestItem(
                    document_id=document_id,
                    revision_id=f"revision-{document_id}",
                    revision_number=1,
                    content_hash="a" * 64,
                    display_name=display_name,
                    enabled=enabled,
                )
                for document_id, display_name, enabled in documents
            ),
            key=lambda item: item.document_id,
        )
    )
    content = record.content_version.model_copy(update={"manifest": manifest})
    return replace(
        record,
        content_version=content,
        document_index_version=record.document_index_version.model_copy(
            update={
                "content_manifest_hash": content.manifest_hash,
            }
        ),
        table_fact_index_version=record.table_fact_index_version.model_copy(
            update={
                "content_manifest_hash": content.manifest_hash,
            }
        ),
    )


def _with_document_subjects(candidate, query: str, names: tuple[str, ...]):
    goal = candidate.goal_candidates[0]
    subjects = []
    for index, name in enumerate(names, start=1):
        start = query.index(name)
        subjects.append(
            SubjectMentionV1(
                subject_id=f"subject-{index}",
                label=name,
                span=RequirementSpanV1(
                    start=start,
                    end=start + len(name),
                    text_sha256=hashlib.sha256(name.encode("utf-8")).hexdigest(),
                ),
            )
        )
    return candidate.model_copy(
        update={
            "goal_candidates": (
                goal.model_copy(update={"subject_mentions": tuple(subjects)}),
                *candidate.goal_candidates[1:],
            ),
        }
    )


@pytest.mark.parametrize(
    ("reference", "names", "expected"),
    [
        ("按《指南2021》查定义", ("指南2021.pdf",), "按 查定义"),
        ("文件名以20220105结尾的《行业周报》，日期", ("行业周报：样本20220105.pdf",), " ，日期"),
        (
            "比较行业周报《甲》和《乙》的变化",
            ("行业周报：甲20220105.pdf", "行业周报：乙20220112.pdf"),
            "比较 的变化",
        ),
    ],
)
def test_only_mask_verified_title_metadata(reference, names, expected):
    query = reference + "，截至2023年是否有效？\n" + reference
    assert (
        mask_bound_document_titles(query, names) == expected + "，截至2023年是否有效？\n" + expected
    )
    assert mask_bound_document_titles(query, ("错误.docx", *names[1:])) == query
    if len(names) > 1:
        assert mask_bound_document_titles(query, names[::-1]) == query


@pytest.mark.parametrize(
    ("query", "labels", "names"),
    [
        ("根据《公开手册》查阅。", ("公开手册",), ("公开手册.docx", "公开手册.pdf")),
        ("根据《公开手册》查阅。", ("公开手册",), ("公开手册旧版.pdf",)),
        ("根据《公开手册》查阅。", ("手册",), ("手册.pdf",)),
        ("不要按《公开手册》查阅。", ("公开手册",), ("公开手册.pdf",)),
        ("按《旧版.pdf》查阅。", ("旧版.pdf",), ("旧版.pdf.docx",)),
        ("文件名以20220105结尾的《行业周报》", ("行业周报",), ("行业周报：样本20220104.pdf",)),
        (
            "比较行业周报《甲》和《乙》",
            ("甲", "乙"),
            ("行业周报：甲20220105.pdf", "其他周报：乙20220112.pdf"),
        ),
        (
            "比较行业周报《甲》和《乙》",
            ("甲", "乙"),
            ("行业周报：甲20220105.pdf", "行业周报：乙20220112.pdf", "行业周报：乙20220119.pdf"),
        ),
    ],
)
def test_alias_cannot_select_by_substring_negation_or_guessed_version(query, labels, names):
    candidate, _, _ = _query_context(((query, "knowledge.question_answer"),))
    candidate = _with_document_subjects(candidate, query, labels)
    goal = candidate.goal_candidates[0].model_copy(
        update={"document_answer_purpose": "document_content"}
    )
    (result,) = resolve_goal_document_subjects(
        candidate.model_copy(update={"goal_candidates": (goal,)}),
        query,
        tuple(_identity("kb-a", f"d-{i}", name) for i, name in enumerate(names)),
        document_available=lambda *_: True,
        allow_title_aliases=True,
    )
    assert not result.subject_bindings and result.missing_requirements == ("document_identity",)


@pytest.mark.parametrize(
    "condition", ["exact", "off", "duplicate", "unavailable", "partial", "unreviewed", "collision"]
)
def test_only_one_active_reviewed_title_resolves(condition):
    query = "年度研究报告中，市场有哪些变化？"
    candidate, _, _ = _query_context(((query, "knowledge.question_answer"),))
    label = "年度研究报告" if condition != "partial" else "研究报告"
    candidate = _with_document_subjects(candidate, query, (label,))
    goal = candidate.goal_candidates[0].model_copy(
        update={"document_answer_purpose": "document_content"}
    )
    identity = _identity("kb-a", "doc-a", "001年度研究报告.docx")
    if condition != "unreviewed":
        identity = identity.model_copy(update={"reviewed_title": "年度研究报告"})
    identities = [identity]
    if condition == "duplicate":
        identities.append(identity.model_copy(update={"document_id": "doc-b"}))
    if condition == "collision":
        identities.append(_identity("kb-b", "doc-b", "年度研究报告.pdf"))
    (result,) = resolve_goal_document_subjects(
        candidate.model_copy(update={"goal_candidates": (goal,)}),
        query,
        tuple(identities),
        document_available=lambda *_: condition != "unavailable",
        allow_title_aliases=condition != "off",
    )
    assert bool(result.subject_bindings) == (condition == "exact")


def test_same_goal_two_exact_documents_get_complete_non_authorizing_match() -> None:
    candidate, _, packet = _query_context(
        (
            (
                "列出《差旅制度.pdf》和《产品手册.pdf》的资料",
                "knowledge.question_answer",
            ),
        )
    )
    candidate = _with_document_subjects(
        candidate,
        packet.effective_query,
        ("差旅制度.pdf", "产品手册.pdf"),
    )
    identities = (
        _identity("kb-a", "doc-travel", "差旅制度.pdf"),
        _identity("kb-b", "doc-product", "产品手册.pdf"),
    )
    matches = resolve_goal_document_subjects(
        candidate,
        packet.effective_query,
        identities,
        document_available=lambda _kb, _doc: True,
    )

    assert len(matches) == 1
    assert matches[0].candidate_id == "g1"
    assert matches[0].missing_requirements == ()
    assert [
        (item.subject_id, item.binding.kb_id, item.binding.document_id)
        for item in matches[0].subject_bindings
    ] == [
        ("subject-1", "kb-a", "doc-travel"),
        ("subject-2", "kb-b", "doc-product"),
    ]
    assert resolve_goal_document_identities(
        candidate,
        packet.effective_query,
        identities,
        document_available=lambda _kb, _doc: True,
    )[0].missing_requirements == ("document_identity",)


def test_same_goal_document_subjects_fail_closed_when_one_is_ambiguous() -> None:
    candidate, _, packet = _query_context(
        (
            (
                "列出《差旅制度.pdf》和《产品手册.pdf》的资料",
                "knowledge.question_answer",
            ),
        )
    )
    candidate = _with_document_subjects(
        candidate,
        packet.effective_query,
        ("差旅制度.pdf", "产品手册.pdf"),
    )
    matches = resolve_goal_document_subjects(
        candidate,
        packet.effective_query,
        (
            _identity("kb-a", "doc-travel", "差旅制度.pdf"),
            _identity("kb-b", "doc-product-1", "产品手册.pdf"),
            _identity("kb-c", "doc-product-2", "产品手册.pdf"),
        ),
        document_available=lambda _kb, _doc: True,
    )
    assert matches[0].subject_bindings == ()
    assert matches[0].missing_requirements == ("document_identity",)

    unavailable = resolve_goal_document_subjects(
        candidate,
        packet.effective_query,
        (
            _identity("kb-a", "doc-travel", "差旅制度.pdf"),
            _identity("kb-b", "doc-product-1", "产品手册.pdf"),
        ),
        document_available=lambda _kb, doc: doc != "doc-product-1",
    )
    assert unavailable[0].subject_bindings == ()
    assert unavailable[0].missing_requirements == ("document_identity",)


def test_same_goal_document_subject_requires_verified_local_title_span() -> None:
    candidate, _, packet = _query_context(
        (
            ("列出《差旅制度.pdf》的资料", "knowledge.question_answer"),
            ("列出《产品手册.pdf》的资料", "knowledge.question_answer"),
        )
    )
    candidate = _with_document_subjects(
        candidate,
        packet.effective_query,
        ("差旅制度.pdf",),
    )
    first = candidate.goal_candidates[0]
    outside = SubjectMentionV1(
        subject_id="subject-outside",
        label="产品手册.pdf",
        span=RequirementSpanV1(
            start=packet.effective_query.index("产品手册.pdf"),
            end=packet.effective_query.index("产品手册.pdf") + len("产品手册.pdf"),
            text_sha256=hashlib.sha256("产品手册.pdf".encode("utf-8")).hexdigest(),
        ),
    )
    forged = candidate.model_copy(
        update={
            "goal_candidates": (
                first.model_copy(update={"subject_mentions": (outside,)}),
                candidate.goal_candidates[1],
            )
        }
    )
    identities = (_identity("kb-b", "doc-product", "产品手册.pdf"),)
    assert resolve_goal_document_subjects(
        forged,
        packet.effective_query,
        identities,
        document_available=lambda _kb, _doc: True,
    )[0].missing_requirements == ("document_identity",)

    no_span = first.model_copy(
        update={"subject_mentions": (first.subject_mentions[0].model_copy(update={"span": None}),)}
    )
    candidate_without_span = candidate.model_copy(
        update={
            "goal_candidates": (
                no_span,
                candidate.goal_candidates[1],
            )
        }
    )
    assert (
        resolve_goal_document_subjects(
            candidate_without_span,
            packet.effective_query,
            (_identity("kb-a", "doc-travel", "差旅制度.pdf"),),
            document_available=lambda _kb, _doc: True,
        )[0].subject_bindings
        == ()
    )


def test_projection_uses_one_grant_scoped_active_release_read() -> None:
    source = FakeSnapshotSource(
        (
            _record_with_documents(
                "kb-a",
                (
                    ("doc-a", "差旅制度.pdf", True),
                    ("doc-b", "未选中.pdf", True),
                    ("doc-c", "已停用.pdf", False),
                ),
            ),
        )
    )
    grant = _grant(("kb-a",)).model_copy(update={"document_ids": ("doc-a", "doc-c")})
    capture = AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW).capture(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        grant=grant,
        retrieval_target_ids=("kb-a",),
        include_document_identities=True,
    )

    assert source.calls == [("kb-a",)]
    assert [
        (item.document_id, item.revision_id, item.release_id)
        for item in capture.document_identities
    ] == [
        ("doc-a", "revision-doc-a", "release-kb-a-12"),
    ]
    assert capture.snapshot.scope_grant_hash == grant.grant_hash
    assert "未选中.pdf" not in str(capture.document_identities)
    candidate, _, packet = _query_context((("总结《差旅制度.pdf》", "knowledge.question_answer"),))
    matched = resolve_goal_document_identities(
        candidate,
        packet.effective_query,
        capture.document_identities,
        document_available=lambda _kb, _doc: True,
    )
    assert matched[0].binding.document_id == "doc-a"
    assert matched[0].binding.release_id == capture.snapshot.knowledge_bases[0].release_id


@pytest.mark.parametrize("change", [{}, {"revision_id": "other"}, {"content_hash": "e" * 64}])
def test_alias_capture_uses_only_the_reviewed_revision(change):
    from app.domain.knowledge_base.business_date_review import (
        ReleaseDocumentReviewV4,
        ReviewedDocumentTitleV1,
    )

    record = _record_with_documents("kb-a", (("doc-a", "编号-年度报告.pdf", True),))
    item = record.content_version.manifest[0]
    entry = ReviewedDocumentTitleV1(
        document_id=item.document_id,
        revision_id=item.revision_id,
        content_hash=item.content_hash,
        alias="年度报告",
        reviewed_at=NOW,
        reviewed_by="admin",
    ).model_copy(update=change)
    grant = _grant(("kb-a",))

    def reviewed(kb, release, release_hash, content, content_hash):
        assert (kb, release, content_hash) == (
            "kb-a",
            record.release.release_id,
            record.content_version.manifest_hash,
        )
        return ReleaseDocumentReviewV4(
            kb_id=kb,
            release_id=release,
            release_manifest_hash=release_hash,
            content_version_id=content,
            content_manifest_hash=content_hash,
            title_entries=(entry,),
        )

    capture = AuthorizedKnowledgeBaseSnapshotService(
        FakeSnapshotSource((record,)),
        clock=lambda: NOW,
        review_reader=reviewed,
    ).capture(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        grant=grant,
        retrieval_target_ids=("kb-a",),
        include_document_identities=True,
    )
    (identity,) = capture.document_identities
    assert identity.reviewed_title == (None if change else "年度报告")
    assert ("reviewed_title" in identity.model_dump(mode="json")) == (not change)


def test_default_capture_does_not_project_document_names() -> None:
    source = FakeSnapshotSource(
        (_record_with_documents("kb-a", (("doc-a", "差旅制度.pdf", True),)),)
    )
    capture = AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW).capture(
        request_id="request-1",
        trace_id="request-1",
        grant=_grant(("kb-a",)),
        retrieval_target_ids=("kb-a",),
    )
    assert capture.document_identities == ()


def test_exact_names_bind_each_goal_without_borrowing_from_another_goal() -> None:
    candidate, _, packet = _query_context(
        (
            ("总结《差旅制度.pdf》", "knowledge.question_answer"),
            ("总结《产品手册.pdf》", "knowledge.question_answer"),
            ("分析东丽销售", "business.descriptive_analysis"),
        )
    )
    identities = (
        _identity("kb-a", "doc-travel", "差旅制度.pdf"),
        _identity("kb-b", "doc-product", "产品手册.pdf"),
    )
    matches = resolve_goal_document_identities(
        candidate,
        packet.effective_query,
        identities,
        document_available=lambda _kb, _doc: True,
    )

    assert [item.candidate_id for item in matches] == ["g1", "g2"]
    assert [item.binding.document_id for item in matches] == ["doc-travel", "doc-product"]
    assert [item.binding.kb_id for item in matches] == ["kb-a", "kb-b"]
    assert all(item.missing_requirements == () for item in matches)


def test_no_exact_name_or_duplicate_name_requires_local_clarification() -> None:
    candidate, _, packet = _query_context(
        (
            ("总结《差旅制度.PDF》", "knowledge.question_answer"),
            ("总结《产品手册.pdf》", "knowledge.question_answer"),
        )
    )
    identities = (
        _identity("kb-a", "doc-travel", "差旅制度.pdf"),
        _identity("kb-a", "doc-product-1", "产品手册.pdf"),
        _identity("kb-b", "doc-product-2", "产品手册.pdf"),
    )
    matches = resolve_goal_document_identities(
        candidate,
        packet.effective_query,
        identities,
        document_available=lambda _kb, _doc: True,
    )

    assert [item.binding for item in matches] == [None, None]
    assert [item.missing_requirements for item in matches] == [
        ("document_identity",),
        ("document_identity",),
    ]

    forged_first = candidate.goal_candidates[0].model_copy(
        update={
            "standalone_query": "总结《产品手册.pdf》",
        }
    )
    forged_candidate = candidate.model_copy(
        update={
            "goal_candidates": (forged_first, candidate.goal_candidates[1]),
        }
    )
    forged_matches = resolve_goal_document_identities(
        forged_candidate,
        packet.effective_query,
        identities,
        document_available=lambda _kb, _doc: True,
    )
    assert forged_matches[0].binding is None


def test_live_admission_and_forged_spans_fail_closed() -> None:
    candidate, _, packet = _query_context((("总结《差旅制度.pdf》", "knowledge.question_answer"),))
    identities = (_identity("kb-a", "doc-travel", "差旅制度.pdf"),)
    matches = resolve_goal_document_identities(
        candidate,
        packet.effective_query,
        identities,
        document_available=lambda _kb, _doc: False,
    )
    assert matches[0].missing_requirements == ("document_identity",)
    with pytest.raises(MultiGoalUnderstandingError, match="DOCUMENT_ADMISSION_UNAVAILABLE"):
        resolve_goal_document_identities(
            candidate,
            packet.effective_query,
            identities,
            document_available=lambda _kb, _doc: 1 / 0,
        )
    with pytest.raises(MultiGoalUnderstandingError, match="REQUIREMENT_SPAN_MISMATCH"):
        resolve_goal_document_identities(
            candidate,
            "伪造" + packet.effective_query,
            identities,
            document_available=lambda _kb, _doc: True,
        )


def test_ten_goals_keep_ten_distinct_document_bindings() -> None:
    parts = tuple((f"总结《制度{i:02d}.pdf》", "knowledge.question_answer") for i in range(10))
    candidate, _, packet = _query_context(parts)
    identities = tuple(_identity("kb-a", f"doc-{i:02d}", f"制度{i:02d}.pdf") for i in range(10))
    matches = resolve_goal_document_identities(
        candidate,
        packet.effective_query,
        identities,
        document_available=lambda _kb, _doc: True,
    )
    assert len(matches) == 10
    assert len({item.binding.document_id for item in matches}) == 10


def test_reply_matches_only_pinned_goal_and_entire_document_name() -> None:
    candidate, _, packet = _query_context(
        (
            ("总结《差旅制度.pdf》", "knowledge.question_answer"),
            ("总结另一份手册", "knowledge.question_answer"),
        )
    )
    identities = (
        _identity("kb-a", "doc-travel", "差旅制度.pdf"),
        _identity("kb-b", "doc-manual", "产品手册.pdf"),
    )
    match = resolve_goal_document_reply(
        candidate,
        packet.effective_query,
        "g2",
        " 产品手册.pdf ",
        identities,
        document_available=lambda _kb, _doc: True,
    )
    assert match.candidate_id == "g2"
    assert match.binding is not None
    assert match.binding.candidate_id == "g2"
    assert match.binding.document_id == "doc-manual"
    assert (
        resolve_goal_document_reply(
            candidate,
            packet.effective_query,
            "g2",
            "请找产品手册.pdf",
            identities,
            document_available=lambda _kb, _doc: True,
        ).binding
        is None
    )
    explicit_other_document = resolve_goal_document_reply(
        candidate,
        packet.effective_query,
        "g2",
        "差旅制度.pdf",
        identities,
        document_available=lambda _kb, _doc: True,
    )
    assert explicit_other_document.binding is not None
    assert explicit_other_document.binding.candidate_id == "g2"


def test_reply_duplicate_or_unavailable_document_stays_unbound() -> None:
    candidate, _, packet = _query_context(
        (
            (
                "总结手册",
                "knowledge.question_answer",
            ),
        )
    )
    duplicate = (
        _identity("kb-a", "doc-a", "产品手册.pdf"),
        _identity("kb-b", "doc-b", "产品手册.pdf"),
    )
    assert resolve_goal_document_reply(
        candidate,
        packet.effective_query,
        "g1",
        "产品手册.pdf",
        duplicate,
        document_available=lambda _kb, _doc: True,
    ).missing_requirements == ("document_identity",)
    assert (
        resolve_goal_document_reply(
            candidate,
            packet.effective_query,
            "g1",
            "产品手册.pdf",
            duplicate[:1],
            document_available=lambda _kb, _doc: False,
        ).binding
        is None
    )


def test_reply_rejects_unknown_target_and_forged_original_span() -> None:
    candidate, _, packet = _query_context(
        (
            (
                "总结手册",
                "knowledge.question_answer",
            ),
        )
    )
    identity = (_identity("kb-a", "doc-a", "产品手册.pdf"),)
    with pytest.raises(MultiGoalUnderstandingError, match="DOCUMENT_TARGET_INVALID"):
        resolve_goal_document_reply(
            candidate,
            packet.effective_query,
            "g2",
            "产品手册.pdf",
            identity,
            document_available=lambda _kb, _doc: True,
        )
    with pytest.raises(MultiGoalUnderstandingError, match="REQUIREMENT_SPAN_MISMATCH"):
        resolve_goal_document_reply(
            candidate,
            "伪造" + packet.effective_query,
            "g1",
            "产品手册.pdf",
            identity,
            document_available=lambda _kb, _doc: True,
        )
