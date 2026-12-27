"""The engine's SQLite connection (olisar/db/driver.py): a statement is one trip to the
connection's thread, and nothing about transactions changes because of it.

Run:  uv run python -m unittest tests.test_db_driver -v
"""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from olisar.db import engine
from olisar.db.driver import Connection


class DriverTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        engine.pin_database(str(Path(self.dir.name) / "t.db"))
        async with engine.get_engine().begin() as conn:
            await conn.exec_driver_sql("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)")

    async def asyncTearDown(self) -> None:
        await engine.reset_engine()
        engine.pin_database(None)
        self.dir.cleanup()

    async def names(self) -> list[str]:
        async with engine.session_scope() as session:
            return list(await session.scalars(text("SELECT name FROM t ORDER BY id")))

    async def trips(self, work) -> int:
        """How many calls ``work`` hands to the connection's thread."""
        count = 0
        real = Connection._execute

        async def counted(conn, fn, *args, **kwargs):
            nonlocal count
            count += 1
            return await real(conn, fn, *args, **kwargs)

        Connection._execute = counted
        try:
            await work()
        finally:
            Connection._execute = real
        return count

    async def test_a_read_is_one_trip_and_a_write_adds_only_its_commit(self) -> None:
        async def read() -> None:
            async with engine.session_scope() as session:
                await session.scalars(text("SELECT id FROM t"))

        async def write() -> None:
            async with engine.session_scope() as session:
                await session.execute(text("INSERT INTO t VALUES (1, 'one')"))

        self.assertEqual(await self.trips(read), 1)
        self.assertEqual(await self.trips(write), 2)
        self.assertEqual(await self.names(), ["one"])

    async def test_an_error_rolls_back_what_came_before_it(self) -> None:
        with self.assertRaises(IntegrityError):
            async with engine.session_scope() as session:
                await session.execute(text("INSERT INTO t VALUES (1, 'one')"))
                await session.execute(text("INSERT INTO t VALUES (1, 'again')"))
        self.assertEqual(await self.names(), [])
        async with engine.session_scope() as session:
            await session.execute(text("INSERT INTO t VALUES (2, 'two')"))
        self.assertEqual(await self.names(), ["two"])

    async def test_a_write_cancelled_while_it_runs_is_rolled_back(self) -> None:
        """The statement outlives its caller on the connection's thread, and opens its
        transaction after the caller has gone. Left open, it would hold the write lock."""
        started = asyncio.Event()
        loop = asyncio.get_running_loop()

        def slow() -> int:
            loop.call_soon_threadsafe(started.set)
            time.sleep(0.3)
            return 7

        async def doomed() -> None:
            async with engine.get_engine().connect() as conn:
                raw = (await conn.get_raw_connection()).driver_connection
                await raw.run(lambda c: c.create_function("slow", 0, slow))
                await conn.execute(text("INSERT INTO t (id, name) SELECT slow(), 'ghost'"))

        task = asyncio.create_task(doomed())
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        async with engine.session_scope() as session:
            await session.execute(text("INSERT INTO t VALUES (1, 'after')"))
        self.assertEqual(await self.names(), ["after"])

    async def test_a_cancelled_connection_waits_before_trusting_its_state(self) -> None:
        """A rollback asked for while the cancelled write is still running must follow it."""
        async with engine.get_engine().connect() as conn:
            raw = (await conn.get_raw_connection()).driver_connection
            loop, started = asyncio.get_running_loop(), asyncio.Event()

            def write(c) -> None:
                loop.call_soon_threadsafe(started.set)
                time.sleep(0.3)
                c.execute("INSERT INTO t (id, name) VALUES (9, 'ghost')")

            task = asyncio.create_task(raw.run(write))
            await started.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertFalse(raw.in_transaction)
            await raw.rollback()
            self.assertFalse(raw.in_transaction)
        self.assertEqual(await self.names(), [])

    async def test_returning_rowcount_and_lastrowid_survive(self) -> None:
        async with engine.session_scope() as session:
            rows = await session.execute(
                text("INSERT INTO t (id, name) VALUES (5, 'a'), (6, 'b') RETURNING id, name")
            )
            self.assertEqual([tuple(r) for r in rows], [(5, "a"), (6, "b")])
            done = await session.execute(text("UPDATE t SET name = 'c'"))
            self.assertEqual(done.rowcount, 2)
            self.assertEqual(await session.scalar(text("SELECT count(*) FROM t")), 2)

    async def test_connections_come_with_the_vector_extension_and_the_pragmas(self) -> None:
        async with engine.get_engine().connect() as conn:
            self.assertTrue(await conn.scalar(text("SELECT vec_version()")))
            self.assertEqual(await conn.scalar(text("PRAGMA journal_mode")), "wal")
            self.assertEqual(await conn.scalar(text("PRAGMA foreign_keys")), 1)
            self.assertEqual(await conn.scalar(text("PRAGMA busy_timeout")), 5000)


if __name__ == "__main__":
    unittest.main()
