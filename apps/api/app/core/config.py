"""Single source of configuration (cf. V1 config_loader, but typed via pydantic-settings).

Reads .env from the repo root. Feature flags default off; flip them per phase.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# repo root = enterprise-rag-v2/ (this file is apps/api/app/core/config.py)
_REPO_ROOT = Path(__file__).resolve().parents[4]


class FeatureFlags(BaseSettings):
    """V2 rollout flags. Old behavior is not removed until a flag's rollout completes."""

    model_config = SettingsConfigDict(
        env_prefix="FF_V2_", env_file=_REPO_ROOT / ".env", extra="ignore"
    )

    chat_api: bool = False
    context: bool = False
    # Shared top-level conversation context. Kept separate from the existing
    # context flag so the RAG compatibility rollout can be reversed alone.
    shared_context_tool: bool = False
    # RAGFlow-style conversation-memory actions (recall / verification /
    # correction) are additionally gated. Turning this off returns to the
    # pre-shared-context RAG chain without changing its memory, logs, or SSE.
    conversation_memory_actions: bool = False
    # Actor-owned, revisioned, idempotent server session persistence. This is
    # only the storage foundation in QR-02; QR-03 controls memory read cutover.
    server_session_memory: bool = False
    # Query Routing context-budget compiler. It emits safe Shadow telemetry
    # only and never changes memory selection, retrieval, prompts, or answers.
    context_budget_compiler: bool = False
    # Budget-driven atomic context assembly. Query Routing keeps complete
    # memory rounds and Analysis keeps complete Evidence items; disabling it
    # restores the prior selection and prompt assembly paths unchanged.
    context_budget_assembly: bool = False
    # Quality-gated Shadow/Canary/Primary controller for context assembly.
    # It cannot enable either prerequisite or approve its own quality gate.
    context_quality_cutover: bool = False
    # Batch 02 compiler/controller seam. It remains disabled until a later
    # orchestrator wires signed plans into the chat path.
    agent_run_planner: bool = False
    # Batch 03 scheduler and tool-envelope boundary. It stays isolated from
    # the live chat path until Evidence verification is available.
    executor: bool = False
    # Batch 03 Evidence Bundle assembly. Individual tools cannot expose an
    # answer; this flag only enables the verified internal hand-off.
    evidence_bundle: bool = False
    # Batch 04 deterministic sufficiency and bounded delta-replan seam.
    evidence_judge: bool = False
    # Batch 04 claim verification and immutable verified analysis snapshot.
    verified_snapshot: bool = False
    # Batch 04 VAS-only inline/report delivery planning.
    agent_run_delivery: bool = False
    table_facts: bool = False
    # Exact model/grade/standard identifiers supplement semantic retrieval.
    # Off restores the previous vector-only candidate ordering.
    identifier_hybrid_retrieval: bool = False
    # Structure-preserving Markdown parser and chunker. Off restores the
    # legacy TextParser + block-packing path exactly; existing indexes remain
    # readable but must be rebuilt to gain the new boundaries.
    markdown_structural_ingestion: bool = False
    # Deterministic PDF margin-noise governance. It removes only repeated
    # headers/footers and page markers before chunking; off preserves the
    # previous embedded-text parser and existing index behavior.
    pdf_layout_noise_filter: bool = False
    # Demand-driven GLM-OCR enrichment. The text-first parser remains the
    # decision owner; this only enables provider calls for scanned/image PDFs,
    # image uploads, and individually detected low-quality PDF pages.
    glm_ocr_ingestion: bool = False
    db: bool = False
    # Deterministic PDF margin-noise governance. It removes only repeated
    # headers/footers and page markers before chunking; off preserves the
    # previous embedded-text parser and existing index behavior.
    pdf_layout_noise_filter: bool = False
    # Demand-driven GLM-OCR enrichment. The text-first parser remains the
    # decision owner; this only enables provider calls for scanned/image PDFs,
    # image uploads, and individually detected low-quality PDF pages.
    glm_ocr_ingestion: bool = False
    # Deterministic answer-facing table labels, formats and progressive reveal
    # metadata. It runs only after DB result policy; off emits the legacy table.
    table_presentation_v1: bool = False
    # Exact-name, parameterized waybill lookup. It is independently reversible
    # and never enables arbitrary filters or free-form SQL.
    driver_waybill_lookup_v1: bool = False
    # Same-year compact Chinese date ranges and the bounded "销售数据" alias.
    # Disabled mode refuses the new form instead of widening it to a year.
    compact_date_range_v1: bool = False
    # Domain-governed relative periods: business analytics/reporting use the
    # source cutoff, while knowledge documents use the request timestamp in
    # the declared user timezone. Neither path reads an unbound server clock.
    relative_time_v1: bool = False
    observability: bool = False
    # QR-04 typed parent-child lineage. Requires the observability sink; it
    # records only bounded schema/hash/ref/count/reason/status/duration fields.
    trace_lineage: bool = False
    # QR-05 encrypted, actor-projected replay capture. Requires SQLite and a
    # separately supplied REPLAY_ENCRYPTION_KEY; it never bypasses read audit.
    restricted_replay: bool = False
    # QR-06 trusted ingress envelope. Requires authenticated identity,
    # actor-owned sessions, an active verified release, and frozen registries.
    # Turning it off restores the existing ChatRequest entry path unchanged.
    query_envelope_v1: bool = False
    # QR-08 governed semantic Goal construction. It consumes the one shared
    # ContextPacket and stops before Execution; off preserves the old router.
    goal_routing_v1: bool = False
    # QR-08 request-scoped authorization intersection. It may only narrow
    # Goals/resources and cannot bypass role, source, row or field policies.
    authorized_scope_grant: bool = False
    # Admit active logical knowledge bases into the governed source catalog.
    # Existing role/request intersections still authorize every request; off
    # restores the static AgentRun YAML registry exactly.
    dynamic_kb_scope_catalog: bool = False
    # Execution-layer authorized resource routing. It consumes only a verified
    # ScopeGrant and the active safe KB catalog; off restores the legacy single
    # kb_id retrieval path without changing authorization, SSE, or citations.
    authorized_resource_routing: bool = False
    # QR-09 actor/session-bound, expiring and bounded clarification state.
    # Off preserves the existing stateless clarification behavior.
    pending_route_state: bool = False
    # QR-10 observes RoutePlan outcomes without affecting legacy execution.
    route_plan_shadow: bool = False
    # QR-11 makes a validated RoutePlan authoritative at the Execution seam.
    # Off is the one-switch rollback to the existing router and execution path.
    route_plan_v1: bool = False
    # EE-11 stores and serves payload-free Legacy/V1 comparison projections.
    # Requires SQLite + Observability + typed Trace. Off stops all new
    # comparison writes/reads without changing chat, Execution or Evidence.
    execution_evidence_comparison: bool = False
    # EE-13 passively translates the one already-authorized Legacy result into
    # Evidence v1. It never invokes a source or reads conversation memory.
    execution_evidence_shadow: bool = False
    # AN-04 consumes the EE-13 governed Bundle in a passive Analysis Shadow and
    # writes an admin-safe comparison. It never replaces Legacy delivery or
    # invokes a source/model; off removes the Analysis observer and read API.
    analysis_shadow_v1: bool = False
    # AN-05 publishes a framework-neutral AnalysisDirective from governed
    # RoutePlan semantics. It never reads Evidence or changes Legacy delivery;
    # off removes the adjacent Routing artifact and keeps the AN-04 fallback.
    analysis_directive_v1: bool = False
    # AN-06 evaluates safe Analysis Shadow projections and allows audited
    # administrator review. It never invokes a source/model or changes answers;
    # off removes evaluation/review APIs while preserving Shadow records.
    analysis_shadow_review_v1: bool = False
    # D3 projects sealed Analysis v2 artifacts through Delivery into a
    # payload-free AnswerView summary. It serves either Analysis Shadow or
    # document Primary; only the passive Shadow observer requires Observability.
    delivery_view_model_v1: bool = False
    # D5 publishes the governed AnswerView on the canonical chat SSE and
    # persists the same model for hydration. Off retains the complete legacy
    # text/table/citation path.
    delivery_view_sse_v1: bool = False
    # First-batch document RAG Primary cutover. It reuses one authorized
    # retrieval result, then requires governed Evidence, Analysis and Delivery
    # before user-visible output. It does not depend on Shadow comparison or
    # structured SSE. Off restores the full legacy document answer path;
    # business and hybrid routes are never selected.
    document_rag_primary_v1: bool = False
    ui: bool = False
    # Read-only, database-backed knowledge-base operations snapshot. It never
    # grants retrieval scope or mutates an index; off makes the console fail
    # closed instead of falling back to demonstration data.
    kb_runtime_console: bool = False
    report_pdf: bool = False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_REPO_ROOT / ".env", extra="ignore", populate_by_name=True
    )

    app_env: str = "dev"
    api_host: str = "127.0.0.1"
    api_port: int = 5100
    api_key: str = "change_me"
    admin_role: str = "admin"
    auth_cookie_name: str = "v2_session"
    auth_cookie_secure: bool = False
    auth_session_ttl_seconds: int = 12 * 60 * 60
    auth_max_login_attempts: int = 5
    auth_lockout_seconds: int = 15 * 60
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    # Chat transport mode:
    # auto = honor request.stream; stream = force SSE; non_stream = force JSON.
    chat_response_mode: str = "auto"
    # Embedding: cloud Zhipu/GLM primary + local ST fallback. The env names are
    # reused verbatim from V1 (EMBEDDING_API_KEY / LOCAL_EMBEDDING_PATH) so an
    # existing V1 .env binds directly — see config/embedding.yaml in the V1 repo.
    embedding_zhipu_api_key: str = Field(
        "", validation_alias=AliasChoices("EMBEDDING_API_KEY", "EMBEDDING_ZHIPU_API_KEY")
    )
    embedding_zhipu_model: str = Field(
        "embedding-3", validation_alias=AliasChoices("EMBEDDING_MODEL", "EMBEDDING_ZHIPU_MODEL")
    )
    embedding_zhipu_base_url: str = "https://open.bigmodel.cn/api/paas/v4/embeddings"
    embedding_timeout_seconds: int = 60
    embedding_batch_size: int = 16
    embedding_local_model_name: str = Field(
        "", validation_alias=AliasChoices("LOCAL_EMBEDDING_PATH", "EMBEDDING_LOCAL_MODEL_NAME")
    )
    embedding_local_device: str = "cpu"
    embedding_local_files_only: bool = True
    embedding_normalize: bool = True
    # Markdown ingestion budget. These values are inert unless the structural
    # Markdown feature flag is enabled.
    markdown_chunk_target_chars: int = Field(default=800, ge=200, le=4_000)
    markdown_chunk_overlap_chars: int = Field(default=80, ge=0, le=1_000)
    # App-state persistence (registry / review queue / table facts). Default
    # in-memory keeps tests fast; set persistence_backend=sqlite in .env for a
    # durable store that survives restarts.
    persistence_backend: str = "memory"
    database_url: str = f"sqlite:///{(_REPO_ROOT / 'data' / 'app.db').as_posix()}"
    # QR-03 is inert unless the feature flag is also enabled. Shadow compares
    # safe projections while keeping client history authoritative; primary
    # makes the owned server session the only context source and writer.
    server_session_memory_mode: Literal["disabled", "shadow", "primary"] = "disabled"
    session_memory_max_turns: int = Field(default=40, ge=2, le=500)
    session_memory_max_tokens: int = Field(default=4000, ge=128, le=128_000)
    session_memory_turn_lease_seconds: int = Field(default=300, ge=30, le=3600)
    # Context-quality cutover is independently reversible. Shadow is the safe
    # default; Canary and Primary remain Legacy until their explicit gates pass.
    context_budget_rollout_mode: Literal["shadow", "canary", "primary"] = "shadow"
    context_budget_canary_basis_points: int = Field(default=0, ge=0, le=10_000)
    context_quality_gate_id: str = ""
    context_quality_gate_passed: bool = False
    context_quality_gate_owner_approved: bool = False
    context_budget_primary_approved: bool = False
    # QR-09 bounded clarification. The feature flag is the runtime gate; these
    # values are inert when it is disabled.
    pending_route_max_attempts: int = Field(default=2, ge=1, le=5)
    pending_route_ttl_seconds: int = Field(default=600, ge=30, le=86_400)
    # QR-05 encrypted replay lifetime. The encryption key intentionally is not
    # a Settings field so settings dumps/health responses cannot disclose it.
    replay_retention_days: int = Field(default=7, ge=1, le=365)
    replay_encryption_key: SecretStr = Field(default=SecretStr(""), exclude=True)
    # EE-11 ordinary comparison summaries contain only safe hashes/counts.
    execution_evidence_comparison_retention_days: int = Field(default=30, ge=1, le=365)
    analysis_shadow_retention_days: int = Field(default=30, ge=1, le=365)
    analysis_shadow_max_claims: int = Field(default=256, ge=1, le=1024)
    analysis_shadow_max_comparison_cells: int = Field(default=4096, ge=1, le=16_384)
    analysis_shadow_max_duration_ms: int = Field(default=15_000, ge=1, le=3_600_000)
    # EE-13 hard allowlist. Empty means no capability may enter Shadow even
    # when the feature switch is enabled.
    execution_evidence_shadow_capabilities: str = ""
    # DB results are ignored unless their governed query_meta.db_slot appears
    # here. Customer/production slots must never be listed during EE-13.
    execution_evidence_shadow_safe_db_slots: str = ""
    # P4-A observability is append-only JSONL and stays off unless
    # FF_V2_OBSERVABILITY=true. The directory contains no secrets or raw DB slot
    # values; records are sanitized before writing.
    observability_log_dir: str = (_REPO_ROOT / "logs" / "query_log").as_posix()
    observability_retention_days: int = 30
    # P3-3: release manifests (scripts/release/snapshot.py writes here; GET
    # /api/admin/releases only ever reads). No secrets — hashes only.
    release_manifest_dir: str = (_REPO_ROOT / "data" / "releases").as_posix()
    # P6: config-driven prompt label recorded in release manifests. There is
    # no real prompt-versioning system yet (out of scope until one exists);
    # the owner bumps this string when prompts change materially.
    prompt_version: str = "unversioned"
    # TM-3 advanced PDF (heavy deps, off by default — text-first + the needs_ocr
    # terminal state stay the default). Set a provider AND install the matching
    # optional extra to enable: ocr_provider=rapidocr (pip install -e .[ocr]),
    # pdf_table_provider=pymupdf uses the core dependency; pdfplumber needs
    # pip install -e .[pdf_tables]. Empty = off.
    ocr_provider: str = ""
    pdf_table_provider: str = ""
    ocr_lang: str = "ch"
    ocr_api_key: SecretStr = Field(
        default=SecretStr(""),
        exclude=True,
        validation_alias=AliasChoices("OCR_API_KEY", "GLM_OCR_API_KEY"),
    )
    ocr_model: str = "glm-ocr"
    ocr_base_url: str = "https://open.bigmodel.cn/api/paas/v4/layout_parsing"
    ocr_timeout_seconds: int = Field(default=120, ge=1, le=600)
    ocr_max_file_size_bytes: int = Field(
        default=50 * 1024 * 1024,
        ge=1 * 1024 * 1024,
        le=100 * 1024 * 1024,
    )
    # P5 gray release: sticky per-session cutover to V2. whitelist wins; else a
    # deterministic hash(session_id) % 100 < percentage. 0 = nobody (shadow only).
    gray_release_percentage: int = 0
    gray_release_whitelist: str = ""
    # R4 formal PDF export. Browser binaries are provisioned explicitly by
    # deployment tooling; application startup never downloads Chromium.
    report_pdf_timeout_seconds: float = 45.0
    report_pdf_max_concurrency: int = 2
    report_pdf_max_detail_rows: int = 10_000
    report_pdf_max_file_size_bytes: int = 25 * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def normalized_chat_response_mode(self) -> str:
        value = self.chat_response_mode.strip().lower().replace("-", "_")
        if value in {"", "auto", "client", "request"}:
            return "auto"
        if value in {"stream", "streaming", "sse", "true", "1", "on"}:
            return "stream"
        if value in {"non_stream", "nonstream", "json", "false", "0", "off"}:
            return "non_stream"
        raise ValueError("CHAT_RESPONSE_MODE must be auto, stream, or non_stream")

    @property
    def gray_release_session_whitelist(self) -> list[str]:
        return [s.strip() for s in self.gray_release_whitelist.split(",") if s.strip()]

    @property
    def flags(self) -> FeatureFlags:
        return FeatureFlags()


@lru_cache
def get_settings() -> Settings:
    return Settings()
