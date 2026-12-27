"""Reading the whole search index without holding up the bot.

A replay counts every message the server has, and looks through tens of thousands of them for
words. The bot does everything else on one event loop, so while that ran on it nothing else
did: no replies, no gateway heartbeat, for seconds at a time on a big server. The heavy reads
run in a thread instead, over a connection of their own that can't write, and the counting that
goes with each runs there too, so only the result comes back.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from olisar.db.engine import current_db_path

Read = Callable[..., Any]


def _open(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("PRAGMA query_only=1")
    con.execute("PRAGMA cache_size=-16384")
    return con


@asynccontextmanager
async def reading() -> AsyncIterator[Read]:
    """``read(fn, *args)`` runs ``fn(connection, *args)`` in a thread and returns its result.
    One call at a time: the connection is shared between them."""
    con = await asyncio.to_thread(_open, current_db_path())
    running: asyncio.Future | None = None

    async def read(fn: Callable[..., Any], *args: Any) -> Any:
        nonlocal running
        running = asyncio.ensure_future(asyncio.to_thread(fn, con, *args))
        # Shielded: a cancelled run (the bot shutting down) can't stop the thread, and the
        # connection has to outlive it.
        return await asyncio.shield(running)

    try:
        yield read
    finally:
        if running is None or running.done():
            con.close()
        else:
            running.add_done_callback(lambda done: (done.exception(), con.close()))


def marks(values) -> str:
    """``(?, ?, …)`` for a list of values in raw SQL."""
    return "(" + ", ".join("?" * len(values)) + ")"


def when(stored: str) -> datetime:
    """A stored time as a datetime. Raw SQL hands back the text, and every one is UTC."""
    return datetime.fromisoformat(stored).replace(tzinfo=timezone.utc)
