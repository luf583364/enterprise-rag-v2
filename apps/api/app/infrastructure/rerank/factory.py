"""Build the configured cross-encoder reranker from the unified V2 config.

Config lives under `retrieval.reranker` (migrated verbatim from V1's
retriever.yaml — the block existed unconsumed since P0):

- `enabled: false` or a missing/nonexistent `model_path` → None (graceful
  absence, same law as embedding/LLM factories).
- `shadow` is consumed by the Container, not here: shadow=true builds the
  reranker for the experiment platform but keeps it OFF the live chat path.
"""

from __future__ import annotations

from pathlib import Path

from app.core.app_config import AppConfig, get_app_config
from app.core.config import Settings
from app.domain.retrieval.rerank import Reranker
from app.infrastructure.rerank.cross_encoder import CrossEncoderConfig, CrossEncoderReranker


def build_reranker(settings: Settings, app_config: AppConfig | None = None) -> Reranker | None:
    cfg = reranker_config(app_config)
    if not cfg.get("enabled", False):
        return None
    model_path = str(cfg.get("model_path") or "").strip()
    if not model_path or not Path(model_path).exists():
        if settings.flags.network_modes_v1:
            from app.infrastructure.llm.model_runtime_scope import PurposeRerankProxy

            return PurposeRerankProxy()
        return None
    if settings.app_env == "test":
        return None
    device = str(cfg.get("device") or "").strip().lower()
    return CrossEncoderReranker(
        CrossEncoderConfig(
            model_path=model_path,
            device=None if device in {"", "auto"} else device,
            max_length=int(cfg.get("max_length") or 512),
            batch_size=int(cfg.get("batch_size") or 16),
            top_n=int(cfg.get("top_n") or 20),
        )
    )


def reranker_config(app_config: AppConfig | None = None) -> dict:
    retrieval = (app_config or get_app_config()).retrieval
    if not isinstance(retrieval, dict):
        return {}
    cfg = retrieval.get("reranker")
    return cfg if isinstance(cfg, dict) else {}
