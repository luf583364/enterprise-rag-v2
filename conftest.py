"""Repo-root pytest config.

Redirect pytest's temp base to a local, gitignored dir. The default base under
the system temp (``%LOCALAPPDATA%\\Temp\\pytest-of-<user>``) hits WinError 5
(permission denied) on this Windows setup — the same footgun V1 worked around
with a local tmp dir. Setting ``PYTEST_DEBUG_TEMPROOT`` before the tmp_path
factory initializes makes ``tmp_path`` write under the repo instead.
"""

import os
from pathlib import Path

_LOCAL_TMP = Path(__file__).resolve().parent / ".pytest_local_tmp"
_LOCAL_TMP.mkdir(exist_ok=True)
os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", str(_LOCAL_TMP))
