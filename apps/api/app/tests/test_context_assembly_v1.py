"""Context assembly v1: atomic budgeting and rollback compatibility."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.application.orchestration.answer_service import AnswerService
from app.core.config import FeatureFlags
from app.domain.context.assembly import (
    AtomicContextBlockV1,
    assemble_atomic_context,
)
from app.domain.context.working_memory import (
    WorkingMemorySelection,
    enforce_working_memory_budget,
)
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.tokens.estimator import estimate_tokens
from app.schemas.chat import ChatTurn


class _TwoEvidenceRetrieval:
    def retrieve(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        period_start=None,
        period_end=None,
    ) -> EvidencePack:
        del company, period_start, period_end
        return EvidencePack(
            query=query,
            items=[
                EvidenceItem(
                    text="A" * 100,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="file-1",
                    source_span="chunk-1",
                ),
                EvidenceItem(
                    text="B" * 100,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="file-2",
                    source_span="chunk-2",
                ),
            ],
            vector_hits=2,
            retrieved_count=2,
        )


def _enabled_answer_service() -> AnswerService:
    return AnswerService(
        _TwoEvidenceRetrieval(),  # type: ignore[arg-type]
        generation_config={"default_max_tokens": 64, "hard_max_tokens": 64},
        context_config={"model_context_limit": 4096, "safety_margin_tokens": 0},
        query_policy={"unknown": {"max_output_tokens": 64, "max_context_tokens": 30}},
        context_assembly_enabled=True,
    )


def test_atomic_assembly_is_deterministic_and_returns_source_order() -> None:
    plan = assemble_atomic_context(
        stage="analysis_evidence",
        budget_tokens=10,
        blocks=[
            AtomicContextBlockV1(
                block_id="older",
                token_count=4,
                priority=1,
                ordinal=0,
            ),
            AtomicContextBlockV1(
                block_id="high-priority",
                token_count=6,
                priority=9,
                ordinal=1,
            ),
            AtomicContextBlockV1(
                block_id="low-priority",
                token_count=4,
                priority=0,
                ordinal=2,
            ),
        ],
    )

    assert plan.selected_block_ids == ("older", "high-priority")
    assert plan.dropped_block_ids == ("low-priority",)
    assert plan.selected_tokens == 10
    assert plan.dropped_tokens == 4


def test_required_block_is_never_partially_truncated_even_when_over_budget() -> None:
    plan = assemble_atomic_context(
        stage="routing_memory",
        budget_tokens=5,
        blocks=[
            AtomicContextBlockV1(
                block_id="required-round",
                token_count=8,
                ordinal=0,
                required=True,
            ),
            AtomicContextBlockV1(
                block_id="optional-round",
                token_count=1,
                ordinal=1,
            ),
        ],
    )

    assert plan.selected_block_ids == ("required-round",)
    assert plan.dropped_block_ids == ("optional-round",)
    assert plan.selected_tokens == 8
    assert plan.overflow is True
    assert "REQUIRED_BLOCKS_OVERFLOW" in plan.reason_codes


def test_assembly_rejects_duplicate_ids_and_raw_content_fields() -> None:
    duplicate = AtomicContextBlockV1(block_id="same", token_count=1, ordinal=0)
    with pytest.raises(ValueError, match="unique"):
        assemble_atomic_context(
            stage="analysis_evidence",
            budget_tokens=10,
            blocks=[duplicate, duplicate],
        )

    with pytest.raises(ValidationError):
        AtomicContextBlockV1(
            block_id="safe-descriptor-only",
            token_count=1,
            ordinal=0,
            text="must not leak into the plan",  # type: ignore[call-arg]
        )


def test_working_memory_budget_preserves_latest_complete_round() -> None:
    old_round = [
        ChatTurn(role="user", content="old question " * 20),
        ChatTurn(role="assistant", content="old answer " * 20),
    ]
    latest_round = [
        ChatTurn(role="user", content="latest question " * 10),
        ChatTurn(role="assistant", content="latest answer " * 10),
    ]
    selection = WorkingMemorySelection(
        selected_turns=old_round + latest_round,
        total_turns=2,
        selected_count=2,
        selection_mode="all",
        relevance_reason="test",
        memory_summary="",
        memory_tokens=sum(estimate_tokens(turn.content) for turn in old_round + latest_round),
    )
    latest_budget = sum(estimate_tokens(turn.content) for turn in latest_round)

    bounded, plan = enforce_working_memory_budget(
        selection,
        max_memory_tokens=latest_budget,
    )

    assert bounded.selected_turns == latest_round
    assert bounded.selected_count == 1
    assert plan.selected_block_ids == ("memory-round:1",)
    assert plan.dropped_block_ids == ("memory-round:0",)


def test_answer_service_flag_off_preserves_the_legacy_evidence_path() -> None:
    result = AnswerService(
        _TwoEvidenceRetrieval(),  # type: ignore[arg-type]
        context_assembly_enabled=False,
    ).answer("query", "kb-1")

    assert [item.file_id for item in result.evidence.items] == ["file-1", "file-2"]
    assert result.context_assembly_plan is None


def test_answer_service_flag_on_selects_complete_evidence_items() -> None:
    result = _enabled_answer_service().answer("query", "kb-1")

    assert [item.file_id for item in result.evidence.items] == ["file-1"]
    assert result.context_assembly_plan is not None
    assert result.context_assembly_plan.stage == "analysis_evidence"
    assert result.context_assembly_plan.selected_block_ids == ("evidence:0",)
    assert result.context_assembly_plan.dropped_block_ids == ("evidence:1",)
    assert result.evidence.context_selected_count == 1
    assert result.evidence.context_dropped_count == 1


def test_exact_identifier_rows_use_bounded_complete_analysis_context() -> None:
    class ExactRowsRetrieval:
        def retrieve(self, query: str, kb_id: str, **_kwargs) -> EvidencePack:
            return EvidencePack(
                query=query,
                items=[
                    EvidenceItem(
                        text=(
                            "headers: 牌号 / 数量 / 成交方式 / 备注 / 交期\n"
                            f"row: 牌号=Y40; 数量={row}; 成交方式=FOB宁波; "
                            f"备注={'已上传交单资料' * 40}; 交期=46173"
                        ),
                        source_type="chunk",
                        kb_id=kb_id,
                        file_id="purchase-file",
                        table_id="purchase:Sheet1",
                        row_id=f"r{row}",
                        source_span=f"Sheet1:r{row}",
                    )
                    for row in range(1, 37)
                ],
            )

    service = AnswerService(
        ExactRowsRetrieval(),  # type: ignore[arg-type]
        generation_config={"default_max_tokens": 64, "hard_max_tokens": 64},
        context_config={"model_context_limit": 24000, "safety_margin_tokens": 0},
        query_policy={
            "single_fact": {
                "max_output_tokens": 64,
                "max_context_tokens": 6000,
            }
        },
        context_assembly_enabled=True,
    )

    result = service.answer(
        "查询牌号 Y40 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、"
        "采购单价、采购总额、交期。",
        "xlsx",
        query_type="single_fact",
    )

    assert len(result.evidence.items) == 36
    assert result.context_assembly_plan is not None
    assert result.context_assembly_plan.dropped_block_ids == ()


def test_shadow_observes_budget_plan_but_keeps_legacy_evidence_authoritative() -> None:
    result = _enabled_answer_service().answer(
        "query",
        "kb-1",
        context_assembly_enabled=False,
        observe_context_assembly=True,
    )

    assert [item.file_id for item in result.evidence.items] == ["file-1", "file-2"]
    assert result.context_assembly_plan is not None
    assert result.context_assembly_plan.dropped_block_ids == ("evidence:1",)
    assert result.context_assembly_applied is False


class _FailBudgetGenerator:
    def stream_generate(self, prompt, evidence, **kwargs):
        del prompt, kwargs
        if len(evidence.items) == 1:
            raise RuntimeError("budget path failed")
        yield "legacy recovered"

    def generate(self, prompt, evidence, **kwargs):
        del prompt, kwargs
        if len(evidence.items) == 1:
            raise RuntimeError("budget path failed")
        return "legacy recovered"


def test_budget_generation_failure_falls_back_before_any_new_answer_is_visible() -> None:
    service = AnswerService(
        _TwoEvidenceRetrieval(),  # type: ignore[arg-type]
        generator=_FailBudgetGenerator(),  # type: ignore[arg-type]
        generation_config={"default_max_tokens": 64, "hard_max_tokens": 64},
        context_config={"model_context_limit": 4096, "safety_margin_tokens": 0},
        query_policy={"unknown": {"max_output_tokens": 64, "max_context_tokens": 30}},
        context_assembly_enabled=True,
    )

    result = service.stream_answer(
        "query",
        "kb-1",
        context_assembly_enabled=True,
        observe_context_assembly=True,
    )

    assert "".join(result.chunks) == "legacy recovered"
    assert [item.file_id for item in result.evidence.items] == ["file-1", "file-2"]
    assert result.context_assembly_applied is False
    assert result.context_assembly_fallback_reason == "BUDGET_V1_GENERATION_FAILED"


def test_internal_assembly_plan_does_not_change_the_existing_answer_dto() -> None:
    result = _enabled_answer_service().answer("query", "kb-1")

    assert result.context_assembly_plan is not None
    assert "context_assembly_plan" not in result.model_dump()


def test_enabled_answer_service_requires_all_budget_configs() -> None:
    with pytest.raises(ValueError, match="requires generation, context, and query"):
        AnswerService(
            _TwoEvidenceRetrieval(),  # type: ignore[arg-type]
            context_assembly_enabled=True,
        )


def test_feature_flag_defaults_off_and_accepts_explicit_local_enable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FF_V2_CONTEXT_BUDGET_ASSEMBLY", raising=False)
    assert FeatureFlags(_env_file=None).context_budget_assembly is False

    monkeypatch.setenv("FF_V2_CONTEXT_BUDGET_ASSEMBLY", "true")
    assert FeatureFlags(_env_file=None).context_budget_assembly is True


def test_safe_configuration_mirrors_include_the_new_flag() -> None:
    repository_root = Path(__file__).resolve().parents[4]
    env_example = (repository_root / ".env.example").read_text(encoding="utf-8")
    yaml_example = (repository_root / "apps/api/config/application.example.yaml").read_text(
        encoding="utf-8"
    )

    assert "FF_V2_CONTEXT_BUDGET_ASSEMBLY=false" in env_example
    assert "context_budget_assembly: false" in yaml_example
