"""Encrypted intent selection with an immutable original query and scope ceiling."""

from typing import Literal

from pydantic import model_validator

from app.domain.evidence.subject_clarification import SubjectClarificationEvidenceV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.agent_run.understanding import SubjectMentionV1, UnderstandingCandidateV2


class SubjectRoutingContextV1(ContractModel):
    schema_version: Literal["subject-routing-context.v1"] = "subject-routing-context.v1"
    original: OriginalGoalRoutingContextV1
    route: RoutePlanV3
    ceiling: AuthorizedScopeGrantV3
    evidence: SubjectClarificationEvidenceV1

    @model_validator(mode="after")
    def _bound(self):
        proof, envelope = self.evidence, self.original.query_envelope
        if (
            proof.route_hash != canonical_sha256(self.route)
            or proof.grant_hash != self.ceiling.grant_hash
            or self.ceiling.query_envelope_hash != self.original.query_envelope_hash
            or proof.request_id != envelope.request_context.request_id
            or proof.actor_id != envelope.actor_context.actor_id
            or proof.session_id != envelope.conversation_context.conversation_session_id
            or proof.release_id != envelope.runtime_snapshot.release_id
            or self.ceiling.scope_outcome != "full"
            or not any(
                goal.goal_id == proof.goal_id
                and goal.requirement_id == proof.requirement_id
                and any(subject.subject_id == proof.subject_id for subject in goal.subjects)
                for goal in self.route.goals
            )
        ):
            raise ValueError("subject context binding mismatch")
        return self

    @property
    def scope_hash(self):
        return canonical_sha256([item.model_dump(mode="json") for item in self.ceiling.goal_grants])

    @property
    def scope_ceiling(self):
        return self.ceiling.goal_grants

    def select(self, labels: tuple[str, ...]) -> UnderstandingCandidateV2:
        """Replace only the unresolved subject; preserve every original requirement."""
        if not labels or len(labels) > 16 or len(set(labels)) != len(labels):
            raise ValueError("invalid subject selection")
        identity = next(i for i in self.original.identities if i.goal_id == self.evidence.goal_id)
        goals = []
        for goal in self.original.resolved_goals.candidate.goal_candidates:
            if goal.candidate_id == identity.candidate_id:
                mentions = tuple(
                    SubjectMentionV1(
                        subject_id=self.evidence.subject_id
                        if index == 0
                        else f"choice-{index + 1}",
                        label=label,
                    )
                    for index, label in enumerate(labels)
                )
                goal = goal.model_copy(
                    update={
                        "subject_mentions": mentions,
                        # Overview hints were inferred for the unresolved subject only.
                        "overview_points": (),
                        # One confirmed subject does not introduce a list intent.
                        # Preserve real enumeration in the original query and in
                        # an explicit selection of multiple subjects.
                        "standalone_query": goal.standalone_query
                        + (
                            "\n用户确认查询主体："
                            if len(labels) == 1
                            else "\n用户确认查询主体（分别核验）："
                        )
                        + "、".join(labels),
                    }
                )
            goals.append(goal)
        return UnderstandingCandidateV2.model_validate(
            self.original.resolved_goals.candidate.model_copy(
                update={"goal_candidates": tuple(goals)}
            ).model_dump()
        )


class SubjectSelectionProofV1(ContractModel):
    context: SubjectRoutingContextV1
    labels: tuple[str, ...]

    def require(self, *, state, resolved, packet, grant):
        if (
            canonical_sha256(self.context) != state.subject_context_hash
            or self.context.evidence.proof_hash != state.subject_proof_hash
            or resolved.candidate != self.context.select(self.labels)
            or packet.effective_query != self.context.original.packet.effective_query
        ):
            raise ValueError("subject selection changed original intent")
