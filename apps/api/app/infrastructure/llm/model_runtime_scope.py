"""Request-local model selection; cached factories never hold request authority."""

from __future__ import annotations

from concurrent.futures import Future
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from threading import Lock
import time
from typing import TYPE_CHECKING, Protocol, cast

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.domain.generation.generator import Generator
from app.domain.observability.sink import observe_stage
from app.domain.ingestion.parsers.advanced import OcrEngine, OcrResult
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.retrieval.evidence import EvidencePack
from app.domain.retrieval.evidence import EvidenceItem
from app.domain.retrieval.rerank import Reranker, RerankResult
from app.domain.tokens.embedding_budget import EmbeddingInputBudget
from app.infrastructure.embedding.base import EmbeddingProvider, embedding_fingerprint

if TYPE_CHECKING:
    from app.infrastructure.llm.attachment_semantic_completion import (
        BoundedAnalysisCompletionRequest,
    )


class ModelPort(Generator, Protocol):
    def complete(self, request: BoundedAnalysisCompletionRequest) -> str: ...


ModelResolver = Callable[
    [str, EvidencePack | None], ModelPort | EmbeddingProvider | OcrEngine | Reranker
]


class RequestEmbeddingCache:
    """Single-flight query vectors; lifetime is exactly one published model scope."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._queries: dict[tuple[str, str], Future[tuple[float, ...]]] = {}
        self._computations = 0
        self._hits = 0
        self._provider_latency_ms = 0
        self._failed_calls = 0
        self._first_call_started_at: datetime | None = None
        self._last_call_completed_at: datetime | None = None

    def claim(self, key: tuple[str, str]) -> tuple[Future[tuple[float, ...]], bool]:
        with self._lock:
            existing = self._queries.get(key)
            if existing is not None:
                self._hits += 1
                return existing, False
            created: Future[tuple[float, ...]] = Future()
            self._queries[key] = created
            self._computations += 1
            return created, True

    def stats(self) -> tuple[int, int, int]:
        """Return computations, cache hits and unique keys without exposing query text."""

        with self._lock:
            return self._computations, self._hits, len(self._queries)

    def record_provider_call(
        self,
        *,
        started_at: datetime,
        completed_at: datetime,
        duration_ms: int,
        failed: bool,
    ) -> None:
        with self._lock:
            self._provider_latency_ms += max(0, duration_ms)
            self._failed_calls += int(failed)
            if self._first_call_started_at is None or started_at < self._first_call_started_at:
                self._first_call_started_at = started_at
            if self._last_call_completed_at is None or completed_at > self._last_call_completed_at:
                self._last_call_completed_at = completed_at

    def telemetry(self) -> "EmbeddingCallTelemetry":
        with self._lock:
            return EmbeddingCallTelemetry(
                provider_calls=self._computations,
                cache_hits=self._hits,
                unique_keys=len(self._queries),
                provider_latency_ms=self._provider_latency_ms,
                failed_calls=self._failed_calls,
                first_call_started_at=self._first_call_started_at,
                last_call_completed_at=self._last_call_completed_at,
            )


@dataclass(frozen=True, slots=True)
class EmbeddingCallTelemetry:
    provider_calls: int
    cache_hits: int
    unique_keys: int
    provider_latency_ms: int
    failed_calls: int
    first_call_started_at: datetime | None
    last_call_completed_at: datetime | None


@dataclass(frozen=True)
class _PublishedScope:
    resolve: ModelResolver
    embedding_cache: RequestEmbeddingCache = field(default_factory=RequestEmbeddingCache)


@dataclass(frozen=True)
class _LegacyScope:
    authorize: Callable[[], None]


_scope: ContextVar[_PublishedScope | _LegacyScope | None] = ContextVar(
    "model_runtime", default=None
)


@contextmanager
def published_model_scope(
    resolver: ModelResolver,
    *,
    embedding_cache: RequestEmbeddingCache | None = None,
):
    token = _scope.set(_PublishedScope(resolver, embedding_cache or RequestEmbeddingCache()))
    try:
        yield
    finally:
        _scope.reset(token)


@contextmanager
def legacy_model_scope(authorize_legacy: Callable[[], None]):
    if isinstance(_scope.get(), _PublishedScope):
        raise EgressPolicyDenied()
    token = _scope.set(_LegacyScope(authorize_legacy))
    try:
        yield
    finally:
        _scope.reset(token)


def require_legacy_model_access() -> None:
    """Call outside transport catches, immediately before every old-provider send."""
    scope = _scope.get()
    if isinstance(scope, _PublishedScope):
        raise EgressPolicyDenied()
    if isinstance(scope, _LegacyScope):
        scope.authorize()
        return
    settings = get_settings()
    if settings.flags.network_modes_v1:
        raise EgressPolicyDenied()
    if settings.persistence_backend != "sqlite":
        return
    # No cached permission and no schema creation. Retained bindings still guard
    # old workers after feature-flag rollback. Failure to inspect is denial.
    from app.infrastructure.persistence.db import make_session_factory
    from app.infrastructure.persistence.sqlite_network_policy_store import SQLiteNetworkPolicyStore
    from app.infrastructure.persistence.tables import SessionNetworkBindingRow

    database = make_url(settings.database_url).database
    if not database or database == ":memory:" or not Path(database).is_file():
        raise EgressPolicyDenied("network_policy_unavailable")
    engine = create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True),
    )
    try:
        sessions = make_session_factory(engine)
        store = SQLiteNetworkPolicyStore(sessions)
        if store.has_cutover(settings.canonical_organization_id):
            raise EgressPolicyDenied()
        with sessions() as session:
            bound = session.scalar(
                select(SessionNetworkBindingRow.session_id)
                .where(SessionNetworkBindingRow.workspace_id == settings.canonical_organization_id)
                .limit(1)
            )
        if bound is not None:
            raise EgressPolicyDenied()
    except EgressPolicyDenied:
        raise
    except Exception:
        raise EgressPolicyDenied("network_policy_unavailable") from None
    finally:
        engine.dispose()


@dataclass(frozen=True)
class PurposeModelProxy:
    purpose: str
    legacy: ModelPort | None = None

    def _resolve(self, evidence: EvidencePack | None) -> ModelPort:
        scope = _scope.get()
        if isinstance(scope, _PublishedScope):
            return cast(ModelPort, scope.resolve(self.purpose, evidence))
        require_legacy_model_access()
        if self.legacy is None:
            raise EgressPolicyDenied("purpose_model_unavailable")
        return self.legacy

    @property
    def provider_id(self) -> str:
        return (
            "published-model-access"
            if isinstance(_scope.get(), _PublishedScope)
            else getattr(self.legacy, "provider_id", "legacy")
        )

    @property
    def provider_version(self) -> str:
        return getattr(self._resolve(None), "provider_version", "unknown")

    def generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str:
        with observe_stage("model.completion", purpose=self.purpose, operation="generate"):
            return self._resolve(evidence).generate(
                prompt,
                evidence,
                max_tokens=max_tokens,
                usage_sink=usage_sink,
            )

    def stream_generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> Iterator[str]:
        with observe_stage("model.completion", purpose=self.purpose, operation="stream_generate"):
            yield from self._resolve(evidence).stream_generate(
                prompt,
                evidence,
                max_tokens=max_tokens,
                usage_sink=usage_sink,
            )

    def complete(self, request: BoundedAnalysisCompletionRequest) -> str:
        with observe_stage("model.completion", purpose=self.purpose, operation="complete"):
            return self._resolve(None).complete(request)

    def verification_limits(self) -> tuple[int, int, int]:
        return self._resolve(None).verification_limits()

    def verification_uses_shared_reasoning(self) -> bool:
        return self._resolve(None).verification_uses_shared_reasoning()


@dataclass(frozen=True)
class PurposeEmbeddingProxy:
    """The existing cached vector store resolves its model for each operation."""

    legacy: EmbeddingProvider | None = None

    @property
    def input_budget(self) -> EmbeddingInputBudget | None:
        return getattr(self._resolve(), "input_budget", None)

    def _resolve(self) -> EmbeddingProvider:
        scope = _scope.get()
        if isinstance(scope, _PublishedScope):
            return cast(EmbeddingProvider, scope.resolve("embedding", None))
        require_legacy_model_access()
        if self.legacy is None:
            raise EgressPolicyDenied("purpose_model_unavailable")
        return self.legacy

    @property
    def fingerprint(self) -> str:
        if isinstance(_scope.get(), _PublishedScope):
            return embedding_fingerprint(self._resolve())
        # Startup may inspect legacy metadata without performing model I/O.
        return embedding_fingerprint(self.legacy)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._resolve().embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        scope = _scope.get()
        if not isinstance(scope, _PublishedScope):
            return self._resolve().embed_query(text)
        provider = self._resolve()
        normalized_query = " ".join(text.split())
        key = (embedding_fingerprint(provider), normalized_query)
        future, owner = scope.embedding_cache.claim(key)
        if owner:
            call_started_at = datetime.now(UTC)
            call_started = time.monotonic()
            failed = False
            try:
                future.set_result(tuple(provider.embed_query(text)))
            except BaseException as exc:
                failed = True
                future.set_exception(exc)
                raise
            finally:
                scope.embedding_cache.record_provider_call(
                    started_at=call_started_at,
                    completed_at=datetime.now(UTC),
                    duration_ms=max(0, int((time.monotonic() - call_started) * 1000)),
                    failed=failed,
                )
        else:
            # Cached compute must still re-check the live request authorization;
            # only the duplicate provider inference is skipped.
            revalidate = getattr(provider, "authorize_cached_query", None)
            if callable(revalidate):
                revalidate(text)
        return list(future.result())


@dataclass(frozen=True)
class PurposeRerankProxy:
    """Pass the exact candidate evidence to the retained request resolver."""

    def rerank(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        if not items:
            return []
        scope = _scope.get()
        if not isinstance(scope, _PublishedScope):
            raise EgressPolicyDenied("network_context_required")
        pack = EvidencePack(query=query, items=items)
        model = cast(Reranker, scope.resolve("document_rerank", pack))
        return model.rerank(query, items)

    def rerank_candidates(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        return self.rerank(query, items)

    def rerank_candidates_with_trace(self, query: str, items: list[EvidenceItem]) -> RerankResult:
        import time

        started = time.monotonic()
        reranked = self.rerank(query, items)
        return RerankResult(
            items=reranked,
            invocation_count=1 if items else 0,
            inference_ms=max(0, int((time.monotonic() - started) * 1000)),
            applied=bool(items),
        )


@dataclass(frozen=True)
class PurposeOcrProxy:
    """The cached parser selects OCR from the current task's retained release."""

    legacy: OcrEngine | None = None

    def _resolve(self) -> OcrEngine:
        scope = _scope.get()
        if isinstance(scope, _PublishedScope):
            return cast(OcrEngine, scope.resolve("ocr", None))
        require_legacy_model_access()
        if self.legacy is None:
            raise EgressPolicyDenied("purpose_model_unavailable")
        return self.legacy

    @property
    def name(self) -> str:
        return self._resolve().name

    def recognize(
        self,
        path: str,
        *,
        content_type: str,
        lang: str = "ch",
        pages: set[int] | None = None,
    ) -> OcrResult:
        return self._resolve().recognize(path, content_type=content_type, lang=lang, pages=pages)
