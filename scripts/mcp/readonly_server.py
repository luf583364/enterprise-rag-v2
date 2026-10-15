"""Absolute-path STDIO launcher; independent of Codex's current directory."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "api"))

from app.mcp_readonly import main  # noqa: E402

if __name__ == "__main__":
    main()
