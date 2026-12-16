"""Offline comparison with synthetic records; never use a developer's database."""

import json
import sqlite3
import sys
from contextlib import closing
from types import SimpleNamespace

import pytest

from scripts.evaluation import compare_ingestion_records as audit
from app.domain.ingestion.parsers.advanced import RawTable
from app.domain.ingestion.parsers.base import ParsedBlock, ParsedTable, ParsedTableRow


def record(key, text, **meta):
    return audit.VectorRecord(id=key, text=text, metadata=meta)


def test_identical_text_at_different_rows_and_tables_has_distinct_evidence():
    def row(table, line):
        return record(
            f"{table}:{line}",
            "strength=2 MPa",
            chunk_type="table_text",
            table_id=table,
            row_id=line,
            page=3,
        )

    original = row("t1", "r1")
    result = audit.compare([original], [original, row("t1", "r2"), row("t2", "r2")])
    assert result["tables_newly_represented"] == 1
    assert result["added_equal_row_in_other_table"] == result["added_equal_row_in_same_table"] == 1
    lost = audit.compare([original], [])
    assert lost["tables_missing"] == lost["removed"] == 1
    assert lost["published_table_pages"] == [3]
    with pytest.raises(ValueError, match="Duplicate"):
        audit.compare([original], [original, original])


def test_pdf_diagnostic_excludes_ocr_pages_and_preserves_stdout(monkeypatch, capsys):
    monkeypatch.setattr(
        audit.PdfTextParser, "read_pages", lambda *_: (SimpleNamespace(tables=[]), {3}, {})
    )

    def extract(*_):
        print("layout suggestion")
        return [RawTable(page=i, raw_matrix=[["order"], ["example"]]) for i in [2, 3]]

    monkeypatch.setattr(audit.PymupdfTableExtractor, "extract", extract)
    parsed, missing = audit._pdf_candidate("example.pdf")
    assert missing == {3}
    assert [t.page for t in parsed.tables] == [2]
    assert capsys.readouterr().out == ""


def test_pdf_caption_is_distinct_from_changed_values_or_locations():
    old = record("row", "row: a=1", chunk_type="table_text", page=2)
    title = "table_title: page:2:table:0\n"
    new = record("row", title + old.text, **old.metadata)
    stats = audit.compare([old], [new])
    assert stats["pdf_caption_only_rows"] == 1 and stats["unchanged_table_rows"] == 0
    assert audit.compare([old], [old])["unchanged_table_rows"] == 1
    changed = record("row", title + "row: a=2", **old.metadata)
    moved = record("row", new.text, chunk_type="table_text", page=3)
    for other in (changed, moved):
        assert audit.compare([old], [other])["pdf_caption_only_rows"] == 0


def test_repacked_text_retains_order_but_not_starting_block():
    a, b, c = "a" * 300, "b" * 300, "c" * 25
    blocks = [ParsedBlock(block_id=str(i), text=t) for i, t in enumerate([a, b, c])]

    def prose(i, start, text):
        return record(f"d:prose:{i}", text, chunk_type="prose", block_id=str(start))

    old = [prose(0, 0, a + "\n" + b), prose(1, 2, c)]
    new = [prose(0, 0, a), prose(1, 1, b + "\n" + c)]
    assert audit._legacy_packing_matches(blocks, old)
    assert not audit._legacy_packing_matches(blocks, new)
    result = audit.compare(old, new[::-1])
    assert result["prose_changed"] == 2
    assert result["relocated"] == 1
    assert result["joined_prose_identical"]
    assert not audit.compare(old, new[:1])["joined_prose_identical"]


def test_normalized_values_cannot_lose_units_or_change_dash_to_zero():
    row = ParsedTableRow(row_id="r1", source_span="t:r1", cells={"强度 MPa": "12", "模量 GPa": "-"})
    table = ParsedTable(table_id="t", rows=[row])
    bad = record(
        "bad",
        "row: 强度 MPa=120; 模量 GPa=0",
        chunk_type="table_text",
        table_id="t",
        row_id="r1",
        source_span="t:r2",
    )
    stats = audit._row_quality([table], [bad])
    assert stats["missing_named_values"] == stats["recognized_unit_values"] == 2
    assert stats["dash_values"] == stats["source_span_mismatches"] == 1
    assert audit._row_quality([table], [])["missing_rows"] == 1


def test_active_input_requires_consistent_document_scope_and_version():
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE knowledge_bases (kb_id,active_release_id,status,emergency_disabled);
            INSERT INTO knowledge_bases VALUES ('k','p','active',0);
            CREATE TABLE knowledge_base_releases (kb_id,release_id,document_index_version_id,
                content_version_id,status,release_number,table_fact_index_version_id);
            INSERT INTO knowledge_base_releases VALUES ('k','p','i','v','ready',3,'t');
            CREATE TABLE index_versions (kb_id,index_id,content_version_id,status,content_manifest_hash);
            INSERT INTO index_versions VALUES ('k','i','v','ready','m');
            CREATE TABLE knowledge_base_content_versions (kb_id,content_version_id,manifest_hash,status);
            INSERT INTO knowledge_base_content_versions VALUES ('k','v','m','ready');
            CREATE TABLE knowledge_base_table_fact_index_versions (kb_id,table_fact_index_version_id,
                content_version_id,status,content_manifest_hash,artifact_hash);
            INSERT INTO knowledge_base_table_fact_index_versions VALUES ('k','t','v','ready','m','a');
            CREATE TABLE knowledge_base_content_manifest_items (kb_id,content_version_id,document_id,
                revision_id,revision_number,content_hash,display_name,enabled);
            INSERT INTO knowledge_base_content_manifest_items VALUES ('k','v','d','r',1,'h','x.docx',1);
            CREATE TABLE knowledge_base_documents (kb_id,document_id,tombstoned_at,emergency_disabled);
            INSERT INTO knowledge_base_documents VALUES ('k','d',NULL,0);
            CREATE TABLE document_revisions (kb_id,document_id,revision_id,revision_number,
                content_hash,storage_ref,media_type);
            INSERT INTO document_revisions VALUES ('k','d','r',1,'h','ref','docx');
            CREATE TABLE vector_records (collection,kb_id,file_id,record_id,text,metadata_json);
        """)
        meta = dict(
            kb_id="k",
            file_id="d",
            document_id="d",
            enabled=True,
            raw_content_hash="h",
            revision_content_hash="h",
            revision_id="r",
            revision_number=1,
            content_version_id="v",
            content_manifest_hash="m",
        )
        db.execute(
            "INSERT INTO vector_records VALUES (?, 'k','d','id','body',?)",
            (audit._candidate_collection_name("i", "m"), json.dumps(meta)),
        )
        row, records = audit.active_input(db, "k", "d")
        assert records[0].text == "body"
        invalid = SimpleNamespace(kb_id="k", artifact_hash="stale")
        artifacts = SimpleNamespace(resolve_table_fact_index_artifact=lambda *_: (invalid, []))
        with pytest.raises(ValueError, match="table facts"):
            audit._fact_delta(artifacts, row, "k", "d", [])
        db.execute(
            "UPDATE vector_records SET metadata_json=?",
            (json.dumps(meta | {"revision_id": "old"}),),
        )
        with pytest.raises(ValueError, match="source version"):
            audit.active_input(db, "k", "d")
        db.execute("UPDATE knowledge_base_documents SET emergency_disabled=1")
        with pytest.raises(ValueError, match="enabled document"):
            audit.active_input(db, "k", "d")


@pytest.mark.parametrize("extension", ["-wal", "-journal"])
def test_refuse_unstable_snapshot_before_open(tmp_path, monkeypatch, extension):
    snapshot = tmp_path / "example.db"
    snapshot.touch()
    (tmp_path / ("example.db" + extension)).touch()
    monkeypatch.setattr(
        sys, "argv", ["audit", "--snapshot", str(snapshot), "--kb", "k", "--document", "d"]
    )
    monkeypatch.setattr(
        sqlite3, "connect", lambda *_args, **_kwargs: pytest.fail("opened unstable snapshot")
    )
    with pytest.raises(ValueError, match="quiescent"):
        audit.main()


def test_changed_snapshot_cannot_emit_partial_results(tmp_path, monkeypatch, capsys):
    snapshot = tmp_path / "example.db"
    snapshot.touch()
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    monkeypatch.setattr(
        sys, "argv", ["audit", "--snapshot", str(snapshot), "--kb", "k", "--document", "d"]
    )
    states = iter([1, 2])
    monkeypatch.setattr(audit, "_snapshot_state", lambda _: next(states))
    monkeypatch.setattr(audit, "audit", lambda *_: {"records": 1})
    with pytest.raises(SystemExit) as exc:
        audit.main()
    assert exc.value.code == 2
    assert not capsys.readouterr().out
