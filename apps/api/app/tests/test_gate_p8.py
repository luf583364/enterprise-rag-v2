"""P8 gate: KB / index versioning.

Skip-marked placeholders from the plan are replaced with executable acceptance
flows. Contract pins stay unchanged in intent.
"""

from __future__ import annotations

import sys
from pathlib import Path


# --- contract pins (keep green throughout) -----------------------------------


def test_collection_naming_law_locked() -> None:
    """kb_{kb_id}_v{n} + the legacy fallback name are load-bearing constants
    (manifests, exporters, and rollback all key off them)."""
    from app.domain.knowledge_base.index_registry import LEGACY_COLLECTION, collection_name

    assert collection_name("kb1", 2) == "kb_kb1_v2"
    assert LEGACY_COLLECTION == "kb_default"


# --- acceptance spec ----------------------------------------------------------


def test_p8_0_per_kb_collection_routing(tmp_path: Path) -> None:
    """Active-version KBs read/write their version collection; KBs without
    versions continue to use kb_default; reprocess/delete-style file operations
    touch the resolved collection rather than legacy."""
    from app.application.ingestion.ingestion_service import IngestionService
    from app.domain.ingestion.models import IngestionJob
    from app.domain.knowledge_base.index_registry import LEGACY_COLLECTION
    from app.domain.retrieval.planner import RetrievalIndexBinding, RetrievalPlanner
    from app.domain.table_facts.repository import InMemoryTableFactRepository
    from app.infrastructure.vector.memory_store import InMemoryVectorStore

    registry = _registry(tmp_path / "state.db")
    v1 = registry.create_version("kb1")
    registry.mark_ready(v1["index_id"], chunk_count=0)
    registry.activate(v1["index_id"])

    vector_store = InMemoryVectorStore()
    facts = InMemoryTableFactRepository()
    ingestion = IngestionService(
        _ParserRouter(),
        vector_store,
        facts,
        collection=LEGACY_COLLECTION,
        collection_resolver=registry.active_collection,
    )
    versioned_collection = v1["collection"]
    assert vector_store.count(LEGACY_COLLECTION) == 0

    kb1_path = _write_text(tmp_path / "kb1.txt", "alpha beta versioned text")
    kb1_job = IngestionJob(
        job_id="job-kb1",
        kb_id="kb1",
        file_id="file-kb1",
        file_name="kb1.txt",
        content_type="text/plain",
    )
    ingestion.ingest(kb1_job, str(kb1_path))
    assert vector_store.count(versioned_collection) > 0
    assert vector_store.count(LEGACY_COLLECTION) == 0

    def resolve_index_binding(kb_id: str | None) -> RetrievalIndexBinding:
        active = registry.resolve_active_version(kb_id or "", current_fingerprint="")
        if active is None:
            return RetrievalIndexBinding(collection=LEGACY_COLLECTION, index_version=None)
        return RetrievalIndexBinding(
            collection=str(active["collection"]),
            index_version=str(active["index_id"]),
        )

    planner = RetrievalPlanner(
        facts,
        vector_store,
        collection=LEGACY_COLLECTION,
        index_binding_resolver=resolve_index_binding,
    )
    versioned_pack = planner.plan("alpha", "kb1")
    assert versioned_pack.vector_hits > 0
    assert versioned_pack.index_version == v1["index_id"]

    legacy_path = _write_text(tmp_path / "legacy.txt", "gamma legacy text with enough chars")
    legacy_job = IngestionJob(
        job_id="job-kb2",
        kb_id="kb2",
        file_id="file-kb2",
        file_name="legacy.txt",
        content_type="text/plain",
    )
    ingestion.ingest(legacy_job, str(legacy_path))
    assert vector_store.count(LEGACY_COLLECTION) > 0
    legacy_pack = planner.plan("gamma", "kb2")
    assert legacy_pack.vector_hits > 0
    assert legacy_pack.index_version is None

    before_legacy = vector_store.count(LEGACY_COLLECTION)
    kb1_path.write_text("alpha reprocessed text with enough chars", encoding="utf-8")
    ingestion.ingest(
        IngestionJob(
            job_id="job-kb1",
            kb_id="kb1",
            file_id="file-kb1",
            file_name="kb1.txt",
            content_type="text/plain",
        ),
        str(kb1_path),
    )
    assert vector_store.count(LEGACY_COLLECTION) == before_legacy
    assert vector_store.delete_by_file(versioned_collection, "file-kb1") > 0
    assert vector_store.count(LEGACY_COLLECTION) == before_legacy


def test_p8_1_version_lifecycle_exactly_one_active(tmp_path: Path) -> None:
    """Registry lifecycle: create/building, mark ready, activate, atomic retire
    of prior active, illegal transitions, fallback, and restart durability."""
    from app.domain.knowledge_base.index_registry import LEGACY_COLLECTION

    registry = _registry(tmp_path / "state.db")

    v1 = registry.create_version("kb1", embedding_fingerprint="embed-a")
    assert v1["version"] == 1
    assert v1["status"] == "building"
    assert v1["collection"] == "kb_kb1_v1"
    try:
        registry.activate(v1["index_id"])
    except ValueError:
        pass
    else:
        raise AssertionError("building versions must not activate")

    registry.mark_ready(v1["index_id"], chunk_count=2, validation={"ok": True})
    registry.activate(v1["index_id"])
    assert registry.active_collection("kb1") == "kb_kb1_v1"
    assert [row["status"] for row in registry.list("kb1")].count("active") == 1

    v2 = registry.create_version("kb1")
    registry.mark_ready(v2["index_id"], chunk_count=3)
    registry.activate(v2["index_id"])
    rows = registry.list("kb1")
    assert [row["status"] for row in rows].count("active") == 1
    assert next(row for row in rows if row["index_id"] == v1["index_id"])["status"] == "retired"
    assert registry.active_collection("kb1") == "kb_kb1_v2"

    try:
        registry.mark_ready("missing", chunk_count=1)
    except KeyError:
        pass
    else:
        raise AssertionError("unknown versions must raise KeyError")
    assert registry.active_collection("kb-with-no-rows") == LEGACY_COLLECTION

    restarted = _registry(tmp_path / "state.db")
    assert restarted.active_collection("kb1") == "kb_kb1_v2"
    assert restarted.list("kb1") == rows


def test_p8_2_rebuild_job_and_validation_report(tmp_path: Path) -> None:
    """Rebuild creates a new ready version in a new collection, leaves the old
    collection untouched, and stores per-file counts plus sample hit comparison."""
    from app.application.ingestion.index_rebuild_service import IndexRebuildService
    from app.application.ingestion.ingestion_service import IngestionService
    from app.domain.ingestion.job_store import InMemoryIngestionJobStore
    from app.domain.ingestion.models import IngestionJob
    from app.domain.knowledge_base.index_registry import LEGACY_COLLECTION
    from app.domain.table_facts.repository import InMemoryTableFactRepository
    from app.infrastructure.storage.file_store import FileStore
    from app.infrastructure.vector.memory_store import InMemoryVectorStore

    registry = _registry(tmp_path / "state.db")
    v1 = registry.create_version("kb1")
    registry.mark_ready(v1["index_id"], chunk_count=0)
    registry.activate(v1["index_id"])
    vector_store = InMemoryVectorStore()
    file_store = FileStore(tmp_path / "raw")
    jobs = InMemoryIngestionJobStore()
    facts = InMemoryTableFactRepository()
    ingestion = IngestionService(
        _ParserRouter(),
        vector_store,
        facts,
        collection=LEGACY_COLLECTION,
        collection_resolver=registry.active_collection,
    )
    for index, text in enumerate(
        ("alpha first file with enough chars", "beta second file with enough chars"),
        start=1,
    ):
        file_id = f"file-{index}"
        path = file_store.save("kb1", file_id, text.encode("utf-8"), suffix=".txt")
        job = IngestionJob(
            job_id=f"job-{index}",
            kb_id="kb1",
            file_id=file_id,
            file_name=f"{file_id}.txt",
            content_type="text/plain",
        )
        jobs[job.job_id] = job
        ingestion.ingest(job, str(path))

    old_collection = v1["collection"]
    old_count = vector_store.count(old_collection)
    assert old_count > 0

    rebuilt = IndexRebuildService(
        registry=registry,
        ingestion_service=ingestion,
        vector_store=vector_store,
        jobs=jobs,
        file_store=file_store,
    ).rebuild("kb1")

    assert rebuilt["version"] == 2
    assert rebuilt["status"] == "ready"
    assert rebuilt["collection"] != old_collection
    assert vector_store.count(old_collection) == old_count
    assert rebuilt["chunk_count"] > 0
    report = rebuilt["validation_json"]
    assert set(report["per_file_chunk_counts"]) == {"file-1", "file-2"}
    assert len(report["sample_query_hits"]) >= 1
    assert {"query", "old_hits", "new_hits"} <= set(report["sample_query_hits"][0])
    assert registry.active_collection("kb1") == old_collection


def test_p8_3_manifest_carries_real_index_versions(tmp_path: Path, monkeypatch) -> None:
    """Release manifest index_map uses active index ids; KBs without versions
    map to 'legacy'; manifest_hash still verifies with the existing formula."""
    from app.application.bootstrap.container import get_container
    from app.application.observability.release_service import compute_manifest_hash
    from app.core import app_config, config
    from app.domain.knowledge_base.index_registry import IndexVersionRegistry
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
    from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry

    repo_root = Path(__file__).resolve().parents[4]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from scripts.release.snapshot import build_manifest

    db_path = tmp_path / "state.db"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PERSISTENCE_BACKEND", "sqlite")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    config.get_settings.cache_clear()
    app_config.get_app_config.cache_clear()
    get_container.cache_clear()

    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    sessions = make_session_factory(engine)
    kb_registry = SqliteKnowledgeRegistry(sessions)
    kb_registry.create("kb1", "Versioned KB")
    kb_registry.create("kb2", "Legacy KB")
    versions = IndexVersionRegistry(sessions)
    v1 = versions.create_version("kb1")
    versions.mark_ready(v1["index_id"], chunk_count=1)
    versions.activate(v1["index_id"])

    manifest = build_manifest(notes="p8 test")
    assert manifest["index_map"] == {"kb1": v1["index_id"], "kb2": "legacy"}
    assert manifest["manifest_hash"] == compute_manifest_hash(manifest)


def _registry(db_path: Path):
    from app.domain.knowledge_base.index_registry import IndexVersionRegistry
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory

    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    return IndexVersionRegistry(make_session_factory(engine))


def _write_text(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


class _ParserRouter:
    def select(self, _content_type: str, _file_name: str):
        return _TextParser()


class _TextParser:
    def parse(self, path: str, *, file_id: str, file_name: str, content_type: str):
        from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument

        text = Path(path).read_text(encoding="utf-8")
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=[ParsedBlock(block_id="b1", text=text, source_span="file")],
            tables=[],
        )
