"""Verified, citation-bound calculations over governed attachment Evidence."""

from abc import ABC, abstractmethod

from app.domain.agent_run.analysis_candidates import (
    ATTACHMENT_BLANK_COUNT_FORMULA,
    ATTACHMENT_TABLE_EVIDENCE_LIMITED,
    AnalysisBudgetUsageV1,
    AnalysisCandidateSetV1,
    AnalysisStrategyRefV1,
    CandidateCalculationV1,
    CandidateClaimV1,
)
from app.domain.agent_run.analysis_verification import CalculationVerificationDecisionV1
from app.domain.agent_run.attachment_analysis_draft import ATTACHMENT_SELECTED_RANGE_ONLY
from app.domain.agent_run.claims import ClaimScopeV2
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.context.attachment_analysis import TABLE_CELL_SEPARATOR, TABLE_MANIFEST_SCHEMA
from app.domain.evidence.candidates import AttachmentChunkSupportContentV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.tokens.estimator import estimate_tokens


class AttachmentCalculationGap(ValueError):
    """Safe, reader-facing explanation of an unavailable calculation."""


class RegisteredAttachmentCalculation(ABC):
    """The calculation verifier replays the registered method on the frozen bundle."""

    strategy_version = verifier_version = "v1"

    @abstractmethod
    def _question_key(self):
        """Bind the exact resolved calculation inputs to the evidence bundle."""

    @abstractmethod
    def _findings(self, items):
        """Produce the entire bounded answer or an explicit coverage gap."""

    @staticmethod
    def _evidence_order(item):
        return item.evidence_id

    def _calculate(self, bundle):
        items = sorted(bundle.items, key=self._evidence_order)
        if len(items) > 256:
            lines, limited = [self.over_budget_message], True
            items = items[:1]
        else:
            try:
                lines, limited = self._findings(items)
            except AttachmentCalculationGap as exc:
                lines, limited = [str(exc)], True
        refs = tuple(item.evidence_id for item in items)
        formula = self.formula_id
        key = canonical_sha256([bundle.bundle_hash, self._question_key(), formula])
        result = CandidateCalculationV1(
            calculation_id=f"{self.calculation_prefix}-{key[:24]}",
            formula_id=formula,
            input_evidence_ids=refs,
            result="\n\n".join(lines),
        )
        return result, limited

    def propose(self, analysis_input):
        calc, limited = self._calculate(analysis_input.evidence)
        budget = analysis_input.budget
        fits = (
            budget.max_claims >= 1
            and len(calc.result) <= 16_000
            and estimate_tokens(calc.result) <= budget.max_output_tokens
        )
        claims = (
            (
                CandidateClaimV1(
                    claim_id=f"claim-{calc.calculation_id}",
                    statement_kind="calculation",
                    text=calc.result,
                    scope=ClaimScopeV2(subject_refs=analysis_input.directive.subject_refs),
                    verification_mode="registered_calculation",
                    calculation_ref=calc.calculation_id,
                    evidence_ids=calc.input_evidence_ids,
                ),
            )
            if fits
            else ()
        )
        return AnalysisCandidateSetV1(
            candidate_set_id=f"candidates-{calc.calculation_id}",
            analysis_input_ref=ArtifactRef(
                artifact_id=analysis_input.analysis_input_id,
                revision=1,
                artifact_hash=analysis_input.analysis_input_hash,
            ),
            analysis_input_hash=analysis_input.analysis_input_hash,
            strategy_ref=AnalysisStrategyRefV1(
                strategy_id=self.strategy_id,
                strategy_version="v1",
                strategy_kind=self.strategy_kind,
                implementation_revision="v1",
            ),
            outcome=("ready_with_limitations" if limited else "ready")
            if fits
            else "budget_exceeded",
            claims=claims,
            calculations=(calc,) if fits else (),
            limitations=(
                (ATTACHMENT_SELECTED_RANGE_ONLY,)
                if len(analysis_input.evidence.items) > 256
                else ()
            )
            + ((self.limitation_code,) if limited else ()),
            reason_codes=(f"{self.reason_prefix}_ANALYZED",)
            if fits
            else (f"{self.reason_prefix}_BUDGET_EXCEEDED",),
            budget_usage=AnalysisBudgetUsageV1(
                required_claims=1,
                produced_claims=len(claims),
                required_comparison_cells=0,
                produced_comparison_cells=0,
                elapsed_ms=0,
            ),
        )

    def verify(self, calculation, evidence):
        expected, _ = self._calculate(evidence)
        supported = calculation == expected
        return CalculationVerificationDecisionV1(
            calculation_id=calculation.calculation_id,
            outcome="supported" if supported else "unsupported",
            reason_code=f"{self.reason_prefix}_RECOMPUTED"
            if supported
            else f"{self.reason_prefix}_MISMATCH",
            verifier_id=self.verifier_id,
            verifier_version=self.verifier_version,
        )


class AttachmentBlankCountStrategy(RegisteredAttachmentCalculation):
    strategy_id = verifier_id = "attachment-column-blank-count"
    strategy_kind = "deterministic_table_calculation"
    formula_id = ATTACHMENT_BLANK_COUNT_FORMULA
    calculation_prefix = "blank-count"
    reason_prefix = "ATTACHMENT_BLANK_COUNT"
    limitation_code = ATTACHMENT_TABLE_EVIDENCE_LIMITED
    over_budget_message = "本次表格超过单次可逐行引用的预算，无法核对整列空白数。"

    def __init__(self, columns: tuple[str, ...]):
        self.columns = columns

    def _question_key(self):
        return self.columns

    @staticmethod
    def _evidence_order(item):
        content = item.candidate.content
        return (
            (content.row_start or 0) if isinstance(content, AttachmentChunkSupportContentV1) else 0,
            item.evidence_id,
        )

    def _findings(self, items):
        chunks = [item.candidate.content for item in items]
        if not chunks or any(not isinstance(c, AttachmentChunkSupportContentV1) for c in chunks):
            raise AttachmentCalculationGap("缺少完整的附件表格证据，无法统计空白。")
        if (
            len(
                {
                    (c.attachment_ref, c.table_id, c.manifest_hash, c.chunk_manifest_hash)
                    for c in chunks
                }
            )
            != 1
            or chunks[0].table_id is None
        ):
            raise AttachmentCalculationGap("请指定一张可核验的表格，无法跨表统计空白。")
        if any(c.manifest_schema_version != TABLE_MANIFEST_SCHEMA for c in chunks):
            raise AttachmentCalculationGap(
                "无法核对原始表格的行列边界，请重新上传单一、列数一致且无合并单元格的 CSV 或 XLSX 表。"
            )
        if len(chunks) < 2 or any(
            c.coverage_status != "complete"
            or c.total_chunks != len(chunks)
            or c.row_start != i
            or c.row_end != i
            or c.char_start != 0
            or c.char_end != len(c.text)
            for i, c in enumerate(chunks, 1)
        ):
            raise AttachmentCalculationGap("缺少完整连续的数据行，无法核对整列空白数。")
        headers = chunks[0].text.split(TABLE_CELL_SEPARATOR)
        if not all(headers) or len(headers) != len(set(headers)):
            raise AttachmentCalculationGap("首行列名重复或缺失，无法唯一识别要统计的列。")
        if not set(self.columns) <= set(headers):
            raise AttachmentCalculationGap("表头缺少要统计的列，请核对列名后重试。")
        indices = [headers.index(name) for name in self.columns]
        counts = [0] * len(indices)
        for chunk in chunks[1:]:
            cells = chunk.text.split(TABLE_CELL_SEPARATOR)
            if len(cells) != len(headers):
                raise AttachmentCalculationGap("表格列数不一致，无法核对整列空白数。")
            for i, column in enumerate(indices):
                if not cells[column]:
                    counts[i] += 1
        lines = [
            f"「{name}」空白 {count} 格。" for name, count in zip(self.columns, counts, strict=True)
        ]
        lines.append(
            f"已核对表头以下 {len(chunks) - 1} 行。空单元格和纯空白计入，零、文本和公式不计入。"
        )
        return lines, False
