from datetime import UTC, datetime

import pytest

from app.application.query_routing.eligible_knowledge_base_resolver import (
    EligibleKnowledgeBaseResolver,
    EligibleKnowledgeBaseResolverError,
    build_retrieval_targets,
)
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.knowledge_base.registry import KnowledgeBaseClassificationStatus
from app.tests.test_authorized_knowledge_base_snapshot import _grant, _record


NOW = datetime(2026, 8, 20, 9, 0, tzinfo=UTC)


class _Catalog:
    def __init__(self, records):
        self.records = {item.knowledge_base.kb_id: item for item in records}
        self.calls: list[str] = []

    def get(self, kb_id: str):
        self.calls.append(kb_id)
        record = self.records.get(kb_id)
        return record.knowledge_base if record is not None else None


class _Source:
    def __init__(self, records):
        self.records = {item.knowledge_base.kb_id: item for item in records}
        self.calls: list[tuple[str, ...]] = []

    def read_authorized_release_records(self, knowledge_base_ids: tuple[str, ...]):
        self.calls.append(knowledge_base_ids)
        return tuple(self.records[kb_id] for kb_id in knowledge_base_ids)


class _Artifacts:
    def __init__(self, *, failures: dict[str, str] | None = None):
        self.failures = failures or {}
        self.calls: list[str] = []

    def resolve_knowledge_base_snapshot(self, snapshot_ref):
        self.calls.append(snapshot_ref.kb_id)
        code = self.failures.get(snapshot_ref.kb_id)
        if code:
            raise KnowledgeBaseSnapshotError(code)
        return object()


def _confirmed(kb_id: str):
    record = _record(kb_id, 1)
    return record.__class__(
        **{
            **record.__dict__,
            "knowledge_base": record.knowledge_base.model_copy(
                update={
                    "owner_department_id": "department-1",
                    "classification_status": KnowledgeBaseClassificationStatus.CONFIRMED,
                }
            ),
        }
    )


def test_partially_available_release_remains_eligible_for_whole_kb_selection():
    from dataclasses import replace
    from app.domain.knowledge_base.documents import ContentVersionManifestItem

    record = _confirmed("kb-a")
    manifest = tuple(
        ContentVersionManifestItem(
            document_id=doc,
            revision_id=f"r-{doc}",
            revision_number=1,
            content_hash="a" * 64,
            display_name=doc,
            enabled=True,
        )
        for doc in ("kept", "removed")
    )
    content = record.content_version.model_copy(update={"manifest": manifest})
    binding = {"content_manifest_hash": content.manifest_hash}
    partial = replace(
        record,
        content_version=content,
        tombstoned_manifest_documents=("removed",),
        document_index_version=record.document_index_version.model_copy(update=binding),
        table_fact_index_version=record.table_fact_index_version.model_copy(update=binding),
    )
    artifacts = _Artifacts()
    result = EligibleKnowledgeBaseResolver(
        knowledge_bases=_Catalog((partial,)),
        snapshot_source=_Source((partial,)),
        artifact_resolver=artifacts,
    ).resolve(grant=_grant(("kb-a",)))
    assert result.knowledge_base_ids == ("kb-a",)
    assert artifacts.calls == ["kb-a"]


def test_published_tombstone_is_excluded_before_automatic_kb_selection():
    from dataclasses import replace

    removed = replace(_confirmed("kb-a"), tombstoned_manifest_documents=("doc-removed",))
    ready = _confirmed("kb-b")
    records = (removed, ready)
    artifacts = _Artifacts()
    result = EligibleKnowledgeBaseResolver(
        knowledge_bases=_Catalog(records),
        snapshot_source=_Source(records),
        artifact_resolver=artifacts,
    ).resolve(grant=_grant(("kb-a", "kb-b")))
    assert result.knowledge_base_ids == ("kb-b",)
    assert [item.reason_code for item in result.exclusions] == [
        "RELEASE_CONTAINS_DELETED_DOCUMENTS"
    ]
    assert artifacts.calls == ["kb-b"]


@pytest.mark.parametrize(
    "documents, eligible",
    [
        (("kept",), ("kb-a",)),
        (("kept", "removed"), ()),
    ],
)
def test_explicit_document_grant_checks_only_its_own_subset(documents, eligible):
    from dataclasses import replace

    records = (replace(_confirmed("kb-a"), tombstoned_manifest_documents=("removed",)),)
    grant = _grant(("kb-a",)).model_copy(update={"document_ids": documents})
    result = EligibleKnowledgeBaseResolver(
        knowledge_bases=_Catalog(records),
        snapshot_source=_Source(records),
        artifact_resolver=_Artifacts(),
    ).resolve(grant=grant)
    assert result.knowledge_base_ids == eligible


def test_five_authorized_knowledge_bases_yield_only_two_runnable_targets() -> None:
    ready_a = _confirmed("kb-a")
    ready_b = _confirmed("kb-b")
    pending = _record("kb-pending", 1)
    emergency = _confirmed("kb-emergency")
    emergency = emergency.__class__(
        **{
            **emergency.__dict__,
            "knowledge_base": emergency.knowledge_base.model_copy(
                update={"emergency_disabled": True}
            ),
        }
    )
    no_release = _confirmed("kb-no-release")
    no_release = no_release.__class__(
        **{
            **no_release.__dict__,
            "knowledge_base": no_release.knowledge_base.model_copy(
                update={
                    "migration_state": "legacy",
                    "active_release_id": None,
                }
            ),
        }
    )
    records = (ready_b, pending, emergency, no_release, ready_a)
    source = _Source(records)
    artifacts = _Artifacts()

    eligible = EligibleKnowledgeBaseResolver(
        knowledge_bases=_Catalog(records),
        snapshot_source=source,
        artifact_resolver=artifacts,
    ).resolve(grant=_grant(tuple(sorted(item.knowledge_base.kb_id for item in records))))

    assert eligible.knowledge_base_ids == ("kb-a", "kb-b")
    assert {item.reason_code for item in eligible.exclusions} == {
        "EMERGENCY",
        "NO_ACTIVE_RELEASE",
        "NOT_CONFIRMED",
    }
    assert source.calls == [("kb-a",), ("kb-b",)]
    assert artifacts.calls == ["kb-a", "kb-b"]


@pytest.mark.parametrize(
    "status",
    [
        KnowledgeBaseClassificationStatus.PENDING,
        KnowledgeBaseClassificationStatus.SPLIT_REQUIRED,
        KnowledgeBaseClassificationStatus.EXCLUDED,
    ],
)
def test_non_confirmed_governance_states_remain_authorized_but_are_not_eligible(
    status: KnowledgeBaseClassificationStatus,
) -> None:
    record = _record("kb-a", 1)
    record = record.__class__(
        **{
            **record.__dict__,
            "knowledge_base": record.knowledge_base.model_copy(
                update={"classification_status": status}
            ),
        }
    )
    source = _Source((record,))

    result = EligibleKnowledgeBaseResolver(
        knowledge_bases=_Catalog((record,)),
        snapshot_source=source,
        artifact_resolver=_Artifacts(),
    ).resolve(grant=_grant(("kb-a",)))

    assert result.knowledge_base_ids == ()
    assert result.exclusions[0].reason_code == "NOT_CONFIRMED"
    assert source.calls == []


def test_missing_or_deleted_knowledge_base_is_excluded_without_snapshot_read() -> None:
    source = _Source(())
    result = EligibleKnowledgeBaseResolver(
        knowledge_bases=_Catalog(()),
        snapshot_source=source,
        artifact_resolver=_Artifacts(),
    ).resolve(grant=_grant(("kb-deleted",)))

    assert result.knowledge_base_ids == ()
    assert result.exclusions[0].reason_code == "NOT_FOUND"
    assert source.calls == []


def test_unavailable_artifact_is_excluded_but_binding_tamper_fails_closed() -> None:
    record = _confirmed("kb-a")
    unavailable = EligibleKnowledgeBaseResolver(
        knowledge_bases=_Catalog((record,)),
        snapshot_source=_Source((record,)),
        artifact_resolver=_Artifacts(
            failures={"kb-a": "KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_UNAVAILABLE"}
        ),
    ).resolve(grant=_grant(("kb-a",)))
    assert unavailable.knowledge_base_ids == ()
    assert unavailable.exclusions[0].reason_code == "ARTIFACT_NOT_REOPENABLE"

    with pytest.raises(
        EligibleKnowledgeBaseResolverError,
        match="KNOWLEDGE_BASE_ELIGIBILITY_BINDING_INVALID",
    ):
        EligibleKnowledgeBaseResolver(
            knowledge_bases=_Catalog((record,)),
            snapshot_source=_Source((record,)),
            artifact_resolver=_Artifacts(
                failures={"kb-a": "KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_BINDING_MISMATCH"}
            ),
        ).resolve(grant=_grant(("kb-a",)))


def test_non_ready_active_release_is_excluded_without_opening_artifacts() -> None:
    record = _confirmed("kb-a")
    record = record.__class__(
        **{
            **record.__dict__,
            "release": record.release.model_copy(update={"status": "failed"}),
        }
    )
    artifacts = _Artifacts()

    result = EligibleKnowledgeBaseResolver(
        knowledge_bases=_Catalog((record,)),
        snapshot_source=_Source((record,)),
        artifact_resolver=artifacts,
    ).resolve(grant=_grant(("kb-a",)))

    assert result.knowledge_base_ids == ()
    assert result.exclusions[0].reason_code == "RELEASE_NOT_READY"
    assert artifacts.calls == []


def test_targets_are_sorted_unique_bounded_and_never_silently_truncated() -> None:
    ten = tuple(f"kb-{index:02d}" for index in range(10))
    targets = build_retrieval_targets(tuple(reversed(ten)) + ("kb-03",))
    assert targets.knowledge_base_ids == ten

    with pytest.raises(
        EligibleKnowledgeBaseResolverError,
        match="KNOWLEDGE_BASE_RETRIEVAL_TARGET_LIMIT_EXCEEDED",
    ):
        build_retrieval_targets(tuple(f"kb-{index:02d}" for index in range(11)))
