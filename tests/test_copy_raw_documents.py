from scripts.migration.copy_raw_documents import copy_raw_documents


def test_copy_raw_documents_allowlist_idempotent_and_dry_run(tmp_path, capsys):
    source = tmp_path / "legacy"
    dest = tmp_path / "raw"
    (source / "docs").mkdir(parents=True)
    (source / "node_modules").mkdir()
    (source / "logs").mkdir()

    (source / "docs" / "a.docx").write_text("docx", encoding="utf-8")
    (source / "docs" / "dump.sql").write_text("sql", encoding="utf-8")
    (source / "docs" / "bad_cases.jsonl").write_text("{}", encoding="utf-8")
    (source / "docs" / "config.yaml").write_text("k: v", encoding="utf-8")
    (source / "docs" / "index.bin").write_text("vector", encoding="utf-8")
    (source / "node_modules" / "pkg.pdf").write_text("skip", encoding="utf-8")
    (source / "logs" / "old.log").write_text("skip", encoding="utf-8")

    dry_stats = copy_raw_documents(source, dest, dry_run=True)
    assert dry_stats.copied == 4
    assert not dest.exists()
    assert "DRY-RUN copy" in capsys.readouterr().out

    stats = copy_raw_documents(source, dest, dry_run=False)
    assert stats.copied == 4
    assert stats.excluded == 3
    assert (dest / "docs" / "a.docx").read_text(encoding="utf-8") == "docx"
    assert not (dest / "docs" / "index.bin").exists()
    assert not (dest / "node_modules" / "pkg.pdf").exists()

    second = copy_raw_documents(source, dest, dry_run=False)
    assert second.copied == 0
    assert second.skipped_same == 4
