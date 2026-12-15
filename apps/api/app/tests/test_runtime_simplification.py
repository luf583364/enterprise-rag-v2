"""Controlled production-loop regressions; no provider or business data calls."""

import json

import pytest

from app.domain.agent_run.attachment_read import AttachmentReadSource, select_attachment_read
from app.domain.context.attachment_analysis import AttachmentSegmentV1, AttachmentSourceLocatorV1
from app.tests.test_bounded_attachment_read import source
from app.tests.test_bounded_chat_agent import Adapter, request, run_agent


@pytest.mark.anyio
@pytest.mark.parametrize("context_tokens,expected_calls", [(None, 4), (32000, 2)])
async def test_whole_source_fits_one_observation_without_skipping_tail(
    tmp_path, monkeypatch, context_tokens, expected_calls
):
    from app.schemas.events import DoneEvent
    from app.infrastructure.storage.bounded_agent_runs import AgentRunStore

    monkeypatch.setattr(
        Adapter,
        "office_binding_metadata",
        lambda self: {"model": "fake", "max_output_tokens": 1000, "context_tokens": context_tokens},
    )
    texts = [f"第 {i} 项条件，仅在验收后生效。" for i in range(70)]
    manifest = source().manifest.model_copy(
        update={
            "segments": tuple(
                AttachmentSegmentV1(
                    segment_id=f"part:{i}",
                    kind="text",
                    text=text,
                    locator=AttachmentSourceLocatorV1(source_span=f"paragraph:{i}"),
                )
                for i, text in enumerate(texts)
            )
        }
    )
    material = AttachmentReadSource(manifest, "v1", "a" * 64)
    tail = select_attachment_read(material, query=texts[-1])["read_chunks"][0]["chunk_id"]

    async def verify(*args, **kwargs):
        (claim,) = kwargs["attachment_analysis_draft"].claims
        assert claim.document.body == texts[-1]
        assert claim.source_chunk_ids == (tail,)
        yield DoneEvent(request_id="test-request", latency_ms=1)

    final = (
        "submit_attachment_analysis",
        {
            "draft": {
                "claims": [
                    {
                        "source_refs": ["attachment"],
                        "source_chunk_ids": [tail],
                        "document": {"slot": "conclusion", "body": texts[-1]},
                    }
                ]
            }
        },
    )

    def turns():
        for _ in range(4):
            yield ("read_attachment", {"attachment_ref": "attachment"})
            store = AgentRunStore(tmp_path / "runs")
            state = store.read(store.list("owner", "owned-session")[0]["run_id"])
            if state["sources"]["attachment"]["summary_read_finished"]:
                yield final
                return
        raise AssertionError("reading did not make bounded progress")

    state, inputs, events, _ = await run_agent(
        tmp_path,
        turns(),
        chat_request=request(attachment_refs=["attachment"]).model_copy(
            update={"message": "请总结整份材料。"}
        ),
        read_manifest=lambda ref: material,
        delegate=verify,
    )
    assert not [event for event in events if event.type == "error"]
    assert state["model_calls"] == expected_calls
    assert list(state["sources"]["attachment"]["read_chunks"].values()) == texts
    observations = [json.loads(m["content"]) for m in inputs[-1]["messages"] if m["role"] == "tool"]
    assert observations[-1]["cumulative_read_scope"] == "complete"
    assert observations[-1]["next_chunk_id"] is None
    assert sum(len(page["read_chunks"]) for page in observations) == 70
    assert len(state["tool_calls"]) == expected_calls


@pytest.mark.parametrize("budget", [600, 1600, 4000])
def test_bounded_continuous_read_keeps_cursor_and_exact_source(budget):
    material = source()
    collected = []
    cursor = None
    while True:
        page = select_attachment_read(material, start_at_chunk_id=cursor, token_budget=budget)
        assert page["read_chunks"]
        collected.extend(page["read_chunks"])
        cursor = page["next_chunk_id"]
        if cursor is None:
            break
    from app.domain.context.attachment_analysis import build_attachment_chunks
    from app.domain.agent_run.attachment_full_text_execution import (
        ATTACHMENT_FULL_TEXT_CHUNK_TARGET_TOKENS,
    )

    expected = build_attachment_chunks(
        material.manifest, target_tokens=ATTACHMENT_FULL_TEXT_CHUNK_TARGET_TOKENS
    ).chunks
    assert [c["chunk_id"] for c in collected] == [c.chunk_id for c in expected]
    assert [c["text"] for c in collected] == [c.text for c in expected]


def test_continuous_read_checks_cancellation_before_consuming_more_source():
    checks = []

    def cancelled():
        checks.append(True)
        if len(checks) == 3:
            raise RuntimeError("AGENT_RUN_CANCELLED")

    with pytest.raises(RuntimeError, match="CANCELLED"):
        select_attachment_read(source(), token_budget=100000, check=cancelled)
    assert len(checks) == 3


@pytest.mark.parametrize("suffix", ["md", "docx"])
def test_parsed_long_document_preserves_all_text_and_locators_in_fewer_reads(tmp_path, suffix):
    from hashlib import sha256
    from app.domain.context.attachment_analysis import project_attachment_manifest
    from app.domain.ingestion.parsers.docx_parser import DocxParserReal
    from app.domain.ingestion.parsers.markdown_parser import MarkdownParser

    texts = [f"登记项目 {i:03}：已收货 {i} 件，计划复核 {i + 2} 件。" for i in range(100)]
    texts.append("最后一项限制：数量单位为件，计划复核并不等于已完成验收；保修期限未提供。")
    path = tmp_path / f"material.{suffix}"
    if suffix == "md":
        path.write_text("# 合成登记说明\n\n" + "\n\n".join(texts), encoding="utf-8")
        parser, content_type = MarkdownParser(), "text/markdown"
    else:
        from docx import Document

        document = Document()
        document.add_heading("合成登记说明", level=1)
        for text in texts:
            document.add_paragraph(text)
        document.save(path)
        parser, content_type = DocxParserReal(), source().manifest.content_type
    parsed = parser.parse(
        str(path), file_id="attachment", file_name=path.name, content_type=content_type
    )
    manifest = project_attachment_manifest(
        parsed, attachment_ref="attachment", source_truncated=False
    )
    material = AttachmentReadSource(manifest, "v1", sha256(path.read_bytes()).hexdigest())
    results = []
    for budget in (None, 20000):
        chunks, cursor, pages = [], None, 0
        while True:
            page = select_attachment_read(material, start_at_chunk_id=cursor, token_budget=budget)
            assert page["read_chunks"] and page["content_sha256"] == material.content_sha256
            chunks.extend(page["read_chunks"])
            pages += 1
            cursor = page["next_chunk_id"]
            if cursor is None:
                break
        results.append((chunks, pages))
    assert results[0][0] == results[1][0]
    assert results[1][1] < results[0][1]
    complete_text = "\n".join(chunk["text"] for chunk in results[1][0])
    assert all(text in complete_text for text in texts)
    assert all(chunk["locator"] for chunk in results[1][0])


def test_model_reserves_current_input_and_output_before_expanding_observation():
    from app.infrastructure.llm.bounded_agent_model import BoundedAgentModel

    budgets = []
    for prompt, output in [("short", 1000), ("longer " * 500, 1000), ("short", 4000)]:
        adapter = Adapter([(None, {"content": "reply"})])
        adapter.office_binding_metadata = lambda: {
            "model": "fake",
            "context_tokens": 32000,
            "max_output_tokens": output,
        }
        model = BoundedAgentModel(
            adapter_factory=lambda: adapter, before_call=lambda: None, record_call=lambda _: None
        )
        model.invoke(prompt)
        budgets.append(model.observation_token_budget)
    assert 0 < budgets[1] < budgets[0] < 32000 - 1000
    assert 0 < budgets[2] < budgets[0]


def test_single_semantic_claim_uses_existing_batch_receipt_path():
    from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
    from app.application.analysis.attachment_semantic_entailment_verifier import (
        BatchAttachmentSemanticEntailmentVerifier,
        attachment_revision_verification,
    )
    from app.tests.test_claim_verifier_v2 import _candidate_set
    from app.tests.test_attachment_semantic_entailment_verifier import _claim
    from app.tests.test_attachment_verification_batches import supported_units
    from app.tests.test_verification_alignment_v3 import data

    source_input, claim = _claim(text="Alpha is approved.", evidence_text="Alpha is approved.")
    calls = []

    class Completion:
        def verification_limits(self):
            return 24000, 8192, 60000

        def complete(self, request):
            calls.append(request)
            return json.dumps({"units": supported_units(data(request))})

    verifier = ClaimVerifierV2(
        semantic_verifier=BatchAttachmentSemanticEntailmentVerifier(
            Completion(), max_input_tokens=None, max_output_tokens=None, max_duration_ms=None
        )
    )
    receipts = set()
    for revised in (False, True):
        with attachment_revision_verification(receipts, revised=revised):
            result = verifier.verify(source_input, _candidate_set(source_input, (claim,)))
        assert [c.claim_id for c in result.verified_claims] == [claim.claim_id]
    assert len(calls) == 1


def test_verified_facts_arrive_before_coverage_but_coverage_failure_blocks_completion():
    from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
    from app.domain.agent_run.attachment_request_coverage import (
        ATTACHMENT_REQUEST_COVERAGE_VERSION,
        AttachmentRequestCoverageV1,
    )
    from app.tests.test_claim_verifier_v2 import _candidate_set, _semantic_claim
    from app.tests.test_verified_section_stream import Verifier
    from app.tests._analysis_v2_fixtures import attachment_input

    source_input = attachment_input()
    claim = _semantic_claim(source_input.evidence.items[0], claim_id="supported-fact")
    events = []

    class Coverage(Verifier):
        def review_request_coverage(self, analysis_input, candidates, *, timeout_ms=None):
            events.append("coverage")
            return AttachmentRequestCoverageV1(
                schema_version=ATTACHMENT_REQUEST_COVERAGE_VERSION,
                analysis_input_hash=analysis_input.analysis_input_hash,
                candidate_set_hash=candidates.candidate_set_hash,
                failure_code="ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE",
            )

    result = ClaimVerifierV2(semantic_verifier=Coverage()).verify(
        source_input,
        _candidate_set(source_input, (claim,)),
        require_request_coverage=True,
        section_consumer=lambda section: events.append(section.claim.claim_id),
    )
    assert events == ["supported-fact", "coverage"]
    assert result.request_coverage.failure_code == "ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE"
    assert "ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE" in result.limitations
