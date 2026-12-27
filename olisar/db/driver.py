"""The SQLite connection behind the app's engine: aiosqlite, with one thread trip per statement.

aiosqlite runs every sqlite3 call on the connection's own thread. SQLAlchemy opens a cursor,
executes, fetches and closes it as four separate calls, then commits and rolls back a session
that only read, so a two-row lookup crossed between threads ten times. Nearly all the time a
small query took was those crossings. Here a statement is one crossing, and ending a
transaction that never began is none.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from typing import Any, TypeVar

import aiosqlite

T = TypeVar("T")


class _Cursor:
    """The part of an aiosqlite cursor SQLAlchemy uses. ``execute`` brings every row back with
    it, which SQLAlchemy did anyway in its next call; a streamed result is therefore read whole."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection
        self._rows: list[Any] = []
        self.description: Any = None
        self.lastrowid: int | None = None
        self.rowcount = -1

    async def execute(self, sql: str, parameters: Iterable[Any] = ()) -> _Cursor:
        return await self._call("execute", sql, parameters)

    async def executemany(self, sql: str, parameters: Iterable[Iterable[Any]]) -> _Cursor:
        return await self._call("executemany", sql, parameters)

    async def _call(self, method: str, sql: str, parameters: Iterable[Any]) -> _Cursor:
        def run(conn: sqlite3.Connection) -> tuple[Any, list[Any], int | None, int]:
            cursor = conn.cursor()
            try:
                getattr(cursor, method)(sql, parameters)
                rows = cursor.fetchall() if cursor.description else []
                return cursor.description, rows, cursor.lastrowid, cursor.rowcount
            finally:
                cursor.close()

        self.description, self._rows, self.lastrowid, self.rowcount = await self._connection.run(run)
        return self

    async def fetchall(self) -> list[Any]:
        rows, self._rows = self._rows, []
        return rows

    async def fetchmany(self, size: int = 1) -> list[Any]:
        rows, self._rows = self._rows[:size], self._rows[size:]
        return rows

    async def fetchone(self) -> Any:
        return self._rows.pop(0) if self._rows else None

    async def close(self) -> None:
        self._rows = []


class Connection(aiosqlite.Connection):
    # False from the moment a call is handed to the thread until its answer is back. A
    # cancelled caller stops waiting but the statement still runs, so it stays False then.
    _idle = True

    async def _execute(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        self._idle = False
        try:
            result = await super()._execute(fn, *args, **kwargs)
        except Exception:
            self._idle = True
            raise
        self._idle = True
        return result

    async def run(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Run ``fn`` with the sqlite3 connection, on its thread, in one trip."""
        return await self._execute(fn, self._conn)

    async def cursor(self) -> _Cursor:  # type: ignore[override]
        return _Cursor(self)

    def _nothing_to_end(self) -> bool:
        """Whether a commit or rollback would do nothing. Only trusted while no statement can
        still be running: one left behind by a cancelled caller may be about to open a
        transaction, and has to be waited out and rolled back."""
        return self._idle and not self.in_transaction

    async def commit(self) -> None:
        if not self._nothing_to_end():
            await super().commit()

    async def rollback(self) -> None:
        if not self._nothing_to_end():
            await super().rollback()


def connect(database: str, **kwargs: Any) -> Connection:
    """An unopened connection, for SQLAlchemy's ``async_creator_fn``."""
    connection = Connection(lambda: sqlite3.connect(database, **kwargs), iter_chunk_size=64)
    connection._thread.daemon = True  # as SQLAlchemy sets it: an open pool can't hold up exit
    return connection
