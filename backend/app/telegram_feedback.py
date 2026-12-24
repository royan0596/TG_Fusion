from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from typing import Any, AsyncIterator


@asynccontextmanager
async def typing_feedback(
    client: Any,
    target: Any,
    *,
    min_display_seconds: float = 0.6,
) -> AsyncIterator[None]:
    """Show Telegram's typing status without making message delivery depend on it."""
    action_factory = getattr(client, "action", None)
    if not callable(action_factory):
        yield
        return

    try:
        action = action_factory(target, "typing")
        await action.__aenter__()
    except Exception:
        yield
        return

    try:
        await asyncio.sleep(max(0.0, float(min_display_seconds)))
        yield
    finally:
        with suppress(Exception):
            await action.__aexit__(None, None, None)
