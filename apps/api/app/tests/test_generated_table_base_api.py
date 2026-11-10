from datetime import UTC, datetime, timedelta
from hashlib import sha256
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from app.api import bounded_agent as api
from app.application.orchestration import bounded_agent_online as online
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
from app.schemas.chat import ChatRequest
from app.schemas.events import AgentFilesEvent
from app.tests.test_generated_table_edit import original


@pytest.fixture
def bound(tmp_path, monkeypatch):
    store = AgentRunStore(tmp_path / "runs")
    request = ChatRequest(
        message="edit",
        session_id="session",
        attachment_refs=["att_current"],
        client_correlation_id="old",
        expected_session_revision=0,
    )
    old, _ = store.bind("actor", request, 300)
    draft = original()
    columns = list(draft.claims[0].record_set.columns)
    rows = [list(row) for claim in draft.claims for row in claim.record_set.rows]
    file = store.path(old["run_id"]) / "analysis.xlsx"
    book = Workbook()
    book.active.title = "Actions"
    for row in [columns, *rows]:
        book.active.append(row)
    book.save(file)
    book.close()
    digest = sha256(file.read_bytes()).hexdigest()
    artifact = dict(
        artifact_id="analysis",
        filename=file.name,
        sha256=digest,
        columns=columns,
        rows=rows,
        url=f"/api/chat/agent-runs/{old['run_id']}/files/analysis",
    )
    pinned_source = {
        "att_current": dict(content_sha256=sha256(b"original").hexdigest(), source_version="v1")
    }
    store.update(
        old["run_id"],
        status="completed",
        analysis_draft=draft.model_dump(mode="json"),
        files=[artifact],
        sources=pinned_source,
    )
    request = request.model_copy(update={"client_correlation_id": "current"})
    current, _ = store.bind("actor", request, 300)
    manifest = AgentFilesEvent(
        run_id=old["run_id"],
        session_id="session",
        files=[{key: artifact[key] for key in ("artifact_id", "filename", "sha256", "url")}],
    )
    state = SimpleNamespace(readable=True)

    def read_original(*_, **__):
        if not state.readable:
            raise PermissionError("revoked")
        return SimpleNamespace(created_at="v1"), b"original"

    principal = SimpleNamespace(user_id="actor", session_id="auth")
    actor = SimpleNamespace(actor_id="actor", has_capability=lambda _: False)
    identities = SimpleNamespace(
        authorization=SimpleNamespace(resolve=lambda _: actor),
        store=SimpleNamespace(
            get_session=lambda _: SimpleNamespace(
                revoked_at=None, expires_at=datetime.now(UTC) + timedelta(hours=1)
            )
        ),
    )
    container = SimpleNamespace(
        chat_attachment_store=SimpleNamespace(read_owned_original=read_original),
        data_query_rule_service=SimpleNamespace(list_rules=lambda **_: []),
    )
    sources = SimpleNamespace(latest_generated_files=manifest, bind_agent_attachment=lambda _: None)
    monkeypatch.setattr(api, "get_identity_service", lambda _: identities)
    monkeypatch.setattr(
        online, "sessions", lambda *_: SimpleNamespace(current_revision=lambda _: 0)
    )
    monkeypatch.setitem(
        sys.modules,
        "app.application.orchestration.bounded_chat_agent",
        SimpleNamespace(BoundedChatAgent=lambda **kwargs: SimpleNamespace(**kwargs)),
    )
    monkeypatch.setattr(
        store, "list", lambda *_: (_ for _ in ()).throw(AssertionError("must not enumerate runs"))
    )
    agent = api.build_agent(
        (store, current["run_id"]),
        request,
        principal,
        container,
        SimpleNamespace(flags=SimpleNamespace(bounded_goal_selection_v1=False)),
        sources,
    )
    return SimpleNamespace(
        store=store,
        old=old["run_id"],
        current=current["run_id"],
        file=file,
        sources=sources,
        artifact=artifact,
        agent=agent,
        state=state,
        rows=rows,
    )


def test_reopens_only_registered_verified_workbook_and_pins_it_once(bound):
    bases = bound.agent.read_generated_tables("att_current")
    assert len(bases) == 1
    assert [list(row.values) for row in bases[0].rows] == bound.rows
    assert all(row.source_refs == ("att_current",) for row in bases[0].rows)
    assert bound.agent.read_generated_tables("att_current") == bases
    assert bound.store.read(bound.current)["base_files"] == [
        dict(run_id=bound.old, artifact_id="analysis", sha256=bound.artifact["sha256"])
    ]


@pytest.mark.parametrize("case", ["no_history", "legacy_query"])
def test_absent_manifest_or_non_analysis_file_is_not_a_table_base(bound, case):
    if case == "no_history":
        bound.sources.latest_generated_files = None
    else:
        bound.store.update(bound.old, analysis_draft=None)
    assert bound.agent.read_generated_tables("att_current") == ()
    assert not bound.store.read(bound.current).get("base_files")


@pytest.mark.parametrize("mixed", [False, True])
def test_old_table_for_another_source_does_not_block_a_legitimate_current_file_read(bound, mixed):
    draft = bound.store.read(bound.old)["analysis_draft"]
    for claim in draft["claims"][:1] if mixed else draft["claims"]:
        claim["source_refs"] = ["att_other"]
    bound.store.update(bound.old, analysis_draft=draft)
    assert bound.agent.read_generated_tables("att_current") == ()
    assert not bound.store.read(bound.current).get("base_files")


@pytest.mark.parametrize(
    "case",
    [
        "revoked",
        "different_actor",
        "different_session",
        "failed",
        "file_changed",
        "manifest_hash",
        "state_rows",
        "unbound_rows",
        "tool_scope",
    ],
)
def test_base_rejects_changed_permissions_identity_files_cells_or_source_scope(bound, case):
    if case == "revoked":
        bound.state.readable = False
    elif case == "different_actor":
        bound.store.update(bound.old, actor_id="foreign")
    elif case == "different_session":
        bound.store.update(bound.old, session_id="foreign")
    elif case == "failed":
        bound.store.update(bound.old, status="failed")
    elif case == "file_changed":
        bound.file.write_bytes(b"changed")
    elif case == "manifest_hash":
        value = bound.sources.latest_generated_files.model_dump(mode="json")
        value["files"][0]["sha256"] = "0" * 64
        bound.sources.latest_generated_files = AgentFilesEvent.model_validate(value)
    elif case == "state_rows":
        artifact = {**bound.artifact, "rows": [["changed", *bound.rows[0][1:]], *bound.rows[1:]]}
        bound.store.update(bound.old, files=[artifact])
    elif case == "unbound_rows":
        draft = bound.store.read(bound.old)["analysis_draft"]
        draft["claims"][0]["record_set"]["rows"][0][0] = "changed"
        bound.store.update(bound.old, analysis_draft=draft)
    with pytest.raises((HTTPException, PermissionError, ValueError)):
        bound.agent.read_generated_tables("att_other" if case == "tool_scope" else "att_current")
    assert not bound.store.read(bound.current).get("base_files")
