"""Build V2 config defaults from the frozen V1 config tree.

This is a migration helper, not runtime coupling. Runtime still reads only the
unified V2 application config.
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

SENSITIVE_KEYS = {"api_key", "glm_api_key", "password", "user"}
DEFAULT_V1_ROOT = Path(r"E:\TraeWorkStation\AICustomerService\demo")
SUPPORTED_UPLOAD_EXTENSIONS = [".pdf", ".docx", ".xlsx", ".txt", ".md"]


def build_v1_compatible_defaults(v1_root: Path = DEFAULT_V1_ROOT) -> dict[str, Any]:
    config_dir = v1_root / "config"
    api = _section(config_dir, "api.yaml", "api")
    embedding = _section(config_dir, "embedding.yaml", "embedding")
    llm = _section(config_dir, "llm.yaml", "llm")
    retriever = _section(config_dir, "retriever.yaml", "doc_retriever")
    vectorstore = _section(config_dir, "vectorstore.yaml", "vectorstore")
    knowledge_admin = _read_yaml(config_dir / "knowledge_admin.yaml")
    intent = _section(config_dir, "intent.yaml", "intent")
    router_lora = _read_yaml(config_dir / "router_lora.yaml")
    database = _section(config_dir, "database.yaml", "database")

    return {
        "app": _app_defaults(api),
        "api": _api_defaults(api),
        "embedding": _embedding_defaults(embedding),
        "llm": _llm_defaults(llm),
        "retrieval": _retrieval_defaults(retriever),
        "vectorstore": _vectorstore_defaults(vectorstore),
        "knowledge_admin": knowledge_admin,
        "intent": intent,
        "router_lora": _lower_keys(router_lora),
        "databases": _database_slot_defaults(database),
    }


def merge_missing_config(current: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """Fill keys absent from current config without overwriting owner edits."""

    result = deepcopy(current)
    for key, value in defaults.items():
        if key not in result:
            result[key] = deepcopy(value)
            continue
        if isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = merge_missing_config(result[key], value)
    return result


def sanitize_for_commit(config: dict[str, Any]) -> dict[str, Any]:
    """Replace secret-looking scalar values with environment placeholders."""

    return _sanitize(config)


def _app_defaults(api: dict[str, Any]) -> dict[str, Any]:
    return {
        "env": "dev",
        "host": api.get("host", "127.0.0.1"),
        "port": api.get("port", 5100),
        "reload": api.get("reload", False),
    }


def _api_defaults(api: dict[str, Any]) -> dict[str, Any]:
    auth = dict(api.get("auth") or {})
    auth["api_key"] = "${API_KEY}"
    upload = dict(api.get("upload") or {})
    upload["allowed_extensions"] = _supported_extensions(upload.get("allowed_extensions"))
    rag = dict(api.get("rag") or {})
    rag["allowed_extensions"] = _supported_extensions(rag.get("allowed_extensions"))
    return {
        "cors_allow_origins": api.get("cors_allow_origins", []),
        "auth": auth,
        "upload": upload,
        "rag": rag,
        "admin": api.get("admin", {}),
        "query_log": api.get("query_log", {}),
    }


def _embedding_defaults(embedding: dict[str, Any]) -> dict[str, Any]:
    return {
        "provider_order": [embedding.get("provider", "zhipu"), "sentence_transformer"],
        "zhipu": {
            "api_key": f"${{{embedding.get('api_key_env') or 'EMBEDDING_API_KEY'}}}",
            "model": embedding.get("model", "embedding-3"),
            "base_url": embedding.get(
                "base_url", "https://open.bigmodel.cn/api/paas/v4/embeddings"
            ),
            "timeout_seconds": embedding.get("timeout", 60),
            "batch_size": embedding.get("batch_size", 16),
        },
        "sentence_transformer": {
            "model_name": "${LOCAL_EMBEDDING_PATH}",
            "device": embedding.get("device", "cpu"),
            "local_files_only": True,
            "normalize": embedding.get("normalize_embeddings", True),
        },
    }


def _llm_defaults(llm: dict[str, Any]) -> dict[str, Any]:
    return {
        "provider_order": [llm.get("provider", "glm"), llm.get("fallback_provider", "ollama")],
        "glm": {
            "api_key": f"${{{llm.get('glm_api_key_env') or 'GLM_API_KEY'}}}",
            "model": llm.get("glm_model") or llm.get("model") or "glm-4-flash",
            "understanding_model": "glm-5.1",
            "understanding_timeout_seconds": 45,
            "understanding_retry_times": 0,
            "understanding_retry_delay_seconds": 0.5,
            "understanding_temperature": 0.0,
            "understanding_max_tokens": 1024,
            "understanding_max_chars": 16000,
            "understanding_thinking_type": "disabled",
            "attachment_semantic_model": llm.get("attachment_semantic_model")
            or llm.get("glm_model")
            or llm.get("model")
            or "glm-5.1",
            "attachment_semantic_timeout_seconds": 60,
            "attachment_semantic_retry_times": 0,
            "attachment_semantic_retry_delay_seconds": 0.5,
            "attachment_semantic_temperature": 0.0,
            "attachment_semantic_max_prompt_chars": 65536,
            "attachment_semantic_thinking_type": "disabled",
            "base_url": llm.get("glm_base_url", "https://open.bigmodel.cn/api/paas/v4"),
            "timeout_seconds": llm.get("timeout", 60),
            "retry_times": llm.get("retry_times", 2),
            "retry_delay_seconds": llm.get("delay", 1.0),
            "temperature": llm.get("temperature", 0.05),
            "max_chars": llm.get("max_chars", 8000),
        },
        "ollama": {
            "base_url": llm.get("ollama_base_url", "http://127.0.0.1:11434"),
            "model": llm.get("ollama_model", "qwen:7b-chat"),
            "timeout_seconds": llm.get("timeout", 60),
            "retry_times": llm.get("retry_times", 2),
            "retry_delay_seconds": llm.get("delay", 1.0),
            "num_ctx": llm.get("num_ctx", 4096),
            "num_predict": llm.get("num_predict", 512),
        },
        "enable_fallback": llm.get("enable_fallback", True),
        "probe_on_start": llm.get("probe_on_start", False),
        "probe_timeout": llm.get("probe_timeout", 2),
    }


def _retrieval_defaults(retriever: dict[str, Any]) -> dict[str, Any]:
    return {
        "chunk_size": retriever.get("chunk_size", 500),
        "chunk_overlap": retriever.get("chunk_overlap", 50),
        "retrieval_k": retriever.get("retrieval_k", 10),
        "k_probe": retriever.get("k_probe", 2),
        "top_collections": retriever.get("top_collections", 3),
        "min_probe_score": retriever.get("min_probe_score", 0.01),
        "min_evidence_score": retriever.get("min_evidence_score", 0.005),
        "probe_max_workers": retriever.get("probe_max_workers", 4),
        "aggregator": retriever.get("aggregator", {}),
        "judge": retriever.get("judge", {}),
        "composer": retriever.get("composer", {}),
        "reranker": retriever.get("reranker", {}),
        "query_rewrite": retriever.get("query_rewrite", {}),
    }


def _vectorstore_defaults(vectorstore: dict[str, Any]) -> dict[str, Any]:
    return {
        "root_dir": "data/generated_indexes/vector_doc",
        "rebuild": vectorstore.get("rebuild", True),
        "collection_processor": vectorstore.get("collection_processor", "kb_"),
    }


def _database_slot_defaults(database: dict[str, Any]) -> dict[str, Any]:
    defaults = {
        "enabled": False,
        "driver": "oracle+oracledb",
        "port": 1521,
        "charset": database.get("charset", "AL32UTF8"),
        "pool_size": database.get("pool_size", 5),
        "query_timeout": database.get("query_timeout", 60),
        "connect_timeout": database.get("connect_timeout", 5),
        "read_timeout": database.get("read_timeout", 30),
        "write_timeout": database.get("write_timeout", 30),
        "require_non_root": True,
        "readonly": True,
        "oracle_client_lib_dir": "${ORACLE_CLIENT_LIB_DIR}",
    }
    return {
        "sales_db": {
            **defaults,
            "host": "${SALES_DB_HOST}",
            "database": "${SALES_DB_SERVICE_NAME}",
            "service_name": "${SALES_DB_SERVICE_NAME}",
            "sid": "${SALES_DB_SID}",
            "dsn": "${SALES_DB_DSN}",
            "user": "${SALES_DB_USER}",
            "password": "${SALES_DB_PASSWORD}",
        },
        "express_db": {
            **defaults,
            "host": "${EXPRESS_DB_HOST}",
            "database": "${EXPRESS_DB_SERVICE_NAME}",
            "service_name": "${EXPRESS_DB_SERVICE_NAME}",
            "sid": "${EXPRESS_DB_SID}",
            "dsn": "${EXPRESS_DB_DSN}",
            "user": "${EXPRESS_DB_USER}",
            "password": "${EXPRESS_DB_PASSWORD}",
        },
    }


def _section(config_dir: Path, filename: str, section: str) -> dict[str, Any]:
    data = _read_yaml(config_dir / filename)
    value = data.get(section, {})
    return value if isinstance(value, dict) else {}


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def _supported_extensions(value: Any) -> list[str]:
    if not isinstance(value, list):
        return SUPPORTED_UPLOAD_EXTENSIONS
    allowed = {str(item).lower() for item in value}
    return [item for item in SUPPORTED_UPLOAD_EXTENSIONS if item in allowed]


def _lower_keys(value: dict[str, Any]) -> dict[str, Any]:
    return {str(key).lower(): item for key, item in value.items()}


def _sanitize(value: Any, key: str = "") -> Any:
    if isinstance(value, dict):
        return {item_key: _sanitize(item, item_key) for item_key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize(item, key) for item in value]
    if key in SENSITIVE_KEYS:
        return f"${{{key.upper()}}}"
    return value
