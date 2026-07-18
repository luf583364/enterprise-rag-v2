"""Single source of configuration (cf. V1 config_loader, but typed via pydantic-settings).

Reads .env from the repo root. Feature flags default off; flip them per phase.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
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
    db: bool = False
    observability: bool = False
    ui: bool = False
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
    # App-state persistence (registry / review queue / table facts). Default
    # in-memory keeps tests fast; set persistence_backend=sqlite in .env for a
    # durable store that survives restarts.
    persistence_backend: str = "memory"
    database_url: str = f"sqlite:///{(_REPO_ROOT / 'data' / 'app.db').as_posix()}"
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
    # pdf_table_provider=pdfplumber (pip install -e .[pdf_tables]). Empty = off.
    ocr_provider: str = ""
    pdf_table_provider: str = ""
    ocr_lang: str = "ch"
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
