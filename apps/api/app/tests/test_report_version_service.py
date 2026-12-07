from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.application.reporting.report_version_service import (
    ReportRenderIdentityV4,
    ReportVersionService,
    report_snapshot_v4_idempotency_key,
    report_snapshot_v4_series_key,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.integrity import ReportSnapshotIntegrityError
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.persistence.tables import (
    ReportSnapshotV4RequestLinkRow,
    ReportSnapshotV4Row,
)
from app.tests.test_report_snapshot_v4_projection import _v4


RENDER = ReportRenderIdentityV4(
    template_id="sales-analysis-v1",
    template_version="1",
    renderer_version="renderer-v1",
)


def test_exact_provenance_retry_reuses_revision_and_runtime_metadata_is_external(
    tmp_path,
) -> None:
    store, sessions = _store(tmp_path)
    service = ReportVersionService(store)
    snapshot, *_ = _v4()

    first = service.persist_generated(
        snapshot,
        canonical_html=b"<html>canonical</html>",
        render_identity=RENDER,
        runtime_retry_metadata={"attempt": 1},
    )
    retried = service.persist_generated(
        snapshot,
        canonical_html=b"<html>ignored retry render</html>",
        render_identity=RENDER,
        runtime_retry_metadata={"attempt": 2, "worker": "retry"},
    )

    assert first.reused is False
    assert retried.reused is True
    assert retried.snapshot == first.snapshot
    with sessions() as session:
        rows = session.query(ReportSnapshotV4Row).all()
        assert len(rows) == 1
        assert rows[0].runtime_retry_metadata_json == {"attempt": 2, "worker": "retry"}
    assert store.get_canonical_html_v4(snapshot.report_snapshot_id) == b"<html>canonical</html>"


def test_authoritative_change_creates_next_immutable_revision_and_supersedes(tmp_path) -> None:
    store, _ = _store(tmp_path)
    service = ReportVersionService(store)
    snapshot, *_ = _v4()
    first = service.persist_generated(
        snapshot,
        canonical_html=b"<html>v1</html>",
        render_identity=RENDER,
    ).snapshot
    changed_payload = snapshot.model_dump(
        mode="json",
        exclude={"schema_version", "content_hash"},
        round_trip=True,
    )
    changed_payload["data_as_of"] = snapshot.data_as_of + timedelta(days=1)
    changed = _with_new_request(
        ReportSnapshotV4.freeze(**changed_payload),
        "request-authoritative-change",
    )

    second = service.persist_generated(
        changed,
        canonical_html=b"<html>v2</html>",
        render_identity=RENDER,
    ).snapshot

    assert second.report_snapshot_id == first.report_snapshot_id
    assert second.revision == 2
    assert second.supersedes == first.to_ref()
    assert second.content_hash != first.content_hash
    assert store.get_snapshot_v4(first.report_snapshot_id, revision=1) == first
    assert store.get_snapshot(first.report_snapshot_id) == second


def test_template_or_renderer_change_is_authoritative_even_when_snapshot_matches(tmp_path) -> None:
    store, _ = _store(tmp_path)
    service = ReportVersionService(store)
    snapshot, *_ = _v4()
    first = service.persist_generated(
        snapshot,
        canonical_html=b"<html>v1</html>",
        render_identity=RENDER,
    ).snapshot

    second = service.persist_generated(
        _with_new_request(snapshot, "request-renderer-change"),
        canonical_html=b"<html>v2</html>",
        render_identity=RENDER.model_copy(update={"renderer_version": "renderer-v2"}),
    ).snapshot

    assert second.revision == 2
    assert second.supersedes == first.to_ref()


def test_same_facts_across_requests_reuse_one_revision_and_both_recover(tmp_path) -> None:
    store, _ = _store(tmp_path)
    service = ReportVersionService(store)
    snapshot, *_ = _v4()
    first = service.persist_generated(
        snapshot,
        canonical_html=b"<html>request-one</html>",
        render_identity=RENDER,
    ).snapshot
    request_two = _for_request(snapshot, "request-two")
    second = service.persist_generated(
        request_two,
        canonical_html=b"<html>request-two</html>",
        render_identity=RENDER,
    )

    assert second.reused is True
    assert second.snapshot == first
    assert (
        store.get_snapshot_v4_by_request_id(
            snapshot.request_ref.request_id,
            actor_id=snapshot.creator_provenance.actor_ref,
        )
        == first
    )
    assert (
        store.get_snapshot_v4_by_request_id(
            request_two.request_ref.request_id,
            actor_id=snapshot.creator_provenance.actor_ref,
        )
        == first
    )
    assert (
        store.get_snapshot_v4_by_request_id(
            request_two.request_ref.request_id,
            actor_id="other-actor",
        )
        is None
    )


def test_concurrent_cross_request_reuse_keeps_one_revision_and_both_links(tmp_path) -> None:
    store, sessions = _store(tmp_path)
    service = ReportVersionService(store)
    snapshot, *_ = _v4()
    request_two = _for_request(snapshot, "request-two")

    def persist(candidate: ReportSnapshotV4):
        return service.persist_generated(
            candidate,
            canonical_html=b"<html>canonical</html>",
            render_identity=RENDER,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = tuple(pool.map(persist, (snapshot, request_two)))

    assert {item.snapshot.to_ref() for item in results} == {results[0].snapshot.to_ref()}
    assert sorted(item.reused for item in results) == [False, True]
    with sessions() as session:
        assert session.query(ReportSnapshotV4Row).count() == 1
        assert session.query(ReportSnapshotV4RequestLinkRow).count() == 2
    for candidate in (snapshot, request_two):
        assert (
            store.get_snapshot_v4_by_request_id(
                candidate.request_ref.request_id,
                actor_id=candidate.request_ref.actor_id,
            )
            == results[0].snapshot
        )


@pytest.mark.parametrize(
    "change",
    (
        "kpi",
        "table",
        "narrative",
        "quality",
        "limitation",
        "data_as_of",
        "settings",
        "period_label",
        "source_report",
        "release",
    ),
)
def test_same_series_authoritative_change_creates_next_revision(tmp_path, change) -> None:
    store, _ = _store(tmp_path)
    service = ReportVersionService(store)
    snapshot, *_ = _v4()
    changed = _with_new_request(
        _authoritative_change(snapshot, change),
        f"request-same-series-{change}",
    )

    first = service.persist_generated(
        snapshot,
        canonical_html=b"<html>v1</html>",
        render_identity=RENDER,
    ).snapshot
    second = service.persist_generated(
        changed,
        canonical_html=b"<html>v2</html>",
        render_identity=RENDER,
    ).snapshot

    assert report_snapshot_v4_series_key(changed) == report_snapshot_v4_series_key(snapshot)
    assert report_snapshot_v4_idempotency_key(
        changed, RENDER
    ) != report_snapshot_v4_idempotency_key(snapshot, RENDER)
    assert second.report_snapshot_id == first.report_snapshot_id
    assert second.revision == 2
    assert second.supersedes == first.to_ref()


@pytest.mark.parametrize(
    "change",
    ("profile", "authorization_scope", "data_profile", "source_binding", "policy"),
)
def test_profile_or_authorization_scope_change_starts_an_isolated_series(
    tmp_path,
    change,
) -> None:
    store, _ = _store(tmp_path)
    service = ReportVersionService(store)
    snapshot, *_ = _v4()
    changed = _with_new_request(
        _authoritative_change(snapshot, change),
        f"request-isolated-series-{change}",
    )

    first = service.persist_generated(
        snapshot,
        canonical_html=b"<html>v1</html>",
        render_identity=RENDER,
    ).snapshot
    second = service.persist_generated(
        changed,
        canonical_html=b"<html>isolated</html>",
        render_identity=RENDER,
    ).snapshot

    assert report_snapshot_v4_series_key(changed) != report_snapshot_v4_series_key(snapshot)
    assert second.report_snapshot_id != first.report_snapshot_id
    assert second.revision == 1
    assert second.supersedes is None


def test_archive_is_reversible_external_metadata_and_owner_scoped(tmp_path) -> None:
    store, _ = _store(tmp_path)
    service = ReportVersionService(store)
    snapshot, *_ = _v4()
    stored = service.persist_generated(
        snapshot,
        canonical_html=b"<html>canonical</html>",
        render_identity=RENDER,
    ).snapshot
    original_hash = stored.content_hash

    service.set_archived(
        stored.report_snapshot_id,
        actor_id=stored.creator_provenance.actor_ref,
        archived=True,
        changed_at=stored.frozen_at + timedelta(minutes=1),
    )
    metadata = store.get_snapshot_metadata(stored.report_snapshot_id)
    assert metadata is not None and metadata.is_archived is True
    assert store.get_snapshot(stored.report_snapshot_id).content_hash == original_hash
    assert store.get_snapshot_v4(stored.report_snapshot_id, actor_id="other-tenant") is None
    with pytest.raises(KeyError):
        service.set_archived(
            stored.report_snapshot_id,
            actor_id="other-tenant",
            archived=False,
            changed_at=stored.frozen_at + timedelta(minutes=2),
        )

    service.set_archived(
        stored.report_snapshot_id,
        actor_id=stored.creator_provenance.actor_ref,
        archived=False,
        changed_at=stored.frozen_at + timedelta(minutes=3),
    )
    restored = store.get_snapshot_metadata(stored.report_snapshot_id)
    assert restored is not None and restored.is_archived is False
    assert store.get_snapshot(stored.report_snapshot_id).content_hash == original_hash


def test_every_v4_read_revalidates_payload_and_html_hash(tmp_path) -> None:
    store, sessions = _store(tmp_path)
    snapshot, *_ = _v4()
    stored = (
        ReportVersionService(store)
        .persist_generated(
            snapshot,
            canonical_html=b"<html>canonical</html>",
            render_identity=RENDER,
        )
        .snapshot
    )
    with sessions.begin() as session:
        row = session.get(ReportSnapshotV4Row, (stored.report_snapshot_id, stored.revision))
        row.canonical_html = b"<html>tampered</html>"

    with pytest.raises(ReportSnapshotIntegrityError):
        store.get_snapshot_v4(stored.report_snapshot_id)

    with sessions.begin() as session:
        row = session.get(ReportSnapshotV4Row, (stored.report_snapshot_id, stored.revision))
        row.canonical_html = b"<html>canonical</html>"
        row.snapshot_payload_json = {
            **row.snapshot_payload_json,
            "report_family": "logistics_standard_v1",
        }

    with pytest.raises(ReportSnapshotIntegrityError):
        store.get_snapshot_v4(stored.report_snapshot_id)


def _store(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'report-v4.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    return SqliteReportStore(sessions), sessions


def _for_request(snapshot: ReportSnapshotV4, request_id: str) -> ReportSnapshotV4:
    payload = snapshot.model_dump(
        mode="json",
        exclude={"schema_version", "content_hash", "report_snapshot_id"},
        round_trip=True,
    )
    payload["report_snapshot_id"] = f"report:{request_id}"
    payload["request_ref"].update(
        {
            "request_id": request_id,
            "trace_id": request_id,
            "agent_run_id": f"agent-run:{request_id}",
            "query_envelope_hash": "1" * 64,
            "context_packet_id": f"context:{request_id}",
        }
    )
    payload["creator_provenance"]["authorization_ref"].update(
        {"grant_id": f"grant:{request_id}", "grant_hash": "2" * 64}
    )
    for field in (
        "analysis_output_refs",
        "verified_analysis_snapshot_refs",
        "citation_catalog_refs",
        "delivery_plan_refs",
    ):
        payload[field] = [
            {
                **item,
                "artifact_id": f"{item['artifact_id']}:{request_id}",
                "artifact_hash": "3" * 64,
            }
            for item in payload[field]
        ]
    presentation = payload["presentation_snapshot"]
    citation_map = {
        value: f"citation:{request_id}:{index}"
        for index, value in enumerate(presentation["citation_ids"], start=1)
    }
    presentation["citation_ids"] = list(citation_map.values())
    for index, narrative in enumerate(presentation["narratives"], start=1):
        narrative.update(
            {
                "narrative_id": f"narrative:{request_id}:{index}",
                "claim_text_hash": "4" * 64,
                "claim_ids": [f"claim:{request_id}:{index}"],
                "citation_ids": [citation_map[value] for value in narrative["citation_ids"]],
                "evidence_ids": [
                    f"evidence:{request_id}:{item_index}"
                    for item_index, _value in enumerate(
                        narrative["evidence_ids"],
                        start=1,
                    )
                ],
                "data_view_ids": [
                    f"view:{request_id}:{item_index}"
                    for item_index, _value in enumerate(
                        narrative["data_view_ids"],
                        start=1,
                    )
                ],
            }
        )
    for index, table in enumerate(presentation["tables"], start=1):
        table["table_id"] = f"table:{request_id}:{index}"
    return ReportSnapshotV4.freeze(**payload)


def _with_new_request(snapshot: ReportSnapshotV4, request_id: str) -> ReportSnapshotV4:
    payload = snapshot.model_dump(
        mode="json",
        exclude={"schema_version", "content_hash"},
        round_trip=True,
    )
    payload["request_ref"].update(
        {
            "request_id": request_id,
            "trace_id": request_id,
            "agent_run_id": f"agent-run:{request_id}",
            "query_envelope_hash": canonical_sha256((request_id, "query-envelope")),
            "context_packet_id": f"context:{request_id}",
        }
    )
    return ReportSnapshotV4.freeze(**payload)


def _authoritative_change(snapshot: ReportSnapshotV4, change: str) -> ReportSnapshotV4:
    payload = snapshot.model_dump(
        mode="json",
        exclude={"schema_version", "content_hash"},
        round_trip=True,
    )
    if change == "kpi":
        payload["presentation_snapshot"]["kpis"][0]["display_value"] = "999"
    elif change == "table":
        payload["presentation_snapshot"]["tables"][0]["rows"][0][0] = "changed"
    elif change == "narrative":
        payload["presentation_snapshot"]["narratives"][0]["body"] += " changed"
    elif change == "quality":
        payload["quality"] = "complete"
    elif change == "limitation":
        payload["limitations"][0]["message"] += " changed"
    elif change == "data_as_of":
        payload["data_as_of"] = snapshot.data_as_of + timedelta(days=1)
    elif change == "settings":
        payload["effective_settings"]["currency"] = "USD"
    elif change == "period_label":
        payload["reporting_period"]["period_label"] = "June 2022"
    elif change == "source_report":
        payload["source_report_snapshot_refs"] = [
            VersionedArtifactRefV1(
                artifact_id="source-report:changed",
                artifact_schema_version="report-snapshot.v4",
                revision=1,
                artifact_hash="7" * 64,
            ).model_dump(mode="json")
        ]
    elif change == "release":
        payload["runtime_ref"] = RuntimeLineageRefV1.build(
            release_id="release-changed",
            runtime_data_profile_refs=snapshot.runtime_ref.runtime_data_profile_refs,
            capability_registry_version=snapshot.runtime_ref.capability_registry_version,
            source_binding_versions=snapshot.runtime_ref.source_binding_versions,
            policy_snapshot_version=snapshot.runtime_ref.policy_snapshot_version,
        ).model_dump(mode="json")
    elif change == "profile":
        payload["report_profile_ref"]["artifact_hash"] = "5" * 64
    elif change == "authorization_scope":
        payload["creator_provenance"]["authorization_ref"]["authorization_revision"] += 1
    elif change == "data_profile":
        profile = snapshot.runtime_ref.runtime_data_profile_refs[0].model_copy(
            update={"artifact_hash": "6" * 64}
        )
        runtime = RuntimeLineageRefV1.build(
            release_id=snapshot.runtime_ref.release_id,
            runtime_data_profile_refs=(profile,),
            capability_registry_version=snapshot.runtime_ref.capability_registry_version,
            source_binding_versions=snapshot.runtime_ref.source_binding_versions,
            policy_snapshot_version=snapshot.runtime_ref.policy_snapshot_version,
        )
        payload["runtime_ref"] = runtime.model_dump(mode="json")
        payload["data_profile_refs"] = [profile.model_dump(mode="json")]
    elif change == "source_binding":
        runtime = RuntimeLineageRefV1.build(
            release_id=snapshot.runtime_ref.release_id,
            runtime_data_profile_refs=snapshot.runtime_ref.runtime_data_profile_refs,
            capability_registry_version=snapshot.runtime_ref.capability_registry_version,
            source_binding_versions=("source-binding-changed",),
            policy_snapshot_version=snapshot.runtime_ref.policy_snapshot_version,
        )
        payload["runtime_ref"] = runtime.model_dump(mode="json")
        payload["source_binding_versions"] = ["source-binding-changed"]
    elif change == "policy":
        runtime = RuntimeLineageRefV1.build(
            release_id=snapshot.runtime_ref.release_id,
            runtime_data_profile_refs=snapshot.runtime_ref.runtime_data_profile_refs,
            capability_registry_version=snapshot.runtime_ref.capability_registry_version,
            source_binding_versions=snapshot.runtime_ref.source_binding_versions,
            policy_snapshot_version="policy-snapshot-changed",
        )
        payload["runtime_ref"] = runtime.model_dump(mode="json")
    else:
        raise AssertionError(change)
    return ReportSnapshotV4.freeze(**payload)
