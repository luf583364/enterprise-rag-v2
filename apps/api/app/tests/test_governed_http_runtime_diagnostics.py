"""Request correlation through the real published model runtime, without model IO."""

from dataclasses import replace

from app.tests.test_model_request_runtime import (
    configured as configured,
    harness as harness,
    runtime,
)


def test_default_transport_keeps_request_id_and_does_not_replace_injected_client(configured):
    injected_runtime = runtime(configured)
    assert injected_runtime.resolve("answer", None)._client is injected_runtime.client
    default_runtime = replace(injected_runtime, client=None)
    model = default_runtime.resolve("answer", None)
    assert model._client.request_id == default_runtime.context.request_id
    assert injected_runtime.client.calls == []
