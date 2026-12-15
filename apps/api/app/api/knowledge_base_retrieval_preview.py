"""Session-authenticated, single-KB retrieval preview transport."""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from threading import BoundedSemaphore
from typing import Annotated, TypeVar
from urllib.parse import urlsplit
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, HTTPException, Path, Request

from app.api.auth import enforce_capability, require_authenticated, require_session_capability
from app.api.citations import citation_items_from_evidence
from app.api.model_access import get_model_access_service
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.resource_authorization_runtime_service import (
    RuntimeResourceAuthorizationUnavailable,
)
from app.application.bootstrap.container import Container, get_container
from app.application.evidence.knowledge_base_evidence_membership import (
    KnowledgeBaseEvidenceMembershipDenied,
)
from app.application.ingestion.index_rebuild_service import CandidateIndexBuildError
from app.application.knowledge_base.knowledge_base_retrieval_preview import (
    RetrievalPreviewEnvelope,
    RetrievalPreviewScope,
    best_preview_passage,
    capture_retrieval_preview_scope,
    compare_preview_rankings,
    direct_preview_span,
    prepare_preview_vector,
    preview_display_indices,
    rank_preview_candidates,
    rerank_within_preview_budget,
    retrieve_preview,
    select_hybrid_preview_hits,
)
from app.application.model_access.model_access_service import (
    FrozenEmbeddingSnapshotResolver,
    FrozenEmbeddingSnapshotRuntime,
    ModelAccessError,
)
from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotUnavailable
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal, UserStatus
from app.domain.knowledge_base.errors import (
    KnowledgeBaseRealtimeAccessDenied,
    KnowledgeBaseSnapshotError,
)
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import AuditPersistenceError, require_audit_sink
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    ActorContext,
    DeliveryPreference,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
)
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryVersionUnavailable,
    SourceBindingVersionedScopeRegistryProvider,
    source_binding_version,
)
from app.domain.retrieval.errors import RetrievalOperationalError
from app.domain.retrieval.evidence import EvidenceItem
from app.domain.evidence.rank_fusion import evidence_identity_key
from app.domain.retrieval.snapshot_validation import SnapshotEvidenceMismatch
from app.infrastructure.embedding.base import EmbeddingError
from app.infrastructure.model_access_secrets import ModelAccessSecretUnavailable
from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessStoreError
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    SQLiteNetworkPolicyStore,
)
from app.schemas.knowledge_base_retrieval_preview import (
    ComparedPreviewHit,
    RetrievalPreviewComparison,
    RetrievalPreviewHybridResult,
    RetrievalPreviewHit,
    RetrievalPreviewIndex,
    RetrievalPreviewRequest,
    RetrievalPreviewResult,
)

router = APIRouter(dependencies=[Depends(require_flag("kb_retrieval_preview_v1"))])
require_preview_manager = require_session_capability("knowledge.kb.manage")
KbId = Annotated[str, Path(min_length=1, max_length=64)]
Principal = Annotated[IdentityPrincipal, Depends(require_authenticated)]
Manager = Annotated[AuthorizationContext, Depends(require_preview_manager)]
Runtime = Annotated[Container, Depends(get_container)]
Config = Annotated[Settings, Depends(get_settings)]
_T = TypeVar("_T")
_slots = BoundedSemaphore(2)
_timeout_seconds = 12
_max_hits = 8
_max_excerpt_chars = 4000


def _error(status: int, code: str) -> HTTPException:
    return HTTPException(status, detail={"code": code})


def _scope(
    kb_id: str,
    query: str,
    principal: IdentityPrincipal,
    actor: AuthorizationContext,
    container: Container,
    request_id: str | None = None,
) -> RetrievalPreviewScope:
    enforce_capability(actor, "knowledge.query.execute")
    if (
        principal.credential_kind != "auth_session"
        or not principal.session_id
        or actor.actor_id != principal.user_id
    ):
        raise _error(403, "KB_RETRIEVAL_PREVIEW_DENIED")
    snapshots = container.authorized_knowledge_base_snapshot_service
    if snapshots is None or container.knowledge_base_evidence_membership_verifier is None:
        raise _error(503, "KB_RETRIEVAL_PREVIEW_UNAVAILABLE")
    identity = ActorContext(
        actor_id=principal.user_id,
        role=principal.role.value,
        authorization_revision=actor.authorization_revision,
        formal_role_keys=actor.role_keys,
        primary_department_id=principal.primary_department_id,
        auth_session_id=principal.session_id,
        identity_version="identity.v1",
    )
    context = ScopeRegistryContext(
        actor_id=identity.actor_id,
        role=identity.role,
        workspace_preference="knowledge",
        authorization_revision=identity.authorization_revision,
        auth_session_id=identity.auth_session_id,
        identity_version=identity.identity_version,
        primary_department_id=identity.primary_department_id,
    )
    runtime = container.runtime_snapshot_provider.freeze(context)
    provider = container.scope_registry_provider
    if isinstance(provider, SourceBindingVersionedScopeRegistryProvider):
        registry = provider.snapshot_for_source_binding_version(
            runtime.source_binding_version, context
        )
    else:
        registry = provider.snapshot(context)
        if source_binding_version(registry) != runtime.source_binding_version:
            raise _error(409, "KB_RETRIEVAL_PREVIEW_CHANGED")
    request_id = request_id or uuid4().hex
    envelope = RetrievalPreviewEnvelope(
        request_context=RequestContext(
            request_id=request_id,
            trace_id=request_id,
            root_span_id=request_id,
            received_at=datetime.now(UTC),
        ),
        actor_context=identity,
        query_input=QueryInput(raw_query=query, locale="zh-CN", timezone="Asia/Shanghai"),
        workspace_preference="knowledge",
        requested_resources=RequestedResources(
            selection_mode="scoped", knowledge_base_ids=(kb_id,)
        ),
        delivery_preference=DeliveryPreference(mode="analysis", stream=False),
        runtime_snapshot=runtime,
        replay_policy=ReplayPolicy(
            trace_detail_level="standard", restricted_snapshot_enabled=False
        ),
    )
    return capture_retrieval_preview_scope(
        envelope, registry, snapshots, container.resource_authorization_runtime_service
    )


def _index(
    scope: RetrievalPreviewScope,
    request: Request,
    settings: Settings,
    container: Container,
    actor: AuthorizationContext,
) -> tuple[RetrievalPreviewIndex, FrozenEmbeddingSnapshotRuntime | None]:
    ref = scope.ref
    version = container.knowledge_base_version_store.get_document_index_version(
        ref.kb_id, ref.document_index_version_id
    )
    inspection = container.knowledge_base_candidate_artifact_reader.get_document_index_artifact(
        ref.kb_id, ref.document_index_version_id
    )
    if (
        version is None
        or version.status != "ready"
        or version.document_index_version_id != ref.document_index_version_id
        or inspection.artifact_hash != version.artifact_hash
    ):
        raise _error(503, "KB_RETRIEVAL_PREVIEW_INDEX_UNAVAILABLE")
    name = None
    comparison = None
    snapshot = None
    binding = inspection.model_access_embedding_snapshot
    if binding is not None and binding.embedding_fingerprint == version.embedding_fingerprint:
        try:
            service = get_model_access_service(request, settings, container)
            model = FrozenEmbeddingSnapshotResolver(
                service.store, service.scope, tuple(service.destinations.values())
            ).resolve(binding.model_access_snapshot_id, binding.network_mode)
            if model.binding == binding:
                name = model.model.display_name
                if (
                    settings.flags.kb_retrieval_preview_hybrid_v1
                    and settings.flags.model_access_v1
                    and settings.flags.network_modes_v1
                    and getattr(container, "state_sessions", None) is not None
                    and (
                        model.destination.network_mode != "connected"
                        or actor.has_capability("network.external_model.use")
                    )
                    and model.connection.connection_id
                    not in service.store.get_state(service.scope)["disabled_connection_ids"]
                ):
                    host = urlsplit(model.destination.base_url).hostname
                    if host:
                        comparison = RetrievalPreviewComparison(
                            ref=canonical_sha256(
                                [
                                    ref.kb_id,
                                    ref.release_id,
                                    ref.document_index_version_id,
                                    version.artifact_hash,
                                    binding.embedding_fingerprint,
                                    model.policy_binding.model_dump(mode="json"),
                                    model.destination.model_dump(mode="json"),
                                ]
                            ),
                            service_host=host,
                        )
                        snapshot = model
        except (ModelAccessError, ModelAccessStoreError, ModelAccessSecretUnavailable):
            # A stale or disabled connection does not invalidate local lexical recall.
            pass
    return RetrievalPreviewIndex(
        release_id=ref.release_id,
        index_version=version.version,
        embedding_model=name,
        comparison=comparison,
    ), snapshot


def _check_access(scope: RetrievalPreviewScope, container: Container) -> None:
    container.retrieval_service.revalidate_snapshot_access(
        stage="delivery", snapshot_refs=(scope.ref,), **scope.access_arguments()
    )
    kb = container.kb_registry.get(scope.ref.kb_id)
    if kb is None or kb.active_release_id != scope.ref.release_id:
        raise _error(409, "KB_RETRIEVAL_PREVIEW_CHANGED")


async def _bounded(work: Callable[[], _T]) -> _T:
    def run() -> _T:
        if not _slots.acquire(blocking=False):
            raise _error(503, "KB_RETRIEVAL_PREVIEW_BUSY")
        try:
            return work()
        except EgressPolicyDenied:
            raise _error(403, "KB_RETRIEVAL_PREVIEW_EGRESS_DENIED") from None
        except (
            KnowledgeBaseRealtimeAccessDenied,
            KnowledgeBaseEvidenceMembershipDenied,
            PermissionError,
        ):
            raise _error(403, "KB_RETRIEVAL_PREVIEW_DENIED") from None
        except EmbeddingError as exc:
            if str(exc) == "MODEL_PROVIDER_TIMEOUT":
                raise _error(504, "KB_RETRIEVAL_PREVIEW_TIMEOUT") from None
            raise _error(503, "KB_RETRIEVAL_PREVIEW_EMBEDDING_UNAVAILABLE") from None
        except (ModelAccessError, ModelAccessStoreError, ModelAccessSecretUnavailable):
            raise _error(503, "KB_RETRIEVAL_PREVIEW_EMBEDDING_UNAVAILABLE") from None
        except RetrievalOperationalError:
            raise _error(503, "KB_RETRIEVAL_PREVIEW_UNAVAILABLE") from None
        except (CandidateIndexBuildError, KnowledgeBaseSnapshotError, SnapshotEvidenceMismatch):
            raise _error(503, "KB_RETRIEVAL_PREVIEW_INDEX_UNAVAILABLE") from None
        except (
            AuditPersistenceError,
            RuntimeSnapshotUnavailable,
            RuntimeResourceAuthorizationUnavailable,
            ScopeRegistryVersionUnavailable,
        ):
            raise _error(503, "KB_RETRIEVAL_PREVIEW_UNAVAILABLE") from None
        finally:
            _slots.release()

    try:
        with anyio.fail_after(_timeout_seconds):
            return await anyio.to_thread.run_sync(run, abandon_on_cancel=True)
    except TimeoutError:
        raise _error(504, "KB_RETRIEVAL_PREVIEW_TIMEOUT") from None


@router.get("/{kb_id}/retrieval-preview", response_model=RetrievalPreviewIndex)
async def get_retrieval_preview_index(
    kb_id: KbId,
    request: Request,
    principal: Principal,
    actor: Manager,
    container: Runtime,
    settings: Config,
) -> RetrievalPreviewIndex:
    request.state.authorization_audit_route = "/api/knowledge-bases/{kb_id}/retrieval-preview"

    def work():
        scope = _scope(kb_id, "knowledge retrieval preview", principal, actor, container)
        index, _ = _index(scope, request, settings, container, actor)
        _check_access(scope, container)
        return index

    return await _bounded(work)


def _citations(
    query: str, items: list[EvidenceItem], subject: str | None = None
) -> list[RetrievalPreviewHit]:
    result = []
    for citation, item in zip(citation_items_from_evidence(items), items, strict=True):
        span = direct_preview_span(item.text, subject) if subject is not None else None
        full_start = 0
        focus = None
        if span is not None:
            focus = item.text[span[0] : span[1]].strip()
        if len(item.text) > _max_excerpt_chars:
            if span is not None and span[1] - span[0] <= _max_excerpt_chars:
                start, end = span
            else:
                _, start, end = best_preview_passage(query, item.text)
            full_start = max(
                0, min(start - _max_excerpt_chars // 2, len(item.text) - _max_excerpt_chars)
            )
            full_start = max(full_start, end - _max_excerpt_chars)
            focus = item.text[start:end].strip()
        result.append(
            RetrievalPreviewHit.model_validate(
                {
                    **citation.model_dump(),
                    "preview_text": item.text[full_start : full_start + _max_excerpt_chars],
                    # Short chunks may describe several subjects; do not hide equal-scoring passages.
                    "focus_text": focus,
                }
            )
        )
    return result


@router.post(
    "/{kb_id}/retrieval-preview",
    response_model=RetrievalPreviewResult | RetrievalPreviewHybridResult,
)
async def run_retrieval_preview(
    kb_id: KbId,
    body: RetrievalPreviewRequest,
    request: Request,
    principal: Principal,
    actor: Manager,
    container: Runtime,
    settings: Config,
) -> RetrievalPreviewResult | RetrievalPreviewHybridResult:
    request.state.authorization_audit_route = "/api/knowledge-bases/{kb_id}/retrieval-preview"
    started = time.monotonic()
    deadline = started + _timeout_seconds

    def work():
        scope = _scope(
            kb_id,
            body.query,
            principal,
            actor,
            container,
            getattr(request.state, "authorization_audit_request_id", None),
        )
        if scope.ref.release_id != body.expected_release_id:
            raise _error(409, "KB_RETRIEVAL_PREVIEW_CHANGED")
        sink = container.observability_sink
        require_audit_sink(sink)
        index, snapshot = _index(scope, request, settings, container, actor)
        if body.comparison_ref is not None:
            if index.comparison is None or snapshot is None:
                raise _error(503, "KB_RETRIEVAL_PREVIEW_COMPARISON_UNAVAILABLE")
            if index.comparison.ref != body.comparison_ref:
                raise _error(409, "KB_RETRIEVAL_PREVIEW_CHANGED")
        pack = retrieve_preview(body.query, scope, container.retrieval_service)
        lexical_candidates, subject = rank_preview_candidates(body.query, pack.items)
        lexical = [
            lexical_candidates[index]
            for index in preview_display_indices(lexical_candidates, max_hits=_max_hits)
        ]
        items = lexical
        compared = []
        rerank_status = "unavailable"
        if body.comparison_ref is not None:
            model_service = get_model_access_service(request, settings, container)

            def revalidate() -> None:
                _check_access(scope, container)
                try:
                    current = model_service.current_actor(scope.grant.actor_id)
                except ModelAccessError:
                    raise EgressPolicyDenied("network_permission_denied") from None
                if (
                    current.actor_id != scope.grant.actor_id
                    or current.user_status is not UserStatus.ACTIVE
                    or current.authorization_revision != actor.authorization_revision
                    or not current.has_capability("knowledge.kb.manage")
                    or not current.has_capability("knowledge.query.execute")
                    or (
                        snapshot.destination.network_mode == "connected"
                        and not current.has_capability("network.external_model.use")
                    )
                ):
                    raise EgressPolicyDenied("network_permission_denied")
                live_index, _ = _index(scope, request, settings, container, current)
                if (
                    live_index.comparison is None
                    or live_index.comparison.ref != body.comparison_ref
                ):
                    raise _error(409, "KB_RETRIEVAL_PREVIEW_CHANGED")

            context = prepare_preview_vector(
                body.query,
                scope,
                snapshot,
                store=SQLiteNetworkPolicyStore(container.state_sessions),
                network_scope=NetworkPolicyScope(
                    model_service.scope.workspace_id, scope.grant.data_profile_version
                ),
                revalidate=revalidate,
                deadline=deadline,
            )
            dense = retrieve_preview(
                body.query, scope, container.retrieval_service, request_context=context
            )
            compared = compare_preview_rankings(
                lexical_candidates, dense.items, max_hits=None, subject=subject
            )
            reranker = container.local_retrieval_preview_reranker
            if reranker is not None and compared:
                # Score the bounded fused candidates before applying the display/file cap.
                rerank_candidates = compared[: min(pack.rerank_top_n, dense.rerank_top_n)]
                revalidate()
                if time.monotonic() >= deadline:
                    raise TimeoutError()
                container.knowledge_base_evidence_membership_verifier.require_membership(
                    tuple(hit.item.knowledge_base_lineage for hit in rerank_candidates)
                )
                ranked = rerank_within_preview_budget(
                    lambda: reranker.rerank_candidates_with_trace(
                        body.query,
                        [hit.item for hit in rerank_candidates],
                    ),
                    deadline=deadline,
                )
                rerank_status = "failed"
                if ranked is not None and ranked.applied:
                    by_id = {
                        evidence_identity_key(hit.item, require_lineage=True): hit
                        for hit in rerank_candidates
                    }
                    compared = [
                        by_id[evidence_identity_key(item, require_lineage=True)]
                        for item in ranked.items
                    ]
                    if subject is not None:
                        compared.sort(
                            key=lambda hit: direct_preview_span(hit.item.text, subject) is None
                        )
                    rerank_status = "applied"
            compared = select_hybrid_preview_hits(compared, max_hits=_max_hits)
            items = [item.item for item in compared]
            revalidate()
        delivered = lexical + items if body.comparison_ref else items
        if delivered:
            container.knowledge_base_evidence_membership_verifier.require_membership(
                tuple(item.knowledge_base_lineage for item in delivered)
            )
        _check_access(scope, container)
        try:
            sink.record_audit(
                AuditRecord(
                    request_id=scope.grant.request_id,
                    db_slot="knowledge_base",
                    actor_id=principal.user_id,
                    query_id="knowledge-retrieval-preview.v1",
                    query_type="knowledge_retrieval_preview",
                    release_id=scope.ref.release_id,
                    source_version=scope.ref.document_index_version_id,
                    row_count=len(items),
                    outcome="ok",
                    reason="hybrid" if body.comparison_ref else "local_lexical",
                    latency_ms=int((time.monotonic() - started) * 1000),
                )
            )
        except Exception:
            raise AuditPersistenceError() from None
        if body.comparison_ref is not None:
            return RetrievalPreviewHybridResult(
                request_id=scope.grant.request_id,
                index=index,
                lexical_hits=_citations(body.query, lexical, subject),
                rerank_status=rerank_status,
                hits=[
                    ComparedPreviewHit(
                        **citation.model_dump(),
                        lexical_rank=hit.lexical[0] if hit.lexical else None,
                        lexical_score=hit.lexical[1] if hit.lexical else None,
                        vector_rank=hit.vector[0] if hit.vector else None,
                        vector_score=hit.vector[1] if hit.vector else None,
                    )
                    for citation, hit in zip(
                        _citations(body.query, items, subject), compared, strict=True
                    )
                ],
            )
        return RetrievalPreviewResult(
            request_id=scope.grant.request_id,
            index=index,
            hits=_citations(body.query, items, subject),
        )

    return await _bounded(work)
