"""What the console's pages cost the database, on a server with a lot in it.

Run:  uv run python -m unittest tests.test_console_queries -v

The bot and the console share one event loop and one SQLite file, so a page that reads every
row holds the bot up too. The pages that count messages did (400k index rows for the Knowledge
page's channel list), the source list ran a query per source, and the marketplace asked the
registry about one extension at a time.
"""

from __future__ import annotations

import asyncio
import re
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from sqlalchemy import event, text

from api.auth import sessions
from api.auth.deps import GuildContext
from api.routers import admin, knowledge, marketplace, member
from olisar import runtime_config, runtime_keys
from olisar.db import engine
from olisar.db.engine import get_engine, session_scope
from olisar.db.models import (
    AdminUser,
    GeminiUsage,
    GuildChannelInfo,
    KBChunk,
    KBSource,
    Message,
    SearchMessage,
    Session,
    UserMemory,
    UserProfile,
    utcnow,
)
from olisar.gemini.quota import quota_day
from olisar.guild_setup import ensure_guild_defaults
from scripts.init_db import create_schema

HOME, OTHER = 1001, 2002
MEMBER, SOMEONE = 7, 8
OPERATOR = AdminUser(discord_user_id=1, username="op")
HERE = GuildContext(admin=OPERATOR, guild_id=HOME)


class ConsoleQueryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine.pin_database(str(Path(tmp.name) / "bot.db"))
        runtime_config.invalidate()
        await create_schema()
        async with session_scope() as s:
            await ensure_guild_defaults(s, HOME, name="Home")
            await ensure_guild_defaults(s, OTHER, name="Other")

    async def asyncTearDown(self) -> None:
        for path in list(engine._engines):
            await engine.reset_engine(path)
        engine.pin_database(None)
        runtime_config.invalidate()
        runtime_keys.invalidate()

    def _statements(self) -> list[tuple[str, tuple]]:
        ran: list[tuple[str, tuple]] = []

        def on_execute(_conn, _cursor, sql, params, _context, _many):  # noqa: ANN001
            ran.append((sql, params))

        sync_engine = get_engine().sync_engine
        event.listen(sync_engine, "before_cursor_execute", on_execute)
        self.addCleanup(event.remove, sync_engine, "before_cursor_execute", on_execute)
        return ran

    async def _plan(self, sql: str, params: tuple) -> str:
        async with get_engine().connect() as conn:
            rows = await conn.exec_driver_sql("EXPLAIN QUERY PLAN " + sql, params)
            return "\n".join(r[-1] for r in rows)

    async def _index_names(self) -> set[str]:
        async with session_scope() as s:
            return set(await s.scalars(text("SELECT name FROM sqlite_master WHERE type = 'index'")))

    async def _seed_messages(self) -> None:
        async with session_scope() as s:
            s.add_all([
                GuildChannelInfo(channel_id=50, guild_id=HOME, name="general", position=0),
                GuildChannelInfo(channel_id=51, guild_id=HOME, name="ships", position=1),
            ])
            n = 0
            for guild, channel, author, count in (
                (HOME, 50, MEMBER, 4), (HOME, 51, MEMBER, 2), (HOME, 50, SOMEONE, 3), (OTHER, 60, MEMBER, 5),
            ):
                for _ in range(count):
                    n += 1
                    s.add(Message(guild_id=guild, channel_id=channel, message_id=n, author_id=author,
                                  content="hi"))
                    s.add(SearchMessage(guild_id=guild, channel_id=channel, message_id=n,
                                        channel_name={50: "general", 51: "ships"}.get(channel, "x"),
                                        author_id=author, content="hi"))

    async def test_message_counts_never_read_the_messages(self):
        await self._seed_messages()
        ran = self._statements()
        status = await knowledge.reindex_status(HERE)
        async with session_scope() as s:
            breakdowns = await member._breakdowns(s, HOME, MEMBER)
            hours = await member._hours_utc(s, HOME, MEMBER)

        self.assertEqual({c["name"]: c["indexed"] for c in status["channels"]}, {"general": 7, "ships": 2})
        self.assertEqual(breakdowns["messages"], [
            {"label": "#general", "value": 4}, {"label": "#ships", "value": 2}])
        self.assertEqual(sum(part["value"] for part in breakdowns["indexed"]), 6)
        self.assertEqual(sum(hours), 6)

        counts = [(sql, params) for sql, params in ran
                  if "count(" in sql and re.search(r"(FROM|JOIN) (search_)?message\b", sql)
                  and "author_is_bot" not in sql]
        self.assertGreaterEqual(len(counts), 4)
        for sql, params in counts:
            plan = await self._plan(sql, params)
            touching = [step for step in plan.splitlines() if re.search(r"\b(search_)?message\b", step)]
            with self.subTest(sql=sql):
                self.assertTrue(touching, plan)
                for step in touching:
                    self.assertIn("COVERING INDEX", step)

    async def test_threads_of_a_channel_thats_not_indexed_arent_listed_as_indexed(self):
        async with session_scope() as s:
            s.add_all([
                GuildChannelInfo(channel_id=50, guild_id=HOME, name="general"),
                GuildChannelInfo(channel_id=51, guild_id=HOME, name="diary", kind="forum", index_enabled=False),
                GuildChannelInfo(channel_id=500, guild_id=HOME, name="chat", kind="thread", parent_id=50),
                GuildChannelInfo(channel_id=510, guild_id=HOME, name="entry", kind="thread", parent_id=51),
            ])
        status = await knowledge.reindex_status(HERE)
        self.assertEqual({c["name"] for c in status["channels"]}, {"general", "chat"})

    async def test_an_older_database_swaps_its_indexes_and_keeps_its_rows(self):
        await self._seed_messages()
        new = {"ix_message_author_guild", "ix_search_message_guild_channel", "ix_search_message_author_guild"}
        old = {
            "ix_message_author_id": "message (author_id)",
            "ix_search_message_guild_id": "search_message (guild_id)",
            "ix_search_message_author_id": "search_message (author_id)",
        }
        async with session_scope() as s:
            for name in new:
                await s.execute(text(f"DROP INDEX {name}"))
            for name, on in old.items():
                await s.execute(text(f"CREATE INDEX {name} ON {on}"))
        for _ in range(2):  # every start runs it
            await create_schema()
            names = await self._index_names()
            self.assertLessEqual(new, names)
            self.assertFalse(set(old) & names)
        async with session_scope() as s:
            self.assertEqual(await s.scalar(text("SELECT count(*) FROM search_message")), 14)
            self.assertEqual(await s.scalar(text("PRAGMA integrity_check")), "ok")

    async def test_the_source_list_is_one_query_however_many_sources(self):
        async with session_scope() as s:
            for i in range(5):
                source = KBSource(guild_id=HOME, type="doc", uri=f"s{i}", title=f"Source {i}")
                s.add(source)
                await s.flush()
                s.add_all([KBChunk(guild_id=HOME, source_id=source.id, ordinal=c, content="x")
                           for c in range(i)])
            s.add(KBSource(guild_id=OTHER, type="doc", uri="theirs", title="Theirs"))
        ran = self._statements()
        listed = await knowledge.list_sources(HERE)
        self.assertEqual([r["chunks"] for r in listed], [0, 1, 2, 3, 4])
        self.assertEqual(len(ran), 1)

    async def test_profiles_list_each_members_facts_most_salient_first(self):
        async with session_scope() as s:
            s.add_all([
                UserProfile(user_id=MEMBER, guild_id=HOME, display_name="Ada", persona_summary="Flies."),
                UserProfile(user_id=SOMEONE, guild_id=HOME, display_name="Bo"),
                UserProfile(user_id=9, guild_id=HOME, display_name="Gone", memory_opt_out=True),
                UserProfile(user_id=MEMBER, guild_id=OTHER, display_name="Elsewhere"),
                UserMemory(user_id=MEMBER, guild_id=HOME, content="low", salience=0.1),
                UserMemory(user_id=MEMBER, guild_id=HOME, content="high", salience=0.9),
                UserMemory(user_id=MEMBER, guild_id=HOME, content="also low", salience=0.1),
                UserMemory(user_id=MEMBER, guild_id=OTHER, content="theirs", salience=1.0),
            ])
        listed = await admin.get_profiles(HERE)
        self.assertEqual([p["display_name"] for p in listed], ["Ada", "Bo"])
        self.assertEqual([m["content"] for m in listed[0]["memories"]], ["high", "low", "also low"])
        self.assertEqual(listed[1]["memories"], [])

    async def test_usage_totals_add_up_every_day_and_today_apart(self):
        today = quota_day()
        self.assertEqual(await admin.get_stats(OPERATOR),
                         {"today": {"requests": 0, "grounding": 0}, "by_model": {}})
        async with session_scope() as s:
            s.add_all([
                GeminiUsage(day=today, model="a", request_count=2, token_count=20, grounding_count=1),
                GeminiUsage(day=today - timedelta(days=1), model="a", request_count=3, token_count=30),
                GeminiUsage(day=today, model="b", request_count=5, token_count=50),
            ])
        self.assertEqual(await admin.get_stats(OPERATOR), {
            "today": {"requests": 7, "grounding": 1},
            "by_model": {
                "a": {"requests": 5, "tokens": 50, "grounding": 1},
                "b": {"requests": 5, "tokens": 50, "grounding": 0},
            },
        })

    async def test_a_session_is_good_until_it_expires_or_its_admin_is_gone(self):
        async with session_scope() as s:
            s.add(AdminUser(discord_user_id=1, username="op"))
        token = await sessions.sign_sid(await sessions.create_session(1))
        ran = self._statements()
        self.assertEqual((await sessions.get_admin_for_token(token)).discord_user_id, 1)
        self.assertEqual(len([sql for sql, _ in ran if "app_config" not in sql]), 1)

        async with session_scope() as s:
            await s.execute(text("UPDATE session SET expires_at = :past"),
                            {"past": utcnow() - timedelta(minutes=1)})
        self.assertIsNone(await sessions.get_admin_for_token(token))
        async with session_scope() as s:
            self.assertEqual(await s.scalar(text("SELECT count(*) FROM session")), 0)
        self.assertIsNone(await sessions.get_admin_for_token(token))

        async with session_scope() as s:
            s.add(Session(sid="orphan", admin_user_id=1, expires_at=utcnow() + timedelta(days=1)))
        async with get_engine().connect() as conn:
            await conn.exec_driver_sql("PRAGMA foreign_keys = OFF")
            await conn.exec_driver_sql("DELETE FROM admin_user")
            await conn.commit()
            await conn.exec_driver_sql("PRAGMA foreign_keys = ON")
        with patch.object(sessions, "_unsign_sid", return_value="orphan"):
            self.assertIsNone(await sessions.get_admin_for_token("signed"))


class RegistryLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_lookups_overlap_up_to_the_cap_and_answer_in_order(self):
        running = most = 0

        async def registry(path: str) -> httpx.Response:
            nonlocal running, most
            running += 1
            most = max(most, running)
            n = int(path)
            await asyncio.sleep(0.001 * (20 - n))  # the first asked answers last
            running -= 1
            if n == 3:
                raise HTTPException(status_code=502, detail="unreachable")
            return httpx.Response(200, json=n)

        with patch.object(marketplace, "_registry_get", registry):
            answers = await marketplace._lookup_all([str(n) for n in range(20)])
        self.assertEqual([r and r.json() for r in answers if r is None or r.json()],
                         [None if n == 3 else n for n in range(1, 20)])
        self.assertEqual(most, marketplace._LOOKUPS_AT_ONCE)


if __name__ == "__main__":
    unittest.main()
