from __future__ import annotations

from app.application.orchestration.single_invocation_bridge import SingleInvocationBridge


def test_bridge_invokes_source_once_and_shares_the_exact_result_object() -> None:
    bridge = SingleInvocationBridge()
    source_calls = 0
    seen: list[int] = []
    result = {"rows": [["governed-value"]]}

    def invoke():
        nonlocal source_calls
        source_calls += 1
        return result

    dual = bridge.invoke_once(
        invoke,
        legacy_consumer=lambda value: seen.append(id(value)) or "legacy",
        shadow_consumer=lambda value: seen.append(id(value)) or "shadow",
    )

    assert source_calls == 1
    assert seen == [id(result), id(result)]
    assert dual.source_result is result
    assert dual.legacy_projection == "legacy"
    assert dual.shadow_projection == "shadow"


def test_shadow_projection_failure_never_reinvokes_source_or_legacy_consumer() -> None:
    bridge = SingleInvocationBridge()
    calls = {"source": 0, "legacy": 0, "shadow": 0}

    def invoke():
        calls["source"] += 1
        return object()

    def legacy(value):
        calls["legacy"] += 1
        return value

    def shadow(_value):
        calls["shadow"] += 1
        raise RuntimeError("adapter unavailable")

    dual = bridge.invoke_once(
        invoke,
        legacy_consumer=legacy,
        shadow_consumer=shadow,
    )

    assert calls == {"source": 1, "legacy": 1, "shadow": 1}
    assert dual.shadow_projection is None
    assert dual.shadow_error_code == "SHADOW_PROJECTION_FAILED"
