"""One mixed candidate set: exact order values and independently grounded rules."""

from time import monotonic_ns

from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.domain.agent_run.analysis_candidates import (
    AnalysisBudgetUsageV1,
    AnalysisCandidateSetV1,
    AnalysisStrategyRefV1,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.knowledge_goal_query_binding import (
    KnowledgeGoalQueryBindingError,
    KnowledgeGoalQueryBindingV1,
)
from app.domain.evidence.candidates import BusinessRecordContent, DocumentSupportContent
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.tokens.estimator import estimate_tokens


class KnowledgeRecordAnalysisStrategy:
    """Consume the original mixed input; never infer that a rule applies to an order."""

    def __init__(
        self,
        *,
        knowledge_strategy,
        goal_query_binding: KnowledgeGoalQueryBindingV1 | None = None,
    ) -> None:
        self._knowledge = knowledge_strategy
        self._goal_query_binding = goal_query_binding
        self._structural = StructuralAnalysisStrategy(include_document_excerpts=False)

    def for_goal_query(self, binding: KnowledgeGoalQueryBindingV1):
        return KnowledgeRecordAnalysisStrategy(
            knowledge_strategy=self._knowledge.with_goal_query(binding),
            goal_query_binding=binding,
        )

    def propose(self, analysis_input):
        started = monotonic_ns()
        if self._goal_query_binding is None:
            return self._result(analysis_input, started, reason="COMPOSITE_GOAL_QUERY_UNBOUND")
        try:
            self._goal_query_binding.question_for(analysis_input)
        except KnowledgeGoalQueryBindingError as exc:
            return self._result(analysis_input, started, reason=exc.code)
        db_ids, document_ids = set(), set()
        for item in analysis_input.evidence.items:
            if isinstance(item.candidate.content, BusinessRecordContent):
                db_ids.add(item.evidence_id)
            elif isinstance(item.candidate.content, DocumentSupportContent):
                document_ids.add(item.evidence_id)
            else:
                return self._result(analysis_input, started, reason="COMPOSITE_CONTENT_UNSUPPORTED")
        if (
            analysis_input.directive.analysis_kind != "grounded_answer"
            or not db_ids
            or not document_ids
        ):
            return self._result(analysis_input, started, reason="COMPOSITE_EVIDENCE_INCOMPLETE")
        structural = self._structural.propose(analysis_input)
        if structural.outcome not in {"ready", "ready_with_limitations"}:
            return self._result(
                analysis_input, started, reason="COMPOSITE_RECORD_ANALYSIS_NOT_READY"
            )
        # Both strategies see the same immutable bundle, input hash and budget.
        # The explicit mixed knowledge strategy validates every item but only
        # sends DocumentSupport to its model; DB values stay structural.
        knowledge = self._knowledge.propose(analysis_input)
        if (
            knowledge.outcome not in {"ready", "ready_with_limitations"}
            or knowledge.analysis_input_ref != structural.analysis_input_ref
            or knowledge.analysis_input_hash != analysis_input.analysis_input_hash
        ):
            return self._result(
                analysis_input, started, reason="COMPOSITE_KNOWLEDGE_ANALYSIS_NOT_READY"
            )
        records = tuple(
            claim
            for claim in structural.claims
            if claim.verification_mode == "exact_scalar"
            and claim.evidence_ids
            and set(claim.evidence_ids) <= db_ids
        )
        rules = tuple(
            claim
            for claim in knowledge.claims
            if claim.statement_kind == "fact"
            and claim.verification_mode == "semantic_entailment"
            and claim.evidence_ids
            and set(claim.evidence_ids) <= document_ids
            and not claim.premise_claim_ids
        )
        if not records or not rules or len(rules) != len(knowledge.claims):
            return self._result(analysis_input, started, reason="COMPOSITE_CLAIMS_INCOMPLETE")
        return self._result(
            analysis_input,
            started,
            claims=(*records, *rules),
            limitations=tuple(sorted(set((*structural.limitations, *knowledge.limitations)))),
        )

    @staticmethod
    def _result(analysis_input, started, *, claims=(), limitations=(), reason=None):
        elapsed = max(0, (monotonic_ns() - started) // 1_000_000)
        required = len(claims)
        exceeded = (
            required > analysis_input.budget.max_claims
            or sum(estimate_tokens(claim.text) for claim in claims)
            > analysis_input.budget.max_output_tokens
            or elapsed > analysis_input.budget.max_duration_ms
        )
        if exceeded:
            reason = "COMPOSITE_ANALYSIS_BUDGET_EXCEEDED"
        if reason:
            claims, limitations = (), ()
        return AnalysisCandidateSetV1(
            candidate_set_id="composite-candidates-"
            + canonical_sha256(
                {
                    "input": analysis_input.analysis_input_hash,
                    "claims": [claim.model_dump(mode="json") for claim in claims],
                    "reason": reason,
                }
            )[:24],
            analysis_input_ref=ArtifactRef(
                artifact_id=analysis_input.analysis_input_id,
                revision=1,
                artifact_hash=analysis_input.analysis_input_hash,
            ),
            analysis_input_hash=analysis_input.analysis_input_hash,
            strategy_ref=AnalysisStrategyRefV1(
                strategy_id="knowledge-record-analysis",
                strategy_version="v1",
                strategy_kind="structural_records_and_grounded_rules",
                implementation_revision="v1",
            ),
            outcome=("budget_exceeded" if exceeded else "unsupported")
            if reason
            else "ready_with_limitations"
            if limitations
            else "ready",
            claims=claims,
            budget_usage=AnalysisBudgetUsageV1(
                required_claims=required,
                produced_claims=len(claims),
                required_comparison_cells=0,
                produced_comparison_cells=0,
                elapsed_ms=elapsed,
            ),
            limitations=limitations,
            reason_codes=(reason or "COMPOSITE_RECORDS_AND_RULES_READY",),
        )
