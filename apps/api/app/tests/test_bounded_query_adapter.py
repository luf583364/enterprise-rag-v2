"""The production query seam preserves the governed view, including empty results."""

from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.tests.test_bounded_chat_agent import request, setup
from app.tests.test_bounded_query_delivery import changed_view, governed_view


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("empty", [False, True])
async def test_production_query_adapter_keeps_full_view_and_rule_pin(tmp_path, monkeypatch, empty):
    import app.api.bounded_agent as api
    import app.api.data_platform as data

    view = governed_view()
    if empty:
        blocks = [
            {**block, "rows": [], "row_count": 0, "preview_row_count": 0}
            if block["kind"] == "data_table"
            else block
            for block in view.model_dump()["blocks"]
            if block["kind"] in {"data_table", "limitations"}
        ]
        view = changed_view(view, blocks=blocks)
    rule = SimpleNamespace(
        rule_id="sales_order_count",
        metric_id="sales_order_count",
        rule_version="1",
        definition_hash="a" * 64,
        source_id="sales_order_analytics",
        display_name="订单数",
        can_execute=True,
    )
    actor = SimpleNamespace(has_capability=lambda capability: True)
    identities = SimpleNamespace(authorization=SimpleNamespace(resolve=lambda principal: actor))
    rules = SimpleNamespace(list_rules=lambda **kwargs: [rule], require_query=lambda **kwargs: rule)
    monkeypatch.setattr(api, "get_identity_service", lambda settings: identities)
    monkeypatch.setattr(api, "guard", lambda *args: None)
    monkeypatch.setattr(
        api, "get_app_config", lambda: SimpleNamespace(analytics={"source_profile": "synthetic"})
    )

    async def query(*args):
        return SimpleNamespace(request_id="query-result", answer_view=view)

    monkeypatch.setattr(data, "_query", query)
    store, run = setup(tmp_path)
    agent = api.build_agent(
        (store, run),
        request(),
        object(),
        SimpleNamespace(data_query_rule_service=rules),
        Settings(_env_file=None),
        SimpleNamespace(bind_agent_attachment=lambda ref: None),
    )
    result = await agent.query("sales_order_count", "2024-06-01", "2024-08-01")
    assert result["answer_view"] == view.model_dump(mode="json")
    assert store.read(run)["rules"] == {"sales_order_count": "a" * 64}
    assert result["columns"]
    assert bool(result["rows"]) is not empty


def test_only_knowledge_citations_bind_kb_documents_and_empty_events_keep_pins(
    tmp_path, monkeypatch
):
    import app.api.bounded_agent as api
    from app.domain.agent_run.answer_view_model import CitationItemV2
    from app.schemas.events import CitationItem

    actor = SimpleNamespace(has_capability=lambda capability: False)
    identities = SimpleNamespace(authorization=SimpleNamespace(resolve=lambda principal: actor))
    monkeypatch.setattr(api, "get_identity_service", lambda settings: identities)
    monkeypatch.setattr(api, "guard", lambda *args: None)
    store, run = setup(tmp_path)
    store.update(run, knowledge_scope={"kb_ids": ["kb"]})
    looked_up = []

    def document(kb, ref):
        looked_up.append(ref)
        return object() if ref == "document" else None

    agent = api.build_agent(
        (store, run),
        request(),
        object(),
        SimpleNamespace(knowledge_base_change_store=SimpleNamespace(get_document=document)),
        Settings(_env_file=None),
        SimpleNamespace(bind_agent_attachment=lambda ref: None),
    )
    agent.pin_citations([CitationItem(citation_id="knowledge", file_id="document")])
    agent.pin_citations(
        [
            CitationItemV2(
                citation_id="attachment-citation",
                evidence_id="attachment-evidence",
                source_type="temporary_attachment",
                file_id="attachment",
            )
        ]
    )
    agent.pin_citations([])
    assert looked_up == ["document"]
    assert store.read(run)["knowledge_documents"] == [{"kb_id": "kb", "document_id": "document"}]


@pytest.mark.anyio
async def test_explicit_no_file_prevents_the_actual_query_export_effect(tmp_path):
    from app.tests.test_bounded_chat_agent import run_agent
    from app.tests.test_bounded_query_delivery import args, old_query, question

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [("fixed_monthly_query", args(excel=True)), (None, {})],
        query=old_query,
        chat_request=question("查询2025年前两个月订单数，不生成文件，不要表格。"),
    )
    assert not state["files"]
    assert not any(event.type == "agent_files" for event in events)
    assert not any(event.type == "error" for event in events)
    assert len(inputs) == 2
