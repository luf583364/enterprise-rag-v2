"""P8 gate — KB / 索引版本化 (docs/decisions/p7_p11_execution_plan.md §P8).

Same rules as test_gate_p0 (pins stay green; skip-marked specs are the phase
contract, placeholder bodies replaced per the 2026-07-02 ruling).
"""

from __future__ import annotations

import pytest


# --- contract pins (keep green throughout) -----------------------------------


def test_collection_naming_law_locked() -> None:
    """kb_{kb_id}_v{n} + the legacy fallback name are load-bearing constants
    (manifests, exporters, and rollback all key off them)."""
    from app.domain.knowledge_base.index_registry import LEGACY_COLLECTION, collection_name

    assert collection_name("kb1", 2) == "kb_kb1_v2"
    assert LEGACY_COLLECTION == "kb_default"


# --- acceptance spec (Codex: implement, then remove skip) ---------------------


@pytest.mark.skip(reason="P8-0 Codex: per-KB collection routing with legacy fallback")
def test_p8_0_per_kb_collection_routing(tmp_path) -> None:
    """The routing seam: RetrievalPlanner gains a collection_resolver
    (Callable[[str | None], str]; None → default collection — constructor
    stays backward-compatible, every existing test passes unmodified).
    With a container whose registry has an ACTIVE index version for kb1:
    (1) uploading a file to kb1 upserts into that version's collection (assert
    vector_store.count(versioned_collection) > 0 and count(kb_default)
    unchanged); (2) a doc-route chat against kb1 retrieves from the versioned
    collection (citations non-empty); (3) a KB with NO version rows keeps
    reading/writing kb_default — pre-P8 data works with zero migration;
    (4) admin delete/reprocess for a versioned KB's file touches the versioned
    collection, not kb_default."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P8-1 Codex: version lifecycle, exactly one active")
def test_p8_1_version_lifecycle_exactly_one_active(tmp_path) -> None:
    """IndexVersionRegistry over a temp DB: create_version(kb1) → v1
    (building, collection kb_kb1_v1); mark_ready(v1, chunk_count=N) →
    activate(v1) → active. create_version(kb1) again → v2; activating v2
    (after ready) retires v1 ATOMICALLY — list(kb1) shows exactly one
    'active' at every point; active_collection(kb1) tracks the flip;
    activate on a 'building' version raises ValueError; unknown index_id
    raises KeyError; active_collection for a KB with no rows returns
    LEGACY_COLLECTION. Restart contract: a new registry over the same DB
    file sees identical state."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P8-2 Codex: rebuild job + validation report")
def test_p8_2_rebuild_job_and_validation_report(tmp_path) -> None:
    """Seed kb1 with 2 raw files ingested under v1 (active). Trigger a rebuild
    (the P8-2 entrypoint — reuses IngestionService + the P1-1 stage/progress/
    logs machinery) → a NEW version v2 in a NEW collection: v1's collection
    row-for-row untouched (rollback asset — assert its count unchanged),
    v2.chunk_count > 0, v2.validation_json holds the report {per-file chunk
    counts, old-vs-new sample-query hit comparison for >=1 real query} and
    v2 lands in 'ready' (NOT auto-activated — activation is the explicit
    human/gate step)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")


@pytest.mark.skip(reason="P8-3 Codex: manifest index_map carries real versions")
def test_p8_3_manifest_carries_real_index_versions(tmp_path) -> None:
    """With a registry holding an active version for kb1:
    scripts/release/snapshot.py build_manifest()'s index_map maps kb1 → that
    version's index_id (the P6 count-hash placeholder is gone); a KB with no
    versions maps to 'legacy'; manifest_hash still verifies via
    release_service.compute_manifest_hash (formula unchanged — only the
    values changed)."""
    raise AssertionError("spec placeholder — Codex replaces with the real flow")
