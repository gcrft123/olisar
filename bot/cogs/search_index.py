"""Search backfill worker — fills the server-wide search index with history.

Live ingestion (the conversation cog) captures new messages going forward; this
worker walks each channel's *past* into ``search_message`` so ``search_messages``
can reach things posted before Olisar was watching (and in channels set to
``off``, per the admin's all-channel opt-in).

Resumable and bounded per tick: it pages older history per channel, tracking the
oldest id reached in ``GuildChannelInfo.last_indexed_message_id`` and stopping a
channel once history is exhausted (``backfill_done``). FTS indexes each row on
insert via triggers, so no embeddings and no rate-limit wall — only Discord's own
history rate limits, which discord.py handles. Channels Olisar can't read are
marked done and skipped.
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter

import aiohttp
import discord
from discord.ext import commands, tasks
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert

from bot.content import download_images, image_attachments, message_text
from olisar.context import name_map
from olisar.db.engine import session_scope
from olisar.db.models import Guild, GuildChannelInfo, ImageBacklog, Message, SearchMessage
from olisar.gemini.vision import cant_describe_now, describe_images
from olisar.memory.media import store_image_description
from olisar.memory.purge import purge_search_rows
from olisar.memory.writer import (
    Indexable,
    dm_index_backlog,
    record_search_messages,
    roster_threads,
)
from olisar.peers import is_member_author

log = logging.getLogger("olisar.search_index")

# Each tick walks CHANNELS_PER_TICK channels at once, PAGES_PER_TICK pages back in each:
#   pages/min = PAGES_PER_TICK * CHANNELS_PER_TICK * (60 / TICK_SECONDS) = 60
# olisar/replay/preflight.py estimates how long a backfill has left from the same numbers.
TICK_SECONDS = 40
PAGE = 100              # messages per history request (max Discord allows; keeps calls efficient)
PAGES_PER_TICK = 10     # history pages per channel per tick
CHANNELS_PER_TICK = 4   # channels advanced per tick
# Seconds between one channel's history requests. Discord limits those per channel, and
# discord.py makes everything else that reads the channel wait once they're used up.
PAGE_GAP = 1.5
CAPTIONS_PER_TICK = 2   # historical images described per tick: 3 a minute while there are images left
# Posts with images put aside for describing (ImageBacklog) per tick. Describing them is far
# slower than reading history, so it goes on after a server's text is all searchable.
IMAGES_PER_TICK = 20
CAPTION_TRIES = 3       # times an image that fails by itself is tried before it's given up on
# While Gemini or Discord can't be used, the ticks skipped between tries double up to an hour.
CAPTION_TICKS_OFF = 3600 // TICK_SECONDS
ARCHIVE_LIMIT = 100     # archived threads/posts discovered per parent channel
LEFTOVERS_PER_TICK = 20 # possible leftover threads looked up per tick (_clear_leftover_threads)
DM_INDEX_PER_TICK = 2_000 # DM messages copied from the message table into the index per tick


def _out_of_reach(exc: Exception) -> bool:
    """Whether Discord couldn't be reached or couldn't answer, which says nothing about what
    was asked for: no network, a timeout, a 5xx or a rate limit."""
    if isinstance(exc, discord.HTTPException):
        return exc.status == 429 or exc.status >= 500
    return isinstance(exc, (OSError, aiohttp.ClientError))


class SearchIndex(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._caption_failures: Counter[int] = Counter()  # by message, for CAPTION_TRIES
        self._caption_failed = 0  # the last message that failed: it goes to the back of the line
        self._caption_ticks_off = self._caption_next_off = 0
        self._off: set[int] = set()  # the not-indexed channels leftovers were looked for under
        self._leftovers: dict[int, int] = {}  # channel id -> server id, still to look up
        self.tick.start()

    def cog_unload(self) -> None:
        self.tick.cancel()

    async def _finish(self, channel_id: int) -> None:
        """Mark a channel done without reading it: it's gone, unreadable, or holds no
        messages of its own."""
        async with session_scope() as session:
            row = await session.get(GuildChannelInfo, channel_id)
            if row is not None:
                row.backfill_done = True

    async def _describe_waiting(self) -> None:
        """Describe a few of the historical images the backfill came across and add the
        descriptions to their messages' searchable text (best-effort). The post is fetched
        again: its image links expire, and it may have been deleted since. A post stays in
        the backlog until its images are described, or can't ever be."""
        if self._caption_ticks_off:
            self._caption_ticks_off -= 1
            return
        try:
            async with session_scope() as session:
                if await session.scalar(select(ImageBacklog.message_id).limit(1)) is None:
                    return
                # Deleted, or their author asked to be forgotten.
                await session.execute(
                    delete(ImageBacklog).where(
                        ~select(SearchMessage.id)
                        .where(SearchMessage.message_id == ImageBacklog.message_id)
                        .exists()
                    )
                )
                # A server that's no longer approved keeps its place but spends nothing.
                waiting = (
                    await session.execute(
                        select(ImageBacklog.channel_id, ImageBacklog.message_id)
                        .join(SearchMessage, SearchMessage.message_id == ImageBacklog.message_id)
                        .join(Guild, Guild.id == SearchMessage.guild_id)
                        .where(Guild.approved.is_(True))
                        # Newest first, going on from the last failure and then round again.
                        .order_by(
                            ImageBacklog.message_id >= self._caption_failed,
                            ImageBacklog.message_id.desc(),
                        )
                        .limit(CAPTIONS_PER_TICK * 2)
                    )
                ).all()
        except Exception:
            log.exception("couldn't read which images are still to describe")
            return
        described = 0
        for channel_id, message_id in waiting:
            caption = ""
            try:
                message = await self.bot.get_partial_messageable(channel_id).fetch_message(message_id)
                images = await download_images(message)
                if not images and image_attachments(message):
                    raise RuntimeError("none of its images could be read")
                caption = await describe_images(images, raises=True)
                self._caption_next_off = 0
            except (discord.NotFound, discord.Forbidden):
                pass
            except Exception as exc:
                self._caption_failed = message_id
                if _out_of_reach(exc) or await cant_describe_now(exc):
                    log.warning("older images are waiting to be described: %r", exc)
                    self._caption_ticks_off = self._caption_next_off
                    self._caption_next_off = min(self._caption_next_off * 2 + 1, CAPTION_TICKS_OFF)
                    return
                self._caption_failures[message_id] += 1
                if self._caption_failures[message_id] < CAPTION_TRIES:
                    log.warning("couldn't describe the images in message %s yet: %r", message_id, exc)
                    continue
                log.exception("couldn't describe the images in message %s", message_id)
            self._caption_failures.pop(message_id, None)
            async with session_scope() as session:
                await store_image_description(session, message_id=message_id, caption=caption)
                await session.execute(
                    delete(ImageBacklog).where(ImageBacklog.message_id == message_id)
                )
            described += bool(caption)
            if described >= CAPTIONS_PER_TICK:
                return

    async def _resolve(
        self, guild: discord.Guild, channel_id: int
    ) -> discord.abc.GuildChannel | discord.Thread | None:
        """A channel or thread by id, fetching from the API for uncached (e.g.
        archived) threads. None if it's gone or unreadable. Raises when Discord can't be
        reached, since the channel may well be there."""
        ch = guild.get_channel_or_thread(channel_id)
        if ch is not None:
            return ch
        try:
            return await self.bot.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden):
            return None
        except Exception as exc:
            if _out_of_reach(exc):
                raise
            log.exception("couldn't resolve channel %s", channel_id)
            return None

    async def _discover_threads(self, guild: discord.Guild, parent) -> None:
        """Roster a parent's threads (active + recent archived) so the backfill
        reaches them. New rows only — existing thread rows keep their progress. Raises when
        Discord can't be reached: the parent has to stay pending, because its threads are
        looked for only once."""
        threads = list(getattr(parent, "threads", []) or [])
        try:
            async for t in parent.archived_threads(limit=ARCHIVE_LIMIT):
                threads.append(t)
        except discord.Forbidden:
            pass
        except Exception as exc:
            if _out_of_reach(exc):
                raise
            log.exception("couldn't list archived threads for %s", parent.id)
        if not threads:
            return
        async with session_scope() as session:
            added = await roster_threads(
                session, guild.id, parent.id, getattr(parent, "name", ""), [(t.id, t.name) for t in threads]
            )
        if added:
            log.info("rostered %d threads under #%s", added, getattr(parent, "name", parent.id))

    async def _clear_leftover_threads(self) -> None:
        """Delete what's indexed from threads whose channel isn't. A thread first met through
        a message used to go unrecorded, so it was indexed whatever its channel's setting, and
        stayed when that was turned off. Discord has to say which channel each one is under.
        They're looked for once per run for each channel that's not indexed."""
        try:
            is_off = (GuildChannelInfo.kind != "thread") & GuildChannelInfo.index_enabled.is_(False)
            async with session_scope() as session:
                off = {
                    channel_id: guild_id
                    for channel_id, guild_id in await session.execute(
                        select(GuildChannelInfo.channel_id, GuildChannelInfo.guild_id).where(
                            is_off, GuildChannelInfo.guild_id.in_([g.id for g in self.bot.guilds])
                        )
                    )
                }
                for guild_id in {off[channel_id] for channel_id in off.keys() - self._off}:
                    indexed = select(SearchMessage.channel_id).where(SearchMessage.guild_id == guild_id)
                    # A leftover thread may have been recorded since, by a new message in it.
                    fine = select(GuildChannelInfo.channel_id).where(
                        GuildChannelInfo.guild_id == guild_id,
                        func.coalesce(GuildChannelInfo.parent_id, 0).not_in(
                            select(GuildChannelInfo.channel_id).where(is_off)
                        ),
                    )
                    for channel_id in set(await session.scalars(indexed.distinct())) - set(
                        await session.scalars(fine)
                    ):
                        self._leftovers[channel_id] = guild_id
                self._off = set(off)
            for channel_id, guild_id in list(self._leftovers.items())[:LEFTOVERS_PER_TICK]:
                guild = self.bot.get_guild(guild_id)
                thread = await self._resolve(guild, channel_id) if guild else None
                if isinstance(thread, discord.Thread) and thread.parent_id:
                    async with session_scope() as session:
                        if await session.scalar(
                            select(GuildChannelInfo.channel_id).where(
                                is_off, GuildChannelInfo.channel_id == thread.parent_id
                            )
                        ):
                            gone = await purge_search_rows(
                                session,
                                SearchMessage.guild_id == guild_id,
                                SearchMessage.channel_id == channel_id,
                            )
                            log.info("search-index: removed %d message(s) from a not-indexed channel's thread", gone)
                        await roster_threads(
                            session, guild_id, thread.parent_id, getattr(thread.parent, "name", ""),
                            [(thread.id, thread.name)],
                        )
                del self._leftovers[channel_id]
        except Exception:
            log.exception("couldn't clear out threads that aren't meant to be indexed")

    async def _backfill_channel(
        self, guild: discord.Guild, channel_id: int, last_id: int | None, budget: list[int]
    ) -> int:
        """Index the next pages of a channel's history. ``budget`` is how many more posts with
        images this tick may put aside for describing."""
        cursor = last_id
        total = 0
        added = 0  # exact number of messages indexed this pass (new rows written)
        done = False
        try:
            channel = await self._resolve(guild, channel_id)
            # Forums hold no messages of their own — roster their posts (threads) instead.
            if isinstance(channel, discord.ForumChannel):
                await self._discover_threads(guild, channel)
            if not isinstance(channel, (discord.TextChannel, discord.Thread)):
                await self._finish(channel_id)
                return 0
            # Discover a text channel's threads once, at the start of its backfill.
            if isinstance(channel, discord.TextChannel) and last_id is None:
                await self._discover_threads(guild, channel)

            for n in range(PAGES_PER_TICK):
                if n:
                    await asyncio.sleep(PAGE_GAP)
                before = discord.Object(id=cursor) if cursor else None
                batch = [m async for m in channel.history(limit=PAGE, before=before)]
                done = len(batch) < PAGE  # reached the start of the channel
                new = await self._store_page(guild, channel, cursor, batch, done, budget)
                if new is None:
                    return total
                cursor = min((m.id for m in batch), default=cursor)
                added += len(new)
                total += len(batch)
                if done:
                    break
            await self._log_progress(channel_id, channel.name, added, done=done)
        except discord.Forbidden:  # unreadable
            try:
                await self._finish(channel_id)
            except Exception:
                log.exception("couldn't mark channel %s done", channel_id)
        except Exception:
            log.exception("search backfill failed for channel %s", channel_id)
        return total

    async def _store_page(
        self,
        guild: discord.Guild,
        channel,
        cursor: int | None,
        batch: list,
        done: bool,
        budget: list[int],
    ) -> set[int] | None:
        """Index a page and move the channel's place in its history past it, in one
        transaction. Returns the ids added, or None, having done nothing, if the channel's
        place was changed while the page was being fetched: indexing was turned off, the
        index was cleared (which marks the channel done), or a re-index sent it back to the
        start."""
        # Over the whole page (incl. our own messages) so paging always progresses.
        oldest = min((m.id for m in batch), default=cursor)
        async with session_scope() as session:
            # First, because a write is what locks the database: nothing the page is checked
            # against can change between here and the commit.
            moved = await session.execute(
                update(GuildChannelInfo)
                .where(
                    GuildChannelInfo.channel_id == channel.id,
                    GuildChannelInfo.index_enabled.is_(True),
                    GuildChannelInfo.backfill_done.is_(False),
                    GuildChannelInfo.last_indexed_message_id.is_not_distinct_from(cursor),
                )
                .values(last_indexed_message_id=oldest, backfill_done=done)
                .execution_options(synchronize_session=False)
            )
            if not moved.rowcount:
                return None
            new = await record_search_messages(
                session,
                guild.id,
                [
                    Indexable(
                        channel.id, channel.name, m.id, m.author.id, m.author.display_name,
                        message_text(m),
                    )
                    for m in batch
                    # never index our own messages
                    if not (self.bot.user and m.author.id == self.bot.user.id)
                ],
            )
            pictured = [
                m.id
                for m in batch
                if m.id in new and is_member_author(m.author) and image_attachments(m)
            ][: budget[0]]
            if pictured:
                budget[0] -= len(pictured)
                await session.execute(
                    insert(ImageBacklog).on_conflict_do_nothing(),
                    [{"message_id": mid, "channel_id": channel.id} for mid in pictured],
                )
        return new

    async def _log_progress(self, channel_id: int, name: str, added: int, *, done: bool) -> None:
        """Log the exact indexed count for a channel: how many were added this pass and
        the running total now in the index (which the Knowledge page also shows)."""
        async with session_scope() as session:
            indexed = await session.scalar(
                select(func.count()).select_from(SearchMessage).where(
                    SearchMessage.channel_id == channel_id
                )
            ) or 0
        if done:
            log.info("search-index: #%s done — %d message(s) indexed", name, indexed)
        elif added:
            log.info("search-index: #%s +%d this pass — %d indexed so far", name, added, indexed)

    async def _backfill_dm_index(self) -> None:
        """Index DM conversations into the search corpus from the message table (guild 0).
        Discord can't page DM history, but every DM is already stored in ``message``, so
        the DM index is built from there — oldest-first, bounded per tick. The backlog
        query leaves out what record_search_messages would skip, so a page of messages
        it will never index can't hold back the ones after it."""
        try:
            async with session_scope() as session:
                todo = (
                    await session.execute(
                        dm_index_backlog()
                        .with_only_columns(
                            Message.channel_id, Message.message_id, Message.author_id, Message.content
                        )
                        .order_by(Message.created_at.asc())
                        .limit(DM_INDEX_PER_TICK)
                    )
                ).all()
                if not todo:
                    return
                names = await name_map(session, {m.author_id for m in todo})
                added = await record_search_messages(
                    session,
                    0,
                    [
                        Indexable(
                            m.channel_id, "Direct messages", m.message_id, m.author_id,
                            names.get(m.author_id, str(m.author_id)), m.content,
                        )
                        for m in todo
                    ],
                )
            if added:
                log.info("search-index: DMs +%d this pass", len(added))
        except Exception:
            log.exception("DM search backfill failed")

    @tasks.loop(seconds=TICK_SECONDS)
    async def tick(self) -> None:
        await self._clear_leftover_threads()
        # Scan pending channels across every guild the bot is in (capped per tick), and only
        # those the operator has approved: reading a waiting server's history and describing
        # its images spends the operator's Gemini quota on a server they haven't let in. A
        # server the bot hasn't recorded yet isn't approved either. Both are filtered in the
        # query, so channels the loop would skip can't fill the cap and stall everyone else's.
        present = [g.id for g in self.bot.guilds]
        try:
            async with session_scope() as session:
                pending = (
                    await session.scalars(
                        select(GuildChannelInfo)
                        .where(
                            GuildChannelInfo.guild_id.in_(present),
                            GuildChannelInfo.guild_id.in_(
                                select(Guild.id).where(Guild.approved.is_(True))
                            ),
                            GuildChannelInfo.backfill_done.is_(False),
                            GuildChannelInfo.index_enabled.is_(True),  # never walk "not indexed" channels
                        )
                        # Any of them, so a few that can't be read don't hold up the rest.
                        .order_by(func.random())
                        .limit(CHANNELS_PER_TICK)
                    )
                ).all()
                targets = [(p.guild_id, p.channel_id, p.last_indexed_message_id) for p in pending]
        except Exception:
            log.exception("search backfill scan failed")
            return
        budget = [IMAGES_PER_TICK]  # shared across channels this tick
        guilds = [(self.bot.get_guild(guild_id), cid, last_id) for guild_id, cid, last_id in targets]
        await asyncio.gather(
            *(self._backfill_channel(g, cid, last_id, budget) for g, cid, last_id in guilds if g)
        )
        # DMs can't be paged from Discord, but they're already in the message table —
        # copy any not-yet-indexed DM messages (guild 0) into the search index.
        await self._backfill_dm_index()
        try:
            await self._describe_waiting()
        except Exception:  # raised out of here, it would end the loop
            log.exception("describing older images failed")

    @tick.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SearchIndex(bot))
