"""Keep request model authority active only while its event iterator executes."""

from collections.abc import AsyncIterator, Callable
from contextlib import nullcontext
import logging

from pydantic import BaseModel

from app.application.chat_model_sources import ChatModelSources
from app.application.model_evidence_scope import model_evidence_observer
from app.application.model_request_runtime import ModelRequestRuntime
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.observability.execution_evidence_trace import (
    PublishedEmbeddingSpanProjection,
    record_published_embedding_span,
)
from app.domain.observability.sink import ObservabilitySink
from app.infrastructure.llm.model_runtime_scope import legacy_model_scope, published_model_scope
from app.schemas.events import DoneEvent, ErrorEvent

logger = logging.getLogger(__name__)


async def model_runtime_stream(
    events: AsyncIterator[BaseModel],
    *,
    runtime: ModelRequestRuntime | None,
    sources: ChatModelSources | None = None,
    authorize_legacy: Callable[[], None] | None = None,
    request_id: str,
    observability_sink: ObservabilitySink | None = None,
    release_id: str | None = None,
) -> AsyncIterator[BaseModel]:
    def scope():
        if runtime is not None:
            return published_model_scope(
                runtime.resolve,
                embedding_cache=runtime.embedding_cache,
            )
        if authorize_legacy is not None:
            return legacy_model_scope(authorize_legacy)
        return nullcontext()

    def observer():
        return (
            model_evidence_observer(sources.observe_bundle)
            if sources is not None
            else nullcontext()
        )

    try:
        while True:
            with scope(), observer():
                event = await anext(events)
                if sources is not None:
                    sources.observe_event(event)
            # No request authority leaks to an unrelated consumer between yields.
            yield event
    except StopAsyncIteration:
        return
    except EgressPolicyDenied as exc:
        yield ErrorEvent(
            code=exc.code,
            message="当前输入或资料不满足此回答方式的使用条件，请检查模式与资料许可。",
        )
        yield DoneEvent(request_id=request_id, latency_ms=0)
    finally:
        try:
            close = getattr(events, "aclose", None)
            if close is not None:
                with scope(), observer():
                    await close()
        finally:
            if runtime is not None:
                computations, hits, unique_keys = runtime.embedding_cache.stats()
                telemetry = runtime.embedding_cache.telemetry()
                logger.info(
                    "request embedding cache summary request_id=%s computations=%s "
                    "hits=%s unique_keys=%s provider_latency_ms=%s failed_calls=%s",
                    request_id,
                    computations,
                    hits,
                    unique_keys,
                    telemetry.provider_latency_ms,
                    telemetry.failed_calls,
                    extra={"request_id": request_id},
                )
                if (
                    telemetry.provider_calls
                    and telemetry.first_call_started_at is not None
                    and telemetry.last_call_completed_at is not None
                ):
                    record_published_embedding_span(
                        observability_sink,
                        trace_id=request_id,
                        release_id=release_id,
                        projection=PublishedEmbeddingSpanProjection(
                            provider_calls=telemetry.provider_calls,
                            cache_hits=telemetry.cache_hits,
                            unique_keys=telemetry.unique_keys,
                            failed_calls=telemetry.failed_calls,
                            provider_latency_ms=telemetry.provider_latency_ms,
                        ),
                        started_at=telemetry.first_call_started_at,
                        completed_at=telemetry.last_call_completed_at,
                    )
