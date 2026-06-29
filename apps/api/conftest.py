"""apps/api pytest config.

apps/api is its own pytest rootdir (it has [tool.pytest.ini_options]), so the
repo-root conftest is not loaded here. Mirror its temp-base redirect: the system
temp (``%LOCALAPPDATA%\\Temp\\pytest-of-<user>``) hits WinError 5 on this Windows
setup, so point ``tmp_path`` at a local gitignored dir via PYTEST_DEBUG_TEMPROOT.
"""

import os
from pathlib import Path

_LOCAL_TMP_RUN = Path(__file__).resolve().parent / f".pytest_local_tmp_run_{os.getpid()}"
_LOCAL_TMP_RUN.mkdir(exist_ok=True)
os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", str(_LOCAL_TMP_RUN))
os.environ.setdefault("APP_ENV", "test")
