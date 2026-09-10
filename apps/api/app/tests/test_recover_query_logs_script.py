from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "maintenance" / "recover_query_logs.py"
spec = importlib.util.spec_from_file_location("recover_query_logs", SCRIPT)
assert spec is not None and spec.loader is not None
recovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "app.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE users (user_id TEXT, username TEXT, display_name TEXT, department TEXT);
            CREATE TABLE chat_sessions (session_id TEXT, owner_actor_id TEXT);
            CREATE TABLE chat_messages (
                session_id TEXT, actor_id TEXT, role TEXT, ordinal INTEGER,
                delivery_status TEXT, request_id TEXT, content TEXT,
                structured_result_json TEXT, created_at TEXT
            );
            INSERT INTO users VALUES ('actor-1', 'hr-user', '张三', '人事部');
        """)
    return path


def add_pair(
    database,
    *,
    request="request-1",
    session="session-1",
    owner="actor-1",
    actor="actor-1",
    status="complete",
    ordinal=2,
    answer="已完成查询",
):
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO chat_sessions VALUES (?, ?)", (session, owner))
        for role, index, request_id, content in (
            ("user", 1, None, "查询 13800138000 的记录"),
            ("assistant", ordinal, request, answer),
        ):
            db.execute(
                "INSERT INTO chat_messages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session,
                    actor,
                    role,
                    index,
                    status,
                    request_id,
                    content,
                    None,
                    "2026-09-10T03:00:00+00:00",
                ),
            )


def test_dry_run_is_read_only_and_reports_missing_records(database, tmp_path):
    add_pair(database)
    original = database.read_bytes()
    log_file = tmp_path / "uncreated" / "queries.jsonl"
    result = recovery.recover(database, log_file)
    assert result["missing_records"] == 1
    assert result["appended"] == 0
    assert not log_file.parent.exists()
    assert database.read_bytes() == original
    assert recovery.build_parser().parse_args([]).apply is False


def test_apply_is_append_only_idempotent_and_marks_unknown_metrics(database, tmp_path):
    add_pair(database)
    add_pair(database, request="existing", session="session-2")
    log_file = tmp_path / "queries.jsonl"
    original = b'{"request_id":"existing","latency_ms":777,"custom":"retained"}'
    log_file.write_bytes(original)
    result = recovery.recover(database, log_file, apply=True)
    assert result["appended"] == 1
    assert result["already_recorded"] == 1
    assert log_file.read_bytes().startswith(original + b"\n")
    record = json.loads(log_file.read_text(encoding="utf-8").splitlines()[1])
    assert record["actor_id"] == "actor-1"
    assert record["actor_username"] == "hr-user"
    assert record["actor_display_name"] == "张三"
    assert record["actor_department"] == "人事部"
    assert record["session_id"] == "session-1"
    assert record["standalone_query"] == "查询 [phone] 的记录"
    assert record["record_source"] == "session_history"
    assert record["latency_ms"] == 0
    assert record["route"] == "historical"
    assert "RUNTIME_METRICS_UNAVAILABLE" in record["reason_codes"]
    before_retry = log_file.read_bytes()
    assert recovery.recover(database, log_file, apply=True)["appended"] == 0
    assert log_file.read_bytes() == before_retry


@pytest.mark.parametrize(
    "kwargs",
    [
        {"owner": "other-user"},
        {"status": None},
        {"status": "failed"},
        {"status": "pending"},
        {"ordinal": 3},
    ],
)
def test_ownership_and_completion_must_be_provable(database, kwargs):
    add_pair(database, **kwargs)
    assert recovery.recovery_candidates(database)[0] == []


def test_conflicting_user_request_and_ambiguous_assistant_request_are_skipped(database):
    add_pair(database, request="duplicate", session="one")
    add_pair(database, request="duplicate", session="two", status="failed")
    add_pair(database, request="conflicting", session="three")
    with sqlite3.connect(database) as db:
        db.execute(
            "UPDATE chat_messages SET request_id='wrong' WHERE session_id='three' AND role='user'"
        )
    records, skipped = recovery.recovery_candidates(database)
    assert records == []
    assert skipped["ambiguous_pairs"] == 1


def test_unvalidated_structured_metadata_is_never_exported(database):
    add_pair(database, answer="")
    with sqlite3.connect(database) as db:
        db.execute(
            "UPDATE chat_messages SET structured_result_json=? WHERE role='assistant'",
            (
                json.dumps(
                    {
                        "version": "message-structured-result.v2",
                        "answer_view_model": {
                            "request_id": "request-1",
                            "schema_version": "answer-view-model.v2",
                            "blocks": [{"kind": "summary", "body": "unverified text"}],
                            "metadata": {"secret": "must never be exported"},
                        },
                    }
                ),
            ),
        )
    records, skipped = recovery.recovery_candidates(database)
    assert records == []
    assert skipped["empty_answers"] == 1


def test_malformed_existing_log_aborts_without_writing(database, tmp_path):
    add_pair(database)
    log_file = tmp_path / "queries.jsonl"
    log_file.write_bytes(b"{broken json")
    with pytest.raises(ValueError):
        recovery.recover(database, log_file, apply=True)
    assert log_file.read_bytes() == b"{broken json"
