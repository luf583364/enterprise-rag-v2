"""Single-page media remains tied to file grants and measured JSON byte budgets."""

import base64
import json
from hashlib import sha256

import pytest
from pydantic import ValidationError

from app.domain.network_policy.contracts import (
    EgressCallV1,
    MAX_EGRESS_WIRE_BYTES,
    MAX_OCR_IMAGE_PIXELS,
    MAX_OCR_SOURCE_BYTES,
    OcrPageMediaV1,
    SourceVersionRefV1,
)
from app.tests.test_network_policy import authorized_source, evaluate, state


def ocr_call(*, internal=False, kind="document"):
    call, facts, actor, auth = state(
        purpose="ocr", method="intranet" if internal else "cloud", internal=internal
    )
    original = b"synthetic original file bytes"
    source = SourceVersionRefV1(
        kind=kind,
        source_id="source-1",
        version="file-revision-1",
        content_hash=sha256(original).hexdigest(),
    )
    image = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a3YQAAAAASUVORK5CYII="
    )
    payload = {
        "model": "synthetic-ocr",
        "file": "data:image/png;base64," + base64.b64encode(image).decode(),
    }
    media = OcrPageMediaV1(
        source=source,
        source_byte_size=len(original),
        page_number=101,
        media_type="image/png",
        image_hash=sha256(image).hexdigest(),
        image_byte_size=len(image),
        width=1,
        height=1,
        wire_bytes=len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()),
    )
    call = update_call(call, input_sources=(source,), input_text="", input_tokens=0, media=media)
    grant = facts.grants[0].model_copy(
        update={
            "source_kind": kind,
            "source_version": source.version,
            "content_hash": source.content_hash,
        }
    )
    facts = facts.model_copy(update={"sources": (authorized_source(source),), "grants": (grant,)})
    return call, facts, actor, auth


def update_call(call, **changes):
    return EgressCallV1.model_validate(
        call.model_dump() | {"input_text": call.input_text} | changes
    )


def update_media(call, **changes):
    return update_call(call, media=call.media.model_dump() | changes)


@pytest.mark.parametrize("internal", [False, True])
@pytest.mark.parametrize("kind", ["document", "attachment"])
def test_exact_file_version_media_with_measured_wire_budget_is_allowed(internal, kind):
    call, facts, actor, auth = ocr_call(internal=internal, kind=kind)
    assert evaluate(call, facts, actor, auth).outcome == "allow"
    assert call.input_tokens == 0 and call.input_text.get_secret_value() == ""
    assert call.media.page_number == 101  # Original page, not selected page count.
    assert "base64" not in call.model_dump_json() and "input_text" not in call.model_dump()


@pytest.mark.parametrize(
    "change",
    [
        {"version": "old-file-revision"},
        {"content_hash": "b" * 64},
        {"source_id": "other-file"},
        {"kind": "conversation_turn"},
    ],
)
def test_media_cannot_claim_a_different_root_or_version(change):
    call, facts, actor, auth = ocr_call()
    source = SourceVersionRefV1.model_validate(call.media.source.model_dump() | change)
    call = update_media(call, source=source)
    assert evaluate(call, facts, actor, auth).reason_code == "egress_source_denied"


def test_media_file_cannot_be_only_an_indirect_parent():
    call, facts, actor, auth = ocr_call()
    derived = SourceVersionRefV1(
        kind="conversation_turn", source_id="summary", version="v1", content_hash="c" * 64
    )
    facts = facts.model_copy(
        update={
            "sources": (*facts.sources, authorized_source(derived, parents=(call.media.source,)))
        }
    )
    call = update_call(call, input_sources=(derived,))
    assert evaluate(call, facts, actor, auth).reason_code == "egress_source_denied"


@pytest.mark.parametrize(
    "failure", ["missing_media", "wrong_purpose", "revoked", "unreadable", "missing_lineage"]
)
def test_media_never_bypasses_existing_purpose_or_file_authority(failure):
    call, facts, actor, auth = ocr_call()
    if failure == "missing_media":
        call = update_call(call, media=None)
    elif failure == "wrong_purpose":
        call = update_call(call, binding=call.binding.model_dump() | {"purpose": "answer"})
    elif failure == "revoked":
        facts = facts.model_copy(
            update={"grants": (facts.grants[0].model_copy(update={"status": "REVOKED"}),)}
        )
    else:
        field = "currently_readable" if failure == "unreadable" else "lineage_resolved"
        facts = facts.model_copy(
            update={"sources": (facts.sources[0].model_copy(update={field: False}),)}
        )
    assert evaluate(call, facts, actor, auth).outcome == "deny"


@pytest.mark.parametrize("kind", ["pixels", "wire_budget", "underreported_wire", "text_tokens"])
def test_media_budget_denial_precedes_synthetic_transport(kind):
    call, facts, actor, auth = ocr_call()
    if kind == "pixels":
        call = update_media(call, width=MAX_OCR_IMAGE_PIXELS, height=2)
    elif kind == "wire_budget":
        call = update_call(call, max_input_bytes=call.media.wire_bytes - 1)
    elif kind == "underreported_wire":
        call = update_media(call, wire_bytes=call.media.image_byte_size)
    else:
        call = update_call(
            call, input_text="real text instructions", input_tokens=call.max_input_tokens + 1
        )
    transmissions = []
    decision = evaluate(call, facts, actor, auth)
    if decision.outcome == "allow":
        transmissions.append(call.call_id)
    assert decision.reason_code == "egress_budget_exceeded"
    assert transmissions == []


@pytest.mark.parametrize(
    "change",
    [
        {"wire_bytes": MAX_EGRESS_WIRE_BYTES + 1},
        {"image_byte_size": MAX_EGRESS_WIRE_BYTES + 1},
        {"source_byte_size": MAX_OCR_SOURCE_BYTES + 1},
        {"source_byte_size": 0},
        {"page_number": 0},
        {"page_number": True},
        {"width": 0},
        {"height": True},
        {"media_type": "application/pdf"},
        {"image_hash": "not-a-hash"},
        {"image": "base64-must-not-enter-contract"},
    ],
)
def test_invalid_or_unbounded_media_is_rejected_at_dto_boundary(change):
    call, *_ = ocr_call()
    with pytest.raises(ValidationError):
        update_media(call, **change)


def test_plain_text_calls_remain_compatible_and_media_is_frozen():
    call, facts, actor, auth = state()
    assert call.media is None and evaluate(call, facts, actor, auth).outcome == "allow"
    media = ocr_call()[0].media
    with pytest.raises(ValidationError):
        media.width = 2
