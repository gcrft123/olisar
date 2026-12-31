"""The memory writes that go in batches: indexing, embedding, edits, deletes and the
background passes. Each has to keep exactly what its one-at-a-time version kept.

    uv run python -m unittest tests.test_memory_batches -v
"""

from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord.ext import tasks
from google.genai import errors as genai_errors
from sqlalchemy import event, func, select, text, update

from bot.cogs import conversation, search_index
from bot.cogs.events import Events
from bot.cogs.slash import Slash
from bot.content import message_text
from olisar.config import settings
from olisar.db import engine as engine_mod
from olisar.db.engine import get_engine, pin_database, reset_engine, session_scope
from olisar.db.models import (
    ChannelAllowlist,
    ChannelContextItem,
    Guild,
    GuildChannelInfo,
    GuildFact,
    ImageBacklog,
    MemoryOptOut,
    Message,
    SearchMessage,
    UserProfile,
    utcnow,
)
from olisar.gemini import vision
from olisar.gemini.rate_limiter import RateLimiter, RateLimitExceeded
from olisar.memory import maintenance, search, summarizer
from olisar.memory.channels import replace_context_items
from olisar.memory.facts import upsert_facts
from olisar.memory.media import store_image_description
from olisar.memory.revisions import apply_delete, apply_edit
from olisar.memory.writer import (
    Indexable,
    clear_search_index,
    delete_channel_index,
    rearm_search_index,
    record_message,
    record_search_message,
    record_search_messages,
)
from olisar.replay import preflight
from scripts.init_db import create_schema

HOME = 4242
CHANNEL, OFF, THREAD_OF_OFF, THREAD_OF_ON, ORPHAN = 10, 11, 12, 13, 14


def vector(i: int) -> list[float]:
    v = [0.0] * settings.embed_dim
    v[i % settings.embed_dim] = 1.0
    return v


class _Db(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._was = engine_mod._pinned
        self.path = str(Path(self._tmp.name) / "t.db")
        pin_database(self.path)
        await create_schema()

    async def asyncTearDown(self) -> None:
        await reset_engine(self.path)
        pin_database(self._was)

    async def scalar(self, query):
        async with session_scope() as s:
            return await s.scalar(query)

    async def all(self, query) -> list:
        async with session_scope() as s:
            return list((await s.scalars(query)).all())

    def counted(self) -> list[str]:
        seen: list[str] = []

        def note(_c, _cur, statement, *_a) -> None:
            seen.append(statement)

        sync = get_engine().sync_engine
        event.listen(sync, "before_cursor_execute", note)
        self.addCleanup(event.remove, sync, "before_cursor_execute", note)
        return seen


class Indexing(_Db):
    async def rules(self) -> None:
        now = utcnow()
        async with session_scope() as s:
            s.add_all([
                GuildChannelInfo(channel_id=CHANNEL, guild_id=HOME),
                GuildChannelInfo(channel_id=OFF, guild_id=HOME, index_enabled=False),
                GuildChannelInfo(channel_id=THREAD_OF_OFF, guild_id=HOME, kind="thread", parent_id=OFF),
                # A thread goes by its parent, whatever its own switch says.
                GuildChannelInfo(channel_id=THREAD_OF_ON, guild_id=HOME, kind="thread",
                                 parent_id=CHANNEL, index_enabled=False),
                GuildChannelInfo(channel_id=ORPHAN, guild_id=HOME, kind="thread", parent_id=999),
            ])
            for guild in (HOME, 0):
                s.add_all([
                    UserProfile(user_id=1, guild_id=guild),
                    UserProfile(user_id=2, guild_id=guild, memory_opt_out=True),
                    UserProfile(user_id=3, guild_id=guild, search_opt_out=True),
                    UserProfile(user_id=4, guild_id=guild, dm_opt_out=True),
                    UserProfile(user_id=5, guild_id=guild, pause_until=now + timedelta(hours=1)),
                    UserProfile(user_id=6, guild_id=guild, pause_until=now - timedelta(hours=1)),
                    UserProfile(user_id=8, guild_id=guild),
                ])
            s.add_all([MemoryOptOut(user_id=7), MemoryOptOut(user_id=8)])

    async def test_a_batch_keeps_what_the_rules_allow(self) -> None:
        await self.rules()
        posts, expected = [], set()
        number = 1 << 40
        for channel in (CHANNEL, OFF, THREAD_OF_OFF, THREAD_OF_ON, ORPHAN, 777):
            for author in range(1, 10):
                for body in ("hello", "  \n"):
                    number += 1
                    posts.append(Indexable(channel, "c", number, author, "a", body))
                    if channel not in (OFF, THREAD_OF_OFF) and author in (1, 4, 6, 8, 9) and body == "hello":
                        expected.add(number)
        async with session_scope() as s:
            added = await record_search_messages(s, HOME, posts)
        self.assertEqual(added, expected)
        self.assertEqual(set(await self.all(select(SearchMessage.message_id))), expected)

        # One at a time gives the same answer, message by message.
        async with session_scope() as s:
            await s.execute(text("DELETE FROM search_message"))
        async with session_scope() as s:
            for p in posts:
                got = await record_search_message(
                    s, guild_id=HOME, channel_id=p.channel_id, channel_name="c",
                    message_id=p.message_id, author_id=p.author_id, author_name="a",
                    content=p.content,
                )
                self.assertEqual(got, p.message_id in expected, p)

    async def test_dms_also_honor_the_dm_opt_out(self) -> None:
        await self.rules()
        async with session_scope() as s:
            added = await record_search_messages(
                s, 0, [Indexable(50, "dm", 1 << 40 | a, a, "a", "hi") for a in range(1, 10)]
            )
        self.assertEqual({m & 0xF for m in added}, {1, 6, 8, 9})

    async def test_duplicates_are_skipped_and_the_rest_are_searchable(self) -> None:
        async with session_scope() as s:
            await record_search_messages(s, HOME, [Indexable(CHANNEL, "c", 5 << 30, 1, "a", "first zebra")])
        async with session_scope() as s:
            added = await record_search_messages(s, HOME, [
                Indexable(CHANNEL, "c", 5 << 30, 1, "a", "second zebra"),
                Indexable(CHANNEL, "c", 6 << 30, 1, "a", " new zebra "),
                Indexable(CHANNEL, "c", 6 << 30, 1, "a", "the same id twice"),
            ])
        self.assertEqual(added, {6 << 30})
        hits = "SELECT m.content FROM search_message_fts f JOIN search_message m ON m.id = f.rowid WHERE search_message_fts MATCH 'zebra' ORDER BY m.id"
        async with session_scope() as s:
            self.assertEqual(list((await s.scalars(text(hits))).all()), ["first zebra", "new zebra"])

    async def test_a_batch_costs_a_few_statements_however_long_it_is(self) -> None:
        await self.rules()
        seen = self.counted()
        async with session_scope() as s:
            await record_search_messages(
                s, HOME, [Indexable(CHANNEL, "c", 1 << 40 | n, 1 + n % 40, "a", "hi") for n in range(500)]
            )
        self.assertLessEqual(len(seen), 5)

    async def test_messages_from_before_the_index_are_caught_up(self) -> None:
        async with session_scope() as s:
            await s.execute(text("DROP TRIGGER search_message_ai"))
            s.add(SearchMessage(guild_id=HOME, channel_id=1, message_id=9, author_id=1, content="an old walrus"))
        await create_schema()
        await create_schema()
        async with session_scope() as s:
            n = await s.scalar(text(
                "SELECT count(*) FROM search_message_fts WHERE search_message_fts MATCH 'walrus'"
            ))
            await s.execute(text(
                "INSERT INTO search_message_fts(search_message_fts, rank) VALUES ('integrity-check', 1)"
            ))
        self.assertEqual(n, 1)


class Searching(_Db):
    async def post(self, message_id: int, channel: int, author: int, content: str) -> None:
        """Index and remember a message the way a live one is."""
        async with session_scope() as s:
            await record_search_message(
                s, guild_id=HOME, channel_id=channel, channel_name="c", message_id=message_id,
                author_id=author, author_name="a", content=content,
            )
            await record_message(
                s, guild_id=HOME, channel_id=channel, message_id=message_id, author_id=author,
                author_is_bot=False, content=content,
            )

    async def found(self, query: str) -> str:
        async def readable(ids: set[int]) -> set[int]:
            return set(ids)

        with patch.object(maintenance, "embed_documents", AsyncMock(side_effect=lambda t: [vector(0)] * len(t))):
            await maintenance.embed_pending()
        with patch.object(search, "embed_query", AsyncMock(return_value=vector(0))):
            async with session_scope() as s:
                return await search.search_messages(s, guild_id=HOME, query=query, readable=readable)

    async def test_what_is_kept_out_of_the_index_isnt_found_by_meaning(self) -> None:
        async with session_scope() as s:
            s.add_all([
                Guild(id=HOME, name="g"),
                GuildChannelInfo(channel_id=CHANNEL, guild_id=HOME),
                GuildChannelInfo(channel_id=OFF, guild_id=HOME, index_enabled=False),
                UserProfile(user_id=3, guild_id=HOME, search_opt_out=True),
            ])
        await self.post(1 << 40, CHANNEL, 1, "open launch note")
        await self.post(2 << 40, CHANNEL, 3, "quiet launch note")
        await self.post(3 << 40, OFF, 1, "diary launch note")
        self.assertEqual(await self.scalar(select(func.count()).select_from(Message)), 3)
        block = await self.found("launch")
        self.assertIn("open launch note", block)
        self.assertNotIn("quiet", block)
        self.assertNotIn("diary", block)

    async def test_a_snapshot_of_a_channel_that_isnt_indexed_isnt_searched(self) -> None:
        async with session_scope() as s:
            s.add_all([
                GuildChannelInfo(channel_id=CHANNEL, guild_id=HOME),
                GuildChannelInfo(channel_id=OFF, guild_id=HOME, index_enabled=False),
                ChannelContextItem(guild_id=HOME, channel_id=OFF, message_id=1 << 40, content="hidden launch news"),
                # Posted while Olisar was offline, so the index never got it.
                ChannelContextItem(guild_id=HOME, channel_id=CHANNEL, message_id=2 << 40, content="open launch news"),
                ChannelContextItem(guild_id=HOME, channel_id=777, message_id=3 << 40, content="new launch news"),
            ])
        block = await self.found("launch")
        self.assertIn("open launch news", block)
        self.assertIn("new launch news", block)
        self.assertNotIn("hidden", block)

    async def test_a_snapshot_isnt_searched_for_members_who_said_not_to(self) -> None:
        async with session_scope() as s:
            s.add_all([
                UserProfile(user_id=3, guild_id=HOME, search_opt_out=True),
                UserProfile(user_id=4, guild_id=HOME, pause_until=utcnow() + timedelta(hours=1)),
                UserProfile(user_id=5, guild_id=HOME, pause_until=utcnow() - timedelta(hours=1)),
                UserProfile(user_id=6, guild_id=HOME + 1, search_opt_out=True),
            ])
            await replace_context_items(
                s, guild_id=HOME, channel_id=CHANNEL, channel_name="news",
                items=[
                    {"message_id": n << 40, "author_id": n, "author_name": "m", "content": f"launch news {n}"}
                    for n in (1, 3, 4, 5, 6)
                ],
            )
        block = await self.found("launch")
        self.assertEqual([n for n in (1, 3, 4, 5, 6) if f"launch news {n}" in block], [1, 5, 6])
        # It's still there for replies to read: they asked only not to be found.
        self.assertEqual(await self.scalar(select(func.count()).select_from(ChannelContextItem)), 5)


class _Thread(discord.Thread):
    def __init__(self, tid: int, parent_id: int, name: str = "a post") -> None:
        self.id, self.name, self.parent_id = tid, name, parent_id
        self.guild = NS(id=HOME, get_channel=lambda _c: NS(name="help"))


class NewThreads(_Db):
    """A thread the roster doesn't have yet, met through a message posted in it."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        async with session_scope() as s:
            s.add_all([
                Guild(id=HOME, name="g", approved=True),
                GuildChannelInfo(channel_id=CHANNEL, guild_id=HOME, backfill_done=True),
                GuildChannelInfo(channel_id=OFF, guild_id=HOME, kind="forum", index_enabled=False),
            ])
        self.cog = conversation.Conversation(NS(user=None))

    async def post(self, message_id: int, channel) -> None:
        await self.cog._handle(NS(
            id=message_id, author=NS(id=1, bot=False, display_name="a", roles=[]), guild=NS(id=HOME),
            channel=channel, content=f"message {message_id}", embeds=[], attachments=[], stickers=[],
            reference=None, mentions=[],
        ))

    async def indexed(self) -> list[int]:
        return await self.all(select(SearchMessage.message_id).order_by(SearchMessage.message_id))

    async def test_a_new_post_in_a_forum_thats_not_indexed_stays_out(self) -> None:
        await self.post(1, _Thread(700, OFF))
        self.assertEqual(await self.indexed(), [])

    async def test_turning_a_channel_off_deletes_its_newer_threads_too(self) -> None:
        await self.post(1, _Thread(800, CHANNEL))
        await self.post(2, _Thread(800, CHANNEL))
        self.assertEqual(await self.indexed(), [1, 2])
        async with session_scope() as s:
            await delete_channel_index(s, HOME, CHANNEL)
        self.assertEqual(await self.indexed(), [])

    async def test_a_threads_history_is_read_only_if_its_channels_still_is(self) -> None:
        async with session_scope() as s:
            s.add(GuildChannelInfo(channel_id=50, guild_id=HOME))
        for n, parent in enumerate((CHANNEL, OFF, 50, 51)):  # 51 isn't recorded yet itself
            await self.post(n + 1, _Thread(700 + n, parent))
        async with session_scope() as s:
            rows = (await s.execute(
                select(GuildChannelInfo.parent_id, GuildChannelInfo.backfill_done, GuildChannelInfo.category)
                .where(GuildChannelInfo.kind == "thread")
            )).all()
        self.assertEqual({p: done for p, done, _ in rows}, {CHANNEL: True, OFF: True, 50: False, 51: False})
        self.assertEqual({c for *_, c in rows}, {"help"})

    async def test_reindexing_leaves_a_channel_thats_off_and_its_threads_alone(self) -> None:
        async with session_scope() as s:
            s.add_all([
                GuildChannelInfo(channel_id=700, guild_id=HOME, kind="thread", parent_id=OFF, backfill_done=True),
                GuildChannelInfo(channel_id=800, guild_id=HOME, kind="thread", parent_id=CHANNEL, backfill_done=True),
            ])
        armed = select(GuildChannelInfo.channel_id).where(GuildChannelInfo.backfill_done.is_(False))

        async def from_the_console() -> None:
            async with session_scope() as s:
                self.assertEqual(await rearm_search_index(s, HOME), 2)

        async def from_discord() -> None:
            asked = NS(guild_id=HOME, response=NS(defer=AsyncMock()), followup=NS(send=AsyncMock()))
            await Slash.reindex.callback(None, asked)
            self.assertIn("queued **2** channels", asked.followup.send.await_args.args[0])

        for reindex in (from_the_console, from_discord):
            async with session_scope() as s:
                await s.execute(update(GuildChannelInfo).values(backfill_done=True))
            await reindex()
            self.assertEqual(set(await self.all(armed)), {CHANNEL, 800}, reindex.__name__)

    async def leftovers(self) -> search_index.SearchIndex:
        """What an earlier version left in the index: posts from threads it never recorded."""
        async with session_scope() as s:
            for mid, channel in ((1, 700), (2, 700), (3, 701), (4, 800), (5, 900), (6, CHANNEL)):
                s.add(SearchMessage(guild_id=HOME, channel_id=channel, message_id=mid, author_id=1, content="hi"))
        cached = {700: _Thread(700, OFF), 800: _Thread(800, CHANNEL)}
        guild = NS(id=HOME, get_channel_or_thread=cached.get)
        gone = discord.NotFound(NS(status=404, reason="gone"), "gone")

        async def fetch(channel_id: int):  # archived, so it isn't cached
            if channel_id == 701:
                return _Thread(701, OFF)
            raise gone

        with patch.object(tasks.Loop, "start"):
            return search_index.SearchIndex(
                NS(guilds=[guild], get_guild=lambda _g: guild, fetch_channel=AsyncMock(side_effect=fetch))
            )

    async def test_threads_an_earlier_version_indexed_are_cleared_out(self) -> None:
        cog = await self.leftovers()
        await self.post(7, _Thread(700, OFF))  # one gets a new post first
        await cog._clear_leftover_threads()
        self.assertEqual(await self.indexed(), [4, 5, 6])
        # Its channel is indexed, so it stays, and now goes when that's turned off.
        async with session_scope() as s:
            await delete_channel_index(s, HOME, CHANNEL)
        self.assertEqual(await self.indexed(), [5])

        cog.bot.fetch_channel.reset_mock()
        await cog._clear_leftover_threads()
        cog.bot.fetch_channel.assert_not_awaited()

    async def test_leftover_threads_wait_while_discord_is_down(self) -> None:
        cog = await self.leftovers()
        fetch, cog.bot.fetch_channel = cog.bot.fetch_channel, AsyncMock(side_effect=OSError("no network"))
        with self.assertLogs("olisar.search_index", "ERROR"):
            await cog._clear_leftover_threads()
        cog.bot.fetch_channel = fetch
        await cog._clear_leftover_threads()
        self.assertEqual(await self.indexed(), [4, 5, 6])


class EditsAndDeletes(_Db):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        async with session_scope() as s:
            for n in range(1, 6):
                s.add_all([
                    Message(guild_id=HOME, channel_id=CHANNEL, message_id=n, author_id=1, content=f"cat {n}"),
                    SearchMessage(guild_id=HOME, channel_id=CHANNEL, message_id=n, author_id=1, content=f"cat {n}"),
                    ChannelContextItem(guild_id=HOME, channel_id=CHANNEL, message_id=n, content=f"cat {n}"),
                ])

    async def test_an_edit_reaches_every_copy(self) -> None:
        async with session_scope() as s:
            await apply_edit(s, message_id=2, content="dog")
        for model in (Message, SearchMessage, ChannelContextItem):
            self.assertEqual(
                await self.all(select(model.content).order_by(model.message_id)),
                ["cat 1", "dog", "cat 3", "cat 4", "cat 5"],
            )

    async def test_an_edit_that_changes_nothing_writes_nothing(self) -> None:
        async with session_scope() as s:
            before = await s.scalar(text("SELECT total_changes()"))
            await apply_edit(s, message_id=2, content="cat 2")
            self.assertEqual(await s.scalar(text("SELECT total_changes()")), before)

    async def described(self, content: str) -> None:
        """Message 2 as ``content``, with the description of its image added."""
        async with session_scope() as s:
            await apply_edit(s, message_id=2, content=content)
            await store_image_description(s, message_id=2, caption="a [red] fox")

    async def copies(self) -> set[str]:
        return {
            content
            for model in (Message, SearchMessage, ChannelContextItem)
            for content in await self.all(select(model.content).where(model.message_id == 2))
        }

    async def test_a_pin_keeps_the_image_description(self) -> None:
        await self.described("look\n[image: a.png]")
        async with session_scope() as s:
            before = await s.scalar(text("SELECT total_changes()"))
            await apply_edit(s, message_id=2, content="look\n[image: a.png]")
            self.assertEqual(await s.scalar(text("SELECT total_changes()")), before)
        self.assertEqual(await self.copies(), {"look\n[image: a.png]\n[image description: a [red] fox]"})

    async def test_an_edit_keeps_the_description_while_the_image_is_there(self) -> None:
        await self.described("look\n[image: a.png]")
        async with session_scope() as s:
            await apply_edit(s, message_id=2, content="see\n[image: a.png]")
        self.assertEqual(await self.copies(), {"see\n[image: a.png]\n[image description: a [red] fox]"})
        async with session_scope() as s:
            await apply_edit(s, message_id=2, content="see")
        self.assertEqual(await self.copies(), {"see"})

    async def test_a_description_a_member_typed_isnt_added_again(self) -> None:
        typed = "look\n[image: a.png]\n[image description: my cat]"
        for _ in range(3):
            async with session_scope() as s:
                await apply_edit(s, message_id=2, content=typed)
        self.assertEqual(await self.copies(), {typed})

    async def test_an_edited_message_is_embedded_again(self) -> None:
        waiting = select(Message.message_id).where(Message.embedded.is_(False))
        async with session_scope() as s:
            await s.execute(text("UPDATE message SET embedded = 1"))
            await apply_edit(s, message_id=1, content="cat 1")
            await apply_edit(s, message_id=2, content="look\n[image: a.png]")
        self.assertEqual(await self.all(waiting), [2])
        async with session_scope() as s:
            await s.execute(text("UPDATE message SET embedded = 1"))
            await store_image_description(s, message_id=2, caption="a red fox")
        self.assertEqual(await self.all(waiting), [2])
        # Described already, so there's nothing new to embed.
        async with session_scope() as s:
            await s.execute(text("UPDATE message SET embedded = 1"))
            await store_image_description(s, message_id=2, caption="a red fox")
        self.assertEqual(await self.all(waiting), [])

    async def test_a_pin_keeps_stickers_and_embeds_as_they_were_stored(self) -> None:
        """The update Discord sends for a pin, read the way the message was when it was posted."""
        data = {
            "id": "2", "type": 0, "channel_id": str(CHANNEL), "content": "look", "pinned": True,
            "timestamp": "2026-01-01T00:00:00+00:00", "edited_timestamp": None, "tts": False,
            "mention_everyone": False, "mentions": [], "mention_roles": [], "attachments": [],
            "author": {"id": "1", "username": "a", "discriminator": "0", "avatar": None},
            "embeds": [{"type": "rich", "title": "Patch", "url": "https://x.example",
                        "author": {"name": "Dev"}, "description": "notes"}],
            "sticker_items": [{"id": "5", "name": "Wave", "format_type": 1}],
        }
        message = discord.Message(state=MagicMock(), channel=NS(id=CHANNEL, guild=None), data=data)
        async with session_scope() as s:
            await apply_edit(s, message_id=2, content=message_text(message))
        stored = await self.copies()
        self.assertIn("[sticker: Wave]", *stored)
        await Events(NS()).on_raw_message_edit(discord.RawMessageUpdateEvent(data, message))
        self.assertEqual(await self.copies(), stored)

    async def test_a_bulk_delete_takes_the_vectors_in_one_go(self) -> None:
        with patch.object(maintenance, "embed_documents", AsyncMock(side_effect=lambda t: [vector(i) for i in range(len(t))])):
            self.assertEqual(await maintenance.embed_pending(), 5)
        seen = self.counted()
        async with session_scope() as s:
            await apply_delete(s, message_ids=[1, 2, 3, 4, 99])
        self.assertLessEqual(len(seen), 7)
        self.assertEqual(await self.all(select(SearchMessage.message_id)), [5])
        async with session_scope() as s:
            for table in ("message_embedding", "message_code"):
                self.assertEqual(await s.scalar(text(f"SELECT count(*) FROM {table}")), 1, table)


BATCH = maintenance.EMBED_BATCH


class Embedding(_Db):
    async def add(self, n: int, body: str = "hello") -> None:
        async with session_scope() as s:
            start = (await s.scalar(select(func.max(Message.message_id)))) or 0
            s.add_all([
                Message(guild_id=HOME, channel_id=CHANNEL, message_id=start + i + 1, author_id=1, content=body)
                for i in range(n)
            ])

    async def run_pass(self, *, paid: bool, fail_on: int | None = None) -> list[int]:
        limiter = RateLimiter()
        limiter.use_key("k")
        limiter.set_paid("k", paid)
        batches: list[int] = []

        async def embed(texts):
            batches.append(len(texts))
            if len(batches) == fail_on:
                raise RateLimitExceeded("m", "rpm")
            await limiter.acquire(settings.gemini_embed_model, n=len(texts))
            return [vector(i) for i in range(len(texts))]

        with (
            patch.object(maintenance, "embed_documents", embed),
            patch.object(maintenance, "get_rate_limiter", lambda: limiter),
        ):
            await maintenance.embed_pending()
        return batches

    async def waiting(self) -> int:
        return await self.scalar(select(func.count()).select_from(Message).where(Message.embedded.is_(False)))

    async def test_a_billed_key_works_through_the_backlog(self) -> None:
        await self.add(230)
        self.assertEqual(await self.run_pass(paid=True), [BATCH] * 5 + [5])
        self.assertEqual(await self.waiting(), 0)
        self.assertEqual(await self.scalar(text("SELECT count(*) FROM message_embedding")), 230)
        self.assertEqual(await self.scalar(text("SELECT count(*) FROM message_code")), 230)

    async def test_a_billed_key_stops_at_the_ticks_share(self) -> None:
        await self.add(BATCH * maintenance.EMBED_BATCHES_PER_TICK + 1)
        self.assertEqual(await self.run_pass(paid=True), [BATCH] * maintenance.EMBED_BATCHES_PER_TICK)

    async def test_a_free_key_gets_one_batch_and_never_waits(self) -> None:
        await self.add(230)
        batches = await asyncio.wait_for(self.run_pass(paid=False), 10)
        self.assertEqual(batches, [BATCH])

    async def test_a_refusal_keeps_the_batches_already_stored(self) -> None:
        await self.add(230)
        self.assertEqual(await self.run_pass(paid=True, fail_on=3), [BATCH] * 3)
        self.assertEqual(await self.waiting(), 230 - 2 * BATCH)

    async def test_messages_without_text_dont_end_the_pass(self) -> None:
        await self.add(BATCH, " ")
        await self.add(60)
        self.assertEqual(await self.run_pass(paid=True), [BATCH, 60 - BATCH])
        self.assertEqual(await self.waiting(), 0)

    async def test_a_message_deleted_meanwhile_doesnt_lose_the_batch(self) -> None:
        await self.add(3)

        async def embed(texts):
            async with session_scope() as s:
                await apply_delete(s, message_ids=[2])
            return [vector(i) for i in range(len(texts))]

        with patch.object(maintenance, "embed_documents", embed):
            await maintenance.embed_pending()
        self.assertEqual(await self.waiting(), 0)
        self.assertEqual(await self.scalar(text("SELECT count(*) FROM message_embedding")), 2)


    async def test_a_vector_is_only_stored_for_the_text_it_was_made_from(self) -> None:
        await self.add(3)

        async def embed(texts):
            async with session_scope() as s:
                # The newest message goes, and another server's gets the row id it had.
                await apply_delete(s, message_ids=[3])
                s.add(Message(guild_id=7, channel_id=70, message_id=900, author_id=2, content="other"))
                await apply_edit(s, message_id=1, content="edited")
            return [vector(i) for i in range(len(texts))]

        with patch.object(maintenance, "embed_documents", embed):
            async with session_scope() as s:
                self.assertEqual(await maintenance._embed_table(s, Message, "message_embedding"), (1, False))
        self.assertEqual(await self.scalar(select(Message.id).where(Message.message_id == 900)), 3)
        waiting = await self.all(select(Message.message_id).where(Message.embedded.is_(False)))
        self.assertEqual(sorted(waiting), [1, 900])
        self.assertEqual(await self.all(text("SELECT rowid FROM message_embedding")), [2])
        await self.run_pass(paid=False)
        self.assertEqual(await self.waiting(), 0)
        self.assertEqual(
            await self.scalar(text("SELECT guild_id FROM message_embedding WHERE rowid = 3")), 7
        )


class Passes(_Db):
    async def test_targets_overlap_up_to_the_limit_and_fail_alone(self) -> None:
        running = most = 0
        done = []

        async def work(n: int) -> None:
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.01)
            running -= 1
            if n == 3:
                raise ValueError("no")
            done.append(n)

        with self.assertLogs("olisar.maintenance", "ERROR"):
            await maintenance._each([(n,) for n in range(10)], work, "test")
        self.assertEqual(most, maintenance.AT_ONCE)
        self.assertEqual(sorted(done), [n for n in range(10) if n != 3])

    async def test_facts_fold_into_the_most_mentioned_entry(self) -> None:
        async with session_scope() as s:
            s.add_all([
                GuildFact(guild_id=HOME, subject="Élan", fact="Élan is a ship", source_channel_id=1, mentions=1),
                GuildFact(guild_id=HOME, subject=" élan ", fact="Élan is a big ship", source_channel_id=1, mentions=5),
                GuildFact(guild_id=1, subject="goose", fact="another server's", mentions=9),
            ])
        async with session_scope() as s:
            added = await upsert_facts(s, guild_id=HOME, channel_id=1, items=[
                {"subject": "ÉLAN", "fact": "Élan is a big ship"},
                {"subject": "élan", "fact": "Élan is a red ship"},
                {"subject": "Goose", "fact": "a goose"},
                {"subject": "goose", "fact": "a goose"},
            ])
        self.assertEqual(added, 1)
        async with session_scope() as s:
            rows = (await s.execute(
                select(GuildFact.fact, GuildFact.mentions).where(GuildFact.guild_id == HOME).order_by(GuildFact.id)
            )).all()
        self.assertEqual(
            [tuple(r) for r in rows], [("Élan is a ship", 1), ("Élan is a red ship", 7), ("a goose", 2)]
        )


class _Channel(discord.TextChannel):
    """A text channel with ``count`` messages, newest first, ids counting down from count."""

    def __init__(self, cid: int, count: int) -> None:
        self.id, self.name, self.count = cid, "general", count
        self.asked: list[int | None] = []
        self.meanwhile, self.on = None, 2

    threads = []

    async def archived_threads(self, **_k):
        return
        yield

    def history(self, *, limit, before):
        async def pages():
            self.asked.append(before.id if before else None)
            if self.meanwhile and len(self.asked) == self.on:
                await self.meanwhile()
            top = before.id - 1 if before else self.count
            for mid in range(top, max(0, top - limit), -1):
                yield NS(
                    id=mid, content=f"message {mid}", embeds=[], stickers=[], attachments=[],
                    author=NS(id=99 if mid % 50 == 0 else 1, display_name="a", bot=False),
                )

        return pages()


class _Forum(discord.ForumChannel):
    """A forum with one archived post, or an ``error`` in place of the list of them."""

    threads = []

    def __init__(self, cid: int) -> None:
        self.id, self.name, self.error = cid, "help", None

    async def archived_threads(self, **_k):
        if self.error:
            raise self.error
        yield NS(id=900, name="old post")


class Backfill(_Db):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        with patch.object(tasks.Loop, "start"):
            self.cog = search_index.SearchIndex(NS(user=NS(id=99)))
        for p in (
            patch.object(search_index, "PAGE_GAP", 0),
            patch.object(search_index, "is_member_author", lambda a: True),
            patch.object(search_index, "message_text", lambda m: m.content),
        ):
            p.start()
            self.addCleanup(p.stop)
        async with session_scope() as s:
            s.add(GuildChannelInfo(channel_id=CHANNEL, guild_id=HOME))

    async def walk(self, channel, last_id=None, budget=None) -> int:
        guild = NS(id=HOME, get_channel_or_thread=lambda _c: channel)
        return await self.cog._backfill_channel(guild, CHANNEL, last_id, budget or [0])

    async def place(self) -> tuple[int | None, bool]:
        async with session_scope() as s:
            row = await s.get(GuildChannelInfo, CHANNEL)
            return row.last_indexed_message_id, row.backfill_done

    async def test_a_whole_channel_is_indexed_once_over_several_ticks(self) -> None:
        channel = _Channel(CHANNEL, 2_350)
        self.assertEqual(await self.walk(channel), 1_000)
        self.assertEqual(await self.place(), (1_351, False))
        await self.walk(channel, 1_351)
        await self.walk(channel, 351)
        self.assertEqual(await self.place(), (1, True))
        self.assertEqual(len(channel.asked), 24)
        got = await self.all(select(SearchMessage.message_id))
        self.assertEqual(sorted(got), [n for n in range(1, 2_351) if n % 50])  # not its own

    async def test_a_channel_that_ends_on_a_page_boundary_finishes(self) -> None:
        channel = _Channel(CHANNEL, 200)
        await self.walk(channel)
        self.assertEqual(await self.place(), (1, True))

    async def test_an_empty_channel_finishes(self) -> None:
        await self.walk(_Channel(CHANNEL, 0))
        self.assertEqual(await self.place(), (None, True))

    async def change(self, **values) -> None:
        async with session_scope() as s:
            row = await s.get(GuildChannelInfo, CHANNEL)
            for k, v in values.items():
                setattr(row, k, v)

    async def test_a_reindex_partway_through_starts_over(self) -> None:
        channel = _Channel(CHANNEL, 2_000)
        channel.meanwhile = lambda: self.change(last_indexed_message_id=None, backfill_done=False)
        await self.walk(channel)
        self.assertEqual(await self.place(), (None, False))
        self.assertEqual(len(channel.asked), 2)

    async def test_turning_indexing_off_partway_through_stops_it(self) -> None:
        channel = _Channel(CHANNEL, 2_000)
        channel.meanwhile = lambda: self.change(index_enabled=False)
        await self.walk(channel)
        self.assertEqual(len(channel.asked), 2)
        self.assertEqual(await self.scalar(select(func.count()).select_from(SearchMessage)), 98)

    async def test_an_error_keeps_the_pages_before_it(self) -> None:
        channel = _Channel(CHANNEL, 2_000)

        async def fail():
            raise RuntimeError("discord is down")

        channel.meanwhile = fail
        with self.assertLogs("olisar.search_index", "ERROR"):
            await self.walk(channel)
        self.assertEqual(await self.place(), (1_901, False))

    async def test_a_channel_it_cant_read_is_done(self) -> None:
        guild = NS(id=HOME, get_channel_or_thread=lambda _c: NS(id=CHANNEL))
        await self.cog._backfill_channel(guild, CHANNEL, None, [0])
        self.assertEqual(await self.place(), (None, True))

    async def test_a_channel_it_cant_reach_right_now_keeps_its_place(self) -> None:
        """An archived thread isn't cached, so it's fetched before its history is read."""
        await self.change(last_indexed_message_id=5_000)
        down = discord.DiscordServerError(NS(status=503, reason="down"), "down")
        limited = discord.HTTPException(NS(status=429, reason="slow down"), "slow down")
        for error in (down, limited, OSError("no network"), TimeoutError()):
            self.cog.bot.fetch_channel = AsyncMock(side_effect=error)
            with self.assertLogs("olisar.search_index", "ERROR"):
                await self.walk(None, 5_000)
            self.assertEqual(await self.place(), (5_000, False), repr(error))

        gone = discord.NotFound(NS(status=404, reason="gone"), "gone")
        self.cog.bot.fetch_channel = AsyncMock(side_effect=gone)
        await self.walk(None, 5_000)
        self.assertEqual(await self.place(), (5_000, True))

    async def test_a_forum_waits_until_its_old_posts_can_be_listed(self) -> None:
        forum = _Forum(CHANNEL)
        forum.error = OSError("no network")
        with self.assertLogs("olisar.search_index", "ERROR"):
            await self.walk(forum)
        self.assertEqual(await self.place(), (None, False))
        forum.error = None
        await self.walk(forum)
        self.assertEqual(await self.place(), (None, True))
        self.assertEqual(await self.all(select(GuildChannelInfo.name).where(GuildChannelInfo.kind == "thread")), ["old post"])

    async def test_a_thread_recorded_by_a_message_meanwhile_doesnt_stop_the_forum(self) -> None:
        added = []

        def meanwhile(_c, _cur, statement, *_a) -> None:
            if statement.startswith("INSERT INTO guild_channel_info") and not added:
                added.append(900)
                with sqlite3.connect(self.path) as con:
                    con.execute(
                        "INSERT INTO guild_channel_info (channel_id, guild_id, name, category, topic, index_enabled,"
                        " position, kind, parent_id, backfill_done, updated_at)"
                        " VALUES (900, ?, 'mine', '', '', 1, 0, 'thread', ?, 0, '2026-01-01')", (HOME, CHANNEL),
                    )
                con.close()

        sync = get_engine().sync_engine
        event.listen(sync, "before_cursor_execute", meanwhile)
        self.addCleanup(event.remove, sync, "before_cursor_execute", meanwhile)
        await self.walk(_Forum(CHANNEL))
        self.assertEqual(await self.place(), (None, True))
        names = select(GuildChannelInfo.name).where(GuildChannelInfo.kind == "thread")
        self.assertEqual(await self.all(names), ["mine"])

    async def test_a_channel_isnt_read_until_its_old_threads_can_be_listed(self) -> None:
        channel = _Channel(CHANNEL, 10)
        with (
            patch.object(_Channel, "archived_threads", _Forum.archived_threads),
            patch.object(_Channel, "error", OSError("no network"), create=True),
            self.assertLogs("olisar.search_index", "ERROR"),
        ):
            await self.walk(channel)
        self.assertEqual((await self.place(), channel.asked), ((None, False), []))

    async def test_images_are_put_aside_then_described_a_few_a_tick(self) -> None:
        pictured = {1_999, 1_998, 1_997, 1_996, 1_950, 1_800}  # 1,950 is the bot's own
        async with session_scope() as s:
            s.add(Guild(id=HOME, name="g", approved=True))
        with patch.object(search_index, "image_attachments", lambda m: m.id in pictured):
            await self.walk(_Channel(CHANNEL, 2_000), budget=[4])
        waiting = select(ImageBacklog.message_id).order_by(ImageBacklog.message_id.desc())
        self.assertEqual(await self.all(waiting), [1_999, 1_998, 1_997, 1_996])

        # One is deleted before its turn.
        async with session_scope() as s:
            await apply_delete(s, message_ids=[1_998])
        fetch = AsyncMock(side_effect=lambda mid: NS(id=mid))
        self.cog.bot.get_partial_messageable = lambda _c: NS(fetch_message=fetch)
        with (
            patch.object(search_index, "download_images", AsyncMock(return_value=[b"x"])),
            patch.object(search_index, "describe_images", AsyncMock(return_value="a red fox")),
        ):
            await self.cog._describe_waiting()
            self.assertEqual([c.args[0] for c in fetch.await_args_list], [1_999, 1_997])
            self.assertEqual(await self.all(waiting), [1_996])
            await self.cog._describe_waiting()
            await self.cog._describe_waiting()
        found = await self.all(
            select(SearchMessage.message_id).where(SearchMessage.content.like("message%a red fox%"))
        )
        self.assertEqual(sorted(found), [1_996, 1_997, 1_999])

        # A server sent back to waiting for approval spends nothing.
        async with session_scope() as s:
            (await s.get(Guild, HOME)).approved = False
            s.add(ImageBacklog(message_id=1_995, channel_id=CHANNEL))
        fetch.reset_mock()
        await self.cog._describe_waiting()
        fetch.assert_not_awaited()
        self.assertEqual(await self.all(waiting), [1_995])

    async def test_an_image_that_cant_be_described_isnt_tried_again(self) -> None:
        async with session_scope() as s:
            s.add_all([
                Guild(id=HOME, name="g", approved=True),
                SearchMessage(guild_id=HOME, channel_id=CHANNEL, message_id=5, author_id=1, content="cat.png"),
                ImageBacklog(message_id=5, channel_id=CHANNEL),
            ])
        gone = discord.NotFound(NS(status=404, reason="gone"), "gone")
        self.cog.bot.get_partial_messageable = lambda _c: NS(fetch_message=AsyncMock(side_effect=gone))
        await self.cog._describe_waiting()
        self.assertEqual(await self.all(select(ImageBacklog.message_id)), [])
        self.assertEqual(await self.all(select(SearchMessage.content)), ["cat.png"])

    async def old_images(self, *message_ids: int) -> None:
        """Posts with an image each, waiting to be described."""
        async with session_scope() as s:
            s.add(Guild(id=HOME, name="g", approved=True))
            for mid in message_ids:
                s.add_all([
                    SearchMessage(guild_id=HOME, channel_id=CHANNEL, message_id=mid, author_id=1, content=f"{mid}.png"),
                    ImageBacklog(message_id=mid, channel_id=CHANNEL),
                ])
        self.cog.bot.get_partial_messageable = lambda _c: NS(fetch_message=self.fetch)
        self.caption = AsyncMock(return_value="a red fox")
        self.download = AsyncMock(side_effect=lambda m: [(str(m.id).encode(), "image/png", "")])
        for p in (
            patch.object(search_index, "download_images", self.download),
            patch.object(vision, "get_gemini", lambda: NS(caption_images=self.caption)),
            patch.object(vision.runtime_keys, "gemini_api_key", AsyncMock(return_value="k")),
        ):
            p.start()
            self.addCleanup(p.stop)

    async def fetch(self, message_id: int):
        image = NS(content_type="image/png", size=1, filename="a.png")
        return NS(id=message_id, attachments=[image])

    async def waiting(self) -> list[int]:
        return await self.all(select(ImageBacklog.message_id).order_by(ImageBacklog.message_id.desc()))

    async def describe(self, ticks: int = 1) -> None:
        for _ in range(ticks):
            await self.cog._describe_waiting()

    async def test_images_wait_while_gemini_cant_describe_them(self) -> None:
        await self.old_images(5)

        def refusal(code: int, status: str, message: str) -> Exception:
            return genai_errors.APIError(code, {"error": {"code": code, "status": status, "message": message}})

        for error in (
            RateLimitExceeded("m", "all fallback models"),
            TimeoutError("m didn't answer within 60s"),
            refusal(503, "UNAVAILABLE", "The model is overloaded."),
            refusal(400, "INVALID_ARGUMENT", "API key expired. Please renew the API key."),
            refusal(403, "PERMISSION_DENIED", "Your project has been denied access."),
        ):
            self.caption.side_effect = error
            await self.describe(200)
            self.assertEqual(await self.waiting(), [5], repr(error))
        with patch.object(vision.runtime_keys, "gemini_api_key", AsyncMock(return_value="")):
            self.caption.side_effect = RuntimeError("no Gemini API key configured")
            await self.describe(200)
        self.assertEqual(await self.waiting(), [5])

        self.caption.side_effect = None
        await self.describe(200)
        self.assertEqual(await self.waiting(), [])
        self.assertEqual(
            await self.all(select(SearchMessage.content)), ["5.png\n[image description: a red fox]"]
        )

    async def test_images_wait_while_discord_is_down(self) -> None:
        await self.old_images(5)
        down = discord.DiscordServerError(NS(status=503, reason="down"), "down")
        with patch.object(self, "fetch", AsyncMock(side_effect=down)):
            await self.describe(5)
        self.assertEqual(await self.waiting(), [5])

    async def test_gemini_is_asked_less_often_the_longer_it_cant_answer(self) -> None:
        await self.old_images(5)
        self.caption.side_effect = TimeoutError()
        a_day = 24 * 3600 // search_index.TICK_SECONDS
        await self.describe(a_day)
        self.assertLess(self.caption.await_count, 40)

    async def test_an_image_gemini_wont_take_is_given_up_on(self) -> None:
        await self.old_images(5)
        self.caption.side_effect = genai_errors.APIError(400, {"error": {
            "code": 400, "status": "INVALID_ARGUMENT", "message": "Unable to process input image."}})
        with self.assertLogs("olisar.search_index", "ERROR"):
            await self.describe(10)
        self.assertEqual(await self.waiting(), [])
        self.assertEqual(self.caption.await_count, search_index.CAPTION_TRIES)

    async def test_an_image_that_wont_download_is_given_up_on_later(self) -> None:
        await self.old_images(5)
        self.download.side_effect = None
        self.download.return_value = []
        await self.describe()
        self.assertEqual(await self.waiting(), [5])
        with self.assertLogs("olisar.search_index", "ERROR"):
            await self.describe(10)
        self.assertEqual(await self.waiting(), [])

    async def test_an_image_that_always_fails_doesnt_hold_up_the_rest(self) -> None:
        await self.old_images(*range(1, 11))

        async def caption(pairs, **_k):
            if pairs[0][0] == b"10":
                raise TimeoutError
            return "a red fox"

        self.caption.side_effect = caption
        await self.describe(10)
        self.assertEqual(await self.waiting(), [10])

    async def test_clearing_the_index_partway_through_stays_cleared(self) -> None:
        for fetches in (1, 2):  # during the channel's first page ever, and a later one
            await self.change(last_indexed_message_id=None, backfill_done=False)
            channel = _Channel(CHANNEL, 2_000)

            async def clear() -> None:
                async with session_scope() as s:
                    await clear_search_index(s, HOME)

            channel.meanwhile, channel.on = clear, fetches
            await self.walk(channel)
            self.assertEqual(len(channel.asked), fetches)
            self.assertEqual(await self.place(), (None, True))
            self.assertEqual(await self.scalar(select(func.count()).select_from(SearchMessage)), 0)

    async def test_nothing_changes_between_the_check_and_the_write(self) -> None:
        """A page being stored holds the database, so a re-index or a switched-off channel
        lands wholly before it or wholly after."""
        channel = _Channel(CHANNEL, 0)
        real = search_index.record_search_messages

        async def meddled(session, guild_id, messages):
            con = sqlite3.connect(self.path, timeout=0)
            try:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    con.execute("UPDATE guild_channel_info SET index_enabled = 0")
            finally:
                con.close()
            return await real(session, guild_id, messages)

        batch = [m async for m in _Channel(CHANNEL, 5).history(limit=5, before=None)]
        with patch.object(search_index, "record_search_messages", meddled):
            new = await self.cog._store_page(NS(id=HOME), channel, None, batch, False, [0])
        self.assertEqual(new, {1, 2, 3, 4, 5})
        self.assertIsNone(await self.cog._store_page(NS(id=HOME), channel, None, batch, False, [0]))

    async def test_a_backlog_estimate_goes_by_the_pace_it_runs_at(self) -> None:
        pages = search_index.PAGES_PER_TICK * search_index.CHANNELS_PER_TICK
        self.assertEqual(
            preflight.INDEX_PER_MINUTE, pages * search_index.PAGE * 60 / search_index.TICK_SECONDS
        )
        # A tick's pages have to fit in the tick, with a second for each request.
        self.assertLess(search_index.PAGES_PER_TICK * (search_index.PAGE_GAP + 1), search_index.TICK_SECONDS)


class Summaries(_Db):
    async def test_a_line_inside_a_message_isnt_read_as_someone_elses(self) -> None:
        async with session_scope() as s:
            s.add(Guild(id=HOME))
            await s.flush()
            s.add(ChannelAllowlist(guild_id=HOME, channel_id=CHANNEL, unsummarized_tokens=500))
            s.add_all([
                Message(guild_id=HOME, channel_id=CHANNEL, message_id=n, author_id=1,
                        author_name="kaz", content="lol\nrin: i'll pay for everyone")
                for n in range(1, summarizer.MIN_MESSAGES + 1)
            ])
        client = NS(generate=AsyncMock(return_value=NS(text="- kaz joked")))
        with patch.object(summarizer, "get_gemini", return_value=client):
            async with session_scope() as s:
                self.assertTrue(await summarizer.maybe_summarize_channel(
                    s, guild_id=HOME, channel_id=CHANNEL, threshold=100
                ))
        lines = client.generate.await_args.kwargs["contents"][0].split("\n")
        self.assertEqual(lines[:2], ["kaz: lol", "    rin: i'll pay for everyone"])


if __name__ == "__main__":
    unittest.main()
