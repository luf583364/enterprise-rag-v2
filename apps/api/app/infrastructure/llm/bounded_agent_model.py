"""LangChain messages over the existing governed, version-bound tool transport."""

import time
from uuid import uuid4
from typing import Any, Callable

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langchain_core.messages.utils import convert_to_openai_messages
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field, PrivateAttr

from app.domain.model_access.tool_turn import tool_arguments, canonical_tool_json
from app.domain.observability.model_calls import model_call_role
from app.infrastructure.llm.model_access_generator import (
    InvalidToolArgumentsError,
    SerialToolCallRequired,
)
from app.domain.agent_run.context_retention import TASK_STATE_MESSAGE_ID, project_tool_context


class BoundedAgentModel(BaseChatModel):
    adapter_factory: Callable[[], Any] = Field(exclude=True)
    before_call: Callable[[], float | None] = Field(exclude=True)
    record_call: Callable[[dict], None] = Field(exclude=True)
    require_source_submission: Callable[[], bool] | None = Field(default=None, exclude=True)
    revision_instruction: Callable[[], str | None] | None = Field(default=None, exclude=True)
    _archived_call_ids: tuple[str, ...] = PrivateAttr(default=())

    @property
    def archived_call_ids(self):
        """Ephemeral projection references; actual content stays in the checkpoint."""
        return self._archived_call_ids

    @property
    def _llm_type(self):
        return "governed-bounded-agent"

    def bind_tools(self, tools, **kwargs):
        return self.bind(tools=[convert_to_openai_tool(t) for t in tools], **kwargs)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        step_id = uuid4().hex
        step_metadata = {"step_id": step_id}
        started, usage = time.perf_counter(), {}
        status = "failed"
        invalid_tool_arguments = False
        self._archived_call_ids = ()
        # Admission failures must preserve the original permission/cancellation error.
        remaining = self.before_call()
        try:
            adapter = self.adapter_factory()
            metadata = adapter.office_binding_metadata()
            # LangGraph replaces the live snapshot at its original checkpoint position.
            for index, source in enumerate(messages):
                if isinstance(source, SystemMessage) and source.id == TASK_STATE_MESSAGE_ID:
                    messages = [*messages[:index], *messages[index + 1 :], source]
                    break
            wire_messages = convert_to_openai_messages(messages)
            for source, message in zip(messages, wire_messages):
                if (
                    isinstance(source, AIMessage)
                    and "reasoning_content" in source.additional_kwargs
                ):
                    message["reasoning_content"] = source.additional_kwargs["reasoning_content"]
                # The call ID already binds the tool name in the governed protocol.
                message.pop("name", None)
            payload = {
                "model": metadata["model"],
                "messages": wire_messages,
                "tools": kwargs.get("tools", []),
                "parallel_tool_calls": False,
                "max_tokens": metadata["max_output_tokens"],
            }
            # These non-thinking models support required tool choice. Keep source
            # answers on the existing submission path without selecting their tool.
            if (
                payload["tools"]
                and self.require_source_submission is not None
                and self.require_source_submission()
            ):
                if metadata["model"] in {"deepseek-flash", "deepseek-v4-pro"} and metadata.get(
                    "reasoning_effort"
                ) in (None, "none"):
                    payload["tool_choice"] = "required"
                wire_messages.insert(
                    1 if wire_messages[0]["role"] == "system" else 0,
                    {
                        "role": "system",
                        "content": (
                            "Use actual tool results to decide whether another read or correction is needed. "
                            "Use submit_attachment_analysis for an initial proposal, or revise_attachment_analysis "
                            "with exactly the server-listed indices when a revision was requested. "
                            "Where evidence is insufficient, confine statements to what the actual read scope supports. "
                            "Do not claim unsearched parts or the whole file lack a value. "
                            "Authorization and the registered tool scope remain unchanged."
                        ),
                    },
                )
                if remaining is not None:
                    wire_messages.append(
                        {
                            "role": "system",
                            "content": f"Execution time remaining: {remaining:.1f} seconds.",
                        }
                    )
            revision = self.revision_instruction() if self.revision_instruction else None
            if revision:
                wire_messages.append({"role": "system", "content": revision})
            projection = project_tool_context(
                payload, context_tokens=metadata.get("context_tokens"), compact_reads=bool(revision)
            )
            self._archived_call_ids = projection.archived_call_ids
            payload = projection.payload
            with model_call_role("main_loop", step_id=step_id):
                response = adapter.complete_tool_turn(payload, timeout=remaining, usage_sink=usage)
            message = response["choices"][0]["message"]
            calls = [
                {
                    "name": t["function"]["name"],
                    "args": tool_arguments(t["function"]["arguments"]),
                    "id": t["id"],
                    "type": "tool_call",
                }
                for t in message.get("tool_calls", [])
            ]
            if len(calls) > 1:
                raise ValueError("AGENT_PARALLEL_TOOL_CALLS_NOT_SUPPORTED")
            status = "completed"
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            content=message.get("content") or "",
                            tool_calls=calls,
                            response_metadata=step_metadata,
                            additional_kwargs={"reasoning_content": message["reasoning_content"]}
                            if "reasoning_content" in message
                            else {},
                        )
                    )
                ]
            )
        except SerialToolCallRequired:
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            content="工具调用批次未执行。",
                            response_metadata=step_metadata,
                            additional_kwargs={"bounded_batch_rejected": True},
                        )
                    )
                ]
            )
        except InvalidToolArgumentsError as exc:
            invalid_tool_arguments = True
            diagnostic = exc.diagnostic
            # This is content describing a failed attempt, not tool execution.
            # Standard conversion keeps content and drops these internal fields.
            content = canonical_tool_json(
                {
                    "status": "invalid_tool_arguments",
                    "executed": False,
                    "untrusted": True,
                    **diagnostic.model_dump(mode="json"),
                }
            )
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            content=content,
                            response_metadata=step_metadata,
                            tool_calls=[],
                            invalid_tool_calls=[
                                {
                                    "name": diagnostic.name,
                                    "id": diagnostic.id,
                                    "args": diagnostic.arguments,
                                    "error": diagnostic.error,
                                    "type": "invalid_tool_call",
                                }
                            ],
                            additional_kwargs={
                                "bounded_tool_arguments_invalid": True,
                                **(
                                    {"reasoning_content": exc.reasoning_content}
                                    if exc.reasoning_content is not None
                                    else {}
                                ),
                            },
                        )
                    )
                ]
            )
        except BaseException as exc:
            status = "cancelled" if type(exc).__name__ == "CancelledError" else "failed"
            raise
        finally:
            self.record_call(
                {
                    "step_id": step_id,
                    "input_tool_call_ids": [m.tool_call_id for m in messages if m.type == "tool"],
                    "seconds": time.perf_counter() - started,
                    "usage": usage,
                    "status": status,
                    "archived_tool_observations": len(self._archived_call_ids),
                    **({"invalid_tool_arguments": True} if invalid_tool_arguments else {}),
                }
            )
