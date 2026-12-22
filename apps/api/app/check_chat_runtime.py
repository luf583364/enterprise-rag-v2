"""Exercise the enabled chat dependencies without touching a session or model."""

import asyncio

from app.core.config import get_settings


async def check_chat_runtime() -> None:
    if not get_settings().flags.bounded_chat_agent_v1:
        return
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent  # noqa: F401
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    async with AsyncSqliteSaver.from_conn_string(":memory:") as saver:
        await saver.aget_tuple({"configurable": {"thread_id": "startup"}})


if __name__ == "__main__":
    asyncio.run(check_chat_runtime())
