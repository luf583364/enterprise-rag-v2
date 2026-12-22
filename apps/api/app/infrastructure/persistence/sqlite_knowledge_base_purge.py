"""Locked, retryable physical cleanup of one archived SQLite knowledge base."""

from __future__ import annotations

import hashlib
import json
import stat
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, inspect, select, text
from sqlalchemy.orm import Session

from app.application.knowledge_base.knowledge_base_retention_service import (
    DEFAULT_REQUEST_RETENTION_WINDOW,
    KNOWLEDGE_BASE_RETENTION_PERIOD,
)
from app.domain.observability.models import AuditRecord
from app.infrastructure.persistence import tables as t
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.sqlite_knowledge_base_retention_store import (
    SqliteKnowledgeBaseRetentionStore,
    citation_reference_exists,
)
from app.infrastructure.storage.file_store import FileStore

# Child records precede their parents. Audit, grants and registry rows never cascade.
_OWNED = (
    t.KnowledgeBaseChangeJobRow,
    t.KnowledgeBaseReleaseRow,
    t.KnowledgeBaseProfileIndexMemberRow,
    t.KnowledgeBaseProfileDraftRow,
    t.KnowledgeBaseProfileVersionRow,
    t.IndexVersionRow,
    t.KnowledgeBaseTableFactIndexVersionRow,
    t.KnowledgeBaseContentManifestItemRow,
    t.KnowledgeBaseContentVersionRow,
    t.DocumentRevisionRow,
    t.KnowledgeBaseDocumentRow,
    t.VectorRecordRow,
    t.TableFactRow,
    t.IngestionJobRow,
)


class PurgeBlocked(ValueError):
    """Only fixed, display-safe reasons may be returned to the administrator."""


def _stamp(path: Path) -> str | None:
    if any(
        parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction())
        for parent in path.parents
    ):
        raise PurgeBlocked("文件路径存在链接，无法安全清理。")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise PurgeBlocked("文件存在共享链接或异常，无法安全清理。")
    return hashlib.sha256(
        f"{path}:{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}".encode()
    ).hexdigest()


def _check_references(session: Session, kb_id: str) -> None:
    for model in (t.KnowledgeBaseActivationEventRow, t.ReleaseBusinessDateReviewRow, t.EvidenceRow):
        if session.scalar(select(model.kb_id).where(model.kb_id == kb_id).limit(1)):
            raise PurgeBlocked("仍有关联的发布、审核或证据记录，不能彻底删除。")
    grant = t.KnowledgeBaseAccessGrantRow
    if session.scalar(
        select(grant.grant_id)
        .where(grant.knowledge_base_id == kb_id, grant.status != "REVOKED")
        .limit(1)
    ) or session.scalar(
        select(t.UserPreferenceRow.default_kb_id)
        .where(t.UserPreferenceRow.default_kb_id == kb_id)
        .limit(1)
    ):
        raise PurgeBlocked("仍有访问授权或默认设置，请先恢复知识库并解除关联。")
    if citation_reference_exists(session, kb_id=kb_id) or session.scalar(
        text("""
        SELECT 1 FROM chat_messages AS m, json_tree(m.citations_json) AS c
        WHERE c.key IN ('kb_id','knowledge_base_id') AND c.value = :kb
        UNION ALL
        SELECT 1 FROM evidence_packs AS e, json_tree(e.items_json) AS item
        WHERE item.key IN ('kb_id','knowledge_base_id') AND item.value = :kb LIMIT 1
    """),
        {"kb": kb_id},
    ):
        raise PurgeBlocked("历史会话仍在引用此知识库。")
    _check_pending_jobs(session, kb_id)


def _check_pending_jobs(session: Session, kb_id: str) -> None:
    if session.scalar(
        select(t.KnowledgeBaseChangeJobRow.kb_id)
        .where(
            t.KnowledgeBaseChangeJobRow.kb_id == kb_id,
            t.KnowledgeBaseChangeJobRow.status.in_(("queued", "running")),
        )
        .limit(1)
    ) or session.scalar(
        select(t.IngestionJobRow.kb_id)
        .where(
            t.IngestionJobRow.kb_id == kb_id,
            t.IngestionJobRow.status.not_in(("ready", "failed", "needs_ocr")),
        )
        .limit(1)
    ):
        raise PurgeBlocked("仍有未完成的文件任务。")


def _check_deadline(row: object, now: datetime) -> None:
    if isinstance(row, t.IndexVersionRow) and row.schema_version == "legacy-index-version.v0":
        return
    if getattr(row, "status", None) == "building":
        raise PurgeBlocked("仍有版本正在构建。")
    start = (
        getattr(row, "ready_at", None)
        or getattr(row, "created_at", None)
        or getattr(row, "approved_at", None)
    )
    baseline = datetime.fromisoformat(start)
    deadline = datetime.fromisoformat(row.retain_until)
    if (
        not baseline.tzinfo
        or not deadline.tzinfo
        or deadline < baseline + KNOWLEDGE_BASE_RETENTION_PERIOD
    ):
        raise PurgeBlocked("版本保留期限异常，不能彻底删除。")
    if deadline > now:
        raise PurgeBlocked(f"仍有版本在保留期内，至少保留至 {deadline.date()}。")


class SqliteKnowledgeBasePurge:
    def __init__(self, sessions: SessionFactory, files: FileStore, candidates, profiles):
        self.sessions = sessions
        self.files = files
        self.candidates = candidates
        self.profiles = profiles
        self.retention = SqliteKnowledgeBaseRetentionStore(sessions)

    def _plan(self, session: Session, kb_id: str, now: datetime):
        _check_references(session, kb_id)
        if any(
            other != kb_id and other.casefold() == kb_id.casefold()
            for other in session.scalars(select(t.KnowledgeBaseRow.kb_id))
        ):
            raise PurgeBlocked("知识库 ID 存在同名路径，不能安全清理。")
        member = t.KnowledgeBaseProfileIndexMemberRow
        profiles = sorted(
            session.scalars(select(member.profile_index_version_id).where(member.kb_id == kb_id))
        )
        if session.scalar(
            select(member.kb_id)
            .where(member.profile_index_version_id.in_(profiles), member.kb_id != kb_id)
            .limit(1)
        ):
            raise PurgeBlocked("其他知识库仍在使用共享画像索引。")
        paths = []
        legacy = []
        for profile_id in profiles:
            _check_deadline(session.get(t.KnowledgeBaseProfileIndexVersionRow, profile_id), now)
            if not self.profiles:
                raise PurgeBlocked("画像索引存储不可用。")
            paths.append(self.profiles.archive_artifact(profile_id))
        digest = hashlib.sha256()
        for model in _OWNED:
            keys = model.__table__.primary_key.columns
            for key in session.execute(select(*keys).where(model.kb_id == kb_id).order_by(*keys)):
                digest.update(json.dumps([model.__tablename__, *key]).encode())
            if not hasattr(model, "retain_until"):
                continue
            for row in session.scalars(select(model).where(model.kb_id == kb_id)):
                _check_deadline(row, now)
                if model is t.KnowledgeBaseReleaseRow:
                    plan = self.retention.inspect_locked(
                        session,
                        kb_id=kb_id,
                        release_id=row.release_id,
                        now=now,
                        request_retention_window=DEFAULT_REQUEST_RETENTION_WINDOW,
                    )
                    if plan.blocker_codes:
                        raise PurgeBlocked("历史版本仍被引用或尚未满足保留条件。")
                    digest.update(plan.plan_hash.encode())
                elif model is t.IndexVersionRow or model is t.KnowledgeBaseTableFactIndexVersionRow:
                    if row.schema_version == "legacy-index-version.v0":
                        legacy.append(row.index_id)
                        continue
                    if not self.candidates:
                        raise PurgeBlocked("版本索引存储不可用。")
                    if model is t.IndexVersionRow:
                        paths.append(self.candidates.archive_artifact("document", row.index_id))
                    else:
                        table_id = row.table_fact_index_version_id
                        if session.scalar(
                            select(model.kb_id)
                            .where(
                                model.table_fact_index_version_id == table_id, model.kb_id != kb_id
                            )
                            .limit(1)
                        ):
                            raise PurgeBlocked("表格索引仍被其他知识库引用。")
                        paths.append(self.candidates.archive_artifact("table", table_id))
        paths.extend(self.files.archive_files(kb_id, legacy))
        stamps = {path: stamp for path in paths if (stamp := _stamp(path))}
        return digest.hexdigest(), profiles, stamps

    def _file_targets(self, session, kb, document_id, now):
        kb_id = kb.kb_id
        item = t.KnowledgeBaseContentManifestItemRow
        versions = select(item.content_version_id).where(
            item.kb_id == kb_id, item.document_id == document_id
        )
        _check_pending_jobs(session, kb_id)
        if session.scalar(
            select(t.IngestionJobRow.job_id)
            .where(t.IngestionJobRow.kb_id == kb_id, t.IngestionJobRow.file_id == document_id)
            .limit(1)
        ):
            raise PurgeBlocked("旧版原件仍有关联，请先完成旧版数据清理。")
        for release in session.scalars(
            select(t.KnowledgeBaseReleaseRow).where(
                t.KnowledgeBaseReleaseRow.kb_id == kb_id,
                t.KnowledgeBaseReleaseRow.content_version_id.in_(versions),
            )
        ):
            if kb.active_release_id == release.release_id:
                raise PurgeBlocked("当前发布仍引用此文件，请先发布不含该文件的版本。")
            plan = self.retention.inspect_locked(
                session,
                kb_id=kb_id,
                release_id=release.release_id,
                now=now,
                request_retention_window=DEFAULT_REQUEST_RETENTION_WINDOW,
            )
            if plan.blocker_codes:
                raise PurgeBlocked("历史发布仍在保留期内或有关联引用。")
        if session.scalar(
            text("""
            SELECT 1 FROM chat_messages AS m, json_tree(m.citations_json) AS c
            WHERE c.key IN ('document_id','file_id') AND c.value = :doc
            UNION ALL
            SELECT 1 FROM evidence_packs AS e, json_tree(e.items_json) AS i
            WHERE i.key IN ('document_id','file_id') AND i.value = :doc
            UNION ALL
            SELECT 1 FROM private_server_citation_catalogs AS p, json_tree(p.payload_json) AS l
            WHERE l.key IN ('document_id','file_id') AND l.value = :doc LIMIT 1
        """),
            {"doc": document_id},
        ):
            raise PurgeBlocked("历史对话或证据仍在引用此文件。")

        paths = set()
        for model in (
            t.KnowledgeBaseContentVersionRow,
            t.IndexVersionRow,
            t.KnowledgeBaseTableFactIndexVersionRow,
        ):
            for row in session.scalars(
                select(model).where(model.kb_id == kb_id, model.content_version_id.in_(versions))
            ):
                _check_deadline(row, now)
                if model is t.KnowledgeBaseContentVersionRow:
                    continue
                if not self.candidates:
                    raise PurgeBlocked("版本索引存储不可用。")
                if model is t.IndexVersionRow:
                    paths.add(self.candidates.archive_artifact("document", row.index_id))
                else:
                    table_id = row.table_fact_index_version_id
                    if session.scalar(
                        select(model.kb_id)
                        .where(model.table_fact_index_version_id == table_id, model.kb_id != kb_id)
                        .limit(1)
                    ):
                        raise PurgeBlocked("表格索引仍由其他知识库使用。")
                    paths.add(self.candidates.archive_artifact("table", table_id))
        revision = t.DocumentRevisionRow
        originals = set()
        for row in session.scalars(
            select(revision).where(revision.kb_id == kb_id, revision.document_id == document_id)
        ):
            _check_deadline(row, now)
            if session.scalar(
                select(revision.document_id)
                .where(
                    revision.kb_id == kb_id,
                    revision.document_id != document_id,
                    revision.content_hash == row.content_hash,
                    ~revision.document_id.in_(
                        select(t.KnowledgeBaseFilePurgeRow.document_id).where(
                            t.KnowledgeBaseFilePurgeRow.kb_id == kb_id,
                            t.KnowledgeBaseFilePurgeRow.completed_at.is_not(None),
                        )
                    ),
                )
                .limit(1)
            ):
                raise PurgeBlocked("同一原件仍由其他文件引用。")
            path, _ = self.files._validated_revision_target(
                kb_id, row.storage_ref, expected_content_hash=row.content_hash
            )
            if path not in originals and _stamp(path) is not None:
                self.files.read_revision_blob(
                    kb_id, row.storage_ref, expected_content_hash=row.content_hash
                )
            originals.add(path)
        if not originals:
            raise PurgeBlocked("缺少原件版本记录。")
        return {path: stamp for path in paths | originals if (stamp := _stamp(path))}

    def purge_file(self, kb_id, document_id, source_version, confirm_name, actor):
        from app.infrastructure.persistence.sqlite_knowledge_base_change_store import (
            _deleted_files_query,
        )

        receipt_type = t.KnowledgeBaseFilePurgeRow
        for final in (False, True):
            with self.sessions() as session:
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
                if not inspect(session.connection()).has_table(receipt_type.__tablename__):
                    raise PurgeBlocked("请先升级文件归档数据库。")
                kb = session.get(t.KnowledgeBaseRow, kb_id)
                deleted = session.execute(_deleted_files_query(kb_id, document_id)).one_or_none()
                if (
                    not kb
                    or kb.status != "active"
                    or kb.emergency_disabled
                    or not deleted
                    or deleted.display_name != confirm_name
                    or deleted.source_content_version_id != source_version
                ):
                    raise PurgeBlocked("文件名或归档版本不匹配，请刷新后重试。")
                now = datetime.now(UTC)
                receipt = session.get(receipt_type, (kb_id, document_id))
                if receipt and receipt.completed_at:
                    raise PurgeBlocked("该文件已彻底删除。")
                stamps = self._file_targets(session, kb, document_id, now)
                if not final and not receipt:
                    session.add(
                        receipt_type(
                            kb_id=kb_id,
                            document_id=document_id,
                            actor_id=actor,
                            source_content_version_id=source_version,
                            file_stamps=sorted(stamps.values()),
                            started_at=now.isoformat(),
                        )
                    )
                    session.commit()
                    continue
                if (
                    not receipt
                    or receipt.source_content_version_id != source_version
                    or not set(stamps.values()).issubset(receipt.file_stamps)
                ):
                    raise PurgeBlocked("文件已发生变化，清理已停止。")
                if not final:
                    continue
                for model in (t.VectorRecordRow, t.TableFactRow):
                    session.execute(
                        delete(model).where(model.kb_id == kb_id, model.file_id == document_id)
                    )
                for path, expected in stamps.items():
                    if _stamp(path) != expected:
                        raise PurgeBlocked("文件发生变化，清理已停止。")
                    path.unlink()
                receipt.completed_at = now.isoformat()
                record = AuditRecord(
                    request_id=uuid.uuid4().hex,
                    actor_id=actor,
                    db_slot="knowledge_base",
                    query_id=document_id,
                    query_type="admin_file_purge",
                    outcome="ok",
                    reason="purge_archived_file",
                    row_count=1,
                    latency_ms=0,
                )
                session.add(
                    t.OutboxRow(
                        kind="audit",
                        payload_json=record.model_dump(mode="json"),
                        created_at=record.ts,
                    )
                )
                session.commit()

    def run(self, kb_id: str, version: int, actor: str) -> None:
        # Persist a fence before touching disk. Interrupted work can only resume
        # against the original manifest, never restore partially removed files.
        for final in (False, True):
            with self.sessions() as session:
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
                if not inspect(session.connection()).has_table("knowledge_base_purges"):
                    raise PurgeBlocked("请先升级知识库数据库，再执行彻底删除。")
                kb = session.get(t.KnowledgeBaseRow, kb_id)
                if not kb or kb.status not in ("archived", "purging") or kb.row_version != version:
                    raise PurgeBlocked("归档状态已变化，请刷新后重试。")
                if kb.active_release_id:
                    raise PurgeBlocked("仍有已激活的发布版本关联此知识库。")
                now = datetime.now(UTC)
                digest, profiles, stamps = self._plan(session, kb_id, now)
                receipt = session.get(t.KnowledgeBasePurgeRow, kb_id)
                if not final and kb.status == "archived" and receipt is None:
                    kb.status = "purging"
                    session.add(
                        t.KnowledgeBasePurgeRow(
                            kb_id=kb_id,
                            actor_id=actor,
                            plan_hash=digest,
                            profile_ids=profiles,
                            file_stamps=sorted(stamps.values()),
                            started_at=now.isoformat(),
                        )
                    )
                    session.commit()
                    continue
                if (
                    kb.status != "purging"
                    or not receipt
                    or receipt.completed_at
                    or receipt.plan_hash != digest
                    or receipt.profile_ids != profiles
                    or not set(stamps.values()).issubset(receipt.file_stamps)
                ):
                    raise PurgeBlocked("清理目标已变化，已停止操作。")
                if not final:
                    continue
                kb.status = "purge_commit"
                session.flush()
                session.execute(
                    delete(t.IngestLogRow).where(
                        t.IngestLogRow.job_id.in_(
                            select(t.IngestionJobRow.job_id).where(t.IngestionJobRow.kb_id == kb_id)
                        )
                    )
                )
                for model in _OWNED:
                    session.execute(delete(model).where(model.kb_id == kb_id))
                session.execute(
                    delete(t.KnowledgeBaseProfileIndexVersionRow).where(
                        t.KnowledgeBaseProfileIndexVersionRow.profile_index_version_id.in_(profiles)
                    )
                )
                for path, expected in stamps.items():
                    if _stamp(path) != expected:
                        raise PurgeBlocked("文件已变化，已停止清理。")
                    path.unlink()
                if self.files.archive_files(kb_id, []):
                    raise PurgeBlocked("清理时出现新文件，已停止操作。")
                self.files.clear_kb_state(kb_id)
                kb.status = "deleted"
                kb.name = kb_id
                kb.owner_display_name = None
                kb.updated_at = receipt.completed_at = now.isoformat()
                kb.row_version += 1
                record = AuditRecord(
                    request_id=uuid.uuid4().hex,
                    actor_id=actor,
                    db_slot="knowledge_base",
                    query_id=kb_id,
                    query_type="admin_kb_purge",
                    outcome="ok",
                    reason="purge_archived",
                    row_count=1,
                    latency_ms=0,
                )
                session.add(
                    t.OutboxRow(
                        kind="audit",
                        payload_json=record.model_dump(mode="json"),
                        created_at=record.ts,
                    )
                )
                session.commit()
