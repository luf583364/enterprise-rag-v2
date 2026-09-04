"""Offline, synthetic acceptance gate for attachment targeted retrieval v1.

This catalogue is intentionally separate from frozen V1/V2 evaluation data.
It contains only synthetic query shapes and tests the public deterministic
strategy/ranker contracts plus the concrete no-fallback guard node bindings.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from app.domain.context.attachment_analysis import AttachmentSourceLocatorV1
from app.domain.context.attachment_query_strategy import select_attachment_query_strategy
from app.domain.observability.badcase import (
    OVERLAP_JACCARD_BLOCK_THRESHOLD,
    IsolationBlocked,
    assert_isolated,
)
from app.domain.retrieval.attachment_targeted import (
    AttachmentRetrievalUniverseMemberV1,
    AttachmentRetrievalUniverseV1,
    AttachmentTargetedChunkV1,
    rank_attachment_targeted_chunks,
)


FIXTURE = Path(__file__).with_name("attachment_targeted_retrieval_cases_v1.jsonl")
REPOSITORY_ROOT = FIXTURE.parents[2]
SCHEMA_VERSION = "attachment-targeted-retrieval-eval.v1"
_TRAINING_ROOTS = (
    REPOSITORY_ROOT / "training",
    REPOSITORY_ROOT / "data" / "training",
    REPOSITORY_ROOT / "tests" / "training",
    REPOSITORY_ROOT / "apps" / "api" / "data" / "training",
)


def _cases() -> list[dict[str, object]]:
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line]


def _universe(*refs: str) -> AttachmentRetrievalUniverseV1:
    return AttachmentRetrievalUniverseV1(
        members=tuple(
            AttachmentRetrievalUniverseMemberV1(
                attachment_ref=ref,
                attachment_order=order,
                manifest_hash=(str(order + 1) * 64),
                chunk_manifest_hash=(str(order + 3) * 64),
                index_hash=(str(order + 5) * 64),
            )
            for order, ref in enumerate(refs)
        )
    )


def _chunk(
    chunk_id: str,
    text: str,
    *,
    attachment_ref: str = "synthetic-a",
    ordinal: int = 1,
    vector: tuple[float, ...] | None = (1.0, 0.0),
    page: int | None = None,
    heading_path: tuple[str, ...] = (),
    table_id: str | None = None,
    row_start: int | None = None,
) -> AttachmentTargetedChunkV1:
    return AttachmentTargetedChunkV1(
        attachment_ref=attachment_ref,
        chunk_id=chunk_id,
        ordinal=ordinal,
        text=text,
        content_hash=("a" if attachment_ref.endswith("a") else "b") * 64,
        token_estimate=8,
        locator=AttachmentSourceLocatorV1(
            page=page,
            heading_path=heading_path,
            table_id=table_id,
            row_start=row_start,
            row_end=row_start,
        ),
        vector=vector,
    )


def _fixture(case: dict[str, object]) -> tuple[AttachmentRetrievalUniverseV1, tuple[AttachmentTargetedChunkV1, ...], tuple[float, ...] | None, bool]:
    fixture_id = str(case["fixture_id"])
    if fixture_id == "cn_clause":
        return _universe("synthetic-a"), (_chunk("cn-clause-8", "第八条 违约责任", page=8),), None, True
    if fixture_id == "arabic_clause":
        return _universe("synthetic-a"), (_chunk("arabic-clause-8", "第8条 合成补救", page=8),), None, True
    if fixture_id == "heading":
        return _universe("synthetic-a"), (_chunk("docx-payment-heading", "synthetic payment terms", heading_path=("Payment Terms",)),), None, True
    if fixture_id == "pdf_page":
        return _universe("synthetic-a"), (_chunk("pdf-page-3", "synthetic obligations", page=3),), None, True
    if fixture_id == "xlsx_row":
        return _universe("synthetic-a"), (_chunk("xlsx-fees-row-2", "synthetic fee row", table_id="fees", row_start=2),), None, True
    if fixture_id == "keyword":
        return _universe("synthetic-a"), (_chunk("keyword-payment", "付款期限为合成日期"),), (1.0, 0.0), False
    if fixture_id == "semantic":
        return _universe("synthetic-a"), (_chunk("semantic-remedy", "未履行义务应赔付损失"),), (1.0, 0.0), False
    if fixture_id == "multi_file":
        return _universe("synthetic-a", "synthetic-b"), (
            _chunk("file-a-payment", "付款期限为合成日期", attachment_ref="synthetic-a"),
            _chunk("file-b-payment", "付款期限为合成日期", attachment_ref="synthetic-b"),
        ), (1.0, 0.0), False
    if fixture_id == "no_hit":
        return _universe("synthetic-a"), (_chunk("irrelevant", "付款期限", vector=(-1.0, 0.0)),), (1.0, 0.0), False
    raise AssertionError(f"fixture has no ranker material: {fixture_id}")


def test_catalogue_schema_guard_bindings_and_safe_content() -> None:
    cases = _cases()
    assert len(cases) >= 12
    case_ids = [str(case["case_id"]) for case in cases]
    assert len(case_ids) == len(set(case_ids))
    assert {str(case["category"]) for case in cases} >= {
        "explicit_locator", "heading_keyword", "semantic_paraphrase", "multi_file", "no_hit", "full_text_routing"
    }
    for case in cases:
        assert set(case) == {"schema_version", "case_id", "category", "fixture_id", "format", "query", "expected", "guard_nodeids", "owner_reviewed"}
        assert case["schema_version"] == SCHEMA_VERSION
        assert case["owner_reviewed"] is True
        expected = case["expected"]
        assert isinstance(expected, dict)
        assert set(expected) == {"strategy", "expected_hit_ids", "citation_required", "forbid_fallback"}
        assert expected["strategy"] in {"targeted", "full_text"}
        assert isinstance(expected["expected_hit_ids"], list)
        assert isinstance(expected["citation_required"], bool)
        assert expected["forbid_fallback"] is True
        assert all("raw_" not in key and key not in {"document_text", "history", "token", "password"} for key in case)
        for nodeid in case["guard_nodeids"]:
            _assert_guard_nodeid(str(nodeid))


def test_strategy_and_ranker_meet_v1_thresholds() -> None:
    cases = _cases()
    successes: dict[str, list[bool]] = {"explicit_locator": [], "heading_keyword": [], "semantic_paraphrase": []}
    for case in cases:
        expected = case["expected"]
        assert isinstance(expected, dict)
        decision = select_attachment_query_strategy(str(case["query"]))
        assert decision.strategy == expected["strategy"], case["case_id"]
        if expected["strategy"] != "targeted":
            continue
        universe, chunks, query_vector, exact_only = _fixture(case)
        result = rank_attachment_targeted_chunks(
            query=str(case["query"]),
            universe=universe,
            chunks=chunks,
            query_vector=query_vector,
            allow_exact_locator_without_semantic=exact_only,
        )
        expected_hit_ids = set(expected["expected_hit_ids"])
        observed = {item.chunk.chunk_id for item in result.chunks}
        matched = expected_hit_ids <= observed
        if str(case["category"]) in successes:
            successes[str(case["category"])].append(matched)
        if expected_hit_ids:
            assert result.outcome == "hits", case["case_id"]
            assert matched, case["case_id"]
            assert expected["citation_required"] is True
        else:
            assert result.outcome in {"empty", "low_confidence"}, case["case_id"]
            assert expected["citation_required"] is False
    assert _recall(successes["explicit_locator"]) == 1.0
    assert _recall(successes["heading_keyword"]) >= 0.95
    assert _recall(successes["semantic_paraphrase"]) >= 0.90


def test_catalogue_is_isolated_from_training_candidates() -> None:
    assert OVERLAP_JACCARD_BLOCK_THRESHOLD == 0.8
    shapes = [str(case["query"]) for case in _cases()]
    with pytest.raises(IsolationBlocked, match="exact_or_normalized_overlap"):
        assert_isolated(shapes[0], shapes)
    for root in _TRAINING_ROOTS:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.suffix.lower() not in {".json", ".jsonl"}:
                continue
            for candidate in _training_texts(path):
                try:
                    assert_isolated(candidate, shapes)
                except IsolationBlocked as exc:  # pragma: no cover - only with local training data
                    pytest.fail(f"training/eval overlap in {path}: {exc.reason}")


def _recall(values: list[bool]) -> float:
    assert values
    return sum(values) / len(values)


def _assert_guard_nodeid(nodeid: str) -> None:
    relative, separator, name = nodeid.partition("::")
    assert separator == "::" and relative.startswith("apps/api/app/tests/test_")
    path = REPOSITORY_ROOT / relative
    assert path.is_file(), nodeid
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    assert any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
        for node in tree.body
    ), nodeid


def _training_texts(path: Path) -> list[str]:
    try:
        payloads = [json.loads(line) for line in path.read_text(encoding="utf-8", errors="ignore").splitlines() if line] if path.suffix == ".jsonl" else [json.loads(path.read_text(encoding="utf-8", errors="ignore"))]
    except json.JSONDecodeError:
        return []
    return _texts(payloads)


def _texts(value: object, key: str | None = None) -> list[str]:
    if isinstance(value, dict):
        return [text for child_key, child in value.items() for text in _texts(child, str(child_key).lower())]
    if isinstance(value, list):
        return [text for child in value for text in _texts(child, key)]
    return [value] if isinstance(value, str) and key in {"input", "query", "query_shape", "text"} else []
