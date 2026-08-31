"""Shared showcase configuration that deliberately keeps secrets out of files."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
WEB_ROOT = REPO_ROOT / "apps" / "web"

USERNAME_ENV = "SHOWCASE_USERNAME"
PASSWORD_ENV = "SHOWCASE_PASSWORD"
OPERATOR_USERNAME_ENV = "SHOWCASE_OPERATOR_USERNAME"
OPERATOR_PASSWORD_ENV = "SHOWCASE_OPERATOR_PASSWORD"


def credentials_from_environment(
    environment: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Return local showcase credentials without ever supplying defaults.

    A default password would inevitably end up in source control or a video.
    Requiring both variables also prevents a half-configured recording run from
    repeatedly trying (and potentially locking) an existing account.
    """

    source = os.environ if environment is None else environment
    username = str(source.get(USERNAME_ENV, "")).strip()
    password = str(source.get(PASSWORD_ENV, ""))
    if not username or not password:
        raise RuntimeError(
            "SHOWCASE_USERNAME and SHOWCASE_PASSWORD must both be provided in the environment"
        )
    return username, password


def operator_credentials_from_environment(
    environment: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    source = os.environ if environment is None else environment
    username = str(source.get(OPERATOR_USERNAME_ENV, "")).strip()
    password = str(source.get(OPERATOR_PASSWORD_ENV, ""))
    if not username or not password:
        raise RuntimeError(
            "SHOWCASE_OPERATOR_USERNAME and SHOWCASE_OPERATOR_PASSWORD must both be provided"
        )
    return username, password
