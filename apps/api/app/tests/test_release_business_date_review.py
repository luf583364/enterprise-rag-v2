from datetime import date
from pathlib import Path

import pytest
import yaml
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.domain.knowledge_base.business_date_review import (
    DocumentBusinessDateReviewV1,
    DocumentTopicReviewV1,
    ReleaseBusinessDateReviewV1,
    ReleaseDocumentReviewV2,
    ReleaseDocumentReviewV3,
)
from app.core.config import FeatureFlags
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.snapshots import (
    AuthorizedDocumentIdentityV1,
    KnowledgeBaseSnapshotRef,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.sqlite_release_business_date_review_store import (
    SqliteReleaseBusinessDateReviewStore,
)
from app.tests.test_sqlite_knowledge_base_version_store import (
    _NOW,
    _add_lineage,
    _lineage,
    _store,
)
from app.tests._configuration_surface_fixtures import configuration_surface_path


@pytest.mark.parametrize(
    "term, start, usable",
    [
        (None, date(2026, 8, 1), True),
        ("one_year", date(2000, 1, 1), False),
        ("two_years", date(2000, 1, 1), False),
        ("permanent", date(2000, 1, 1), True),
        ("permanent", date(9999, 1, 1), False),
    ],
)
def test_business_date_review_requires_exact_active_release_and_is_immutable(
    tmp_path, term, start, usable
):
    versions, sessions, _ = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "Knowledge One")
    objects = _lineage("kb-1")
    _add_lineage(versions, objects)
    release, content = objects["release"], objects["content"]
    proof = KnowledgeBaseEvidenceLineageV1(
        source_kind="chunk",
        kb_id="kb-1",
        kb_release_id="release-1",
        content_version_id="content-1",
        document_index_version_id="document-index-1",
        document_id="doc-1",
        document_revision_id="revision-1",
        chunk_id="chunk-1",
        content_hash="1" * 64,
    )
    store = SqliteReleaseBusinessDateReviewStore(sessions)
    assert store.active_date_for(proof) is None
    review = ReleaseBusinessDateReviewV1(
        kb_id="kb-1",
        release_id="release-1",
        release_manifest_hash=release.manifest_hash,
        content_version_id="content-1",
        content_manifest_hash=content.manifest_hash,
        entries=(
            DocumentBusinessDateReviewV1(
                document_id="doc-1",
                revision_id="revision-1",
                content_hash="1" * 64,
                effective_date=start,
                reviewed_by="reviewer-1",
                reviewed_at=_NOW,
            ),
        ),
    )
    if term:
        review = ReleaseDocumentReviewV3(
            **review.model_dump(exclude={"schema_version"}), validity_terms={"doc-1": term}
        )
    with pytest.raises(ValueError, match="BUSINESS_DATE_REVIEW_RELEASE_MISMATCH"):
        store.save(review.model_copy(update={"release_manifest_hash": "0" * 64}))
    with pytest.raises(ValueError, match="BUSINESS_DATE_REVIEW_DOCUMENT_MISMATCH"):
        store.save(
            review.model_copy(
                update={
                    "entries": (review.entries[0].model_copy(update={"content_hash": "0" * 64}),)
                }
            )
        )
    store.save(review)
    with pytest.raises(ValueError, match="BUSINESS_DATE_REVIEW_ALREADY_SEALED"):
        store.save(review)
    assert store.active_date_for(proof) is None
    with sessions.begin() as session:
        session.execute(
            text(
                "UPDATE knowledge_bases SET migration_state='release_v1', "
                "active_release_id='release-1', row_version=1 WHERE kb_id='kb-1'"
            )
        )
    assert store.active_date_for(proof) == (start if usable else None)
    saved = store.publication_dates(
        "kb-1", "release-1", release.manifest_hash, "content-1", content.manifest_hash
    )
    assert saved == {("doc-1", "revision-1", "1" * 64): (start, term)}
    if term in {"one_year", "two_years"}:
        leap_start = review.entries[0].model_copy(update={"effective_date": date(2024, 2, 29)})
        year = 2025 if term == "one_year" else 2026
        assert review.in_validity_window(leap_start, date(2024, 2, 29))
        assert review.in_validity_window(leap_start, date(year, 2, 27))
        assert not review.in_validity_window(leap_start, date(year, 2, 28))
    wrong_table_index = KnowledgeBaseEvidenceLineageV1.model_validate(
        {
            **proof.model_dump(exclude={"chunk_id"}),
            "source_kind": "table_fact",
            "table_fact_id": "fact-1",
            "table_fact_index_version_id": "other-table-index",
        }
    )
    with pytest.raises(ValueError, match="BUSINESS_DATE_REVIEW_RELEASE_MISMATCH"):
        store.active_date_for(wrong_table_index)
    with pytest.raises(ValueError, match="BUSINESS_DATE_REVIEW_DOCUMENT_MISMATCH"):
        store.active_date_for(proof.model_copy(update={"content_hash": "2" * 64}))
    with sessions.begin() as session:
        session.execute(
            text(
                "UPDATE knowledge_base_documents SET emergency_disabled=1 "
                "WHERE kb_id='kb-1' AND document_id='doc-1'"
            )
        )
    with pytest.raises(ValueError, match="BUSINESS_DATE_REVIEW_DOCUMENT_MISMATCH"):
        store.active_date_for(proof)
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.execute(
            text(
                "UPDATE release_business_date_reviews SET review_hash='0' "
                "WHERE kb_id='kb-1' AND release_id='release-1'"
            )
        )


def test_business_date_review_flag_is_default_off_and_mirrored():
    root = Path(__file__).resolve().parents[4]
    assert FeatureFlags(_env_file=None).kb_business_date_review_v1 is False
    assert FeatureFlags(_env_file=None).kb_document_topics_v1 is False
    assert FeatureFlags(_env_file=None).kb_topic_send_confirmation_v1 is False
    with pytest.raises(ValueError, match="requires kb_document_topics_v1"):
        FeatureFlags(_env_file=None, kb_topic_send_confirmation_v1=True)
    assert FeatureFlags(_env_file=None).kb_document_catalog_goal_v1 is False
    assert FeatureFlags(
        _env_file=None, knowledge_base_release_pipeline=True, kb_business_date_review_v1=True
    ).kb_business_date_review_v1
    with pytest.raises(ValueError, match="requires knowledge_base_release_pipeline"):
        FeatureFlags(_env_file=None, kb_business_date_review_v1=True)
    with pytest.raises(ValueError, match="requires knowledge_base_release_pipeline"):
        FeatureFlags(_env_file=None, kb_document_topics_v1=True)
    with pytest.raises(ValueError, match="requires multi_goal_execution_v1"):
        FeatureFlags(_env_file=None, kb_document_catalog_goal_v1=True)
    assert FeatureFlags(
        _env_file=None,
        knowledge_base_release_pipeline=True,
        kb_document_topics_v1=True,
        kb_document_catalog_goal_v1=True,
        multi_goal_execution_v1=True,
        multi_goal_route_entry_v1=True,
        goal_execution_resolution_v1=True,
        query_envelope_v1=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
        route_plan_v1=True,
        pending_route_state=True,
        knowledge_base_snapshot_pinning=True,
    ).kb_document_catalog_goal_v1
    for filename, enabled in ((".env", True), (".env.example", False)):
        content = (configuration_surface_path(root, filename)).read_text(encoding="utf-8")
        for name in (
            "FF_V2_KB_BUSINESS_DATE_REVIEW_V1",
            "FF_V2_KB_DOCUMENT_TOPICS_V1",
            "FF_V2_KB_TOPIC_SEND_CONFIRMATION_V1",
            "FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1",
        ):
            assert f"{name}={str(enabled).lower()}" in content
    for variant in ("local", "example"):
        data = yaml.safe_load(
            (
                configuration_surface_path(root, f"apps/api/config/application.{variant}.yaml")
            ).read_text(encoding="utf-8")
        )
        for name in (
            "kb_business_date_review_v1",
            "kb_document_topics_v1",
            "kb_topic_send_confirmation_v1",
            "kb_document_catalog_goal_v1",
        ):
            assert data["feature_flags"][name] is (variant == "local")


def test_reviewed_title_is_sealed_independently_of_topics_and_validity(tmp_path):
    from app.domain.knowledge_base.business_date_review import (
        ReleaseDocumentReviewV4,
        ReviewedDocumentTitleV1,
    )

    versions, sessions, _ = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "Knowledge One")
    objects = _lineage("kb-1")
    _add_lineage(versions, objects)
    release, content = objects["release"], objects["content"]
    store = SqliteReleaseBusinessDateReviewStore(sessions)
    entry = ReviewedDocumentTitleV1(
        document_id="doc-1",
        revision_id="revision-1",
        content_hash="1" * 64,
        alias="制造业年度报告",
        reviewed_by="reviewer-1",
        reviewed_at=_NOW,
    )
    review = ReleaseDocumentReviewV4(
        kb_id="kb-1",
        release_id="release-1",
        release_manifest_hash=release.manifest_hash,
        content_version_id="content-1",
        content_manifest_hash=content.manifest_hash,
        title_entries=(entry,),
    )
    with pytest.raises(ValueError, match="DOCUMENT_MISMATCH"):
        store.save(
            review.model_copy(
                update={"title_entries": (entry.model_copy(update={"content_hash": "a" * 64}),)}
            )
        )
    store.save(review)
    args = ("kb-1", "release-1", release.manifest_hash, "content-1", content.manifest_hash)
    with pytest.raises(ValueError, match="RELEASE_MISMATCH"):
        store.publication_review(*args)
    with sessions.begin() as session:
        session.execute(
            text(
                "UPDATE knowledge_bases SET migration_state='release_v1', "
                "active_release_id='release-1', row_version=1 WHERE kb_id='kb-1'"
            )
        )
    assert store.publication_review(*args) == review
    assert not store.publication_topics(*args) and not store.publication_dates(*args)
    with pytest.raises(IntegrityError, match="immutable"), sessions.begin() as session:
        session.execute(
            text("UPDATE release_business_date_reviews SET review_hash=:digest"),
            {"digest": "a" * 64},
        )
    from app.infrastructure.persistence.tables import ReleaseBusinessDateReviewRow

    with sessions() as session:
        row = session.get(ReleaseBusinessDateReviewRow, ("kb-1", "release-1"))
        session.expunge(row)
    row.review_hash = "a" * 64
    with pytest.raises(ValueError, match="HASH_MISMATCH"):
        store._sealed_review(row)


def test_reviewed_topics_require_active_exact_document_revision(tmp_path):
    versions, sessions, _ = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "Knowledge One")
    objects = _lineage("kb-1")
    _add_lineage(versions, objects)
    release, content = objects["release"], objects["content"]
    proof = KnowledgeBaseEvidenceLineageV1(
        source_kind="chunk",
        kb_id="kb-1",
        kb_release_id="release-1",
        content_version_id="content-1",
        document_index_version_id="document-index-1",
        document_id="doc-1",
        document_revision_id="revision-1",
        chunk_id="chunk-1",
        content_hash="1" * 64,
    )
    review = ReleaseDocumentReviewV2(
        kb_id="kb-1",
        release_id="release-1",
        release_manifest_hash=release.manifest_hash,
        content_version_id="content-1",
        content_manifest_hash=content.manifest_hash,
        topic_entries=(
            DocumentTopicReviewV1(
                document_id="doc-1",
                revision_id="revision-1",
                content_hash="1" * 64,
                topics=("碳纤维", "聚丙烯"),
                reviewed_by="reviewer-1",
                reviewed_at=_NOW,
            ),
        ),
    )
    store = SqliteReleaseBusinessDateReviewStore(sessions)
    store.save(review)
    assert store.active_topics_for(proof) is None
    with sessions.begin() as session:
        session.execute(
            text(
                "UPDATE knowledge_bases SET migration_state='release_v1', "
                "active_release_id='release-1', row_version=1 WHERE kb_id='kb-1'"
            )
        )
    assert store.active_topics_for(proof) == ("碳纤维", "聚丙烯")
    assert store.active_topic_review_for(proof) == (review.topic_entries[0], review.review_hash)
    assert store.publication_topics(
        "kb-1", "release-1", release.manifest_hash, "content-1", content.manifest_hash
    ) == {
        ("doc-1", "revision-1", "1" * 64): ("碳纤维", "聚丙烯"),
    }
    ref = KnowledgeBaseSnapshotRef(
        kb_id="kb-1",
        release_id="release-1",
        release_number=1,
        content_version_id="content-1",
        document_index_version_id="document-index-1",
        table_fact_index_version_id="table-index-1",
        profile_version_id="profile-1",
        profile_index_version_id="profile-index-1",
        release_manifest_hash=release.manifest_hash,
        captured_row_version=1,
    )
    identity = AuthorizedDocumentIdentityV1(
        kb_id="kb-1",
        release_id="release-1",
        document_id="doc-1",
        revision_id="revision-1",
        content_hash="1" * 64,
        display_name="policy.txt",
    )
    assert store.active_topic_review_for_identity(identity, ref) == (
        review.topic_entries[0],
        review.review_hash,
    )
    assert store.active_date_review_for_identity(identity, ref) is None
    with pytest.raises(ValueError, match="BUSINESS_DATE_REVIEW_DOCUMENT_MISMATCH"):
        store.active_date_review_for_identity(
            identity.model_copy(update={"content_hash": "2" * 64}), ref
        )
    with pytest.raises(ValueError, match="BUSINESS_DATE_REVIEW_RELEASE_MISMATCH"):
        store.active_topic_review_for_identity(
            identity.model_copy(update={"release_id": "other"}), ref
        )
    assert store.active_date_for(proof) is None
    with pytest.raises(ValueError, match="BUSINESS_DATE_REVIEW_DOCUMENT_MISMATCH"):
        store.active_topics_for(proof.model_copy(update={"document_revision_id": "other-revision"}))
