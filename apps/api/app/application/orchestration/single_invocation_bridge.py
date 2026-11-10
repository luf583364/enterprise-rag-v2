"""Single-source invocation bridge used by passive and controlled Shadow runs.

The bridge deliberately knows nothing about databases, vector stores, tools or
Evidence.  It only guarantees that both consumers receive the exact same
already-authorized result object.  A Shadow consumer failure is returned as
data and can never cause a second source invocation.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar


SourceResultT = TypeVar("SourceResultT")
LegacyProjectionT = TypeVar("LegacyProjectionT")
ShadowProjectionT = TypeVar("ShadowProjectionT")


@dataclass(frozen=True)
class SingleInvocationResult(Generic[SourceResultT, LegacyProjectionT, ShadowProjectionT]):
    source_result: SourceResultT
    legacy_projection: LegacyProjectionT
    shadow_projection: ShadowProjectionT | None
    shadow_error_code: str | None = None


class SingleInvocationBridge:
    """Fan one result out to Legacy and V1 consumers without re-execution."""

    def invoke_once(
        self,
        invoke: Callable[[], SourceResultT],
        *,
        legacy_consumer: Callable[[SourceResultT], LegacyProjectionT],
        shadow_consumer: Callable[[SourceResultT], ShadowProjectionT],
    ) -> SingleInvocationResult[SourceResultT, LegacyProjectionT, ShadowProjectionT]:
        """Controlled Smoke/eval seam. ``invoke`` is called exactly once."""

        source_result = invoke()
        return self.consume_existing(
            source_result,
            legacy_consumer=legacy_consumer,
            shadow_consumer=shadow_consumer,
        )

    def consume_existing(
        self,
        source_result: SourceResultT,
        *,
        legacy_consumer: Callable[[SourceResultT], LegacyProjectionT],
        shadow_consumer: Callable[[SourceResultT], ShadowProjectionT],
    ) -> SingleInvocationResult[SourceResultT, LegacyProjectionT, ShadowProjectionT]:
        """Passive seam. No callable capable of source access is accepted."""

        legacy_projection = legacy_consumer(source_result)
        try:
            shadow_projection = shadow_consumer(source_result)
        except Exception:
            return SingleInvocationResult(
                source_result=source_result,
                legacy_projection=legacy_projection,
                shadow_projection=None,
                shadow_error_code="SHADOW_PROJECTION_FAILED",
            )
        return SingleInvocationResult(
            source_result=source_result,
            legacy_projection=legacy_projection,
            shadow_projection=shadow_projection,
        )
