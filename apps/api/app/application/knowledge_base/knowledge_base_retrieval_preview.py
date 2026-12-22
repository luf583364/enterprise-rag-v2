"""Run one read-only, release-pinned retrieval diagnostic without conversation state."""

import hashlib
import re
import time
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from threading import BoundedSemaphore
from uuid import uuid4

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
)
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.application.model_access.model_access_service import FrozenEmbeddingSnapshotRuntime
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resolver import ResolvedGoalV1
from app.domain.evidence.rank_fusion import RRF_K, evidence_identity_key
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.network_policy.contracts import EgressDecisionV1
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.policy import contains_obvious_credentials
from app.domain.observability.sink import AuditPersistenceError
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.retrieval.identifiers import extract_identifiers
from app.domain.retrieval.lexical import lexical_overlap_score, lexical_query_text
from app.domain.retrieval.rerank import RerankResult
from app.domain.retrieval.request_context import RetrievalRequestContext, normalize_retrieval_query
from app.domain.retrieval.snapshot_validation import require_pack_matches_snapshot
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    SQLiteNetworkPolicyStore,
)

_PASSAGE_CHARS = 240
_SENTENCES = re.compile(r".+?(?:[。！？；!?;]+|\n\s*\n|$)", re.S)
_DIRECT_SUBJECT_BODY = re.compile(
    r"^(?:[,:(]|是|为|由|以|于|成立|创立|设立|位于|总部|主要|从事|负责|提供|专注|拥有)"
)
_LINE_LABEL = re.compile(r"^[^:,.!?。]{1,24}:\s*")
_MAX_HITS_PER_FILE = 2
_TABLE_ROW_QUERY = re.compile(r"表(?:格|中|内)|(?:这|那|哪)一行|对应列")
_RERANK_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preview-rerank")
_RERANK_SLOT = BoundedSemaphore(1)
_DELIVERY_RESERVE_SECONDS = 2.0


class RetrievalPreviewEnvelope(QueryEnvelope):
    """Internal fixed-scope ingress. It cannot be submitted to the chat API."""

    conversation_context: None = None


@dataclass(frozen=True, slots=True)
class RetrievalPreviewScope:
    ref: KnowledgeBaseSnapshotRef
    grant: AuthorizedScopeGrant
    bindings: tuple[KnowledgeBaseSourceBinding, ...]
    auth_session_id: str
    identity_version: str

    def access_arguments(self) -> dict:
        return {
            "scope_grant": self.grant,
            "source_bindings": self.bindings,
            "auth_session_id": self.auth_session_id,
            "identity_version": self.identity_version,
        }


def capture_retrieval_preview_scope(
    envelope: RetrievalPreviewEnvelope,
    registry: AgentRunRegistry,
    snapshots: AuthorizedKnowledgeBaseSnapshotService,
    authorization: ResourceAuthorizationRuntimeService,
) -> RetrievalPreviewScope:
    resources = envelope.requested_resources
    if (
        envelope.workspace_preference != "knowledge"
        or resources.selection_mode != "scoped"
        or len(resources.knowledge_base_ids) != 1
        or resources.document_ids
        or resources.attachment_refs
    ):
        raise ValueError("preview requires exactly one knowledge base")
    (kb_id,) = resources.knowledge_base_ids
    request = envelope.request_context
    grant = AuthorizedScopeService(registry, ttl_seconds=30).authorize(
        envelope=envelope,
        goal_types=("knowledge.question_answer",),
        resolved=ResolvedGoalV1(candidate_id="knowledge-retrieval-preview"),
        grant_id=f"kb-preview:{request.request_id}",
        issued_at=request.received_at,
    )
    grant = authorization.decorate(
        envelope=envelope, grant=grant, issued_at=request.received_at
    ).grant
    if grant.scope_outcome != "full" or grant.knowledge_base_ids != (kb_id,):
        raise PermissionError("KB_RETRIEVAL_PREVIEW_DENIED")
    bindings = tuple(
        KnowledgeBaseSourceBinding(source.source_id, kb_id, tuple(sorted(source.document_ids)))
        for source in registry.enabled_sources("knowledge")
        if source.source_id in grant.authorized_source_ids
        and kb_id in source.knowledge_base_ids
        and "knowledge_text_search" in source.capability_ids()
    )
    if len(bindings) != 1:
        raise PermissionError("KB_RETRIEVAL_PREVIEW_DENIED")
    capture = snapshots.capture(
        request_id=request.request_id,
        trace_id=request.trace_id,
        grant=grant,
        retrieval_target_ids=(kb_id,),
    )
    return RetrievalPreviewScope(
        ref=capture.snapshot.knowledge_bases[0],
        grant=grant,
        bindings=bindings,
        auth_session_id=envelope.actor_context.auth_session_id,
        identity_version=envelope.actor_context.identity_version,
    )


def retrieve_preview(
    query: str,
    scope: RetrievalPreviewScope,
    retrieval: RetrievalService,
    *,
    request_context: RetrievalRequestContext | None = None,
) -> EvidencePack:
    pack = retrieval.retrieve_raw(
        query,
        scope.ref.kb_id,
        snapshot_ref=scope.ref,
        request_context=request_context
        or RetrievalRequestContext(
            normalize_retrieval_query(query), diversify_identifier_sources=True
        ),
        **scope.access_arguments(),
    ).pack
    require_pack_matches_snapshot(pack, scope.ref)
    if (
        pack.partial_result
        or pack.failed_resource_ids
        or datetime.now(UTC) >= scope.grant.expires_at
    ):
        raise KnowledgeBaseSnapshotError("KB_RETRIEVAL_PREVIEW_INCOMPLETE")
    return pack


def best_preview_passage(query: str, text: str) -> tuple[float, int, int]:
    """Select a contiguous source passage, allowing a nearby sentence as context."""
    matches = list(_SENTENCES.finditer(text))
    best = (0.0, 0, min(len(text), _PASSAGE_CHARS))
    for position, sentence in enumerate(matches):
        end = sentence.end()
        if position + 1 < len(matches):
            next_end = matches[position + 1].end()
            if next_end - sentence.start() <= _PASSAGE_CHARS:
                end = next_end
        for start in range(sentence.start(), sentence.end(), _PASSAGE_CHARS // 2):
            stop = min(end, start + _PASSAGE_CHARS)
            score = lexical_overlap_score(query, text[start:stop])
            if score > best[0]:
                best = (score, start, stop)
            if stop == end:
                break
    return best


def direct_preview_span(text: str, name: str) -> tuple[int, int] | None:
    for sentence in _SENTENCES.finditer(text):
        passage = sentence.group()
        for line in re.finditer(r"[^\n]+", passage):
            normalized = "".join(unicodedata.normalize("NFKC", passage[line.start() :]).split())
            body = normalized if normalized.startswith(name) else _LINE_LABEL.sub("", normalized)
            if body.startswith(name) and _DIRECT_SUBJECT_BODY.match(body[len(name) :]):
                return sentence.start() + line.start(), sentence.end()
    return None


def _row_identifier_rank(
    item: EvidenceItem, identifiers: set[str], *, compare_fields: bool
) -> tuple[int, int]:
    if not item.table_id or not item.row_id:
        return (0, 0)
    row = item.text.partition("\nrow: ")[2] or item.text
    matched = identifiers.intersection(extract_identifiers(row))
    field_count = 0
    if compare_fields and matched:
        field_count = sum(
            bool(matched.intersection(extract_identifiers(cell.partition("=")[2])))
            for cell in row.split("; ")
        )
    return (-len(matched), -field_count)


def rank_preview_candidates(
    query: str, items: list[EvidenceItem]
) -> tuple[list[EvidenceItem], str | None]:
    ranked = sorted(items, key=lambda item: -best_preview_passage(query, item.text)[0])
    if _TABLE_ROW_QUERY.search(query) and (identifiers := set(extract_identifiers(query))):
        compare_fields = "对应" in query or "分别" in query
        ranked.sort(
            key=lambda item: _row_identifier_rank(item, identifiers, compare_fields=compare_fields)
        )
    subject = unicodedata.normalize("NFKC", lexical_query_text(query)).rstrip("?!。 ")
    if not re.fullmatch(
        r"[\u3400-\u9fff]{2,32}(?:\([\u3400-\u9fff]{1,16}\)[\u3400-\u9fff]{1,24})?", subject
    ):
        return ranked, None
    # Use only explicit short-name declarations from this request's scoped candidates.
    alias = re.escape(subject)
    declaration = re.compile(rf'({alias}[\u3400-\u9fff]{{1,32}})?\(以下简称[“「"]{alias}[”」"]\)')
    normalized = ["".join(unicodedata.normalize("NFKC", item.text).split()) for item in ranked]
    names = {match.group(1) for text in normalized for match in declaration.finditer(text)}
    name = next(iter(names)) if len(names) == 1 else None
    if not names and any(direct_preview_span(item.text, subject) is not None for item in ranked):
        name = subject
    if name is None:
        return ranked, None
    ranked.sort(key=lambda item: direct_preview_span(item.text, name) is None)
    return ranked, name


def _preview_text_key(item: EvidenceItem) -> str:
    return "".join(item.text.split())


def preview_display_indices(
    items: list[EvidenceItem],
    *,
    max_hits: int,
    preferred: tuple[int, ...] = (),
) -> list[int]:
    """Remove repeated text and limit each file's share of the preview list."""
    shown_texts: set[str] = set()
    shown_per_file: dict[str, int] = {}
    selected: list[int] = []
    order = [*preferred, *(index for index in range(len(items)) if index not in preferred)]
    for index in order:
        item = items[index]
        text_key = _preview_text_key(item)
        count = shown_per_file.get(item.file_id, 0)
        if not text_key or text_key in shown_texts or count >= _MAX_HITS_PER_FILE:
            continue
        shown_texts.add(text_key)
        shown_per_file[item.file_id] = count + 1
        selected.append(index)
        if len(selected) == max_hits:
            break
    return sorted(selected)


def prepare_preview_vector(
    query: str,
    scope: RetrievalPreviewScope,
    snapshot: FrozenEmbeddingSnapshotRuntime,
    *,
    store: SQLiteNetworkPolicyStore,
    network_scope: NetworkPolicyScope,
    revalidate: Callable[[], None],
    deadline: float,
) -> RetrievalRequestContext:
    """Authorize only the submitted query under this request's pinned recipient."""
    digest = canonical_sha256([query])
    grant = scope.grant
    try:
        revision = store.get_state(network_scope)["revision"]
    except Exception:
        raise AuditPersistenceError() from None
    call_id = uuid4().hex

    def authorize(prompt: str) -> None:
        now = datetime.now(UTC)
        if time.monotonic() >= deadline or now >= grant.expires_at:
            raise TimeoutError()
        revalidate()
        reason = None
        if hashlib.sha256(prompt.encode("utf-8")).hexdigest() != digest:
            reason = "egress_source_denied"
        elif contains_obvious_credentials(prompt):
            reason = "sensitive_input_detected"
        try:
            decision = store.record_decision(
                network_scope,
                EgressDecisionV1(
                    outcome="deny" if reason else "allow",
                    reason_code=reason or "egress_allowed",
                    policy_revision=revision,
                    checked_at=now,
                    call_id=call_id,
                ),
                actor_id=grant.actor_id,
                request_id=grant.request_id,
                trace_id=grant.trace_id,
            )
        except Exception:
            raise AuditPersistenceError() from None
        if decision.outcome != "allow":
            raise EgressPolicyDenied(decision.reason_code)
        if time.monotonic() >= deadline or datetime.now(UTC) >= grant.expires_at:
            raise TimeoutError()

    started = time.monotonic()
    remaining = int(deadline - started)
    if remaining <= 0:
        raise TimeoutError()
    bounded = replace(
        snapshot,
        purpose_binding=snapshot.purpose_binding.model_copy(
            update={
                "timeout_seconds": min(snapshot.purpose_binding.timeout_seconds, remaining),
            }
        ),
    )
    vector = bounded.provider(authorize).embed_query(query)
    return RetrievalRequestContext(
        normalized_query=normalize_retrieval_query(query),
        query_vector=tuple(vector),
        embedding_fingerprint=snapshot.binding.embedding_fingerprint,
        embedding_call_count=1,
        embedding_latency_ms=int((time.monotonic() - started) * 1000),
        vector_only=True,
    )


@dataclass(frozen=True, slots=True)
class PreviewComparedItem:
    item: EvidenceItem
    lexical: tuple[int, float] | None
    vector: tuple[int, float] | None


def compare_preview_rankings(
    lexical: list[EvidenceItem],
    vector: list[EvidenceItem],
    *,
    max_hits: int | None,
    subject: str | None = None,
) -> list[PreviewComparedItem]:
    lexical_by_id = {
        evidence_identity_key(item, require_lineage=True): (rank, item)
        for rank, item in enumerate(lexical, 1)
    }
    vector_by_id = {
        evidence_identity_key(item, require_lineage=True): (rank, item)
        for rank, item in enumerate(vector, 1)
        if item.score > 0
    }
    candidates = []
    for key, (_, item) in (lexical_by_id | vector_by_id).items():
        word = lexical_by_id.get(key)
        dense = vector_by_id.get(key)
        candidates.append(
            PreviewComparedItem(
                item=item,
                lexical=(word[0], word[1].score) if word else None,
                vector=(dense[0], dense[1].score) if dense else None,
            )
        )
    candidates.sort(
        key=lambda hit: (
            subject is not None and direct_preview_span(hit.item.text, subject) is None,
            -sum(1 / (RRF_K + signal[0]) for signal in (hit.lexical, hit.vector) if signal),
            hit.lexical is None,
        )
    )
    if max_hits is None:
        return candidates
    return select_hybrid_preview_hits(candidates, max_hits=max_hits)


def select_hybrid_preview_hits(
    ranked: list[PreviewComparedItem],
    *,
    max_hits: int,
) -> list[PreviewComparedItem]:
    items = [hit.item for hit in ranked]
    selected = preview_display_indices(items, max_hits=max_hits)
    if len(selected) > 1 and not any(ranked[index].vector for index in selected):
        first = selected[0]
        first_text = _preview_text_key(items[first])
        # Keep a real vector result visible when the display cap hides that signal.
        best_vector = next(
            (
                index
                for index, hit in enumerate(ranked)
                if hit.vector and (text := _preview_text_key(hit.item)) and text != first_text
            ),
            None,
        )
        if best_vector is not None:
            selected = preview_display_indices(
                items, max_hits=max_hits, preferred=(first, best_vector)
            )
    return [ranked[index] for index in selected]


def rerank_within_preview_budget(
    rerank: Callable[[], RerankResult],
    *,
    deadline: float,
) -> RerankResult | None:
    rerank_deadline = deadline - _DELIVERY_RESERVE_SECONDS
    if time.monotonic() >= rerank_deadline or not _RERANK_SLOT.acquire(blocking=False):
        return None
    try:
        future = _RERANK_POOL.submit(copy_context().run, rerank)
    except BaseException:
        _RERANK_SLOT.release()
        raise
    # A timed-out native inference can finish in the background; do not queue more.
    future.add_done_callback(lambda _: _RERANK_SLOT.release())
    try:
        return future.result(timeout=max(0, rerank_deadline - time.monotonic()))
    except TimeoutError:
        future.cancel()
        return None
