"""Private pipe transport and child entry point for local cross-encoder inference."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.infrastructure.rerank.cross_encoder import CrossEncoderConfig

logger = logging.getLogger(__name__)


class CrossEncoderWorker:
    """One model process per adapter; callers serialize access to its pipe."""

    def __init__(self, config: CrossEncoderConfig) -> None:
        self._config = config
        self._process: subprocess.Popen[bytes] | None = None

    def score(self, pairs: list[tuple[str, str]], *, timeout: float) -> list[float]:
        deadline = time.monotonic() + timeout
        process = self._process
        if process is None:
            config = self._config
            process = self._process = subprocess.Popen(
                [
                    sys.executable,
                    "-u",
                    "-X",
                    "faulthandler",
                    str(Path(__file__).resolve()),
                    config.model_path,
                    config.device or "",
                    str(config.max_length),
                    str(config.batch_size),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        result: Future[list[float]] = Future()

        def exchange() -> None:
            assert process.stdin is not None and process.stdout is not None
            try:
                # Both writes and reads can block when the child stops responding.
                process.stdin.write(json.dumps(pairs).encode("ascii") + b"\n")
                process.stdin.flush()
                reply = json.loads(process.stdout.readline())
                result.set_result(reply)
            except Exception as exc:
                result.set_exception(exc)

        try:
            threading.Thread(target=exchange, name="cross-encoder-pipe", daemon=True).start()
            return result.result(timeout=max(0, deadline - time.monotonic()))
        except Exception as exc:
            exit_code = process.poll()
            if exit_code is not None:
                logger.warning("local rerank worker exited (code=%s)", exit_code)
            self.close()
            if isinstance(exc, TimeoutError):
                raise TimeoutError("local rerank worker deadline exceeded") from None
            raise ConnectionError("local rerank worker unavailable") from None

    def close(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=0.5)
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning("local rerank worker cleanup failed (%s)", type(exc).__name__)


def _main() -> None:
    path, device, max_length, batch_size = sys.argv[1:]
    # Keep library and native stdout away from the response pipe.
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as output:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        from sentence_transformers import CrossEncoder

        model = CrossEncoder(
            path,
            device=device or None,
            max_length=int(max_length),
            local_files_only=True,
            trust_remote_code=False,
        )
        for line in sys.stdin.buffer:
            pairs = json.loads(line)
            scores = [float(score) for score in model.predict(pairs, batch_size=int(batch_size))]
            output.write(json.dumps(scores).encode("ascii") + b"\n")
            output.flush()


if __name__ == "__main__":
    _main()
