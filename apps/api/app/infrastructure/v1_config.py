"""Read selected V1 runtime config without copying secrets into V2.

V1 is frozen and remains outside this repo. This helper reads its YAML defaults
and .env values at runtime so V2 can reuse the already-approved provider/model
choices while keeping secrets out of git.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values

DEFAULT_V1_ROOT = Path(r"E:\TraeWorkStation\AICustomerService\demo")


def v1_root() -> Path:
    return Path(os.getenv("V1_BASELINE_ROOT", str(DEFAULT_V1_ROOT)))


@lru_cache
def load_v1_section(filename: str, section: str) -> dict[str, Any]:
    path = v1_root() / "config" / filename
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    value = data.get(section, {})
    return value if isinstance(value, dict) else {}


@lru_cache
def load_v1_env() -> dict[str, str]:
    path = v1_root() / ".env"
    if not path.exists():
        return {}
    values = dotenv_values(path, encoding="utf-8-sig")
    return {str(key): str(value) for key, value in values.items() if value is not None}


def env_or_v1(name: str, default: str = "") -> str:
    return os.getenv(name) or load_v1_env().get(name) or default
