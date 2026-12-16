"""Synthetic files, retained OCR bindings and the existing guarded transport."""

import base64
import hashlib
import json
import struct
import zlib
import sys
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import fitz
import pytest
from PIL import Image

from app.domain.network_policy.contracts import SourceVersionRefV1
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.ingestion.parsers.base import NeedsOcrError
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed
from app.infrastructure.ocr import model_access_engine as module
from app.infrastructure.ocr.glm_ocr_engine import GlmOcrError
from app.infrastructure.ocr.model_access_engine import PublishedGlmOcrEngine
from app.tests.test_governed_http import synthetic_server
from app.tests.test_model_access_generator import FakeClient, adapter


@pytest.fixture
def image_file(tmp_path):
    path = tmp_path / "synthetic.png"
    Image.new("RGB", (32, 24), "white").save(path)
    return path


def engine(path, *, client=None, authorize=None, destination=None, **changes):
    template = adapter(destination=destination)
    h = SimpleNamespace(
        calls=[], secrets=[], client=client or FakeClient({"md_results": "OCR text"})
    )
    connection, model, binding = template._connection, template._model, template._binding
    model = model.model_copy(update={"model_kind": "ocr", "model_id": "published-ocr"})
    binding = binding.model_copy(update={"purpose_id": "ocr"})
    h.kwargs = (
        dict(
            connection=connection,
            model=model,
            binding=binding,
            destination=template._destination,
            source=SourceVersionRefV1(
                kind="attachment",
                source_id="owned-attachment",
                version="manifest-v1",
                content_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
            ),
            authorize=authorize or h.calls.append,
            secret=lambda: h.secrets.append(1) or "synthetic-secret",
            client=h.client,
        )
        | changes
    )
    h.engine = PublishedGlmOcrEngine(**h.kwargs)
    return h


def test_image_input_has_actual_binary_budget_and_exact_source_provenance(image_file):
    h = engine(image_file)
    result = h.engine.recognize(str(image_file), content_type="image/png")
    assert result.pages[0].text == "OCR text"
    assert len(h.calls) == 2 and h.calls[0] == h.calls[1]
    image = h.calls[0]
    assert image.image == image_file.read_bytes()
    assert image.source.content_hash == image.image_hash == hashlib.sha256(image.image).hexdigest()
    assert (image.width, image.height, image.page_number) == (32, 24, 1)
    assert image.source_byte_size == len(image.image)
    assert not hasattr(image, "input_tokens") and "image=b" not in repr(image)
    url, request = h.client.calls[0]
    assert url.endswith("/layout_parsing")
    payload = request["payload"]
    assert payload["model"] == "published-ocr" and not payload["return_crop_images"]
    assert base64.b64decode(payload["file"].split(",")[1]) == image.image
    assert image.wire_bytes == len(json.dumps(payload, ensure_ascii=False).encode())
    assert image.wire_bytes > len(image.image) and "messages" not in payload
    assert h.secrets == [1]


@pytest.mark.parametrize(
    "first_response",
    [
        {"md_results": ""},
        ProviderRequestFailed(http_status=503),
        {
            "layout_details": [
                [
                    {
                        "label": "table",
                        "content": (
                            "<table><tr><td>Item</td><td>Value</td></tr><tr><td>A</td><td></td><td>42</td></tr></table>"
                        ),
                    }
                ]
            ]
        },
    ],
)
def test_candidate_ocr_retries_one_empty_or_transient_result(image_file, first_response):
    class RetryClient(FakeClient):
        def request_json(self, policy, url, **kwargs):
            self.responses = first_response if not self.calls else {"md_results": "Recovered text"}
            return super().request_json(policy, url, **kwargs)

    h = engine(image_file, client=RetryClient(None), retry_candidate_page=True)
    result = h.engine.recognize(str(image_file), content_type="image/png")
    assert result.pages[0].text == "Recovered text"
    assert len(h.client.calls) == 2
    assert len(h.calls) == 4 and all(call == h.calls[0] for call in h.calls)


@pytest.mark.parametrize("empty_middle", [False, True])
def test_long_candidate_image_keeps_all_parts_on_one_source_page(tmp_path, empty_middle):
    path = tmp_path / "long.png"
    img = Image.new("RGB", (40, 300), "white")
    for y in range(10, img.height, 20):
        img.paste("black", (4, y, 36, y + 3))
    img.save(path)

    class PartClient(FakeClient):
        def request_json(self, policy, url, **kwargs):
            self.responses = {
                "md_results": "" if empty_middle and self.calls else str(len(self.calls) + 1)
            }
            return super().request_json(policy, url, **kwargs)

    h = engine(path, client=PartClient(None), retry_candidate_page=True)
    if empty_middle:
        with pytest.raises(NeedsOcrError) as interrupted:
            h.engine.recognize(str(path), content_type="image/png")
        assert interrupted.value.pages == (1,)
        return
    (page,) = h.engine.recognize(str(path), content_type="image/png").pages
    parts = h.calls[::2]
    assert 1 < len(parts) <= 8 and max(part.height for part in parts) <= img.width * 1.5
    assert b"".join(Image.open(BytesIO(part.image)).tobytes() for part in parts) == img.tobytes()
    assert page.page == 1 and page.text.splitlines() == [str(i + 1) for i in range(len(parts))]
    assert all(part.width == img.width and part.page_number == 1 for part in parts)
    assert all(
        part.source.content_hash == hashlib.sha256(path.read_bytes()).hexdigest() for part in parts
    )


@pytest.mark.parametrize("denied", [False, True])
def test_document_segments_share_context_and_stop_after_failed_pair(tmp_path, denied):
    from contextvars import ContextVar
    from threading import Event

    path = tmp_path / "segments.png"
    img = Image.new("RGB", (60, 400), "white")
    for y in range(10, 400, 20):
        img.paste((y // 2, 0, 0), (5, y, 50, y + 6))
    img.save(path)
    parts = list(module._long_image_parts(path.read_bytes(), *img.size))
    assert len(parts) > 2
    task = ContextVar("task")
    task.set("candidate")
    second = Event()
    seen = []

    class OrderedClient:
        def request_json(self, policy, url, **kwargs):
            assert task.get() == "candidate"
            kwargs["authorize"]()
            index = parts.index(kwargs["payload"]["file"])
            seen.append(index)
            if index == 0:
                assert second.wait(3)
            if index == 1:
                second.set()
                if denied:
                    raise EgressPolicyDenied("egress_source_denied")
            return {"md_results": str(index)}

    source = engine(path).kwargs["source"].model_copy(update={"kind": "document"})
    h = engine(path, client=OrderedClient(), source=source, retry_candidate_page=True)
    if denied:
        with pytest.raises(EgressPolicyDenied):
            h.engine.recognize(str(path), content_type="image/png")
        assert sorted(seen) == [0, 1]
    else:
        (page,) = h.engine.recognize(str(path), content_type="image/png").pages
        assert page.text.splitlines() == list(map(str, range(len(parts))))
        assert len(h.calls) == 2 * len(parts)


@pytest.mark.parametrize("recovered", [True, False])
def test_long_image_grid_retry_reauthorizes_tight_crop_once(tmp_path, recovered):
    path = tmp_path / "table.png"
    img = Image.new("RGBA", (80, 420), "white")
    for y in range(20, 420, 40):
        img.paste("black", (20, y, 60, y + 6))
    img.putpixel((6, 10), (254, 255, 255, 255))
    img.save(path)

    class GridClient(FakeClient):
        def request_json(self, policy, url, **kwargs):
            self.responses = (
                {"md_results": "ok"}
                if self.calls and recovered
                else {
                    "layout_details": [
                        [
                            {
                                "label": "table",
                                "content": "<table><tr><td>A</td><td>B</td></tr><tr><td>1</td></tr></table>",
                            }
                        ]
                    ]
                }
            )
            return super().request_json(policy, url, **kwargs)

    h = engine(path, client=GridClient(None), retry_candidate_page=True)
    if recovered:
        (page,) = h.engine.recognize(str(path), content_type="image/png").pages
        assert page.text.splitlines() == ["ok"] * (len(h.client.calls) - 1)
    else:
        with pytest.raises(NeedsOcrError, match="OCR_TABLE_GRID_INCONSISTENT"):
            h.engine.recognize(str(path), content_type="image/png")
        assert len(h.client.calls) == 2
    first, retry = h.calls[:4:2]
    assert first.source == retry.source and first.page_number == retry.page_number == 1
    assert retry.image_hash == hashlib.sha256(retry.image).hexdigest() != first.image_hash
    assert retry.width < first.width and h.calls[3] == retry
    assert Image.open(BytesIO(retry.image)).getpixel((4, 4)) == (254, 255, 255, 255)
    assert base64.b64decode(h.client.calls[1][1]["payload"]["file"].split(",")[1]) == retry.image


def test_pdf_selected_page_numbers_and_table_parser_are_reused(tmp_path):
    path = tmp_path / "synthetic.pdf"
    with fitz.open() as document:
        for number in range(4):
            page = document.new_page(width=100, height=100)
            page.insert_text((12, 30), f"Page {number + 1}")
        document.save(path)
    h = engine(
        path,
        client=FakeClient(
            {
                "layout_details": [
                    [
                        {"label": "text", "content": "Synthetic page"},
                        {
                            "label": "table",
                            "content": '<table><tr><td colspan="2">cell</td></tr></table>',
                        },
                    ]
                ]
            }
        ),
    )
    result = h.engine.recognize(str(path), content_type="application/pdf", pages={2, 4})
    assert [page.page for page in result.pages] == [2, 4]
    assert [image.page_number for image in h.calls] == [2, 2, 4, 4]
    assert all(image.source == h.kwargs["source"] for image in h.calls)
    assert result.pages[1].tables[0].page == 4
    assert result.pages[1].tables[0].raw_matrix == [["cell", "cell"]]
    assert result.pages[1].tables[0].merged_ranges[0].col_end == 1


@pytest.mark.parametrize("deny_at", [1, 2])
def test_policy_denial_survives_before_secret_and_at_send(image_file, deny_at):
    calls = []
    refusal = EgressPolicyDenied("source_revoked")

    def authorize(image):
        calls.append(image)
        if len(calls) == deny_at:
            raise refusal

    h = engine(image_file, authorize=authorize)
    with pytest.raises(EgressPolicyDenied) as raised:
        h.engine.recognize(str(image_file), content_type="image/png")
    assert raised.value is refusal
    assert len(h.secrets) == deny_at - 1 and not h.client.calls


def test_source_bytes_changed_immediately_before_send_are_denied(image_file):
    h = engine(image_file)
    original = h.client.request_json

    def mutate(*args, **kwargs):
        image_file.write_bytes(b"replaced local source")
        return original(*args, **kwargs)

    h.client.request_json = mutate
    with pytest.raises(EgressPolicyDenied, match="source_version_changed"):
        h.engine.recognize(str(image_file), content_type="image/png")
    assert not h.client.calls


def test_missing_or_mismatched_source_never_reads_secret(image_file):
    h = engine(image_file)
    image_file.write_bytes(b"not the admitted source")
    with pytest.raises(EgressPolicyDenied, match="source_version_changed"):
        h.engine.recognize(str(image_file), content_type="image/png")
    assert not h.secrets and not h.client.calls


@pytest.mark.parametrize(
    "change", ["adapter", "model_kind", "binding_revision", "source", "disabled"]
)
def test_unimplemented_or_unbound_configuration_is_refused(image_file, change):
    h = engine(image_file)
    kwargs = h.kwargs.copy()
    if change == "adapter":
        kwargs["connection"] = kwargs["connection"].model_copy(
            update={"adapter_id": "openai_compatible"}
        )
    elif change == "model_kind":
        kwargs["model"] = kwargs["model"].model_copy(update={"model_kind": "chat"})
    elif change == "binding_revision":
        kwargs["binding"] = kwargs["binding"].model_copy(update={"model_revision": 99})
    elif change == "source":
        kwargs["source"] = kwargs["source"].model_copy(update={"kind": "database"})
    else:
        kwargs["connection"] = kwargs["connection"].model_copy(update={"state": "disabled"})
    with pytest.raises(GlmOcrError, match="MODEL_CONFIG_INVALID"):
        PublishedGlmOcrEngine(**kwargs)
    assert not h.secrets and not h.client.calls


def test_full_json_budget_rejects_base64_expansion_before_authority_and_secret(image_file):
    # A valid PNG below the provider's binary limit exceeds the transport budget
    # after base64. No image OCR or business data is involved.
    Image.new("RGB", (1300, 1300), "white").save(image_file, compress_level=0)
    assert image_file.stat().st_size < 5_242_880
    h = engine(image_file)
    with pytest.raises(ProviderRequestFailed, match="MODEL_REQUEST_TOO_LARGE"):
        h.engine.recognize(str(image_file), content_type="image/png")
    assert not h.calls and not h.secrets and not h.client.calls


def test_invalid_image_is_not_disguised_as_text_or_sent(tmp_path):
    path = tmp_path / "fake.png"
    path.write_text("Private-looking input must never become a text probe")
    h = engine(path)
    with pytest.raises(GlmOcrError, match="MODEL_OCR_INPUT_INVALID"):
        h.engine.recognize(str(path), content_type="image/png")
    assert not h.secrets and not h.client.calls


def test_missing_optional_image_dependency_is_controlled_and_sends_nothing(image_file, monkeypatch):
    h = engine(image_file)
    monkeypatch.setitem(sys.modules, "PIL", None)
    with pytest.raises(GlmOcrError, match="MODEL_CAPABILITY_MISSING"):
        h.engine.recognize(str(image_file), content_type="image/png")
    assert not h.secrets and not h.client.calls


def test_shared_pixel_limit_still_applies_when_pillow_global_guard_is_disabled(
    image_file, monkeypatch
):
    # Rewrite only the synthetic PNG header and its CRC: no large allocation.
    data = image_file.read_bytes()
    header = struct.pack(">II", 10_000, 10_000) + data[24:29]
    image_file.write_bytes(
        data[:16] + header + struct.pack(">I", zlib.crc32(b"IHDR" + header)) + data[33:]
    )
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", None)
    h = engine(image_file)
    with pytest.raises(GlmOcrError, match="MODEL_OCR_INPUT_INVALID"):
        h.engine.recognize(str(image_file), content_type="image/png")
    assert not h.secrets and not h.client.calls


def test_pdf_pages_share_one_deadline_instead_of_resetting_per_page(tmp_path, monkeypatch):
    path = tmp_path / "deadline.pdf"
    with fitz.open() as document:
        document.new_page(width=20, height=20)
        document.new_page(width=20, height=20)
        document.save(path)
    clock = [0.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    h = engine(path)
    original = h.client.request_json

    def slow(*args, **kwargs):
        response = original(*args, **kwargs)
        clock[0] = 61.0
        return response

    h.client.request_json = slow
    with pytest.raises(ProviderRequestFailed, match="MODEL_PROVIDER_TIMEOUT"):
        h.engine.recognize(str(path), content_type="application/pdf")
    assert len(h.client.calls) == 1 and h.secrets == [1]


def test_secret_lookup_time_is_charged_to_original_deadline(image_file, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])

    def slow_secret():
        clock[0] = 61.0
        return "synthetic-secret"

    h = engine(image_file, secret=slow_secret)
    with pytest.raises(ProviderRequestFailed, match="MODEL_PROVIDER_TIMEOUT"):
        h.engine.recognize(str(image_file), content_type="image/png")
    assert not h.client.calls


def test_expired_task_deadline_refuses_before_any_file_io_or_secret(image_file, monkeypatch):
    h = engine(image_file, deadline=datetime.now(UTC) - timedelta(seconds=1))
    monkeypatch.setattr(
        module, "_validate_input", lambda *args, **kwargs: pytest.fail("expired file I/O")
    )
    with pytest.raises(ProviderRequestFailed, match="MODEL_PROVIDER_TIMEOUT"):
        h.engine.recognize("never-inspect-this-path", content_type="image/png")
    assert not h.calls and not h.secrets and not h.client.calls


def test_naive_task_deadline_is_rejected(image_file):
    with pytest.raises(GlmOcrError, match="MODEL_CONFIG_INVALID"):
        engine(image_file, deadline=datetime(2026, 9, 14))


@pytest.mark.parametrize("task_seconds,expected", [(5, 5), (120, 60)])
def test_actual_transport_uses_smaller_task_and_binding_budget(
    image_file, monkeypatch, task_seconds, expected
):
    now = datetime.now(UTC)
    monkeypatch.setattr(module, "datetime", SimpleNamespace(now=lambda _: now))
    monkeypatch.setattr(module.time, "monotonic", lambda: 100.0)
    h = engine(image_file, deadline=now + timedelta(seconds=task_seconds))
    h.engine.recognize(str(image_file), content_type="image/png")
    assert h.client.calls[0][1]["timeout"] == expected


def test_authorization_and_secret_time_reduce_task_deadline_transport_budget(
    image_file, monkeypatch
):
    now, clock = datetime.now(UTC), [100.0]
    monkeypatch.setattr(module, "datetime", SimpleNamespace(now=lambda _: now))
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])

    def authorize(_):
        clock[0] += 1

    def secret():
        clock[0] += 2
        return "synthetic-secret"

    h = engine(image_file, deadline=now + timedelta(seconds=5), authorize=authorize, secret=secret)
    h.engine.recognize(str(image_file), content_type="image/png")
    assert h.client.calls[0][1]["timeout"] == 2


@pytest.mark.parametrize("phase", ["authorize", "secret"])
def test_task_budget_exhausted_during_preparation_never_calls_transport(
    image_file, monkeypatch, phase
):
    now, clock = datetime.now(UTC), [0.0]
    monkeypatch.setattr(module, "datetime", SimpleNamespace(now=lambda _: now))
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    kwargs = {}

    def slow(*args):
        clock[0] = 3.0
        return "synthetic-secret"

    kwargs[phase] = slow
    h = engine(image_file, deadline=now + timedelta(seconds=2), **kwargs)
    with pytest.raises(ProviderRequestFailed, match="MODEL_PROVIDER_TIMEOUT"):
        h.engine.recognize(str(image_file), content_type="image/png")
    assert not h.client.calls
    if phase == "authorize":
        assert not h.secrets


@pytest.mark.parametrize(
    "reply", [{}, {"error": {"message": "private provider detail"}}, {"md_results": 42}]
)
def test_invalid_provider_reply_is_safe_failure(image_file, reply):
    h = engine(image_file, client=FakeClient(reply))
    with pytest.raises(ProviderRequestFailed) as result:
        h.engine.recognize(str(image_file), content_type="image/png")
    assert str(result.value) == "MODEL_PROVIDER_REJECTED"


def test_published_ocr_rejects_misaligned_table_without_retry(image_file):
    h = engine(
        image_file,
        client=FakeClient(
            {
                "layout_details": [
                    [
                        {
                            "label": "table",
                            "content": "<table><tr><td>Item</td><td>Value</td></tr><tr><td>A</td><td></td><td>42</td></tr></table>",
                        }
                    ]
                ]
            }
        ),
    )
    with pytest.raises(NeedsOcrError, match="OCR_TABLE_GRID_INCONSISTENT") as error:
        h.engine.recognize(str(image_file), content_type="image/png")
    assert error.value.pages == (1,)
    assert len(h.client.calls) == 1


def test_actual_guarded_http_transport_and_no_legacy_transport(image_file, monkeypatch):
    from app.infrastructure.ocr import glm_ocr_engine

    monkeypatch.setattr(
        glm_ocr_engine, "_post_json", lambda *args: pytest.fail("legacy transport called")
    )
    body = json.dumps({"md_results": "Real synthetic socket"}).encode()

    def reply(socket, _):
        received = requests[-1]
        while b"\r\n\r\n" not in received:
            received += socket.recv(4096)
        headers, _, payload = received.partition(b"\r\n\r\n")
        size = next(
            int(line.split(b":", 1)[1])
            for line in headers.split(b"\r\n")
            if line.lower().startswith(b"content-length:")
        )
        while len(payload) < size:
            payload += socket.recv(size - len(payload))
        assert json.loads(payload)["model"] == "published-ocr"
        socket.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n" + body
        )

    with synthetic_server(reply) as (destination, requests):
        h = engine(image_file, client=GovernedHttpClient(), destination=destination)
        assert (
            h.engine.recognize(str(image_file), content_type="image/png").pages[0].text
            == "Real synthetic socket"
        )
        assert len(requests) == 1 and len(h.calls) >= 3
