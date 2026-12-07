"""Synthetic read-only reproduction: no live DB, models or app mutation."""

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "api"))
from app.application.conversation.chat_service import _run_doc_answer
from app.schemas.chat import ChatRequest


class SlowSyntheticRetrieval:
    def stream_answer(self, *args, **kwargs):
        time.sleep(0.3)
        raise RuntimeError("synthetic retrieval complete")


async def main():
    heartbeat_ms = []
    started = time.perf_counter()

    async def heartbeat():
        await asyncio.sleep(0.02)
        heartbeat_ms.append(round((time.perf_counter() - started) * 1000, 1))

    tick = asyncio.create_task(heartbeat())
    await asyncio.sleep(0)
    try:
        async for _ in _run_doc_answer(
            SimpleNamespace(standalone_query="synthetic question", entities={}),
            ChatRequest(message="synthetic question", kb_id="synthetic-kb"),
            answer_service=SlowSyntheticRetrieval(),
            sub_queries=None,
            query_class=None,
            document_primary_consumer=lambda *_args: None,
        ):
            pass
    except RuntimeError as exc:
        assert str(exc) == "synthetic retrieval complete"
    await tick
    print(
        json.dumps(
            {
                "heartbeat_due_ms": 20,
                "heartbeat_actual_ms": heartbeat_ms[0],
                "synthetic_sync_retrieval_ms": 300,
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
