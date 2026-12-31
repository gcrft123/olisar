"""Background memory maintenance, called on a loop by the memory_worker cog.

Three passes, all off the reply path:
  1. embed_pending  — embed new messages / summaries / user-memory rows
  2. run_summaries  — summarize channels over their token threshold
  3. run_personas   — (re)build personas for users over their message threshold

Each unit of work runs in its own short transaction so one failure can't roll
back the others.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable

from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from olisar.config import settings
from olisar.context import hang, name_map
from olisar.db.engine import session_scope
from olisar.db.models import (
    ChannelAllowlist,
    ChannelMode,
    ChannelSummary,
    GuildConfig,
    Message,
    SearchMessage,
    UserMemory,
    UserProfile,
)
from olisar.gemini.embeddings import BATCH_SIZE, embed_documents
from olisar.gemini.rate_limiter import RateLimitExceeded, get_rate_limiter
from olisar.memory.facts import extract_and_store_facts
from olisar.memory.personas import maybe_build_user_persona
from olisar.memory.purge import active_memory_guild_ids
from olisar.memory.summarizer import maybe_summarize_channel
from olisar.memory.vectors import upsert_embeddings
from olisar.memory.writer import estimate_tokens

log = logging.getLogger("olisar.maintenance")

EMBED_BATCH = BATCH_SIZE
# Batches of one table embedded per tick while the key's per-minute limit has room to spare.
# A billed key does (3,000 texts a minute); a free one (100) gets the one batch.
EMBED_BATCHES_PER_TICK = 10
# Channels or members summarized at the same time. Nearly all of each one is the wait for Gemini.
AT_ONCE = 4
GLOSSARY_MINE_MIN_MESSAGES = 6
GLOSSARY_MINE_BATCH = 200
# Bounds for the operator-triggered (manual) glossary mines, so one console click stays
# a snappy, finite pass rather than churning the whole history at once.
GLOSSARY_MANUAL_MEMORY_CAP = 400   # un-mined conversational messages per "mine from memory"
GLOSSARY_MANUAL_INDEX_CAP = 600    # indexed messages sampled per "deep mine from index"


def _text_of(row) -> str:
    # Message/UserMemory use `content`; ChannelSummary uses `summary`.
    return (getattr(row, "summary", None) or getattr(row, "content", "") or "")


async def _embed_table(session: AsyncSession, model_cls, table: str) -> tuple[int, bool]:
    """Embed one batch of a table's waiting rows. Returns how many were embedded, and whether
    there may be more waiting."""
    rows = (
        await session.scalars(
            select(model_cls)
            .where(model_cls.embedded == False)  # noqa: E712
            .limit(EMBED_BATCH)
        )
    ).all()
    if not rows:
        return 0, False
    sent = {r.id: _text_of(r) for r in rows}
    todo = [row_id for row_id, body in sent.items() if body.strip()]
    vectors = await embed_documents([sent[row_id] for row_id in todo]) if todo else []

    # Rows with nothing to embed are marked too, so they aren't scanned again. Marking comes
    # first because a write is what locks the database, and what's in it has to be read again:
    # while Gemini was answering, a row may have been edited, or deleted and its id given to a
    # new one. A vector is only stored for the text it was made from; the rest wait for the
    # next batch.
    def mark(ids, embedded: bool):
        return (
            update(model_cls)
            .where(model_cls.id.in_(ids))
            .values(embedded=embedded)
            .execution_options(synchronize_session=False)
        )

    await session.execute(mark(list(sent), True))
    body = model_cls.summary if model_cls is ChannelSummary else model_cls.content
    now = {
        row_id: text or ""
        for row_id, text in await session.execute(
            select(model_cls.id, body).where(model_cls.id.in_(list(sent)))
        )
    }
    changed = [row_id for row_id, text in now.items() if text != sent[row_id]]
    if changed:
        await session.execute(mark(changed, False))
    kept = [(row_id, vec) for row_id, vec in zip(todo, vectors) if now.get(row_id) == sent[row_id]]
    await upsert_embeddings(session, table, kept)
    return len(kept), len(rows) == EMBED_BATCH


async def _embed_backlog(model_cls, table: str) -> int:
    """Embed a table's waiting rows, a batch per transaction, until they're done or going on
    would eat into the requests replies need this minute."""
    total = 0
    for _ in range(EMBED_BATCHES_PER_TICK):
        async with session_scope() as session:
            embedded, more = await _embed_table(session, model_cls, table)
        total += embedded
        if not more or get_rate_limiter().spare(settings.gemini_embed_model) < EMBED_BATCH:
            break
    return total


async def embed_pending() -> int:
    """Embed any unembedded messages, summaries, and user-memory rows. Knowledge-base
    passages have a pass of their own (olisar.knowledge.index)."""
    total = 0
    targets = [
        (Message, "message_embedding"),
        (ChannelSummary, "channel_summary_embedding"),
        (UserMemory, "user_memory_embedding"),
    ]
    for model_cls, table in targets:
        try:
            total += await _embed_backlog(model_cls, table)
        except RateLimitExceeded:
            log.info("embedding deferred: embed rate limit reached")
            break
        except Exception:
            log.exception("embedding pass failed for %s", table)
    return total


async def _memory_guilds() -> list[int]:
    """Guilds the background passes cover: every guild the bot is currently in, plus DMs
    (guild 0), which are stored as their own channels. Deduped, DM bucket last — so a bot in
    many servers maintains all of them, not just the home guild."""
    async with session_scope() as session:
        return await active_memory_guild_ids(session)


async def _each(targets: Iterable[tuple], work: Callable[..., Awaitable[None]], what: str) -> None:
    """Run ``work(*target)`` for every target, ``AT_ONCE`` at a time. One that fails is
    logged and leaves the others alone."""
    slots = asyncio.Semaphore(AT_ONCE)

    async def one(target: tuple) -> None:
        async with slots:
            try:
                await work(*target)
            except Exception:
                log.exception("%s failed for %s", what, target)

    await asyncio.gather(*(one(target) for target in targets))


async def _summarize(guild_id: int, channel_id: int, threshold: int) -> None:
    async with session_scope() as session:
        await maybe_summarize_channel(
            session, guild_id=guild_id, channel_id=channel_id, threshold=threshold
        )


async def _build_persona(guild_id: int, user_id: int, threshold: int) -> None:
    async with session_scope() as session:
        await maybe_build_user_persona(
            session, guild_id=guild_id, user_id=user_id, threshold=threshold
        )


async def run_summaries() -> None:
    targets: list[tuple[int, int, int]] = []  # (guild_id, channel_id, threshold)
    for guild_id in await _memory_guilds():
        try:
            async with session_scope() as session:
                config = await session.get(GuildConfig, guild_id)
                threshold = config.summary_token_threshold if config else 4000
                channel_ids = (
                    await session.scalars(
                        select(ChannelAllowlist.channel_id).where(
                            ChannelAllowlist.guild_id == guild_id,
                            ChannelAllowlist.unsummarized_tokens >= threshold,
                        )
                    )
                ).all()
        except Exception:
            log.exception("failed to scan channels for summarization (guild %s)", guild_id)
            continue
        targets.extend((guild_id, channel_id, threshold) for channel_id in channel_ids)
    await _each(targets, _summarize, "summary")


async def run_glossary() -> None:
    """Mine un-mined messages in memory/both channels for durable guild facts once a
    channel has accumulated enough un-mined text. Independent of summarization and on
    a much lower threshold, so the glossary grows actively."""
    guild_ids = await _memory_guilds()
    try:
        async with session_scope() as session:
            thresholds = dict(
                (
                    await session.execute(
                        select(
                            GuildConfig.guild_id, GuildConfig.glossary_mine_token_threshold
                        ).where(GuildConfig.guild_id.in_(guild_ids))
                    )
                ).all()
            )
            # Every memory channel's unmined backlog in one query that reads only unmined
            # rows, rather than a query per channel and DM every tick whether or not
            # anything new was said there.
            backlog = (
                await session.execute(
                    select(
                        ChannelAllowlist.guild_id,
                        ChannelAllowlist.channel_id,
                        func.count(Message.id),
                        func.sum(func.length(Message.content)),
                    )
                    .join(
                        Message,
                        and_(
                            Message.channel_id == ChannelAllowlist.channel_id,
                            Message.fact_mined == False,  # noqa: E712
                            Message.author_is_bot == False,  # noqa: E712
                        ),
                    )
                    .where(
                        ChannelAllowlist.guild_id.in_(guild_ids),
                        ChannelAllowlist.mode.in_([ChannelMode.memory, ChannelMode.both]),
                    )
                    .group_by(ChannelAllowlist.guild_id, ChannelAllowlist.channel_id)
                )
            ).all()
    except Exception:
        log.exception("failed to scan channels for glossary mining")
        return

    targets: list[tuple[int, int, int]] = []  # (guild_id, channel_id, threshold)
    for guild_id, channel_id, count, chars in backlog:
        threshold = thresholds.get(guild_id, 1500)
        # chars // 4 + count bounds estimate_tokens summed over these rows from above (each
        # counts at least one), so this only skips channels the check below would skip too.
        if count >= GLOSSARY_MINE_MIN_MESSAGES and (chars or 0) // 4 + count >= threshold:
            targets.append((guild_id, channel_id, threshold))

    for guild_id, channel_id, threshold in targets:
        try:
            async with session_scope() as session:
                msgs = [
                    m
                    for m in (
                        await session.scalars(
                            select(Message)
                            .where(
                                Message.channel_id == channel_id,
                                Message.fact_mined == False,  # noqa: E712
                                Message.author_is_bot == False,  # noqa: E712
                            )
                            .order_by(Message.created_at.asc())
                            .limit(GLOSSARY_MINE_BATCH)
                        )
                    ).all()
                    if (m.content or "").strip()
                ]
                if len(msgs) < GLOSSARY_MINE_MIN_MESSAGES:
                    continue
                if sum(estimate_tokens(m.content) for m in msgs) < threshold:
                    continue
                names = await name_map(session, {m.author_id for m in msgs})
                transcript = "\n".join(
                    f"{names.get(m.author_id, str(m.author_id))}: {hang(m.content)}" for m in msgs
                )
                await extract_and_store_facts(
                    session, guild_id=guild_id, channel_id=channel_id, transcript=transcript
                )
                for m in msgs:
                    m.fact_mined = True
        except Exception:
            log.exception("glossary mining failed for channel %s", channel_id)


async def mine_glossary_now(guild_id: int) -> dict:
    """Operator-triggered glossary mine over un-mined conversational memory (the
    ``message`` table) for one guild — the same extraction the background worker runs,
    but on demand and threshold-free. Bounded to ``GLOSSARY_MANUAL_MEMORY_CAP`` messages
    per call; returns how many facts were added, how many messages were mined, and how
    many un-mined remain (so the console can invite another pass)."""
    # 1) Read the batch in one short transaction. Only memory/both channels — the same
    #    scope the auto pass respects, so channels set to "don't remember" stay excluded.
    async with session_scope() as session:
        channel_ids = (
            await session.scalars(
                select(ChannelAllowlist.channel_id).where(
                    ChannelAllowlist.guild_id == guild_id,
                    ChannelAllowlist.mode.in_([ChannelMode.memory, ChannelMode.both]),
                )
            )
        ).all()
        if not channel_ids:
            return {"ok": True, "added": 0, "mined": 0, "remaining": 0}
        rows = [
            m
            for m in (
                await session.scalars(
                    select(Message)
                    .where(
                        Message.channel_id.in_(channel_ids),
                        Message.fact_mined == False,  # noqa: E712
                        Message.author_is_bot == False,  # noqa: E712
                    )
                    .order_by(Message.created_at.asc())
                    .limit(GLOSSARY_MANUAL_MEMORY_CAP)
                )
            ).all()
            if (m.content or "").strip()
        ]
        if not rows:
            return {"ok": True, "added": 0, "mined": 0, "remaining": 0}
        names = await name_map(session, {m.author_id for m in rows})
        items = [(m.id, m.author_id, m.content, m.channel_id) for m in rows]

    # 2) Mine in batches, each its own short transaction (model call + writes) — mirrors
    #    the per-channel auto pass so no write lock is held across many network calls.
    added_total = mined_total = 0
    for channel_id, batch in _channel_batches(items, lambda it: it[3]):
        transcript = "\n".join(
            f"{names.get(aid, str(aid))}: {hang(content)}" for (_id, aid, content, _ch) in batch
        )
        async with session_scope() as session:
            added_total += await extract_and_store_facts(
                session, guild_id=guild_id, channel_id=channel_id, transcript=transcript
            )
            await session.execute(
                update(Message)
                .where(Message.id.in_([mid for (mid, _a, _c, _ch) in batch]))
                .values(fact_mined=True)
            )
        mined_total += len(batch)

    # 3) Report how much un-mined memory is left.
    async with session_scope() as session:
        remaining = await session.scalar(
            select(func.count())
            .select_from(Message)
            .where(
                Message.channel_id.in_(channel_ids),
                Message.fact_mined == False,  # noqa: E712
                Message.author_is_bot == False,  # noqa: E712
            )
        )
    return {
        "ok": True,
        "added": added_total,
        "mined": mined_total,
        "remaining": int(remaining or 0),
    }


async def deep_mine_glossary_now(guild_id: int) -> dict:
    """Operator-triggered DEEP glossary mine over the full message search index (the
    ``search_message`` table, which spans EVERY channel — including ones excluded from
    conversational memory). Samples the most recent ``GLOSSARY_MANUAL_INDEX_CAP`` messages
    and mines them in batches, a channel at a time. Nothing is flagged (the index has no
    mined marker), and re-running is safe: upsert dedups and merely reinforces facts
    already known."""
    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(SearchMessage)
                .where(SearchMessage.guild_id == guild_id)
                .order_by(SearchMessage.created_at.desc())
                .limit(GLOSSARY_MANUAL_INDEX_CAP)
            )
        ).all()
        items = [
            (s.author_name or str(s.author_id), s.content, s.channel_id)
            for s in rows
            if (s.content or "").strip()
        ]
    if not items:
        return {"ok": True, "added": 0, "sampled": 0}
    items.reverse()  # oldest-first, so the model reads the sample chronologically

    added_total = 0
    for channel_id, batch in _channel_batches(items, lambda it: it[2]):
        transcript = "\n".join(f"{name}: {hang(content)}" for (name, content, _ch) in batch)
        async with session_scope() as session:
            added_total += await extract_and_store_facts(
                session, guild_id=guild_id, channel_id=channel_id, transcript=transcript
            )
    return {"ok": True, "added": added_total, "sampled": len(items)}


def _channel_batches(items: list, channel_of) -> list[tuple[int, list]]:
    """``items`` as ``(channel_id, batch)`` pairs of at most GLOSSARY_MINE_BATCH, none of
    which spans two channels. Order is kept within each channel.

    A fact mined from a batch keeps that batch's channel, and a reply only carries it for
    someone who can open the channel (facts.glossary_block). A batch across channels would
    leave its facts with no channel at all, and a fact from a staff channel would reach
    every member."""
    by_channel: dict[int, list] = {}
    for item in items:
        by_channel.setdefault(channel_of(item), []).append(item)
    return [
        (channel_id, rows[i : i + GLOSSARY_MINE_BATCH])
        for channel_id, rows in by_channel.items()
        for i in range(0, len(rows), GLOSSARY_MINE_BATCH)
    ]


async def run_personas() -> None:
    targets: list[tuple[int, int, int]] = []  # (guild_id, user_id, threshold)
    for guild_id in await _memory_guilds():
        try:
            async with session_scope() as session:
                config = await session.get(GuildConfig, guild_id)
                threshold = config.user_persona_msg_threshold if config else 15
                user_ids = (
                    await session.scalars(
                        select(UserProfile.user_id).where(
                            UserProfile.guild_id == guild_id,
                            UserProfile.memory_opt_out == False,  # noqa: E712
                            UserProfile.dm_opt_out == False,  # noqa: E712
                            UserProfile.messages_since_persona >= threshold,
                        )
                    )
                ).all()
            targets.extend((guild_id, uid, threshold) for uid in user_ids)
        except Exception:
            log.exception("failed to scan users for persona synthesis (guild %s)", guild_id)

    await _each(targets, _build_persona, "impression")
