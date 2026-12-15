"""API version shared by health, readiness, and OpenAPI."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import tomllib

_DISTRIBUTION = "enterprise-rag-v2-api"
_PROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"

try:
    installed_version: str | None = version(_DISTRIBUTION)
except PackageNotFoundError:
    installed_version = None


def _source_version() -> str | None:
    if not _PROJECT.is_file():
        return None
    project = tomllib.loads(_PROJECT.read_text(encoding="utf-8"))["project"]
    return project["version"] if project["name"] == _DISTRIBUTION else None


# The adjacent source tree is authoritative even when editable metadata is stale.
__version__ = _source_version() or installed_version
if __version__ is None:
    raise PackageNotFoundError(_DISTRIBUTION)
