"""Keep request model authority active only while its event iterator executes."""

from collections.abc import AsyncIterator, Callable
from contextlib import nullcontext
import logging
import time

from anyio import to_thread

from pydantic import BaseModel

from app.application.model_access.chat_model_sources import ChatModelSources
from app.application.model_access.model_evidence_scope import model_evidence_observer
from app.application.model_access.model_request_runtime import ModelRequestRuntime
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.context.query_plan import (
    HistorySelectionUnavailable,
    SubjectReplySelectionUnavailable,
    QueryPlan,
)
from app.domain.observability.execution_evidence_trace import (
    PublishedEmbeddingSpanProjection,
    record_published_embedding_span,
)
from app.domain.observability.sink import ObservabilitySink
from app.infrastructure.llm.model_runtime_scope import legacy_model_scope, published_model_scope
from app.schemas.events import DoneEvent, ErrorEvent
from app.schemas.chat import ChatRequest

logger = logging.getLogger(__name__)


async def chat_history_stream(
    request: ChatRequest,
    create_events: Callable[..., AsyncIterator[BaseModel]],
    *,
    sources: ChatModelSources | None,
    query_rewriter: object | None,
    prepare_subject_reply: Callable[[], QueryPlan | None] | None = None,
) -> AsyncIterator[BaseModel]:
    """Defer history selection until inside the governed model/error scope."""
    query_plan = None
    if request.skill_selection is not None:
        from app.application.conversation.office_skill_chat import office_query_plan

        request = request.model_copy(update={"history": []})
        query_plan = office_query_plan(request.message)
    elif sources is not None:
        history = await to_thread.run_sync(
            sources.select_history, query_rewriter, prepare_subject_reply
        )
        request = request.model_copy(update={"history": history})
        query_plan = sources.query_plan_override
    elif prepare_subject_reply is not None:
        query_plan = await to_thread.run_sync(prepare_subject_reply)
        if query_plan is not None:
            request = request.model_copy(update={"history": []})
    events = (
        create_events(request, query_plan_override=query_plan)
        if query_plan is not None
        else create_events(request)
    )
    try:
        async for event in events:
            yield event
    finally:
        await events.aclose()


def model_policy_error_event(code: str) -> ErrorEvent:
    messages = {
        "egress_source_denied": "本次问题或历史对话涉及的资料未通过当前服务的访问或用途许可检查。请联系管理员核对资料权限与用途许可。",
        "egress_destination_denied": "模型服务的网络连接未通过安全检查，请联系管理员检查网络及服务地址配置。",
        "network_permission_denied": "当前账号未获准使用此回答方式，请联系管理员或选择其他可用方式。",
        "purpose_model_unavailable": "本次处理所需模型尚未配置或暂时不可用，请联系管理员检查模型配置。",
        "source_version_changed": "资料版本已变化，请重新选择资料后提问。",
        "network_context_changed": "本次处理期间，会话的回答方式或模型配置已变化。请确认当前回答方式后重新发送问题。",
    }
    return ErrorEvent(
        code=code,
        message=messages.get(
            code, "当前输入或资料不满足此回答方式的使用条件，请检查模式与资料许可。"
        ),
    )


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
    started = time.monotonic()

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
                if isinstance(event, DoneEvent):
                    event = event.model_copy(
                        update={
                            "latency_ms": max(
                                event.latency_ms, int((time.monotonic() - started) * 1000)
                            ),
                        }
                    )
                if sources is not None:
                    sources.observe_event(event)
            # No request authority leaks to an unrelated consumer between yields.
            yield event
    except StopAsyncIteration:
        return
    except HistorySelectionUnavailable as exc:
        subject_reply = isinstance(exc, SubjectReplySelectionUnavailable)
        yield ErrorEvent(
            code="QUERY_SUBJECT_REPLY_SELECTION_UNAVAILABLE"
            if subject_reply
            else "QUERY_HISTORY_SELECTION_UNAVAILABLE",
            message="本次主体补充暂时无法识别，原查询尚未完成；请重试或补充完整公司名称。"
            if subject_reply
            else "本次问题的历史依赖判断未完成，请重试或明确是否需要参考前面的资料。",
        )
        yield DoneEvent(request_id=request_id, latency_ms=int((time.monotonic() - started) * 1000))
    except EgressPolicyDenied as exc:
        yield model_policy_error_event(exc.code)
        yield DoneEvent(request_id=request_id, latency_ms=int((time.monotonic() - started) * 1000))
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
