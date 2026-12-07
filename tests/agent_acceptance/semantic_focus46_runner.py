"""Fixed-input verifier adapter; caller must supply the NORMAL request runtime.

No service/identity/grant creation or network action occurs at import. There is
an opt-in eight-task ASGI CLI in semantic_focus46_execute.py; default is offline.
"""
from __future__ import annotations

import json
import time
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

from semantic_focus46_preflight import load_heldout_inputs, load_inputs

DIAGNOSTIC_CALL = ContextVar("semantic_focus46_diagnostic_call", default=False)


class MeteredCompletion:
    def __init__(self, proxy, record):
        self.proxy = proxy
        self.record = record
        self.calls = 0

    def verification_limits(self):
        return self.proxy.verification_limits()

    def complete(self, request):
        permitted = "verification_reduce" if self.calls == 0 else "verification_repair"
        if self.calls >= 2 or request.operation != permitted:
            raise RuntimeError("Diagnostic task permits one verification and at most one protocol repair")
        self.calls += 1
        start = time.monotonic()
        self.record({"status": "call_started", "operation": request.operation,
                "call_ordinal": self.calls, "timeout_ms": request.timeout_ms,
                "max_output_tokens": request.max_output_tokens})
        try:
            token = DIAGNOSTIC_CALL.set(request.operation)
            try:
                raw = self.proxy.complete(request)
            finally:
                DIAGNOSTIC_CALL.reset(token)
        except Exception as exc:
            self.record({"status": "call_failed", "operation": request.operation,
                    "error_class": type(exc).__name__, "seconds": time.monotonic() - start})
            raise
        self.record({"status": "call_returned", "operation": request.operation,
                "raw_public_response": raw, "seconds": time.monotonic() - start})
        return raw



def run_case(case_id, *, runtime, sources, claim, evidence, output_directory, heldout=False):
    """Run one fixed task under existing governed authority, never synthesize it.

    runtime/sources must be returned together by prepare_chat_models; claim and
    evidence come from the host's normal source admission. Before calling, the
    host must have explicit current permission and installed safe wire capture.
    Output directory is a fresh, single-version ledger, not a resume queue.
    """
    from app.application.model_access.chat_model_sources import ChatModelSources
    from app.application.model_access.model_request_runtime import ModelRequestRuntime
    if not isinstance(runtime, ModelRequestRuntime) or not isinstance(sources, ChatModelSources):
        raise TypeError("Require the normal authenticated chat runtime and sources")
    inputs = load_heldout_inputs() if heldout else load_inputs()
    fixed = next((item for item in inputs if item["case_id"] == case_id), None)
    if fixed is None:
        raise ValueError("Unknown frozen case")
    if runtime.context != sources.context or evidence.request_ref.request_id != runtime.context.request_id:
        raise ValueError("Runtime/source/evidence identity mismatch")
    expected_content = fixed["candidate_content"]
    actual_content = json.loads(claim.text) if isinstance(expected_content, dict) else claim.text
    if actual_content != expected_content or claim.statement_kind != fixed["statement_kind"]:
        raise ValueError("Candidate differs from frozen input")
    if claim.verification_mode != "semantic_entailment":
        raise ValueError("This diagnostic requires semantic verification")
    items = {item.evidence_id: item for item in evidence.items}
    if len(claim.evidence_ids) != 1 or claim.evidence_ids[0] not in items:
        raise ValueError("Require exactly one admitted, full frozen paragraph")
    selected = items[claim.evidence_ids[0]]
    if getattr(selected.candidate.content, "text", None) != fixed["source_text"]:
        raise ValueError("Evidence differs from frozen input")
    # Reuses source/version/ownership checks; no hand-built ModelCallSources.
    sources.observe_bundle(evidence)
    if runtime.trusted_sources("attachment_analysis", None) != sources.for_model("attachment_analysis", None):
        raise ValueError("Runtime does not use this request's governed source closure")

    return run_verifier_task(case_id, runtime=runtime, sources=sources, evidence=evidence,
        output_directory=output_directory,
        metadata={"source_text_sha256": fixed["source_text_sha256"],
                  "fixture_reference_date": fixed["verification_date"]},
        invoke=lambda verifier, timeout_ms: verifier.verify(claim, evidence, timeout_ms=timeout_ms))


def run_verifier_task(task_id, *, runtime, sources, evidence, output_directory, metadata, invoke):
    """Shared metered seam for entailment or root's fixed coverage cases.

    invoke(verifier, timeout_ms) must call exactly one verifier operation. The
    coverage adapter must validate its frozen inputs before reaching this seam.
    It uses verifier.review_request_coverage(input, candidates, timeout_ms=...).
    """
    from app.application.analysis.attachment_semantic_entailment_verifier import AttachmentSemanticEntailmentVerifier
    from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy, published_model_scope
    if runtime.context != sources.context or evidence.request_ref.request_id != runtime.context.request_id:
        raise ValueError("Runtime/source/evidence identity mismatch")
    sources.observe_bundle(evidence)
    if runtime.trusted_sources("attachment_analysis", None) != sources.for_model("attachment_analysis", None):
        raise ValueError("Runtime source closure mismatch")
    if not task_id or any(char not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for char in task_id):
        raise ValueError('Unsafe diagnostic task ID')
    output = Path(output_directory)
    output.mkdir(parents=True, exist_ok=True)
    # x mode is an irreversible-attempt marker for this local diagnostic ledger.
    # A crash leaves started, never an invitation to repeat the request.
    ledger = output / f"{task_id}.jsonl"
    with ledger.open("x", encoding="utf-8") as stream:
        def record(value):
            stream.write(json.dumps(value, ensure_ascii=False) + "\n")
            stream.flush()

        record({**metadata, "status": "started", "case_id": task_id,
                "request_id": runtime.context.request_id,
                "model_access_release_id": runtime.context.model_access_release_id,
                "actual_verification_date": evidence.built_at.date().isoformat(),
                "source_bundle_hash": evidence.bundle_hash if hasattr(evidence,'bundle_hash') else None})
        proxy = PurposeModelProxy("attachment_analysis")

        completion = MeteredCompletion(proxy, record)
        from app.application.model_access.model_evidence_scope import model_evidence_scope
        with published_model_scope(runtime.resolve, embedding_cache=runtime.embedding_cache), model_evidence_scope(evidence):
            verifier = AttachmentSemanticEntailmentVerifier(
                completion, max_input_tokens=None, max_output_tokens=None,
                max_duration_ms=None, repair_protocol=True,
            )
            result = invoke(verifier, max(0, int(
                (evidence.scope_grant_ref.expires_at - datetime.now(UTC)).total_seconds() * 1000)))
        record({"status": "completed", "calls": completion.calls,
                "decision": result.model_dump(mode="json")})
        return result
