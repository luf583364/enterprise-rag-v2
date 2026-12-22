"""SQLite retention inspection and durable GC-candidate audit marking."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import func, or_, select

from app.application.knowledge_base.knowledge_base_retention_service import (
    KNOWLEDGE_BASE_RETENTION_PERIOD,
    KnowledgeBaseGcArtifactTargetV1,
    KnowledgeBaseGcAuthorizationV1,
    KnowledgeBaseGcPlanV1,
    KnowledgeBaseRetentionDeadlineV1,
    KnowledgeBaseRetentionError,
)
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    KnowledgeBaseContentVersion,
)
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    ProfileIndexMember,
    validate_release_bindings,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    DocumentRevisionRow,
    EvidenceRow,
    IndexVersionRow,
    KnowledgeBaseActivationEventRow,
    KnowledgeBaseChangeJobRow,
    KnowledgeBaseContentManifestItemRow,
    KnowledgeBaseContentVersionRow,
    KnowledgeBaseProfileIndexVersionRow,
    KnowledgeBaseProfileIndexMemberRow,
    KnowledgeBaseProfileVersionRow,
    KnowledgeBaseReleaseRow,
    KnowledgeBaseRow,
    KnowledgeBaseTableFactIndexVersionRow,
    OutboxRow,
    PrivateServerCitationCatalogRow,
)

_DOCUMENT_INDEX_SCHEMA = "knowledge-base-document-index-version.v1"
_OPEN_JOB_STATUSES = ("queued", "running")


class SqliteKnowledgeBaseRetentionStore:
    """Revalidate every candidate in one transaction before recording intent.

    This adapter never deletes immutable lineage or external artifacts. It
    authorizes exact targets and records the collector's sanitized v1
    acknowledgement. It never records a physical deletion as completed.
    """

    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def inspect(
        self,
        *,
        kb_id: str,
        release_id: str,
        now: datetime,
        request_retention_window: timedelta,
    ) -> KnowledgeBaseGcPlanV1:
        with self._sessions() as session:
            session.connection().exec_driver_sql("BEGIN")
            try:
                plan = self.inspect_locked(
                    session,
                    kb_id=kb_id,
                    release_id=release_id,
                    now=now,
                    request_retention_window=request_retention_window,
                )
            finally:
                session.rollback()
            return plan

    def authorize_collection(
        self,
        *,
        kb_id: str,
        release_id: str,
        expected_plan_hash: str,
        actor_id: str,
        reason: str,
        now: datetime,
        request_retention_window: timedelta,
        collector_available: bool,
    ) -> KnowledgeBaseGcAuthorizationV1:
        reason_hash = canonical_sha256({"reason": reason})
        with self._sessions() as session:
            try:
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
                plan = self.inspect_locked(
                    session,
                    kb_id=kb_id,
                    release_id=release_id,
                    now=now,
                    request_retention_window=request_retention_window,
                )
                if plan.plan_hash != expected_plan_hash:
                    self._append_audit(
                        session,
                        plan=plan,
                        expected_plan_hash=expected_plan_hash,
                        actor_id=actor_id,
                        reason_hash=reason_hash,
                        now=now,
                        outcome="denied",
                        reason_code="KNOWLEDGE_BASE_GC_PLAN_CONFLICT",
                    )
                    session.commit()
                    return _authorization("refused", plan)
                if not plan.eligible:
                    self._append_audit(
                        session,
                        plan=plan,
                        expected_plan_hash=expected_plan_hash,
                        actor_id=actor_id,
                        reason_hash=reason_hash,
                        now=now,
                        outcome="denied",
                        reason_code="KNOWLEDGE_BASE_GC_NOT_ELIGIBLE",
                    )
                    session.commit()
                    return _authorization("refused", plan)
                if not collector_available:
                    self._append_audit(
                        session,
                        plan=plan,
                        expected_plan_hash=expected_plan_hash,
                        actor_id=actor_id,
                        reason_hash=reason_hash,
                        now=now,
                        outcome="denied",
                        reason_code="KNOWLEDGE_BASE_GC_COLLECTOR_UNAVAILABLE",
                    )
                    session.commit()
                    return _authorization("refused", plan)

                acknowledged = session.scalar(
                    select(OutboxRow).where(
                        OutboxRow.kind == "release_op",
                        func.json_extract(OutboxRow.payload_json, "$.query_id")
                        == "knowledge_base_gc",
                        func.json_extract(OutboxRow.payload_json, "$.source_version")
                        == expected_plan_hash,
                        func.json_extract(OutboxRow.payload_json, "$.outcome") == "ok",
                        func.json_extract(OutboxRow.payload_json, "$.reason")
                        == "KNOWLEDGE_BASE_GC_COLLECTOR_ACKNOWLEDGED_NO_DELETE",
                    )
                )
                if acknowledged is not None:
                    payload = acknowledged.payload_json
                    if (
                        payload.get("actor_id") == actor_id
                        and payload.get("reason_hash") == reason_hash
                        and payload.get("release_id") == release_id
                    ):
                        session.rollback()
                        return _authorization("already_acknowledged", plan)
                    self._append_audit(
                        session,
                        plan=plan,
                        expected_plan_hash=expected_plan_hash,
                        actor_id=actor_id,
                        reason_hash=reason_hash,
                        now=now,
                        outcome="denied",
                        reason_code="KNOWLEDGE_BASE_GC_IDEMPOTENCY_CONFLICT",
                    )
                    session.commit()
                    return _authorization("refused", plan)

                authorized = session.scalar(
                    select(OutboxRow).where(
                        OutboxRow.kind == "release_op",
                        func.json_extract(OutboxRow.payload_json, "$.query_id")
                        == "knowledge_base_gc",
                        func.json_extract(OutboxRow.payload_json, "$.source_version")
                        == expected_plan_hash,
                        func.json_extract(OutboxRow.payload_json, "$.reason")
                        == "KNOWLEDGE_BASE_GC_COLLECTION_AUTHORIZED",
                    )
                )
                if authorized is not None:
                    payload = authorized.payload_json
                    if (
                        payload.get("actor_id") == actor_id
                        and payload.get("reason_hash") == reason_hash
                        and payload.get("release_id") == release_id
                    ):
                        session.rollback()
                        return _authorization("authorized", plan)
                    self._append_audit(
                        session,
                        plan=plan,
                        expected_plan_hash=expected_plan_hash,
                        actor_id=actor_id,
                        reason_hash=reason_hash,
                        now=now,
                        outcome="denied",
                        reason_code="KNOWLEDGE_BASE_GC_IDEMPOTENCY_CONFLICT",
                    )
                    session.commit()
                    return _authorization("refused", plan)

                self._append_audit(
                    session,
                    plan=plan,
                    expected_plan_hash=expected_plan_hash,
                    actor_id=actor_id,
                    reason_hash=reason_hash,
                    now=now,
                    outcome="ok",
                    reason_code="KNOWLEDGE_BASE_GC_COLLECTION_AUTHORIZED",
                )
                session.commit()
                return _authorization("authorized", plan)
            except Exception:
                session.rollback()
                raise

    def record_collection_outcome(
        self,
        *,
        plan: KnowledgeBaseGcPlanV1,
        expected_plan_hash: str,
        actor_id: str,
        reason: str,
        now: datetime,
        succeeded: bool,
        failure_code: str | None,
    ) -> None:
        if plan.plan_hash != expected_plan_hash:
            raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_PLAN_CONFLICT")
        if succeeded and failure_code is not None:
            raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_OUTCOME_INVALID")
        if not succeeded and failure_code != "KNOWLEDGE_BASE_GC_COLLECTOR_FAILED":
            raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_OUTCOME_INVALID")
        reason_hash = canonical_sha256({"reason": reason})
        with self._sessions() as session:
            try:
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
                if succeeded and session.scalar(
                    select(func.count())
                    .select_from(OutboxRow)
                    .where(
                        OutboxRow.kind == "release_op",
                        func.json_extract(OutboxRow.payload_json, "$.query_id")
                        == "knowledge_base_gc",
                        func.json_extract(OutboxRow.payload_json, "$.source_version")
                        == expected_plan_hash,
                        func.json_extract(OutboxRow.payload_json, "$.reason")
                        == "KNOWLEDGE_BASE_GC_COLLECTOR_ACKNOWLEDGED_NO_DELETE",
                    )
                ):
                    session.rollback()
                    return
                self._append_audit(
                    session,
                    plan=plan,
                    expected_plan_hash=expected_plan_hash,
                    actor_id=actor_id,
                    reason_hash=reason_hash,
                    now=now,
                    outcome="ok" if succeeded else "error",
                    reason_code=(
                        "KNOWLEDGE_BASE_GC_COLLECTOR_ACKNOWLEDGED_NO_DELETE"
                        if succeeded
                        else failure_code
                    ),
                )
                session.commit()
            except Exception:
                session.rollback()
                raise

    def inspect_locked(
        self,
        session: object,
        *,
        kb_id: str,
        release_id: str,
        now: datetime,
        request_retention_window: timedelta,
    ) -> KnowledgeBaseGcPlanV1:
        kb = session.get(KnowledgeBaseRow, kb_id)
        release = session.get(KnowledgeBaseReleaseRow, (kb_id, release_id))
        if kb is None or release is None:
            raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_RELEASE_NOT_FOUND")
        content = session.get(
            KnowledgeBaseContentVersionRow,
            (kb_id, release.content_version_id),
        )
        document_index = session.scalar(
            select(IndexVersionRow).where(
                IndexVersionRow.kb_id == kb_id,
                IndexVersionRow.index_id == release.document_index_version_id,
            )
        )
        table_index = session.get(
            KnowledgeBaseTableFactIndexVersionRow,
            (kb_id, release.table_fact_index_version_id),
        )
        profile = session.get(
            KnowledgeBaseProfileVersionRow,
            (kb_id, release.profile_version_id),
        )
        profile_index = session.get(
            KnowledgeBaseProfileIndexVersionRow,
            release.profile_index_version_id,
        )
        if any(
            item is None for item in (content, document_index, table_index, profile, profile_index)
        ):
            raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_LINEAGE_INCOMPLETE")
        if (
            document_index.schema_version != _DOCUMENT_INDEX_SCHEMA
            or document_index.kb_id != kb_id
            or len(release.manifest_hash) != 64
            or document_index.artifact_hash is None
            or table_index.artifact_hash is None
        ):
            raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_LINEAGE_INVALID")

        manifest_items = session.scalars(
            select(KnowledgeBaseContentManifestItemRow)
            .where(
                KnowledgeBaseContentManifestItemRow.kb_id == kb_id,
                KnowledgeBaseContentManifestItemRow.content_version_id
                == release.content_version_id,
            )
            .order_by(KnowledgeBaseContentManifestItemRow.ordinal)
        ).all()
        profile_members = session.scalars(
            select(KnowledgeBaseProfileIndexMemberRow)
            .where(
                KnowledgeBaseProfileIndexMemberRow.profile_index_version_id
                == release.profile_index_version_id
            )
            .order_by(KnowledgeBaseProfileIndexMemberRow.ordinal)
        ).all()
        revisions = []
        for item in manifest_items:
            revision = session.get(DocumentRevisionRow, (kb_id, item.revision_id))
            if revision is None or (
                revision.document_id != item.document_id
                or revision.revision_number != item.revision_number
                or revision.content_hash != item.content_hash
            ):
                raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_LINEAGE_INCOMPLETE")
            revisions.append(revision)
        _validate_release_binding_rows(
            release=release,
            content=content,
            manifest_items=manifest_items,
            document_index=document_index,
            table_index=table_index,
            profile=profile,
            profile_index=profile_index,
            profile_members=profile_members,
        )

        deadlines = [
            _deadline("release", release.release_id, release.ready_at, release.retain_until),
            _deadline(
                "content_version",
                content.content_version_id,
                content.created_at,
                content.retain_until,
            ),
            _deadline(
                "document_index",
                document_index.index_id,
                document_index.ready_at,
                document_index.retain_until,
            ),
            _deadline(
                "table_fact_index",
                table_index.table_fact_index_version_id,
                table_index.ready_at,
                table_index.retain_until,
            ),
            _deadline(
                "profile_version",
                profile.profile_version_id,
                profile.approved_at,
                profile.retain_until,
            ),
            _deadline(
                "profile_index",
                profile_index.profile_index_version_id,
                profile_index.ready_at,
                profile_index.retain_until,
            ),
        ]
        deadlines.extend(
            _deadline(
                "document_revision",
                revision.revision_id,
                revision.created_at,
                revision.retain_until,
            )
            for revision in revisions
        )
        ordered_deadlines = tuple(
            sorted(deadlines, key=lambda item: (item.resource_kind, item.resource_id))
        )
        targets = tuple(
            sorted(
                (
                    KnowledgeBaseGcArtifactTargetV1(
                        resource_kind="document_index",
                        resource_id=document_index.index_id,
                        artifact_hash=document_index.artifact_hash,
                    ),
                    KnowledgeBaseGcArtifactTargetV1(
                        resource_kind="table_fact_index",
                        resource_id=table_index.table_fact_index_version_id,
                        artifact_hash=table_index.artifact_hash,
                    ),
                ),
                key=lambda item: (item.resource_kind, item.resource_id),
            )
        )

        blockers: set[str] = set()
        if kb.active_release_id == release_id:
            blockers.add("ACTIVE_RELEASE")
        if any(
            item.status != "ready"
            for item in (release, content, document_index, table_index, profile_index)
        ):
            blockers.add("LINEAGE_NOT_READY")
        if any(
            item.retain_until < item.baseline_at + KNOWLEDGE_BASE_RETENTION_PERIOD
            for item in ordered_deadlines
        ):
            blockers.add("RETENTION_POLICY_INVALID")
        if any(item.retain_until > now for item in ordered_deadlines):
            blockers.add("RETENTION_NOT_EXPIRED")
        lifecycle_anchor = max(item.baseline_at for item in ordered_deadlines)
        if lifecycle_anchor + request_retention_window > now:
            blockers.add("REQUEST_RETENTION_WINDOW_OPEN")
        if session.scalar(
            select(func.count())
            .select_from(KnowledgeBaseChangeJobRow)
            .where(
                KnowledgeBaseChangeJobRow.kb_id == kb_id,
                KnowledgeBaseChangeJobRow.status.in_(_OPEN_JOB_STATUSES),
            )
        ):
            blockers.add("UNFINISHED_CHANGE_JOB")
        if session.scalar(
            select(func.count())
            .select_from(KnowledgeBaseReleaseRow)
            .where(
                KnowledgeBaseReleaseRow.kb_id == kb_id,
                KnowledgeBaseReleaseRow.release_id != release_id,
                or_(
                    KnowledgeBaseReleaseRow.content_version_id == release.content_version_id,
                    KnowledgeBaseReleaseRow.document_index_version_id
                    == release.document_index_version_id,
                    KnowledgeBaseReleaseRow.table_fact_index_version_id
                    == release.table_fact_index_version_id,
                    KnowledgeBaseReleaseRow.profile_version_id == release.profile_version_id,
                ),
            )
        ):
            blockers.add("RELEASE_ARTIFACT_SHARED")
        if session.scalar(
            select(func.count())
            .select_from(KnowledgeBaseActivationEventRow)
            .where(
                KnowledgeBaseActivationEventRow.kb_id == kb_id,
                or_(
                    KnowledgeBaseActivationEventRow.release_id == release_id,
                    KnowledgeBaseActivationEventRow.previous_release_id == release_id,
                ),
            )
        ):
            blockers.add("ACTIVATION_REFERENCE")
        if session.scalar(
            select(func.count())
            .select_from(EvidenceRow)
            .where(
                EvidenceRow.kb_id == kb_id,
                EvidenceRow.release_id == release_id,
            )
        ):
            blockers.add("EVIDENCE_REFERENCE")
        if citation_reference_exists(session, kb_id=kb_id, release_id=release_id):
            blockers.add("CITATION_REFERENCE")

        return KnowledgeBaseGcPlanV1(
            kb_id=kb_id,
            release_id=release_id,
            release_manifest_hash=release.manifest_hash,
            observed_at=now,
            request_retention_window_seconds=int(request_retention_window.total_seconds()),
            retention_deadlines=ordered_deadlines,
            artifact_targets=targets,
            blocker_codes=tuple(sorted(blockers)),
        )

    @staticmethod
    def _append_audit(
        session: object,
        *,
        plan: KnowledgeBaseGcPlanV1,
        expected_plan_hash: str,
        actor_id: str,
        reason_hash: str,
        now: datetime,
        outcome: Literal["ok", "denied", "error"],
        reason_code: str,
    ) -> None:
        # The raw operator reason, paths, backend refs, content, and exceptions
        # are deliberately excluded. Extra safe fields remain durable even
        # though the current AuditRecord sink consumes only its public subset.
        session.add(
            OutboxRow(
                kind="release_op",
                payload_json={
                    "request_id": "kb-gc-" + expected_plan_hash[:24],
                    "workspace_trace_id": None,
                    "ts": now.isoformat(),
                    "db_slot": "knowledge_base_control_plane",
                    "query_id": "knowledge_base_gc",
                    "release_id": plan.release_id,
                    "source_version": expected_plan_hash,
                    "query_type": "release_op",
                    "slot_keys": [
                        "actor_id",
                        "kb_id",
                        "plan_hash",
                        "reason_hash",
                        "release_id",
                    ],
                    "row_count": 0,
                    "outcome": outcome,
                    "reason": reason_code,
                    "latency_ms": 0,
                    "schema_version": 1,
                    "actor_id": actor_id,
                    "kb_id": plan.kb_id,
                    "reason_hash": reason_hash,
                    "target_count": len(plan.artifact_targets),
                    "physical_deletion_performed": False,
                },
                created_at=now.isoformat(),
                attempts=0,
            )
        )


def _validate_release_binding_rows(
    *,
    release: object,
    content: object,
    manifest_items: list[object],
    document_index: object,
    table_index: object,
    profile: object,
    profile_index: object,
    profile_members: list[object],
) -> None:
    """Rehydrate the authoritative contracts and reuse their binding gate.

    A restored SQLite file is not trusted merely because its foreign keys are
    satisfiable. The canonical manifest, ordinals, immutable hashes, and exact
    release references are all revalidated before a candidate can be planned.
    """

    try:
        if tuple(item.ordinal for item in manifest_items) != tuple(range(len(manifest_items))):
            raise ValueError("content manifest ordinals must be contiguous")
        if tuple(item.ordinal for item in profile_members) != tuple(range(len(profile_members))):
            raise ValueError("profile index member ordinals must be contiguous")

        content_contract = KnowledgeBaseContentVersion(
            schema_version=content.schema_version,
            content_version_id=content.content_version_id,
            kb_id=content.kb_id,
            version=content.version,
            status=content.status,
            manifest=tuple(
                ContentVersionManifestItem(
                    document_id=item.document_id,
                    revision_id=item.revision_id,
                    revision_number=item.revision_number,
                    content_hash=item.content_hash,
                    display_name=item.display_name,
                    enabled=item.enabled,
                )
                for item in manifest_items
            ),
            created_at=_aware_datetime(content.created_at),
            retain_until=_aware_datetime(content.retain_until),
            failure_code=content.failure_code,
        )
        if content_contract.manifest_hash != content.manifest_hash:
            raise ValueError("stored content manifest hash does not match canonical manifest")

        document_index_contract = KnowledgeBaseDocumentIndexVersion(
            schema_version=document_index.schema_version,
            document_index_version_id=document_index.index_id,
            kb_id=document_index.kb_id,
            content_version_id=document_index.content_version_id,
            version=document_index.version,
            status=document_index.status,
            content_manifest_hash=document_index.content_manifest_hash,
            artifact_hash=document_index.artifact_hash,
            embedding_fingerprint=document_index.embedding_fingerprint,
            chunk_count=document_index.chunk_count,
            created_at=_aware_datetime(document_index.created_at),
            ready_at=(
                _aware_datetime(document_index.ready_at)
                if document_index.ready_at is not None
                else None
            ),
            retain_until=_aware_datetime(document_index.retain_until),
            failure_code=document_index.failure_code,
        )
        table_index_contract = KnowledgeBaseTableFactIndexVersion(
            schema_version=table_index.schema_version,
            table_fact_index_version_id=table_index.table_fact_index_version_id,
            kb_id=table_index.kb_id,
            content_version_id=table_index.content_version_id,
            version=table_index.version,
            status=table_index.status,
            content_manifest_hash=table_index.content_manifest_hash,
            artifact_hash=table_index.artifact_hash,
            fact_count=table_index.fact_count,
            created_at=_aware_datetime(table_index.created_at),
            ready_at=(
                _aware_datetime(table_index.ready_at) if table_index.ready_at is not None else None
            ),
            retain_until=_aware_datetime(table_index.retain_until),
            failure_code=table_index.failure_code,
        )
        profile_contract = KnowledgeBaseProfileVersion(
            schema_version=profile.schema_version,
            profile_version_id=profile.profile_version_id,
            kb_id=profile.kb_id,
            version=profile.version,
            name=profile.name,
            description=profile.description,
            routing_terms=tuple(profile.routing_terms_json),
            business_domains=tuple(profile.business_domains_json),
            entity_types=tuple(profile.entity_types_json),
            approved_by=profile.approved_by,
            approved_at=_aware_datetime(profile.approved_at),
            retain_until=_aware_datetime(profile.retain_until),
        )
        profile_index_contract = KnowledgeBaseProfileIndexVersion(
            schema_version=profile_index.schema_version,
            profile_index_version_id=profile_index.profile_index_version_id,
            version=profile_index.version,
            status=profile_index.status,
            members=tuple(
                ProfileIndexMember(
                    kb_id=item.kb_id,
                    profile_version_id=item.profile_version_id,
                )
                for item in profile_members
            ),
            artifact_hash=profile_index.artifact_hash,
            embedding_fingerprint=profile_index.embedding_fingerprint,
            created_at=_aware_datetime(profile_index.created_at),
            ready_at=(
                _aware_datetime(profile_index.ready_at)
                if profile_index.ready_at is not None
                else None
            ),
            retain_until=_aware_datetime(profile_index.retain_until),
            failure_code=profile_index.failure_code,
        )
        release_contract = KnowledgeBaseRelease(
            schema_version=release.schema_version,
            release_id=release.release_id,
            kb_id=release.kb_id,
            release_number=release.release_number,
            status=release.status,
            content_version_id=release.content_version_id,
            document_index_version_id=release.document_index_version_id,
            table_fact_index_version_id=release.table_fact_index_version_id,
            profile_version_id=release.profile_version_id,
            profile_index_version_id=release.profile_index_version_id,
            created_at=_aware_datetime(release.created_at),
            ready_at=(_aware_datetime(release.ready_at) if release.ready_at is not None else None),
            retain_until=_aware_datetime(release.retain_until),
            failure_code=release.failure_code,
        )
        if release_contract.manifest_hash != release.manifest_hash:
            raise ValueError("stored release manifest hash does not match canonical release")
        validate_release_bindings(
            release=release_contract,
            content_version=content_contract,
            document_index_version=document_index_contract,
            table_fact_index_version=table_index_contract,
            profile_version=profile_contract,
            profile_index_version=profile_index_contract,
        )
    except KnowledgeBaseRetentionError:
        raise
    except (AttributeError, TypeError, ValueError) as exc:
        raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_RELEASE_BINDING_INVALID") from exc


def _deadline(
    resource_kind: str,
    resource_id: str,
    baseline_at: object,
    retain_until: object,
) -> KnowledgeBaseRetentionDeadlineV1:
    if baseline_at is None:
        raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_LINEAGE_NOT_READY")
    return KnowledgeBaseRetentionDeadlineV1(
        resource_kind=resource_kind,
        resource_id=resource_id,
        baseline_at=_aware_datetime(baseline_at),
        retain_until=_aware_datetime(retain_until),
    )


def _aware_datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_RETENTION_METADATA_INVALID")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_RETENTION_METADATA_INVALID") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_RETENTION_METADATA_INVALID")
    return parsed


def citation_reference_exists(
    session: object, *, kb_id: str, release_id: str | None = None
) -> bool:
    rows = session.scalars(select(PrivateServerCitationCatalogRow)).all()
    for row in rows:
        payload = row.payload_json
        lineages = payload.get("lineages") if isinstance(payload, dict) else None
        if not isinstance(lineages, list):
            raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_CITATION_LINEAGE_INVALID")
        for item in lineages:
            if not isinstance(item, dict):
                raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_CITATION_LINEAGE_INVALID")
            lineage = item.get("knowledge_base_lineage")
            if lineage is None:
                continue
            if not isinstance(lineage, dict):
                raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_CITATION_LINEAGE_INVALID")
            lineage_kb_id = lineage.get("kb_id")
            lineage_release_id = lineage.get("kb_release_id")
            if not isinstance(lineage_kb_id, str) or not isinstance(lineage_release_id, str):
                raise KnowledgeBaseRetentionError("KNOWLEDGE_BASE_GC_CITATION_LINEAGE_INVALID")
            if lineage_kb_id == kb_id and (release_id is None or lineage_release_id == release_id):
                return True
    return False


def _authorization(
    outcome: Literal["authorized", "already_acknowledged", "refused"],
    plan: KnowledgeBaseGcPlanV1,
) -> KnowledgeBaseGcAuthorizationV1:
    return KnowledgeBaseGcAuthorizationV1(
        outcome=outcome,
        plan=plan,
        audit_recorded=True,
    )
