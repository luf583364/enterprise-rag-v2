"""Execution-owned selection of immutable original Goal nodes; never a new Grant."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalResultRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


def _ref(identity, revision, content_hash):
    return ArtifactRef(artifact_id=identity, revision=revision, artifact_hash=content_hash)


def compilation_ref(compilation):
    return _ref("compilation-" + compilation.content_hash[:24], 1, compilation.content_hash)


class GoalSelectionRequestV1(ContractModel):
    schema_version: Literal["execution-goal-selection.v1"] = "execution-goal-selection.v1"
    request_id: ContractId
    trace_id: ContractId
    parent_route_ref: ArtifactRef
    parent_grant_ref: ArtifactRef
    parent_compilation_ref: ArtifactRef
    selected_goal_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    dependency_result_refs: tuple[GoalResultRefV1, ...] = Field(default=(), max_length=64)
    gap: str | None = Field(default=None, min_length=1, max_length=500)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(
        cls, *, route, grant, compilation, selected_goal_ids, dependency_result_refs=(), gap=None
    ):
        values = dict(
            schema_version="execution-goal-selection.v1",
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            parent_route_ref=_ref(route.route_plan_id, route.revision, canonical_sha256(route)),
            parent_grant_ref=_ref(grant.grant_id, 1, grant.grant_hash),
            parent_compilation_ref=compilation_ref(compilation),
            selected_goal_ids=tuple(selected_goal_ids),
            dependency_result_refs=tuple(dependency_result_refs),
            gap=gap,
        )
        normalized = cls.model_construct(**values).model_dump(mode="json")
        value = cls(**values, content_hash=canonical_sha256(normalized))
        value.require_matches(route, grant, compilation)
        return value

    @property
    def selection_ref(self):
        return _ref("selection-" + self.content_hash[:24], 1, self.content_hash)

    @model_validator(mode="after")
    def _valid(self):
        if len(set(self.selected_goal_ids)) != len(self.selected_goal_ids):
            raise ValueError("GOAL_SELECTION_DUPLICATE_GOAL")
        if len({ref.source_node_id for ref in self.dependency_result_refs}) != len(
            self.dependency_result_refs
        ):
            raise ValueError("GOAL_SELECTION_DUPLICATE_DEPENDENCY")
        if any(ref.request_id != self.request_id for ref in self.dependency_result_refs):
            raise ValueError("GOAL_SELECTION_DEPENDENCY_REQUEST_MISMATCH")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("GOAL_SELECTION_HASH_MISMATCH")
        return self

    def require_matches(self, route, grant, compilation):
        type(self).model_validate(self.model_dump(mode="json"))
        if (
            type(route) is not RoutePlanV3
            or not isinstance(grant, AuthorizedScopeGrantV3)
            or self.request_id != grant.request_id
            or self.trace_id != grant.trace_id
            or self.parent_route_ref
            != _ref(route.route_plan_id, route.revision, canonical_sha256(route))
            or self.parent_grant_ref != _ref(grant.grant_id, 1, grant.grant_hash)
            or self.parent_compilation_ref != compilation_ref(compilation)
            or compilation.resolution.route_plan_hash != self.parent_route_ref.artifact_hash
            or compilation.resolution.grant_hash != grant.grant_hash
        ):
            raise ValueError("GOAL_SELECTION_PARENT_MISMATCH")
        goals = {goal.goal_id: goal for goal in route.goals}
        if not set(self.selected_goal_ids).issubset(goals):
            raise ValueError("GOAL_SELECTION_UNKNOWN_GOAL")
        if any(goals[identity].domain != "knowledge" for identity in self.selected_goal_ids):
            raise ValueError("GOAL_SELECTION_KNOWLEDGE_ONLY")


class GoalSelectionRequirementRefV1(ContractModel):
    goal_id: ContractId
    requirement_id: ContractId


class SelectionCoverageContextV1(ContractModel):
    schema_version: Literal["selection-coverage-context.v1"] = "selection-coverage-context.v1"
    selection_ref: ArtifactRef
    parent_route_ref: ArtifactRef
    parent_grant_ref: ArtifactRef
    parent_compilation_ref: ArtifactRef
    selected_goal_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    requirement_refs: tuple[GoalSelectionRequirementRefV1, ...] = Field(min_length=1, max_length=64)
    dependency_result_refs: tuple[GoalResultRefV1, ...] = Field(default=(), max_length=64)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def from_selection(cls, selection, route):
        goals = {goal.goal_id: goal for goal in route.goals}
        values = dict(
            schema_version="selection-coverage-context.v1",
            selection_ref=selection.selection_ref,
            parent_route_ref=selection.parent_route_ref,
            parent_grant_ref=selection.parent_grant_ref,
            parent_compilation_ref=selection.parent_compilation_ref,
            selected_goal_ids=selection.selected_goal_ids,
            requirement_refs=tuple(
                GoalSelectionRequirementRefV1(
                    goal_id=identity, requirement_id=goals[identity].requirement_id
                )
                for identity in selection.selected_goal_ids
            ),
            dependency_result_refs=selection.dependency_result_refs,
        )
        return cls(
            **values,
            content_hash=canonical_sha256(cls.model_construct(**values).model_dump(mode="json")),
        )

    @model_validator(mode="after")
    def _valid(self):
        if (
            len(set(self.selected_goal_ids)) != len(self.selected_goal_ids)
            or tuple(ref.goal_id for ref in self.requirement_refs) != self.selected_goal_ids
            or len({ref.requirement_id for ref in self.requirement_refs})
            != len(self.requirement_refs)
        ):
            raise ValueError("GOAL_SELECTION_REQUIREMENTS_MISMATCH")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("GOAL_SELECTION_COVERAGE_HASH_MISMATCH")
        return self


class GoalExecutionSelectionBatchV1(GoalExecutionBatchV1):
    schema_version: Literal["goal-execution-selection-batch.v1"] = (
        "goal-execution-selection-batch.v1"
    )
    selection_ref: ArtifactRef
    selected_goal_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    deferred_goal_ids: tuple[ContractId, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def _selection_results(self):
        if (
            len(set(self.selected_goal_ids)) != len(self.selected_goal_ids)
            or len(set(self.deferred_goal_ids)) != len(self.deferred_goal_ids)
            or set(self.selected_goal_ids) & set(self.deferred_goal_ids)
            or not {result.goal_id for result in self.results}.issubset(self.selected_goal_ids)
        ):
            raise ValueError("GOAL_SELECTION_BATCH_MISMATCH")
        return self


class GoalSelectionResultV1(ContractModel):
    schema_version: Literal["execution-goal-selection-result.v1"] = (
        "execution-goal-selection-result.v1"
    )
    selection_ref: ArtifactRef
    executed_goal_ids: tuple[ContractId, ...] = Field(default=(), max_length=64)
    deferred_goal_ids: tuple[ContractId, ...] = Field(default=(), max_length=64)
    blocked_goal_ids: tuple[ContractId, ...] = Field(default=(), max_length=64)
    tool_result_refs: tuple[GoalResultRefV1, ...] = Field(default=(), max_length=64)
    sufficiency_ref: ArtifactRef | None = None
    verified_analysis_refs: tuple[ArtifactRef, ...] = ()
    delivery_refs: tuple[ArtifactRef, ...] = ()
    outcome: Literal["ready", "partial", "insufficient", "refused", "failed"]

    @model_validator(mode="after")
    def _closed(self):
        groups = (self.executed_goal_ids, self.deferred_goal_ids, self.blocked_goal_ids)
        if any(len(set(group)) != len(group) for group in groups) or len(
            set().union(*groups)
        ) != sum(map(len, groups)):
            raise ValueError("GOAL_SELECTION_RESULT_PARTITION_MISMATCH")
        if (
            any(ref.source_goal_id not in self.executed_goal_ids for ref in self.tool_result_refs)
            or len({ref.source_node_id for ref in self.tool_result_refs})
            != len(self.tool_result_refs)
            or self.outcome == "ready"
            and self.blocked_goal_ids
        ):
            raise ValueError("GOAL_SELECTION_RESULT_REF_MISMATCH")
        return self

    def require_matches(self, selection, route, *, grant=None, compilation=None, batch=None):
        type(self).model_validate(self.model_dump(mode="json"))
        GoalSelectionRequestV1.model_validate(selection.model_dump(mode="json"))
        selected = set(selection.selected_goal_ids)
        if (
            self.selection_ref != selection.selection_ref
            or selection.parent_route_ref
            != _ref(route.route_plan_id, route.revision, canonical_sha256(route))
            or not (set(self.executed_goal_ids) | set(self.blocked_goal_ids)).issubset(selected)
            or set(self.executed_goal_ids) | set(self.blocked_goal_ids) != selected
            or self.deferred_goal_ids
            != tuple(goal.goal_id for goal in route.goals if goal.goal_id not in selected)
        ):
            raise ValueError("GOAL_SELECTION_RESULT_PARENT_MISMATCH")
        if any(
            ref.request_id != selection.request_id
            or ref.parent_grant_hash != selection.parent_grant_ref.artifact_hash
            or ref.source_goal_id not in selected
            for ref in self.tool_result_refs
        ):
            raise ValueError("GOAL_SELECTION_RESULT_REF_MISMATCH")
        if (grant is None) != (compilation is None):
            raise ValueError("GOAL_SELECTION_RESULT_PROOF_INCOMPLETE")
        if grant is not None:
            selection.require_matches(route, grant, compilation)
            scopes = {scope.node_id: scope for scope in compilation.node_scopes}
            for ref in self.tool_result_refs:
                scope = scopes.get(ref.source_node_id)
                if (
                    scope is None
                    or ref.actor_id != grant.actor_id
                    or ref.release_id != grant.release_id
                    or ref.source_goal_id != scope.goal_id
                    or ref.node_scope_hash != scope.content_hash
                    or ref.output_type != scope.output_type
                    or ref.expires_at > scope.expires_at
                ):
                    raise ValueError("GOAL_SELECTION_RESULT_SCOPE_MISMATCH")
        if batch is not None:
            if (
                type(batch) is not GoalExecutionSelectionBatchV1
                or batch.selection_ref != self.selection_ref
                or batch.selected_goal_ids != selection.selected_goal_ids
                or batch.deferred_goal_ids != self.deferred_goal_ids
                or batch.compilation_hash != selection.parent_compilation_ref.artifact_hash
                or batch.parent_grant_hash != selection.parent_grant_ref.artifact_hash
                or batch.request_id != selection.request_id
                or batch.trace_id != selection.trace_id
            ):
                raise ValueError("GOAL_SELECTION_RESULT_BATCH_MISMATCH")
            GoalExecutionSelectionBatchV1.model_validate(batch.model_dump(mode="json"))
            if grant is not None and (
                batch.actor_id != grant.actor_id
                or batch.release_id != grant.release_id
                or compilation.plan is None
                or batch.max_calls != compilation.plan.max_calls
                or batch.max_elapsed_ms != compilation.plan.max_elapsed_ms
            ):
                raise ValueError("GOAL_SELECTION_RESULT_BATCH_MISMATCH")
            actual = {result.node_id: result for result in batch.results}
            by_goal = {result.goal_id: result for result in batch.results}
            if (
                set(self.executed_goal_ids)
                != {
                    result.goal_id
                    for result in batch.results
                    if result.status not in {"blocked", "cancelled"}
                }
                or set(self.blocked_goal_ids)
                != {
                    identity
                    for identity in selected
                    if identity not in by_goal
                    or by_goal[identity].status in {"blocked", "cancelled"}
                }
                or {ref.source_node_id for ref in self.tool_result_refs}
                != {result.node_id for result in batch.results if result.status == "ok"}
            ):
                raise ValueError("GOAL_SELECTION_RESULT_BATCH_MISMATCH")
            for ref in self.tool_result_refs:
                result = actual.get(ref.source_node_id)
                if result is None or ref != GoalResultRefV1.from_result(
                    result, expires_at=ref.expires_at
                ):
                    raise ValueError("GOAL_SELECTION_RESULT_REF_MISMATCH")
        return self
