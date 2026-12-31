"""An extension's ``host.kv`` store is bounded per extension per server.

Run:  uv run python -m unittest tests.test_extension_kv_limits -v

The store lives in the bot's own database and had no limits at all, so any handler a member
could set off (a tool in a reply, a slash command) could write tens of megabytes a call, and
keep doing it until the disk filled. Now a key is at most 128 characters, a value at most
1 MB of JSON, and one extension keeps at most 10,000 keys and 32 MB in one server. The key-count
and total-size limits are shrunk here so the tests stay fast.

A run's writes also used to hold SQLite's one write lock until the handler ended, through
whatever it waited on in between: a modal left open kept every other write in the bot failing
for up to 15 minutes. They're committed before a call that waits (WaitingCallTests).
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from olisar.sandbox import capabilities
from olisar.sandbox.capabilities import Invocation, dispatch
from tests.schema import create_tables


class _Case(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Path(self._tmp.name) / "t.db"
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{self.db}")
        await create_tables(self.engine)
        Session = async_sessionmaker(self.engine, expire_on_commit=False)

        @contextlib.asynccontextmanager
        async def run(ext_key: str = "polls", guild_id: int = 1, *, also=(), discord=None):
            """One handler run: an invocation over a session committed at the end, as
            ``session_scope`` does for a handler that didn't throw."""
            async with Session() as session:
                yield Invocation(ext_key=ext_key, permissions={"kv", *also}, guild_id=guild_id,
                                 session=session, discord=discord)
                await session.commit()

        self.run = run

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()
        self._tmp.cleanup()

    async def set(self, inv: Invocation, key: str, value) -> None:
        await dispatch(inv, "kv", "set", [key, value])


class KvLimitTests(_Case):
    async def test_a_value_over_the_limit_is_refused(self) -> None:
        async with self.run() as inv:
            with self.assertRaisesRegex(ValueError, "too large"):
                await self.set(inv, "k", "x" * 5_000_000)
            self.assertIsNone(await dispatch(inv, "kv", "get", ["k"]))

    async def test_a_key_over_the_limit_is_refused(self) -> None:
        async with self.run() as inv:
            with self.assertRaisesRegex(ValueError, "128 characters"):
                await self.set(inv, "k" * 129, 1)
            await self.set(inv, "k" * 128, 1)
            self.assertEqual(await dispatch(inv, "kv", "get", ["k" * 128]), 1)

    async def test_a_full_extension_can_still_update_and_delete_its_keys(self) -> None:
        with mock.patch.object(capabilities, "_KV_MAX_KEYS", 3):
            async with self.run() as inv:
                for n in range(3):
                    await self.set(inv, f"p:{n}", {"votes": {}})
            async with self.run() as inv:
                with self.assertRaisesRegex(ValueError, "full"):
                    await self.set(inv, "p:3", {"votes": {}})
                await self.set(inv, "p:0", {"votes": {"123": 1}})
                await dispatch(inv, "kv", "delete", ["p:1"])
                await self.set(inv, "p:3", {"votes": {}})

    async def test_writes_earlier_in_the_same_run_count(self) -> None:
        # One handler run looping over kv.set is the cheap way to fill the store.
        with mock.patch.object(capabilities, "_KV_MAX_KEYS", 5):
            async with self.run() as inv:
                with self.assertRaisesRegex(ValueError, "full"):
                    for n in range(10):
                        await self.set(inv, f"k{n}", n)

    async def test_the_total_size_is_capped(self) -> None:
        with mock.patch.object(capabilities, "_KV_MAX_TOTAL_BYTES", 1000):
            async with self.run() as inv:
                await self.set(inv, "a", "x" * 600)
                with self.assertRaisesRegex(ValueError, "full"):
                    await self.set(inv, "b", "x" * 600)
                # Replacing a value only counts the new one.
                await self.set(inv, "a", "y" * 900)

    async def test_limits_are_per_extension_and_per_server(self) -> None:
        with mock.patch.object(capabilities, "_KV_MAX_KEYS", 2):
            async with self.run("polls", 1) as inv:
                await self.set(inv, "a", 1)
                await self.set(inv, "b", 1)
            async with self.run("events", 1) as inv:
                await self.set(inv, "a", 1)
            async with self.run("polls", 2) as inv:
                await self.set(inv, "a", 1)

    async def test_a_large_member_directory_fits(self) -> None:
        # directory.js keeps every member in one key: name plus up to 500 characters of skills.
        directory = {str(10**17 + n): {"name": f"member{n}", "skills": "s" * 500} for n in range(1500)}
        async with self.run("directory") as inv:
            await self.set(inv, "dir", directory)
        async with self.run("directory") as inv:
            self.assertEqual(len(await dispatch(inv, "kv", "get", ["dir"])), 1500)


class WaitingCallTests(_Case):
    """What the rest of the bot finds in the database while a handler's host call is out."""

    def elsewhere(self) -> dict | str:
        """The store as another connection reads it, or "locked" if it can't write just now."""
        con = sqlite3.connect(self.db, timeout=0, isolation_level=None)
        try:
            con.execute("BEGIN IMMEDIATE")
            return {k: json.loads(v) for k, v in con.execute("SELECT k, v FROM extension_kv")}
        except sqlite3.OperationalError:
            return "locked"
        finally:
            con.close()

    def bridge(self, seen: list):
        """A Discord bridge whose every call notes what ``elsewhere`` found when it arrived."""
        async def waits(*_):
            seen.append(self.elsewhere())
            return {}

        async def downloads(*_):
            seen.append(self.elsewhere())
            return b"hello", "a.txt", "text/plain"

        async def refuses(*_):
            seen.append(self.elsewhere())
            raise RuntimeError("Discord refused it")

        return SimpleNamespace(
            modal=waits, await_component=waits, fetch_attachment_bytes=downloads, reply=refuses,
        )

    async def test_writes_are_saved_before_a_call_that_waits(self) -> None:
        seen: list = []

        async def client(*_):
            seen.append(self.elsewhere())
            return httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200)))

        async def generate(**_):
            seen.append(self.elsewhere())
            return SimpleNamespace(text="hi")

        gemini = SimpleNamespace(generate=generate)
        calls = (
            ("discord", "modal", [{}]),
            ("discord", "awaitComponent", [{}]),
            ("files", "read", ["file"]),
            ("files", "ingest", ["file"]),
            ("fetch", "request", ["https://example.com/", {}]),
            ("generate", "run", [{"task": "say hi"}]),
        )
        grants = ("discord.modal", "discord.components", "fetch", "model.generate")
        for call in calls:
            with self.subTest(call=call[:2]), \
                    mock.patch.object(capabilities, "_vetted_client", client), \
                    mock.patch("olisar.gemini.client.get_gemini", return_value=gemini):
                seen.clear()
                async with self.run(also=grants, discord=self.bridge(seen)) as inv:
                    await self.set(inv, "draft", call[1])
                    # Reading another key sends the write to the database, which locks it.
                    await dispatch(inv, "kv", "get", ["index"])
                    await dispatch(inv, *call)
                    self.assertEqual(seen, [{"draft": call[1]}])

    async def test_a_handler_that_fails_before_waiting_still_loses_its_writes(self) -> None:
        # An ordinary reply, and a call that's refused, don't save anything on the way.
        calls = (
            ("discord", "reply", [{"content": "saved!"}]),
            ("fetch", "request", ["https://example.com/", {}]),
        )
        for call in calls:
            with self.subTest(call=call[:2]):
                seen: list = []
                with self.assertRaisesRegex(Exception, "refused it|isn't allowed to use"):
                    async with self.run(also=("discord.reply",), discord=self.bridge(seen)) as inv:
                        await self.set(inv, "event:1", {"title": "raid"})
                        await dispatch(inv, "kv", "get", ["index"])
                        await dispatch(inv, *call)
                self.assertEqual(self.elsewhere(), {})


if __name__ == "__main__":
    unittest.main()
