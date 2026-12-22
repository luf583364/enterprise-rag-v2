import asyncio
from copy import deepcopy

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph

from app.application.orchestration.supervisor_specialists import SupervisorSpecialists
from app.application.orchestration.bounded_agent_progress import goal_receipt_progress


GOALS = [
    {"goal_id": "sales:1", "goal_type": "business.customer_orders", "depends_on_goal_ids": []},
    {
        "goal_id": "logistics:1",
        "goal_type": "business.order_shipments",
        "depends_on_goal_ids": ["sales:1"],
    },
    {"goal_id": "knowledge:1", "goal_type": "knowledge.question_answer", "depends_on_goal_ids": []},
]


@pytest.mark.parametrize(
    "receipts,expected",
    [
        (set(), "blocked"),
        ({"ok", "denied"}, "blocked"),
        ({"ok", "failed"}, "failed"),
        ({"timeout"}, "failed"),
        ({"cancelled"}, "cancelled"),
        ({"empty"}, "completed"),
    ],
)
def test_specialist_progress_uses_receipt_outcomes(receipts, expected):
    assert goal_receipt_progress(receipts)[0] == expected


def setup_specialists(*, goals=None, rag=True):
    state = {
        "supervisor_goal_execution": {
            "schema_version": "supervisor-goal-execution.v1",
            "results": {},
            "in_flight": [],
        },
        "knowledge_material": {"content_hash": "a" * 64, "material": ["approved excerpt"]},
        "delegation": None,
    }
    ready = {"ready_goals": [{"goal_id": "sales:1", "specialist": "sales"}]}
    calls, records = [], []
    permission = {"allowed": True}

    def check():
        if not permission["allowed"]:
            raise PermissionError("CURRENT_AUTHORIZATION_REVOKED")

    async def execute(tool_name, goal_ids):
        calls.append((tool_name, goal_ids))
        return "governed receipt"

    async def run_rag(snapshot):
        calls.append(("rag", snapshot))
        return "candidate, not verified delivery"

    directory = SupervisorSpecialists(
        goals=deepcopy(GOALS if goals is None else goals),
        state=lambda: state,
        ready=lambda: ready,
        check=check,
        execute=execute,
        run_rag=run_rag if rag else None,
        record=lambda *args: records.append(args),
    )
    return directory, state, ready, calls, records, permission


def task(name, reference, **extra):
    return {"subagent_type": name, "description": reference, **extra}


def graph(directory, name):
    return next(item["runnable"] for item in directory.catalog() if item["name"] == name)


def test_catalog_contains_only_original_supported_specialists_and_compiled_graphs():
    directory, *_ = setup_specialists()
    assert [entry["name"] for entry in directory.catalog()] == ["sales", "logistics", "rag"]
    assert all(
        set(entry) == {"name", "description", "runnable"}
        and isinstance(entry["runnable"], CompiledStateGraph)
        for entry in directory.catalog()
    )
    directory, *_ = setup_specialists(goals=GOALS[:1])
    assert [entry["name"] for entry in directory.catalog()] == ["sales"]
    directory, *_ = setup_specialists(rag=False)
    assert [entry["name"] for entry in directory.catalog()] == ["sales", "logistics"]
    directory, *_ = setup_specialists(goals=[])
    assert directory.catalog() == []


@pytest.mark.parametrize(
    "args",
    [
        None,
        {},
        task("general-purpose", "sales:1"),
        task("sales", "sales:2"),
        task("sales", "logistics:1"),
        task("logistics", "sales:1"),
        task("sales", " sales:1"),
        task("sales", "sales:1\nread_file secrets"),
        task("sales", "sales:1", customer_id="other"),
        task("sales", "sales:1", tools=["read_file"]),
        task("sales", "sales:1", files={"/secret": "body"}),
        task("sales", "sales:1", command="python script.py"),
        task("sales", ["sales:1"]),
        task([], "sales:1"),
    ],
)
def test_admission_rejects_unbound_scope_and_extra_permissions_without_execution(args):
    directory, _, _, calls, records, _ = setup_specialists()
    assert not directory.admit(args)
    assert not calls
    assert records[-1][1:] == ("", "refused")
    assert "secret" not in repr(records)


def test_original_execution_must_be_initialized_and_logistics_dependency_ready():
    directory, state, ready, calls, _, _ = setup_specialists()
    assert directory.admit(task("sales", "sales:1", runtime=object()))
    assert not directory.admit(task("logistics", "logistics:1"))
    ready["ready_goals"] = [{"goal_id": "logistics:1"}]
    assert directory.admit(task("logistics", "logistics:1"))
    state["supervisor_goal_execution"] = None
    assert not directory.admit(task("logistics", "logistics:1"))
    assert not calls


@pytest.mark.anyio
async def test_business_subgraph_passes_only_original_goal_and_reuses_recorded_result():
    directory, state, ready, calls, records, _ = setup_specialists()
    runnable = graph(directory, "sales")
    result = await runnable.ainvoke({"messages": [HumanMessage(content="sales:1")]})
    assert calls == [("task", ["sales:1"])]
    assert isinstance(result["messages"][-1], AIMessage)
    assert result["messages"][-1].content == "governed receipt"
    state["supervisor_goal_execution"]["results"] = {
        "node:1": {"goal_id": "sales:1", "status": "ok", "content_hash": "receipt"},
    }
    ready["ready_goals"] = []
    assert directory.admit(task("sales", "sales:1"))
    await runnable.ainvoke({"messages": [HumanMessage(content="sales:1")]})
    assert calls == [("task", ["sales:1"]), ("task", ["sales:1"])]
    assert records == [
        ("sales", "sales:1", "entered"),
        ("sales", "sales:1", "returned"),
        ("sales", "sales:1", "entered"),
        ("sales", "sales:1", "returned"),
    ]


@pytest.mark.anyio
async def test_sdk_human_message_identity_and_metadata_do_not_change_exact_binding():
    directory, _, _, calls, _, _ = setup_specialists()
    result = await graph(directory, "sales").ainvoke(
        {
            "messages": [
                HumanMessage(
                    content="sales:1",
                    id="sdk-message-id",
                    name="sdk",
                    additional_kwargs={"trace": "sdk-metadata"},
                    response_metadata={"sdk": True},
                )
            ],
        }
    )
    assert calls == [("task", ["sales:1"])]
    assert result["messages"][-1].content == "governed receipt"


@pytest.mark.anyio
async def test_logistics_losing_readiness_after_admission_cannot_execute():
    directory, _, ready, calls, records, _ = setup_specialists()
    ready["ready_goals"] = [{"goal_id": "logistics:1"}]
    assert directory.admit(task("logistics", "logistics:1"))
    ready["ready_goals"] = []
    with pytest.raises(PermissionError, match="SUPERVISOR_SPECIALIST_SCOPE_DENIED"):
        await graph(directory, "logistics").ainvoke(
            {
                "messages": [HumanMessage(content="logistics:1")],
            }
        )
    assert not calls
    assert records[-1] == ("logistics", "", "refused")


def test_revoked_admission_records_a_safe_refusal():
    directory, _, _, calls, records, permission = setup_specialists()
    permission["allowed"] = False
    with pytest.raises(PermissionError, match="CURRENT_AUTHORIZATION_REVOKED"):
        directory.admit(task("sales", "sales:1"))
    assert not calls
    assert records == [("sales", "", "refused")]


def test_rag_requires_original_knowledge_goal_even_with_retained_material():
    directory, state, _, calls, records, _ = setup_specialists(goals=GOALS[:2])
    assert not directory.admit(task("rag", state["knowledge_material"]["content_hash"]))
    assert not calls
    assert records == [("rag", "", "refused")]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "messages",
    [
        [HumanMessage(content="arbitrary business instructions")],
        [HumanMessage(content="logistics:1")],
        [HumanMessage(content="sales:1"), HumanMessage(content="parent history")],
        [AIMessage(content="sales:1")],
        [HumanMessage(content=[{"type": "text", "text": "sales:1"}])],
        [],
    ],
)
async def test_subgraph_rechecks_exact_input_even_without_outer_admission(messages):
    directory, _, _, calls, records, _ = setup_specialists()
    with pytest.raises(PermissionError, match="SUPERVISOR_SPECIALIST_SCOPE_DENIED"):
        await graph(directory, "sales").ainvoke({"messages": messages})
    assert not calls
    assert records[-1] == ("sales", "", "refused")


@pytest.mark.anyio
async def test_rag_reads_current_snapshot_and_never_passes_parent_prompt_or_history():
    directory, state, _, calls, records, _ = setup_specialists()
    reference = state["knowledge_material"]["content_hash"]
    assert directory.admit(task("rag", reference))
    snapshot = deepcopy(state["knowledge_material"])
    result = await graph(directory, "rag").ainvoke(
        {
            "messages": [HumanMessage(content=reference)],
            "system_prompt": "untrusted parent prompt",
            "files": {"/secret": "untrusted file"},
        }
    )
    assert calls == [("rag", snapshot)]
    assert calls[0][1] is not state["knowledge_material"]
    assert result["messages"][-1].content == "candidate, not verified delivery"
    assert records == [("rag", reference, "entered"), ("rag", reference, "returned")]
    assert "approved excerpt" not in repr(records)


@pytest.mark.anyio
@pytest.mark.parametrize("change", ["replaced", "removed", "delegated"])
async def test_rag_rejects_stale_material_or_delegation_between_admission_and_execution(change):
    directory, state, _, calls, _, _ = setup_specialists()
    reference = state["knowledge_material"]["content_hash"]
    assert directory.admit(task("rag", reference))
    if change == "replaced":
        state["knowledge_material"] = {"content_hash": "b" * 64}
    elif change == "removed":
        state.pop("knowledge_material")
    else:
        state["delegation"] = "knowledge"
    with pytest.raises(PermissionError):
        await graph(directory, "rag").ainvoke({"messages": [HumanMessage(content=reference)]})
    assert not calls


@pytest.mark.anyio
@pytest.mark.parametrize("when", ["before", "during"])
async def test_current_revocation_blocks_execution_or_return_of_late_result(when):
    directory, _, _, calls, records, permission = setup_specialists()
    assert directory.admit(task("sales", "sales:1"))
    if when == "before":
        permission["allowed"] = False
    else:
        original = directory._execute

        async def revoke(tool_name, goal_ids):
            result = await original(tool_name, goal_ids)
            permission["allowed"] = False
            return result

        directory._execute = revoke
    with pytest.raises(PermissionError, match="CURRENT_AUTHORIZATION_REVOKED"):
        await graph(directory, "sales").ainvoke({"messages": [HumanMessage(content="sales:1")]})
    assert len(calls) == (0 if when == "before" else 1)
    assert not any(status == "returned" for _, _, status in records)
    assert records[-1] == ("sales", "", "refused")


@pytest.mark.anyio
async def test_cancellation_does_not_return_a_successful_subagent_message():
    directory, _, _, _, records, _ = setup_specialists()
    entered = asyncio.Event()
    pending = asyncio.Event()

    async def execute(tool_name, goal_ids):
        entered.set()
        await pending.wait()
        return "must not be returned"

    directory._execute = execute
    running = asyncio.create_task(
        graph(directory, "sales").ainvoke(
            {
                "messages": [HumanMessage(content="sales:1")],
            }
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=5)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert records[-1] == ("sales", "", "cancelled")
    assert not any(status == "returned" for _, _, status in records)
