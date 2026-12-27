"""Persist observed messages into conversation memory.

Kept deliberately small: the conversation cog calls ``record_message`` for every
message in a channel that's set to ``memory``/``both``. Embedding happens later
on a background queue (Phase 2), so this never blocks a reply.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Select, and_, delete, func, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from olisar.db.models import (
    BotActivity,
    ChannelAllowlist,
    ChannelMode,
    Guild,
    GuildChannelInfo,
    MemoryOptOut,
    Message,
    SearchMessage,
    UserProfile,
    snowflake_time,
    utcnow,
)


def _paused(pause_until) -> bool:
    """Whether a member's self-service pause ("incognito", set from the member portal) is
    still in effect. Expires on its own — no sweep job clears the column, so every read
    compares against now. Naive datetimes come back from SQLite; treat them as UTC, the
    same convention the session code uses."""
    if pause_until is None:
        return False
    if pause_until.tzinfo is None:
        pause_until = pause_until.replace(tzinfo=timezone.utc)
    return pause_until > utcnow()


async def _indexing_disabled(session: AsyncSession, channel_id: int) -> bool:
    """Whether a channel is excluded from the all-channel search index. Threads
    inherit their parent channel's setting (matching mode inheritance)."""
    ci = await session.get(GuildChannelInfo, channel_id)
    if ci is None:
        return False
    if ci.kind == "thread" and ci.parent_id:
        parent = await session.get(GuildChannelInfo, ci.parent_id)
        return parent is not None and not parent.index_enabled
    return not ci.index_enabled


def _channel_and_threads(guild_id: int, channel_id: int):
    """Select of the channel's id plus its thread children's ids (a forum/text
    channel and everything nested under it)."""
    return select(GuildChannelInfo.channel_id).where(
        GuildChannelInfo.guild_id == guild_id,
        (GuildChannelInfo.channel_id == channel_id)
        | (GuildChannelInfo.parent_id == channel_id),
    )


async def delete_channel_index(session: AsyncSession, guild_id: int, channel_id: int) -> int:
    """Drop a channel's (and its threads') rows from the search index, and halt the
    backfill for them. Returns the number of indexed messages removed. The FTS AFTER
    DELETE trigger drops the corresponding search terms automatically."""
    ids = list((await session.scalars(_channel_and_threads(guild_id, channel_id))).all())
    if channel_id not in ids:
        ids.append(channel_id)
    removed = await session.scalar(
        select(func.count())
        .select_from(SearchMessage)
        .where(SearchMessage.guild_id == guild_id, SearchMessage.channel_id.in_(ids))
    ) or 0
    await session.execute(
        delete(SearchMessage).where(
            SearchMessage.guild_id == guild_id, SearchMessage.channel_id.in_(ids)
        )
    )
    await session.execute(
        update(GuildChannelInfo)
        .where(GuildChannelInfo.channel_id.in_(ids))
        .values(backfill_done=True, last_indexed_message_id=None)
    )
    return removed


async def clear_search_index(session: AsyncSession, guild_id: int) -> int:
    """Wipe the entire server-wide search index for a guild and halt all backfill
    (so it doesn't immediately re-crawl). Live indexing of new posts continues — use
    the per-channel "not indexed" toggle to stop that. ``/olisar reindex`` rebuilds it.
    Returns the number of indexed messages removed."""
    removed = await session.scalar(
        select(func.count()).select_from(SearchMessage).where(SearchMessage.guild_id == guild_id)
    ) or 0
    await session.execute(delete(SearchMessage).where(SearchMessage.guild_id == guild_id))
    await session.execute(
        update(GuildChannelInfo)
        .where(GuildChannelInfo.guild_id == guild_id)
        .values(backfill_done=True, last_indexed_message_id=None)
    )
    return removed


async def rearm_search_index(session: AsyncSession, guild_id: int) -> int:
    """Re-walk every indexed channel's history into the search index (the console's
    **Re-index all**). Rows update in place, keyed by message id, so this is safe to run
    anytime. Returns how many channels were queued."""
    # Only channels that are actually in the index. Ones set to "not indexed" stay halted
    # (re-enabling one re-arms it via reindex_channel).
    result = await session.execute(
        update(GuildChannelInfo)
        .where(
            GuildChannelInfo.guild_id == guild_id,
            GuildChannelInfo.index_enabled.is_(True),
        )
        .values(backfill_done=False, last_indexed_message_id=None)
    )
    # DMs are their own category: clearing their rows makes the DM backfill pass rebuild
    # them from the message table, since Discord can't page DM history.
    await session.execute(delete(SearchMessage).where(SearchMessage.guild_id == 0))
    return result.rowcount or 0


async def reindex_channel(session: AsyncSession, guild_id: int, channel_id: int) -> None:
    """Re-arm the backfill for a channel (and its threads) so its history gets
    re-indexed — used when indexing is turned back on."""
    ids = list((await session.scalars(_channel_and_threads(guild_id, channel_id))).all())
    if not ids:
        ids = [channel_id]
    await session.execute(
        update(GuildChannelInfo)
        .where(GuildChannelInfo.channel_id.in_(ids))
        .values(backfill_done=False, last_indexed_message_id=None)
    )


def extract_roles(member: object) -> list[dict]:
    """Turn a discord.Member's roles into JSON-safe records (skipping @everyone).

    Role ids are stored as strings so the dashboard's JSON doesn't lose precision
    on 64-bit snowflakes. Takes ``object`` to avoid importing discord into core.
    """
    roles = getattr(member, "roles", None) or []
    out: list[dict] = []
    for role in roles:
        if getattr(role, "is_default", lambda: False)():
            continue  # skip @everyone
        out.append({"id": str(role.id), "name": role.name})
    return out


def estimate_tokens(text: str) -> int:
    """Cheap, model-agnostic token estimate (~4 chars/token). Good enough for
    budgeting and the summary-threshold counter without a real tokenizer."""
    return max(1, len(text) // 4)


async def get_channel_mode(
    session: AsyncSession, guild_id: int, channel_id: int
) -> ChannelMode:
    """A channel's mode, or ``off`` if it isn't on the allowlist yet."""
    row = await session.scalar(
        select(ChannelAllowlist).where(
            ChannelAllowlist.guild_id == guild_id,
            ChannelAllowlist.channel_id == channel_id,
        )
    )
    return row.mode if row else ChannelMode.off


async def opted_out(session: AsyncSession, user_id: int, guild_id: int) -> bool:
    """Whether ``user_id`` asked not to be remembered in ``guild_id`` (0 for DMs).

    Their profile there says, once they have one; the member portal can change it per
    server. Where they have none yet, "stop remembering" from /forget-me decides, since it
    was a promise about everywhere (``MemoryOptOut``)."""
    flag = await session.scalar(
        select(UserProfile.memory_opt_out).where(
            UserProfile.user_id == user_id, UserProfile.guild_id == guild_id
        )
    )
    if flag is not None:
        return bool(flag)
    return await session.get(MemoryOptOut, user_id) is not None


async def upsert_profile(
    session: AsyncSession,
    guild_id: int,
    user_id: int,
    display_name: str,
    roles: list[dict] | None = None,
    avatar: str | None = None,
    joined_at: datetime | None = None,
) -> UserProfile:
    """Insert or refresh a member's profile (display name, avatar + roles) and return it.
    ``joined_at`` is when they joined the server, from the member object; like the avatar,
    None leaves what's stored alone."""
    profile = await session.scalar(
        select(UserProfile).where(
            UserProfile.user_id == user_id, UserProfile.guild_id == guild_id
        )
    )
    if profile is None:
        profile = UserProfile(
            user_id=user_id,
            guild_id=guild_id,
            display_name=display_name,
            avatar=avatar or "",
            roles=roles or [],
            joined_at=joined_at,
            # Someone who told Olisar to stop remembering them starts out opted out in a
            # server (or their DMs) it's seeing them in for the first time.
            memory_opt_out=await session.get(MemoryOptOut, user_id) is not None,
        )
        session.add(profile)
        return profile
    profile.display_name = display_name or profile.display_name
    # Empty means "not observed this time" (e.g. a writer that has no member object),
    # so it never clears an avatar we already have.
    if avatar:
        profile.avatar = avatar
    if roles is not None:
        profile.roles = roles
    if joined_at is not None:
        profile.joined_at = joined_at
    profile.last_seen = utcnow()
    return profile


async def upsert_roster(session: AsyncSession, guild_id: int, members: list[dict]) -> None:
    """``upsert_profile`` for many members of a server at once. Each has ``user_id``,
    ``display_name``, ``avatar``, ``roles`` and ``joined_at``."""
    if not members:
        return
    # As in upsert_profile: a profile created now starts opted out for someone who asked.
    opted_out = set((await session.scalars(
        select(MemoryOptOut.user_id).where(MemoryOptOut.user_id.in_([m["user_id"] for m in members]))
    )).all())
    now = utcnow()
    row = insert(UserProfile)
    new = row.excluded
    await session.execute(
        row.on_conflict_do_update(
            index_elements=["user_id", "guild_id"],
            set_={
                "display_name": func.coalesce(func.nullif(new.display_name, ""), UserProfile.display_name),
                "avatar": func.coalesce(func.nullif(new.avatar, ""), UserProfile.avatar),
                "roles": new.roles,
                "joined_at": func.coalesce(new.joined_at, UserProfile.joined_at),
                "last_seen": new.last_seen,
            },
        ),
        [
            {**m, "guild_id": guild_id, "memory_opt_out": m["user_id"] in opted_out, "last_seen": now}
            for m in members
        ],
    )


async def _ensure_dm_channel(session: AsyncSession, channel_id: int) -> None:
    """Give a DM channel a ChannelAllowlist row (guild 0, mode=both) so the per-channel
    summary + glossary passes treat it like any other channel. No-op if it already exists.

    ChannelAllowlist.guild_id is a FK to guild.id and foreign_keys=ON, so the synthetic
    guild-0 parent must exist first. It's marked inactive so it never shows in the console
    server switcher or OAuth guild checks (both filter active=True); the guilds cog's
    on_ready reconciliation leaves it inactive (id 0 is never a live Discord guild)."""
    if await session.get(Guild, 0) is None:
        session.add(Guild(id=0, name="Direct messages", active=False))
        await session.flush()  # satisfy the FK before the channel_allowlist insert flushes
    exists = await session.scalar(
        select(ChannelAllowlist.id).where(
            ChannelAllowlist.guild_id == 0, ChannelAllowlist.channel_id == channel_id
        )
    )
    if exists is None:
        session.add(ChannelAllowlist(guild_id=0, channel_id=channel_id, mode=ChannelMode.both))


async def record_message(
    session: AsyncSession,
    *,
    guild_id: int,
    channel_id: int,
    message_id: int,
    author_id: int,
    author_is_bot: bool,
    content: str,
    reply_to: int | None = None,
    display_name: str = "",
    roles: list[dict] | None = None,
    trigger: str | None = None,
) -> Message | None:
    """Store a message and advance the channel's unsummarized-token counter.

    ``trigger`` is only for Olisar's own replies: how it was reached (see ``Message.trigger``).

    Returns the new ``Message`` (so the caller can enqueue it for embedding), or
    ``None`` if it was skipped (duplicate, or the author opted out).
    """
    # Olisar's own replies are stored for context but don't get a user profile
    # or count toward persona regeneration.
    if author_is_bot:
        profile = None
    else:
        profile = await upsert_profile(session, guild_id, author_id, display_name, roles)
        if profile.memory_opt_out:
            return None  # respect opt-out: don't store their content
        if guild_id == 0 and profile.dm_opt_out:
            return None  # user opted their DMs out of storage + indexing
        if _paused(profile.pause_until):
            return None  # temporarily paused from the member portal

    # Guard against re-delivery (gateway reconnects can replay events).
    exists = await session.scalar(
        select(Message.id).where(Message.message_id == message_id)
    )
    if exists is not None:
        return None

    msg = Message(
        guild_id=guild_id,
        channel_id=channel_id,
        message_id=message_id,
        author_id=author_id,
        author_is_bot=author_is_bot,
        author_name=(display_name or "")[:64],
        content=content,
        reply_to_message_id=reply_to,
        trigger=(trigger or None) if author_is_bot else None,
        # The glossary miner reads only people, so a bot's row is done from the start;
        # left unmined it would sit in the miner's backlog for good.
        fact_mined=author_is_bot,
    )
    session.add(msg)

    # Treat each DM as its own channel so the per-channel summary/glossary passes cover
    # it — ensure its allowlist row exists (guild 0, mode=both) from the first stored
    # (non-bot) message. "Accounted for only once a message is sent" is met by this path.
    if guild_id == 0 and not author_is_bot:
        await _ensure_dm_channel(session, channel_id)

    # Count toward this user's next persona regeneration (Phase 2 acts on it).
    if profile is not None:
        profile.messages_since_persona += 1

    await session.execute(
        update(ChannelAllowlist)
        .where(
            ChannelAllowlist.guild_id == guild_id,
            ChannelAllowlist.channel_id == channel_id,
        )
        .values(
            unsummarized_tokens=ChannelAllowlist.unsummarized_tokens
            + estimate_tokens(content)
        )
    )
    return msg


# How a turn Olisar answered with a reaction renders in the transcript it reads back.
# Explained to the model in ``olisar.context.CONTEXT_NOTE`` alongside the other markers
# that aren't speech (`— 3 hours later —`, `Name (bot):`).
ACK_MARKER = "[reacted {emoji}]"


async def record_reaction_ack(
    session: AsyncSession,
    *,
    guild_id: int,
    channel_id: int,
    trigger_message_id: int,
    bot_user_id: int,
    emoji: str,
) -> Message | None:
    """Record a turn Olisar ended with a reaction instead of a message.

    Nothing was sent, so there is no Discord message to store — and storing nothing is
    worse than it sounds: the next reply reads a transcript where someone asked for
    something and Olisar said nothing at all, which is indistinguishable from having
    ignored them. It re-does the action, or apologises for missing it.

    Two details make the synthetic row safe to keep:

    * the id is the *negated* trigger id — never a Discord snowflake, so it can't collide
      with a real message, and unique per triggering message so a retry is idempotent;
    * ``embedded``/``summarized``/``fact_mined`` are pre-set, keeping the marker out of the
      embedding queue, the channel summaries and the glossary miner. It is there to be read
      in the recent window and nowhere else.

    Nameless like every other row of Olisar's own (see ``Message.author_name``), so the
    transcript renders it on its own side of the conversation.
    """
    message_id = -abs(int(trigger_message_id))
    if not message_id:
        return None
    exists = await session.scalar(
        select(Message.id).where(Message.message_id == message_id)
    )
    if exists is not None:
        return None
    msg = Message(
        guild_id=guild_id,
        channel_id=channel_id,
        message_id=message_id,
        author_id=bot_user_id,
        author_is_bot=True,
        author_name="",
        content=ACK_MARKER.format(emoji=emoji),
        embedded=True,
        summarized=True,
        fact_mined=True,
    )
    session.add(msg)
    return msg


async def record_search_message(
    session: AsyncSession,
    *,
    guild_id: int,
    channel_id: int,
    channel_name: str,
    message_id: int,
    author_id: int,
    author_name: str,
    content: str,
) -> bool:
    """Index one message into the server-wide search corpus (``search_message``).

    Captures messages from EVERY channel (the admin opted into all-channel search),
    deliberately separate from conversational memory. Skips empty content, opt-out
    users (right-to-be-forgotten), and duplicates. Returns True if a row was added.
    """
    content = (content or "").strip()
    if not content:
        return False
    # Respect a per-channel indexing opt-out (threads inherit their parent's setting).
    if await _indexing_disabled(session, channel_id):
        return False
    # Respect opt-out (same gate as conversational recording), plus the two portal-set
    # flags that bear on indexing: search_opt_out ("keep talking to me, just don't make me
    # findable") and an active pause. Fetched in one row rather than a scalar per flag.
    flags = (
        await session.execute(
            select(
                UserProfile.memory_opt_out,
                UserProfile.search_opt_out,
                UserProfile.pause_until,
            ).where(UserProfile.user_id == author_id, UserProfile.guild_id == guild_id)
        )
    ).first()
    if flags is not None:
        memory_opted, search_opted, pause_until = flags
        if memory_opted or search_opted or _paused(pause_until):
            return False
    elif await session.get(MemoryOptOut, author_id) is not None:
        return False  # no profile here yet, so their /forget-me opt-out decides (opted_out)
    # DMs: also honour the per-user DM opt-out (kept on the guild-0 profile).
    if guild_id == 0:
        dm_opted = await session.scalar(
            select(UserProfile.dm_opt_out).where(
                UserProfile.user_id == author_id, UserProfile.guild_id == 0
            )
        )
        if dm_opted:
            return False
    # Dedup on the Discord id (gateway re-delivery, or backfill overlapping live).
    exists = await session.scalar(
        select(SearchMessage.id).where(SearchMessage.message_id == message_id)
    )
    if exists is not None:
        return False
    session.add(
        SearchMessage(
            guild_id=guild_id,
            channel_id=channel_id,
            channel_name=(channel_name or "")[:128],
            message_id=message_id,
            author_id=author_id,
            author_name=(author_name or "")[:128],
            content=content,
            # Real post time from the snowflake — correct even for old history
            # backfilled today (the column default would otherwise be 'now').
            created_at=snowflake_time(message_id),
        )
    )
    return True


def dm_index_backlog() -> Select:
    """Stored DMs that ``record_search_message`` would index but the index doesn't hold yet.

    The same gates for guild 0, in SQL: from a person, with text, and from an author whose
    guild-0 profile isn't opted out of memory, search or DMs and isn't paused (or, with no
    profile, who has no /forget-me opt-out). The per-channel indexing switch is left out
    because DM channels never have a ``GuildChannelInfo`` row. The DM backfill reads its work
    from here so a message it will always skip can't be picked again every tick, and the
    Knowledge page counts it to tell when the DM index has caught up."""
    profile = select(UserProfile.user_id).where(
        UserProfile.user_id == Message.author_id, UserProfile.guild_id == 0
    )
    blocked = profile.where(
        or_(
            UserProfile.memory_opt_out.is_(True),
            UserProfile.search_opt_out.is_(True),
            UserProfile.dm_opt_out.is_(True),
            UserProfile.pause_until > utcnow(),
        )
    )
    opted_out_without_profile = and_(
        ~profile.exists(),
        select(MemoryOptOut.user_id).where(MemoryOptOut.user_id == Message.author_id).exists(),
    )
    return select(Message).where(
        Message.guild_id == 0,
        Message.author_is_bot.is_(False),
        # Discord won't send a whitespace-only message, so this is the image-, sticker- or
        # attachment-only case that strip() turns away.
        func.trim(func.coalesce(Message.content, ""), " \t\r\n") != "",
        ~blocked.exists(),
        ~opted_out_without_profile,
        Message.message_id.notin_(
            select(SearchMessage.message_id).where(SearchMessage.guild_id == 0)
        ),
    )


# How many rows of each kind ``bot_activity`` keeps. The feed shows a couple of dozen items
# across every kind, so anything older than this is never read again.
BOT_ACTIVITY_KEEP = 50


async def record_bot_activity(
    session: AsyncSession,
    *,
    kind: str,
    text: str,
    guild_id: int | None = None,
    channel_id: int | None = None,
    request_message_id: int | None = None,
) -> None:
    """Note something Olisar did that leaves no other row behind (see ``BotActivity``),
    and drop that kind's rows past the newest ``BOT_ACTIVITY_KEEP``."""
    session.add(
        BotActivity(
            kind=kind,
            text=(text or "")[:2048],
            guild_id=guild_id,
            channel_id=channel_id or None,
            request_message_id=request_message_id or None,
        )
    )
    await session.flush()
    keep = select(BotActivity.id).where(BotActivity.kind == kind).order_by(
        BotActivity.id.desc()
    ).limit(BOT_ACTIVITY_KEEP)
    await session.execute(
        delete(BotActivity).where(BotActivity.kind == kind, BotActivity.id.not_in(keep))
    )
