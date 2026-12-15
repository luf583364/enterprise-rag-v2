"""Request-bound delegation views over the existing governed executors."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from copy import deepcopy
from typing import TypedDict

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph

from app.application.orchestration.supervisor_goal_execution import _SPECIALISTS


_GOAL_TYPES = {name: goal_type for goal_type, name in _SPECIALISTS.items()}


class _SpecialistState(TypedDict):
    messages: list


class SupervisorSpecialists:
    def __init__(
        self,
        *,
        goals: list[dict],
        state: Callable[[], dict],
        ready: Callable[[], dict],
        check: Callable[[], None],
        execute: Callable[[str, list[str]], Awaitable[str]],
        run_rag: Callable[[dict], Awaitable[str]] | None,
        record: Callable[[str, str, str], None],
        action_scope=lambda name, reference: nullcontext(),
    ):
        self._goals = {goal["goal_id"]: deepcopy(goal) for goal in goals}
        if len(self._goals) != len(goals):
            raise ValueError("SUPERVISOR_SPECIALIST_GOALS_DUPLICATE")
        self._state, self._ready, self._check = state, ready, check
        self._execute, self._run_rag, self._record = execute, run_rag, record
        self._action_scope = action_scope

    def _resolve(self, args):
        self._check()
        if (
            not isinstance(args, dict)
            or set(args) - {"subagent_type", "description", "runtime"}
            or not isinstance(args.get("subagent_type"), str)
            or not isinstance(args.get("description"), str)
        ):
            return None
        name, reference = args["subagent_type"], args["description"]
        if name not in _GOAL_TYPES or not reference:
            return None
        state = self._state()
        if name == "rag":
            snapshot = state.get("knowledge_material")
            if (
                self._run_rag is None
                or state.get("delegation")
                or not any(goal["goal_type"] == _GOAL_TYPES[name] for goal in self._goals.values())
                or not isinstance(snapshot, dict)
                or reference != snapshot.get("content_hash")
            ):
                return None
            return name, reference, deepcopy(snapshot)
        goal = self._goals.get(reference)
        if goal is None or goal["goal_type"] != _GOAL_TYPES[name]:
            return None
        saved = state.get("supervisor_goal_execution")
        if (
            not isinstance(saved, dict)
            or saved.get("schema_version") != "supervisor-goal-execution.v1"
        ):
            return None
        completed = any(
            result.get("goal_id") == reference for result in saved.get("results", {}).values()
        )
        ready = self._ready().get("ready_goals", ())
        if not completed and not any(item.get("goal_id") == reference for item in ready):
            return None
        return name, reference, None

    def _denied(self, args):
        name = args.get("subagent_type") if isinstance(args, dict) else None
        self._record(
            name if isinstance(name, str) and name in _GOAL_TYPES else "unknown", "", "refused"
        )

    def admit(self, args) -> bool:
        try:
            if self._resolve(args) is not None:
                return True
        except PermissionError:
            self._denied(args)
            raise
        self._denied(args)
        return False

    def _compile(self, name):
        async def invoke(state):
            messages = state.get("messages", ())
            description = (
                messages[0].content
                if len(messages) == 1 and isinstance(messages[0], HumanMessage)
                else None
            )
            args = {"subagent_type": name, "description": description}
            try:
                bound = self._resolve(args)
                if bound is None:
                    raise PermissionError("SUPERVISOR_SPECIALIST_SCOPE_DENIED")
                _, reference, snapshot = bound
                self._record(name, reference, "entered")
                with self._action_scope(name, reference):
                    if name == "rag":
                        result = await self._run_rag(snapshot)
                    else:
                        result = await self._execute("task", [reference])
                    self._check()
            except asyncio.CancelledError:
                self._record(name, "", "cancelled")
                raise
            except PermissionError:
                self._denied(args)
                raise
            except Exception:
                self._record(name, "", "failed")
                raise
            self._record(name, reference, "returned")
            return {"messages": [AIMessage(content=result)]}

        graph = StateGraph(_SpecialistState)
        graph.add_node("execute", invoke)
        graph.add_edge(START, "execute")
        graph.add_edge("execute", END)
        return graph.compile()

    def catalog(self) -> list[dict]:
        descriptions = {
            "sales": "Execute or reuse one original sales Goal. description must be its exact Goal ID.",
            "logistics": "Execute or reuse one original dependency-ready logistics Goal. description must be its exact Goal ID.",
            "rag": "Analyze current governed knowledge material. description must be its exact content_hash.",
        }
        return [
            {"name": name, "description": descriptions[name], "runnable": self._compile(name)}
            for name, goal_type in _GOAL_TYPES.items()
            if any(goal["goal_type"] == goal_type for goal in self._goals.values())
            and (name != "rag" or self._run_rag is not None)
        ]
