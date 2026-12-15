"""Pinned Deep Agents adapter with a host-owned tool and delegation catalog."""

from importlib.metadata import version
from typing import ClassVar

from deepagents import (
    FilesystemMiddleware,
    FilesystemPermission,
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import StateBackend
from langchain.agents.middleware import wrap_tool_call
from langchain_core.messages import ToolMessage

from app.infrastructure.llm.bounded_agent_model import BoundedAgentModel


_PROFILE_ID = "enterprise-supervisor:governed"
_VERSIONS = {
    "deepagents": "0.7.38",
    "langchain": "1.5.0",
    "langchain-core": "1.8.0",
    "langgraph": "1.2.20",
    "langgraph-checkpoint": "4.3.1",
    "langgraph-checkpoint-sqlite": "3.1.3",
}

register_harness_profile(
    _PROFILE_ID,
    HarnessProfile(
        general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
        excluded_tools=frozenset({"read_file"}),
        excluded_middleware=frozenset({"SummarizationMiddleware", "PatchToolCallsMiddleware"}),
    ),
)


class SupervisorChatModel(BoundedAgentModel):
    model_name: ClassVar[str] = _PROFILE_ID


def create_supervisor_graph(
    model,
    *,
    tools=(),
    system_prompt=None,
    checkpointer=None,
    middleware=(),
    subagents=(),
    admit_task=lambda _: False,
):
    for package, expected in _VERSIONS.items():
        if version(package) != expected:
            raise RuntimeError("SUPERVISOR_DEPENDENCY_VERSION_UNSUPPORTED")
    available = frozenset(tool.name for tool in tools)
    if len(available) != len(tools):
        raise ValueError("SUPERVISOR_TOOL_CATALOG_DUPLICATE")

    @wrap_tool_call
    async def enforce_supervisor_catalog(request, handler):
        call = request.tool_call
        if call["name"] not in available and (
            call["name"] != "task" or not admit_task(call["args"])
        ):
            return ToolMessage(
                content="SUPERVISOR_SCOPE_DENIED",
                status="error",
                tool_call_id=call["id"],
                name=call["name"],
            )
        return await handler(request)

    backend = StateBackend()
    deny_files = [
        FilesystemPermission(operations=["read", "write"], paths=["/", "/**"], mode="deny")
    ]
    filesystem = FilesystemMiddleware(
        backend=backend,
        tools=["read_file"],
        permissions=deny_files,
        offload_binary_content=False,
        tool_token_limit_before_evict=None,
        human_message_token_limit_before_evict=None,
    )
    return create_deep_agent(
        model,
        tools=tools,
        system_prompt=system_prompt,
        checkpointer=checkpointer,
        permissions=deny_files,
        backend=backend,
        subagents=subagents,
        middleware=[filesystem, enforce_supervisor_catalog, *middleware],
    )
