"""Async SQLAlchemy engine + session factory.

The tricky part here is that ``sqlite-vec`` is a *loadable extension*: it has to
be loaded into every new SQLite connection before any vector query will work. We
do that (plus turn on WAL mode and foreign keys) from a SQLAlchemy ``connect``
event listener, which fires for each pooled connection.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar

import sqlite_vec
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.util import await_only

log = logging.getLogger("olisar.db")

# Engines/sessionmakers are keyed by the SQLite file path rather than a single global, so
# repointing a process (a move swapping its DB file) disposes one entry and builds the next.
#
# A running bot's process is *pinned* to its own database (``pin_database``) at boot: each bot
# runs in its own process (see olisar.runtime.gateway), and which bot the console happens to
# be showing — the registry's "active" profile — must never move a running bot onto another
# bot's data. Unpinned processes (scripts, tests, the standalone dev API) resolve through the
# registry as before.
_engines: dict[str, AsyncEngine] = {}
_sessionmakers: dict[str, async_sessionmaker[AsyncSession]] = {}
_pinned: str | None = None


def pin_database(path: str | None) -> None:
    """Bind this process to one database file for good (``None`` unpins)."""
    global _pinned
    _pinned = str(path) if path else None


def current_db_path() -> str:
    """This process's database: the pinned one, else the registry's active profile's."""
    if _pinned:
        return _pinned
    from olisar.runtime import profiles

    return str(profiles.db_path_for(profiles.active_id()))


def _register_connection_setup(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection, _record):  # noqa: ANN001
        # aiosqlite exposes enable_load_extension/load_extension as *coroutines*
        # (they run on its worker thread), so we can't use sqlite_vec.load()
        # directly. Reach the real aiosqlite connection and drive its async load
        # methods with await_only, which bridges sync->async inside the greenlet.
        driver = dbapi_connection.driver_connection  # aiosqlite.Connection

        async def _load_vec() -> None:
            await driver.enable_load_extension(True)
            await driver.load_extension(sqlite_vec.loadable_path())
            await driver.enable_load_extension(False)

        await_only(_load_vec())

        # Pragmas: WAL lets the API read while the bot writes; foreign_keys
        # enforces our ON DELETE CASCADE; busy_timeout avoids "database locked".
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        # Without a limit the -wal file keeps its high-water mark for good: a big purge
        # left it at 1.9 GB. With one, SQLite cuts it back to 64 MB whenever it restarts
        # the log after a checkpoint.
        cur.execute("PRAGMA journal_size_limit=67108864")
        cur.close()


def get_engine() -> AsyncEngine:
    path = current_db_path()
    engine = _engines.get(path)
    if engine is None:
        # A reply can have several sessions open at once, one per lookup, and the default of 15
        # connections in all was a handful of replies' worth. Past it a session waits up to 30
        # seconds for one. They're opened as needed, and all but five close after use.
        engine = create_async_engine(
            f"sqlite+aiosqlite:///{path}", echo=False, future=True, max_overflow=45
        )
        _register_connection_setup(engine)
        _engines[path] = engine
    return engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    path = current_db_path()
    sessionmaker = _sessionmakers.get(path)
    if sessionmaker is None:
        sessionmaker = async_sessionmaker(
            get_engine(), expire_on_commit=False, class_=AsyncSession
        )
        _sessionmakers[path] = sessionmaker
    return sessionmaker


async def reset_engine(path: str | None = None) -> None:
    """Dispose and forget the engine for ``path`` (default: this process's DB), so the next
    ``get_engine()`` rebuilds it. Disposing closes the pooled aiosqlite connections and
    releases the WAL/SHM handles — required before the file is copied or replaced (a move)."""
    target = path or current_db_path()
    engine = _engines.pop(target, None)
    _sessionmakers.pop(target, None)
    if engine is not None:
        with contextlib.suppress(Exception):
            await engine.dispose()


class _Scope:
    """The outermost ``session_scope`` open in a task, and what waits for it to end."""

    def __init__(self) -> None:
        self.open = True
        self.after: list[Callable[[], Awaitable[None]]] = []


_outermost: ContextVar[_Scope | None] = ContextVar("olisar_session_scope", default=None)


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Transactional session: commits on success, rolls back on error."""
    outer = _outermost.get()
    scope = token = None
    if outer is None or not outer.open:
        scope = _Scope()
        token = _outermost.set(scope)
    try:
        async with get_sessionmaker()() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
    finally:
        if scope is not None:
            scope.open = False
            with contextlib.suppress(ValueError):  # closed from another context
                _outermost.reset(token)
            for fn in scope.after:
                try:
                    await fn()
                except Exception:
                    log.exception("work queued behind a session failed")


def after_session_scope(fn: Callable[[], Awaitable[None]]) -> bool:
    """Run ``fn`` once the ``session_scope`` this code runs inside has ended, its transaction
    committed or rolled back. False, and nothing queued, when none is open.

    For a write that doesn't belong to the caller's transaction. SQLite has one writer at a
    time, and the caller's session may be holding that lock: a second session writing now
    would wait for a lock its own caller won't release until it's done waiting."""
    scope = _outermost.get()
    if scope is None or not scope.open:
        return False
    if fn not in scope.after:
        scope.after.append(fn)
    return True
