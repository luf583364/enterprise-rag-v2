"""SQLite persistence (G1): registry / review / facts survive a restart."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Boolean, Column, Integer, JSON, MetaData, String, Table, Text, inspect, text

from app.domain.ingestion.job_store import InMemoryIngestionJobStore
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.retrieval.request_context import RetrievalRequestContext
from app.domain.table_facts.models import (
    ApprovedMapping,
    TableFact,
    TableInferenceResult,
    TableSchemaMappingCandidate,
)
from app.domain.table_facts.review_store import PendingReview
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_repos import (
    SqliteMappingRegistry,
    SqliteReviewStore,
    SqliteTableFactRepository,
)
from app.infrastructure.persistence.sqlite_registry import (
    SqliteIngestionJobStore,
    SqliteKnowledgeRegistry,
)
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.infrastructure.vector.sqlite_store import SqliteVectorStore


def test_runtime_revision_guard_matches_migration_head():
    from alembic.script import ScriptDirectory
    from app.infrastructure.persistence.db import _REQUIRED_ALEMBIC_REVISION

    api_root = Path(__file__).resolve().parents[2]
    config = Config(str(api_root / "alembic.ini"))
    config.set_main_option("script_location", str(api_root / "alembic"))
    assert ScriptDirectory.from_config(config).get_heads() == [_REQUIRED_ALEMBIC_REVISION]


def _session_factory(db_path: Path):
    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    return make_session_factory(engine)


def _candidate() -> TableSchemaMappingCandidate:
    return TableSchemaMappingCandidate(
        company_source="column", company_column="企业名称", product_model_column="型号"
    )


def _fact(fact_id: str, company: str, model: str) -> TableFact:
    return TableFact(
        fact_id=fact_id,
        kb_id="kb1",
        file_id="f1",
        table_id="t1",
        row_id=fact_id,
        company=company,
        company_source="column",
        product_model=model,
        specification={"规格": "12K"},
    )


def test_approved_mapping_survives_restart_and_counts_hits(tmp_path: Path):
    db = tmp_path / "state.db"
    registry = SqliteMappingRegistry(_session_factory(db))
    registry.save(
        ApprovedMapping(
            mapping_id="m1", parser_family="xlsx", signature_hash="sig1", candidate=_candidate()
        )
    )

    # reopen a fresh engine on the same file — simulates a process restart
    registry2 = SqliteMappingRegistry(_session_factory(db))
    got = registry2.get("sig1", "xlsx")
    assert got is not None
    assert got.candidate.product_model_column == "型号"
    assert got.hit_count == 1  # hit was persisted
    assert registry2.get("sig1", "xlsx").hit_count == 2
    assert [m.signature_hash for m in registry2.list_active()] == ["sig1"]
    assert registry2.get("nope", "xlsx") is None


def test_review_queue_survives_restart_and_dedups_by_signature(tmp_path: Path):
    db = tmp_path / "state.db"
    store = SqliteReviewStore(_session_factory(db))
    result = TableInferenceResult(
        table_id="t1", decision="needs_review", candidate=_candidate(), signature_hash="sig1"
    )
    item = PendingReview(
        signature_hash="sig1",
        parser_family="xlsx",
        table_id="t1",
        decision="needs_review",
        result=result,
        sample_headers=["企业名称", "型号"],
    )
    store.enqueue(item)
    store.enqueue(item)  # same shape again → occurrences++, not re-queued

    store2 = SqliteReviewStore(_session_factory(db))
    pending = store2.list_pending()
    assert len(pending) == 1
    assert pending[0].occurrences == 2
    assert pending[0].sample_headers == ["企业名称", "型号"]
    resolved = store2.resolve("sig1")
    assert resolved is not None
    assert store2.list_pending() == []


def test_table_facts_survive_restart_with_d5_isolation_and_idempotency(tmp_path: Path):
    db = tmp_path / "state.db"
    repo = SqliteTableFactRepository(_session_factory(db))
    repo.add_many(
        [
            _fact("f1:t1:r1", "新创碳谷", "XC-12"),
            _fact("f1:t1:r2", "宝武碳业", "T700"),
        ]
    )
    repo.add_many([_fact("f1:t1:r1", "新创碳谷", "XC-12")])  # idempotent re-index

    repo2 = SqliteTableFactRepository(_session_factory(db))
    assert len(repo2.all("kb1")) == 2  # no dirty duplicate
    models = {f.product_model for f in repo2.query_by_company("kb1", "新创碳谷")}
    assert models == {"XC-12"}  # D5: never leaks 宝武碳业 over the persisted store
    assert repo2.query_by_company("kb1", "某不存在企业") == []
    assert repo2.delete_by_file("f1") == 2
    assert repo2.all("kb1") == []


def test_table_fact_replace_kb_is_scoped_and_durable(tmp_path: Path):
    db = tmp_path / "replace-kb.db"
    repo = SqliteTableFactRepository(_session_factory(db))
    repo.add_many(
        [
            _fact("old-kb1", "company-a", "model-a"),
            _fact("keep-kb2", "company-b", "model-b").model_copy(
                update={"kb_id": "kb2", "file_id": "file-kb2"}
            ),
        ]
    )
    replacement = _fact("new-kb1", "company-c", "model-c")

    repo.replace_kb("kb1", [replacement])

    restarted = SqliteTableFactRepository(_session_factory(db))
    assert [fact.fact_id for fact in restarted.all("kb1")] == ["new-kb1"]
    assert [fact.fact_id for fact in restarted.all("kb2")] == ["keep-kb2"]


def test_knowledge_base_owner_survives_registry_restart(tmp_path: Path) -> None:
    db = tmp_path / "knowledge-owner.db"
    registry = SqliteKnowledgeRegistry(_session_factory(db))
    created = registry.create(
        "kb-owned",
        "Owned KB",
        owner_actor_id="user-42",
        owner_display_name="知识管理员",
    )

    loaded = SqliteKnowledgeRegistry(_session_factory(db)).get("kb-owned")

    assert created.owner_actor_id == "user-42"
    assert loaded is not None
    assert loaded.owner_actor_id == "user-42"
    assert loaded.owner_display_name == "知识管理员"


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_ingestion_job_store_finds_non_failed_jobs_by_content_hash(backend: str, tmp_path: Path):
    store = _job_store(backend, tmp_path)
    store["failed"] = IngestionJob(
        job_id="failed",
        kb_id="kb1",
        file_id="f-failed",
        file_name="failed.txt",
        content_type="text/plain",
        status=IngestionStatus.failed,
        content_hash="hash-a",
    )
    store["match"] = IngestionJob(
        job_id="match",
        kb_id="kb1",
        file_id="f-match",
        file_name="match.txt",
        content_type="text/plain",
        content_hash="hash-a",
        knowledge_metadata={"product_master_id": "pm-a"},
    )
    store["other-kb"] = IngestionJob(
        job_id="other-kb",
        kb_id="kb2",
        file_id="f-other-kb",
        file_name="other.txt",
        content_type="text/plain",
        content_hash="hash-a",
    )
    store["needs-ocr"] = IngestionJob(
        job_id="needs-ocr",
        kb_id="kb1",
        file_id="f-ocr",
        file_name="ocr.pdf",
        content_type="application/pdf",
        status=IngestionStatus.needs_ocr,
        content_hash="hash-ocr",
    )

    found = store.find_by_content_hash("kb1", "hash-a")

    assert found is not None
    assert found.job_id == "match"
    assert found.knowledge_metadata == {"product_master_id": "pm-a"}
    assert store.find_by_content_hash("kb2", "hash-a").job_id == "other-kb"
    assert store.find_by_content_hash("kb1", "hash-ocr").job_id == "needs-ocr"
    assert store.find_by_content_hash("kb1", "hash-missing") is None


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_ingestion_job_store_ignores_failed_duplicate_content_hash(backend: str, tmp_path: Path):
    store = _job_store(backend, tmp_path)
    store["failed"] = IngestionJob(
        job_id="failed",
        kb_id="kb1",
        file_id="f-failed",
        file_name="failed.txt",
        content_type="text/plain",
        status=IngestionStatus.failed,
        content_hash="hash-failed-only",
    )

    assert store.find_by_content_hash("kb1", "hash-failed-only") is None


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_vector_store_updates_file_name_metadata(backend: str, tmp_path: Path):
    store = _vector_store(backend, tmp_path)
    store.upsert(
        "kb_default",
        [
            VectorRecord(
                id="r1",
                text="alpha record text",
                metadata={"kb_id": "kb1", "file_id": "f1", "file_name": "old.txt"},
            ),
            VectorRecord(
                id="r2",
                text="beta record text",
                metadata={"kb_id": "kb1", "file_id": "f2", "file_name": "other.txt"},
            ),
        ],
    )

    updated = store.update_file_name("kb_default", "f1", "new.txt")

    assert updated == 1
    assert store.list_by_file("kb_default", "f1")[0].metadata["file_name"] == "new.txt"
    assert store.list_by_file("kb_default", "f2")[0].metadata["file_name"] == "other.txt"


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_vector_store_updates_file_enabled_metadata_without_deleting_records(
    backend: str, tmp_path: Path
):
    store = _vector_store(backend, tmp_path)
    store.upsert(
        "kb_default",
        [
            VectorRecord(
                id="r1",
                text="alpha record text",
                metadata={"kb_id": "kb1", "file_id": "f1", "enabled": True},
            ),
            VectorRecord(
                id="r2",
                text="beta record text",
                metadata={"kb_id": "kb1", "file_id": "f2", "enabled": True},
            ),
        ],
    )

    updated = store.set_file_enabled("kb_default", "f1", False)

    assert updated == 1
    assert store.count("kb_default") == 2
    assert store.list_by_file("kb_default", "f1")[0].metadata["enabled"] is False
    assert store.list_by_file("kb_default", "f2")[0].metadata["enabled"] is True


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_vector_store_physically_isolates_same_record_and_file_ids_by_kb(
    backend: str, tmp_path: Path
):
    store = _vector_store(backend, tmp_path)
    store.upsert(
        "shared",
        [
            VectorRecord(
                id="same-record",
                text="alpha owned by kb-a",
                metadata={"kb_id": "kb-a", "file_id": "same-file", "enabled": True},
            ),
            VectorRecord(
                id="same-record",
                text="beta owned by kb-b",
                metadata={"kb_id": "kb-b", "file_id": "same-file", "enabled": True},
            ),
        ],
    )

    assert [
        item.record.text for item in store.query("shared", "owned", where={"kb_id": "kb-a"})
    ] == ["alpha owned by kb-a"]
    assert [record.text for record in store.list_by_file("shared", "same-file", kb_id="kb-b")] == [
        "beta owned by kb-b"
    ]

    assert store.delete_by_file("shared", "same-file", kb_id="kb-a") == 1
    assert store.list_by_file("shared", "same-file", kb_id="kb-a") == []
    assert len(store.list_by_file("shared", "same-file", kb_id="kb-b")) == 1


class _FailingReplacementEmbedder:
    def __init__(self) -> None:
        self.fail = False

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.fail:
            raise RuntimeError("forced sqlite embedding failure")
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, _text: str) -> list[float]:
        return [1.0, 0.0]


def test_sqlite_replace_by_file_keeps_old_record_when_embedding_fails(tmp_path: Path):
    embedder = _FailingReplacementEmbedder()
    store = SqliteVectorStore(_session_factory(tmp_path / "atomic-vector.db"), embedder)
    store.upsert(
        "kb_default",
        [
            VectorRecord(
                id="old",
                text="old stable record",
                metadata={"kb_id": "kb1", "file_id": "f1"},
            )
        ],
    )
    embedder.fail = True

    with pytest.raises(RuntimeError, match="forced sqlite embedding failure"):
        store.replace_by_file(
            "kb_default",
            "f1",
            [
                VectorRecord(
                    id="new",
                    text="new unstable record",
                    metadata={"kb_id": "kb1", "file_id": "f1"},
                )
            ],
        )

    assert [record.id for record in store.list_by_file("kb_default", "f1")] == ["old"]


def test_alembic_empty_database_upgrade_head_adds_content_hash(tmp_path: Path):
    db_path = tmp_path / "empty.db"
    cfg = _alembic_config(db_path)

    command.upgrade(cfg, "head")

    assert _has_content_hash(db_path)
    assert _has_knowledge_metadata(db_path)
    assert _has_identity_tables(db_path)
    assert _has_user_preferences(db_path)
    assert _has_user_activity_log(db_path)
    assert _has_report_artifact_provenance(db_path)
    assert _has_report_pdf_artifact_state(db_path)
    assert _has_owned_session_messages(db_path)
    assert _has_knowledge_base_owner(db_path)
    assert _has_report_narrative_snapshots(db_path)
    assert _has_vector_kb_identity(db_path)
    assert _alembic_version(db_path) == ScriptDirectory.from_config(cfg).get_current_head()
    init_db(make_engine(f"sqlite:///{db_path}"))


def test_alembic_existing_baseline_stamp_upgrade_adds_content_hash(tmp_path: Path):
    db_path = tmp_path / "existing.db"
    _create_legacy_ingestion_jobs_table(db_path)
    cfg = _alembic_config(db_path)

    command.stamp(cfg, "20260706_0000")
    command.upgrade(cfg, "head")

    assert _has_content_hash(db_path)
    assert _has_knowledge_metadata(db_path)
    assert _has_identity_tables(db_path)
    assert _has_report_artifact_provenance(db_path)
    assert _has_report_pdf_artifact_state(db_path)
    assert _has_knowledge_base_owner(db_path)
    assert _has_report_narrative_snapshots(db_path)
    assert _has_vector_kb_identity(db_path)
    assert _alembic_version(db_path) == ScriptDirectory.from_config(cfg).get_current_head()
    with pytest.raises(RuntimeError, match="existing database schema is incomplete"):
        init_db(make_engine(f"sqlite:///{db_path}"))


def test_report_artifact_provenance_migration_downgrade_and_upgrade(tmp_path: Path):
    db_path = tmp_path / "artifact-provenance.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "head")

    assert _has_report_artifact_provenance(db_path)
    command.downgrade(cfg, "20260715_0010")
    assert not _has_report_artifact_provenance(db_path)
    command.upgrade(cfg, "head")
    assert _has_report_artifact_provenance(db_path)


def test_knowledge_base_owner_migration_downgrade_and_upgrade(tmp_path: Path):
    db_path = tmp_path / "knowledge-base-owner.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "head")

    assert _has_knowledge_base_owner(db_path)
    command.downgrade(cfg, "20260725_0020")
    assert not _has_knowledge_base_owner(db_path)
    command.upgrade(cfg, "head")
    assert _has_knowledge_base_owner(db_path)


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_prepared_lexical_recall_ranks_chinese_topic_before_partial_overlap(backend, tmp_path):
    store = _vector_store(backend, tmp_path)
    store.upsert(
        "c",
        [
            VectorRecord(id="a-noise", text="原材料 有 市场潜力。", metadata={"kb_id": "kb1"}),
            VectorRecord(id="b-weak", text="可再生能源需求增长。", metadata={"kb_id": "kb1"}),
            VectorRecord(id="c-company", text="海岳能源公布年度财报。", metadata={"kb_id": "kb1"}),
            VectorRecord(
                id="d-answer", text="海岳能源在两地设有生产基地。", metadata={"kb_id": "kb1"}
            ),
            VectorRecord(
                id="e-private", text="海岳能源有几个生产基地？", metadata={"kb_id": "kb2"}
            ),
        ],
    )
    question = "海岳能源有几个生产基地？"
    hits = store.query_prepared(
        "c",
        question,
        RetrievalRequestContext(question),
        where={"kb_id": "kb1"},
    )
    assert [hit.record.id for hit in hits] == ["d-answer", "c-company"]
    assert [hit.record.id for hit in store.query("c", "基地", where={"kb_id": "kb1"})] == [
        "d-answer"
    ]


def _job_store(backend: str, tmp_path: Path):
    if backend == "memory":
        return InMemoryIngestionJobStore()
    return SqliteIngestionJobStore(_session_factory(tmp_path / f"{backend}.db"))


def _vector_store(backend: str, tmp_path: Path):
    if backend == "memory":
        return InMemoryVectorStore()
    return SqliteVectorStore(_session_factory(tmp_path / f"vector-{backend}.db"))


def _alembic_config(db_path: Path) -> Config:
    cfg = Config()
    script_location = Path(__file__).resolve().parents[2] / "alembic"
    cfg.set_main_option("script_location", str(script_location))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return cfg


def _has_content_hash(db_path: Path) -> bool:
    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("ingestion_jobs")}
    indexes = {index["name"] for index in inspector.get_indexes("ingestion_jobs")}
    return "content_hash" in columns and "ix_ingestion_jobs_content_hash" in indexes


def _has_vector_kb_identity(db_path: Path) -> bool:
    inspector = inspect(make_engine(f"sqlite:///{db_path}"))
    columns = {column["name"] for column in inspector.get_columns("vector_records")}
    primary_key = tuple(
        inspector.get_pk_constraint("vector_records").get("constrained_columns") or ()
    )
    indexes = {index["name"] for index in inspector.get_indexes("vector_records")}
    return (
        "kb_id" in columns
        and primary_key == ("collection", "kb_id", "record_id")
        and "ix_vector_records_kb_id" in indexes
        and "ix_vector_records_collection_kb_file" in indexes
    )


def _has_knowledge_base_owner(db_path: Path) -> bool:
    inspector = inspect(make_engine(f"sqlite:///{db_path}"))
    columns = {column["name"] for column in inspector.get_columns("knowledge_bases")}
    indexes = {index["name"] for index in inspector.get_indexes("knowledge_bases")}
    return {
        "owner_actor_id",
        "owner_display_name",
    } <= columns and "ix_knowledge_bases_owner_actor_id" in indexes


def _has_knowledge_metadata(db_path: Path) -> bool:
    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("ingestion_jobs")}
    return "knowledge_metadata_json" in columns


def _has_user_activity_log(db_path: Path) -> bool:
    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    if "user_activity_log" not in set(inspector.get_table_names()):
        return False
    columns = {column["name"] for column in inspector.get_columns("user_activity_log")}
    return {"user_id", "action", "module", "outcome", "ip_address"}.issubset(columns)


def _has_user_preferences(db_path: Path) -> bool:
    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    if "user_preferences" not in set(inspector.get_table_names()):
        return False
    columns = {column["name"] for column in inspector.get_columns("user_preferences")}
    return {"user_id", "default_kb_id", "page_size", "streaming_output"}.issubset(columns)


def _has_report_artifact_provenance(db_path: Path) -> bool:
    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    if "report_export_artifacts" not in set(inspector.get_table_names()):
        return False
    columns = {column["name"] for column in inspector.get_columns("report_export_artifacts")}
    return {
        "snapshot_content_hash",
        "render_input_hash",
        "template_id",
        "template_version",
        "renderer_version",
        "artifact_sha256",
        "media_type",
        "byte_size",
        "artifact_rendered_at",
        "artifact_requested_by",
    }.issubset(columns)


def _has_report_pdf_artifact_state(db_path: Path) -> bool:
    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    if "report_export_artifacts" not in set(inspector.get_table_names()):
        return False
    columns = {column["name"] for column in inspector.get_columns("report_export_artifacts")}
    indexes = {index["name"] for index in inspector.get_indexes("report_export_artifacts")}
    return {"idempotency_key", "error_message"}.issubset(columns) and (
        "uq_report_export_artifact_idempotency" in indexes
    )


def _has_report_narrative_snapshots(db_path: Path) -> bool:
    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    if "report_snapshots" not in set(inspector.get_table_names()):
        return False
    columns = {column["name"] for column in inspector.get_columns("report_snapshots")}
    return "narratives_snapshot_json" in columns


def _has_owned_session_messages(db_path: Path) -> bool:
    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    session_columns = {column["name"] for column in inspector.get_columns("chat_sessions")}
    message_columns = {column["name"] for column in inspector.get_columns("chat_messages")}
    message_indexes = {index["name"] for index in inspector.get_indexes("chat_messages")}
    return (
        {
            "owner_actor_id",
            "message_revision",
            "active_correlation_id",
            "active_started_at",
        }.issubset(session_columns)
        and {
            "ordinal",
            "idempotency_key",
            "actor_id",
            "delivery_status",
            "error_code",
        }.issubset(message_columns)
        and {
            "uq_chat_messages_session_ordinal",
            "uq_chat_messages_session_idempotency",
        }.issubset(message_indexes)
    )


def _has_identity_tables(db_path: Path) -> bool:
    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    session_columns = {column["name"] for column in inspector.get_columns("auth_sessions")}
    return (
        {"users", "auth_sessions"}.issubset(tables)
        and {"username", "password_hash", "role", "is_active"}.issubset(user_columns)
        and {"phone", "position", "timezone", "language"}.issubset(user_columns)
        and {"token_hash", "user_id", "expires_at", "revoked_at"}.issubset(session_columns)
    )


def _alembic_version(db_path: Path) -> str:
    engine = make_engine(f"sqlite:///{db_path}")
    with engine.connect() as connection:
        return str(connection.execute(text("select version_num from alembic_version")).scalar_one())


def _create_legacy_ingestion_jobs_table(db_path: Path) -> None:
    engine = make_engine(f"sqlite:///{db_path}")
    metadata = MetaData()
    Table(
        "knowledge_bases",
        metadata,
        Column("kb_id", String(64), primary_key=True),
        Column("name", String(256), nullable=False),
        Column("collection_name", String(128), nullable=False),
        Column("status", String(32), default="active"),
        Column("created_at", String(64), default=""),
    )
    Table(
        "ingestion_jobs",
        metadata,
        Column("job_id", String(64), primary_key=True),
        Column("kb_id", String(64), nullable=False),
        Column("file_id", String(64), nullable=False, unique=True),
        Column("file_name", String(512), nullable=False),
        Column("content_type", String(128), default=""),
        Column("status", String(32), nullable=False),
        Column("enabled", Boolean, default=True),
        Column("stage", String(32), nullable=True),
        Column("progress", Integer, default=0),
        Column("error", Text, nullable=True),
        Column("quality_stats_json", JSON, nullable=True),
        Column("created_at", String(64), default=""),
        Column("updated_at", String(64), default=""),
    )
    metadata.create_all(engine)
