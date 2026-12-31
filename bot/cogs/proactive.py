"""Proactive participation: Olisar decides, on its own, when to add value.

A background loop scans the latest un-answered message per eligible channel and
runs the cheap→expensive cascade (gates → heuristic → classifier → reply). All
the spam-control knobs live in `proactivity_config` (set via `/olisar proactive`).
Cooldown/rate state is kept in-memory — resetting it on restart is harmless.

A message is judged the moment it's old enough, not at the next tick of a fixed clock.
Nothing can be judged before the minimum age, so a scan at least that often sees every
message while it's still too young, and sleeps until exactly when it won't be.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands, tasks
from sqlalchemy import select
from sqlalchemy.orm import InstrumentedAttribute

from bot.access import member_allowed
from bot.actions import BotActions, MessageActions
from bot.content import channel_identity
from bot.replies import (
    anchor_for,
    composing,
    is_reply_pending,
    record_bot_messages,
    send_paced,
)
from olisar import prompt_overrides
from olisar.context import hang, is_own_message, name_map, persona_name, speaker_name
from olisar.db.engine import session_scope
from olisar.db.models import (
    ChannelAllowlist,
    ChannelMode,
    GuildConfig,
    Message,
    ProactivityConfig,
    ProactivityLevel,
    utcnow,
)
from olisar.pipeline import generate_reply
from olisar.proactivity import (
    FOLLOW_UP_REPLY_NOTE,
    PROACTIVE_NOTE,
    SKIP_SENTINEL,
    classify,
    follow_up_score,
    heuristic_score,
    level_threshold,
    pick_reaction_emoji,
    reaction_score,
    relaxed_threshold,
)

log = logging.getLogger("olisar.proactive")

MIN_AGE = 15.0   # let humans answer first
MAX_AGE = 600.0  # don't resurrect stale messages
# At most one classifier call per server this often. Judging on time finds more messages
# than a fixed clock did, and each one judged is a request off the day's quota.
JUDGE_SECONDS = 25.0

# Passive reactions run on their own looser cadence: react faster (low stakes) and skip
# the classifier entirely — `reaction_score` and the emoji picker are the gates.
REACT_MIN_AGE = 5.0
REACT_MAX_AGE = 300.0
REACT_JUDGE_SECONDS = 30.0  # as JUDGE_SECONDS, for the emoji picker

RETRY_SECONDS = 25.0  # after a scan that failed
MAX_SERVERS_AT_ONCE = 4  # how many servers can be judged or answered at the same time
NEVER = float("-inf")  # not 0.0: the monotonic clock starts near 0 when the machine boots


def _age_seconds(dt: datetime) -> float:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - dt).total_seconds()


class Proactive(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._last_proactive: dict[int, float] = {}  # per-guild last chime (monotonic)
        self._channel_cooldown: dict[int, float] = {}  # per-channel (ids are unique)
        self._user_cooldown: dict[tuple[int, int], float] = {}  # per (guild, member)
        self._recent: dict[int, list[float]] = {}  # per-guild timestamps for the hourly cap
        self._last_considered: dict[int, int] = {}
        self._judged: dict[int, float] = {}  # per-guild last classifier call (monotonic)
        # Separate state for the passive-reaction path so it never interferes with chiming.
        self._react_cooldown: dict[int, float] = {}      # per-channel
        self._react_recent: dict[int, list[float]] = {}  # per-guild, hourly cap
        self._react_considered: dict[int, int] = {}
        self._react_judged: dict[int, float] = {}
        # Each server's turn, by path and guild. A reply can wait minutes on a slow model,
        # and only its own server should wait with it.
        self._turns: dict[tuple[str, int], asyncio.Task] = {}
        self._slots = asyncio.Semaphore(MAX_SERVERS_AT_ONCE)
        self.scan.start()
        self.react_scan.start()

    def cog_unload(self) -> None:
        self.scan.cancel()
        self.react_scan.cancel()
        for turn in self._turns.values():
            turn.cancel()

    @tasks.loop()
    async def scan(self) -> None:
        try:
            wake = await self._scan_once()
        except Exception:
            log.exception("proactive scan failed")
            wake = time.monotonic() + RETRY_SECONDS
        await asyncio.sleep(max(0.0, wake - time.monotonic()))

    @scan.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    @tasks.loop()
    async def react_scan(self) -> None:
        try:
            wake = await self._react_once()
        except Exception:
            log.exception("reaction scan failed")
            wake = time.monotonic() + RETRY_SECONDS
        await asyncio.sleep(max(0.0, wake - time.monotonic()))

    @react_scan.before_loop
    async def _before_react(self) -> None:
        await self.bot.wait_until_ready()

    def _in_quiet_hours(self, pconf: ProactivityConfig) -> bool:
        qh = pconf.quiet_hours or {}
        if "start" not in qh or "end" not in qh or qh["start"] == qh["end"]:
            return False
        start, end = qh["start"], qh["end"]
        hour = datetime.now(timezone.utc).hour
        return (start <= hour < end) if start < end else (hour >= start or hour < end)

    def _may_answer(self, guild_id: int, author_id: int, gconf: GuildConfig | None) -> bool:
        """The conversation handler's access check (roles and the global ban list), applied
        to a message nobody addressed to Olisar. Someone it would ignore if they asked by
        name shouldn't get an answer, or a reaction, when they didn't ask."""
        guild = self.bot.get_guild(guild_id)
        return member_allowed(
            guild.get_member(author_id) if guild else None,
            allowed=gconf.allowed_role_ids if gconf else [],
            blocked=gconf.blocked_role_ids if gconf else [],
            user_id=author_id,
        )

    async def _candidate_channels(self, session, guild_id: int, pconf) -> list[int]:
        if pconf.allowed_channels:
            return [int(c) for c in pconf.allowed_channels]
        return list(
            (
                await session.scalars(
                    select(ChannelAllowlist.channel_id).where(
                        ChannelAllowlist.guild_id == guild_id,
                        ChannelAllowlist.mode.in_([ChannelMode.respond, ChannelMode.both]),
                    )
                )
            ).all()
        )

    async def _scan_once(self) -> float:
        """Start chiming in where it's worth it, at most once per guild. Returns when to
        scan next."""
        return await self._scan_ready(
            self._scan_guild, ProactivityConfig.enabled, considered=self._last_considered, judged=self._judged,
            min_age=MIN_AGE, max_age=MAX_AGE, spacing=JUDGE_SECONDS,
        )

    async def _react_once(self) -> float:
        """The same for reactions."""
        return await self._scan_ready(
            self._scan_reactions_guild, ProactivityConfig.reaction_enabled,
            considered=self._react_considered, judged=self._react_judged,
            min_age=REACT_MIN_AGE, max_age=REACT_MAX_AGE, spacing=REACT_JUDGE_SECONDS,
        )

    async def _scan_ready(
        self,
        scan_guild: Callable[[int, set[int]], Awaitable[bool]],
        turned_on: InstrumentedAttribute[bool],
        *,
        considered: dict[int, int],
        judged: dict[int, float],
        min_age: float,
        max_age: float,
        spacing: float,
    ) -> float:
        """Start ``scan_guild`` on each guild with a message to judge, and return the
        monotonic time of the next scan: when the next message comes of age or a guild's
        ``spacing`` is up, and never more than ``min_age`` away."""
        ready, ripens_in = await self._ready_channels(turned_on, considered, min_age, max_age)
        wake = time.monotonic() + min(min_age, ripens_in)
        for guild in list(self.bot.guilds):
            channels = ready.get(guild.id)
            if not channels:
                continue
            turn = (scan_guild.__name__, guild.id)
            if turn in self._turns:
                continue  # still on its last one
            held_until = judged.get(guild.id, float("-inf")) + spacing
            if time.monotonic() < held_until:
                wake = min(wake, held_until)
                continue
            task = asyncio.create_task(self._take_turn(scan_guild, guild.id, channels))
            self._turns[turn] = task
            task.add_done_callback(lambda _task, turn=turn: self._turns.pop(turn, None))
        return wake

    async def _take_turn(
        self, scan_guild: Callable[[int, set[int]], Awaitable[bool]], guild_id: int,
        channels: set[int],
    ) -> None:
        async with self._slots:
            try:
                await scan_guild(guild_id, channels)
            except Exception:
                log.exception("%s failed for guild %s", scan_guild.__name__, guild_id)

    async def _ready_channels(
        self,
        turned_on: InstrumentedAttribute[bool],
        considered: dict[int, int],
        min_age: float,
        max_age: float,
    ) -> tuple[dict[int, set[int]], float]:
        """The channels, by guild, whose newest message a member wrote between ``min_age``
        and ``max_age`` ago and nobody has judged yet, plus the seconds until the next one
        gets there. Only guilds with ``turned_on`` set count. Two queries for the whole
        install, so a scan with nothing to do costs the same however many servers and
        channels there are."""
        async with session_scope() as session:
            rows = (
                await session.execute(
                    select(
                        Message.guild_id, Message.channel_id, Message.message_id,
                        Message.author_is_bot, Message.created_at,
                    )
                    .where(Message.created_at >= utcnow() - timedelta(seconds=max_age))
                    .order_by(Message.created_at.desc())
                )
            ).all()
            guilds = (
                set((await session.scalars(
                    select(ProactivityConfig.guild_id).where(turned_on == True)  # noqa: E712
                )).all())
                if rows else set()
            )
        ready: dict[int, set[int]] = {}
        ripens_in = float("inf")
        seen: set[int] = set()
        for guild_id, channel_id, message_id, is_bot, created_at in rows:
            if guild_id not in guilds or channel_id in seen:
                continue
            seen.add(channel_id)
            if is_bot or is_reply_pending(message_id) or message_id <= considered.get(channel_id, 0):
                continue
            age = _age_seconds(created_at)
            if age < min_age:
                ripens_in = min(ripens_in, min_age - age)
            else:
                ready.setdefault(guild_id, set()).add(channel_id)
        return ready, ripens_in

    async def _scan_guild(self, guild_id: int, ready: set[int] | None = None) -> bool:
        """Judge one message in the guild, and chime in if it's worth it. ``ready`` limits
        the channels looked at."""
        now = time.monotonic()
        recent = self._recent.setdefault(guild_id, [])
        recent[:] = [t for t in recent if now - t < 3600]

        candidate: tuple[int, int, int, str] | None = None
        conf_threshold = 0.7
        follow_up = 0.0
        async with session_scope() as session:
            pconf = await session.get(ProactivityConfig, guild_id)
            if pconf is None or not pconf.enabled or pconf.level == ProactivityLevel.off:
                return False
            if self._in_quiet_hours(pconf):
                return False
            if now - self._last_proactive.get(guild_id, NEVER) < pconf.global_cooldown_sec:
                return False
            if len(recent) >= pconf.max_per_hour:
                return False

            gconf = await session.get(GuildConfig, guild_id)
            name = await persona_name(session, guild_id)
            conf_threshold = pconf.confidence_threshold
            threshold = level_threshold(pconf.level)
            for cid in await self._candidate_channels(session, guild_id, pconf):
                if ready is not None and cid not in ready:
                    continue
                if now - self._channel_cooldown.get(cid, NEVER) < pconf.channel_cooldown_sec:
                    continue
                # Two rows, not one: whether Olisar wrote the message directly above is
                # what separates "someone is talking back to me" from "someone is talking".
                last_two = (
                    await session.scalars(
                        select(Message)
                        .where(Message.channel_id == cid)
                        .order_by(Message.created_at.desc())
                        .limit(2)
                    )
                ).all()
                latest = last_two[0] if last_two else None
                if latest is None or latest.author_is_bot:
                    continue  # nothing new, or a bot (incl. Olisar) spoke last
                if is_reply_pending(latest.message_id):
                    # Being answered as addressed. Not marked considered: if that path
                    # decides it wasn't addressed after all, it's fair game next tick.
                    continue
                if latest.message_id <= self._last_considered.get(cid, 0):
                    continue
                age = _age_seconds(latest.created_at)
                if age < MIN_AGE or age > MAX_AGE:
                    continue
                # Olisar chimed in on this person moments ago, maybe in another channel.
                # Not marked considered: once the cooldown is up, it's fair game.
                last_on_them = self._user_cooldown.get((guild_id, latest.author_id), NEVER)
                if now - last_on_them < pconf.user_cooldown_sec:
                    continue
                self._last_considered[cid] = latest.message_id  # don't re-evaluate
                if not self._may_answer(guild_id, latest.author_id, gconf):
                    continue
                answered_olisar = len(last_two) > 1 and is_own_message(last_two[1])
                reply_signal = follow_up_score(latest.content, after_olisar=answered_olisar)
                # A reply to Olisar is a message that wants an answer, whether or not it
                # parses as a question — which is all `heuristic_score` can see. Whichever
                # signal is stronger opens the gate.
                if max(heuristic_score(latest.content, age), reply_signal) < threshold:
                    continue
                follow_up = reply_signal
                candidate = (cid, latest.message_id, latest.author_id, latest.content)
                break

        if candidate is None:
            return False
        cid, msg_id, author_id, content = candidate

        # Stage 2 — cheap classifier on the last few messages. A message that answers
        # Olisar is judged as "should I carry this on", against a lowered bar: the
        # operator's threshold is set for interrupting other people's conversations, and
        # this isn't one. `relaxed_threshold` keeps a floor, so it's eased, not waived.
        self._judged[guild_id] = time.monotonic()
        transcript = await self._transcript(cid, own=name)
        should, confidence, reason = await classify(
            transcript, follow_up=follow_up > 0, name=name
        )
        bar = relaxed_threshold(conf_threshold, follow_up)
        if not should or confidence < bar:
            log.info(
                "proactive declined ch=%s conf=%.2f bar=%.2f follow_up=%.2f reason=%s",
                cid, confidence, bar, follow_up, reason,
            )
            return False

        # Stage 3 — full reply (may still self-skip).
        if await self._chime_in(
            guild_id, cid, msg_id, author_id, content, follow_up=follow_up > 0
        ):
            ts = time.monotonic()
            self._last_proactive[guild_id] = ts
            self._channel_cooldown[cid] = ts
            self._user_cooldown[(guild_id, author_id)] = ts
            recent.append(ts)
            log.info(
                "proactive chimed in guild=%s ch=%s conf=%.2f bar=%.2f follow_up=%.2f",
                guild_id, cid, confidence, bar, follow_up,
            )
            return True
        return False

    async def _scan_reactions_guild(self, guild_id: int, ready: set[int] | None = None) -> bool:
        """Looser, emoji-only path: find one fresh message worth a reaction, ask the
        model for a single emoji, and add it. No reply, no classifier."""
        now = time.monotonic()
        recent = self._react_recent.setdefault(guild_id, [])
        recent[:] = [t for t in recent if now - t < 3600]

        candidate: tuple[int, int] | None = None
        async with session_scope() as session:
            pconf = await session.get(ProactivityConfig, guild_id)
            if pconf is None or not pconf.reaction_enabled:
                return False
            if self._in_quiet_hours(pconf):
                return False
            if len(recent) >= pconf.reaction_max_per_hour:
                return False
            gconf = await session.get(GuildConfig, guild_id)
            name = await persona_name(session, guild_id)
            threshold = pconf.reaction_threshold
            for cid in await self._candidate_channels(session, guild_id, pconf):
                if ready is not None and cid not in ready:
                    continue
                if now - self._react_cooldown.get(cid, NEVER) < pconf.reaction_cooldown_sec:
                    continue
                latest = await session.scalar(
                    select(Message)
                    .where(Message.channel_id == cid)
                    .order_by(Message.created_at.desc())
                    .limit(1)
                )
                if latest is None or latest.author_is_bot:
                    continue
                if is_reply_pending(latest.message_id):
                    continue  # a reply (which may itself react) is on its way
                if latest.message_id <= self._react_considered.get(cid, 0):
                    continue
                age = _age_seconds(latest.created_at)
                if age < REACT_MIN_AGE or age > REACT_MAX_AGE:
                    continue
                self._react_considered[cid] = latest.message_id  # don't re-evaluate
                if not self._may_answer(guild_id, latest.author_id, gconf):
                    continue
                # A zero is a hard no whatever the operator's threshold is (the default
                # threshold is 0.0, so without this every question reached the picker).
                score = reaction_score(latest.content)
                if score <= 0 or score < threshold:
                    continue
                candidate = (cid, latest.message_id)
                break

        if candidate is None:
            return False
        cid, msg_id = candidate

        self._react_judged[guild_id] = time.monotonic()
        emoji = await pick_reaction_emoji(await self._transcript(cid, own=name), name=name)
        if not emoji:
            return False
        channel = self.bot.get_channel(cid)
        if channel is None:
            return False
        try:
            await channel.get_partial_message(msg_id).add_reaction(emoji)
        except Exception:
            log.info("couldn't add reaction %s in ch=%s", emoji, cid)
            return False
        ts = time.monotonic()
        self._react_cooldown[cid] = ts
        recent.append(ts)
        log.info("reacted %s guild=%s ch=%s", emoji, guild_id, cid)
        return True

    async def _transcript(self, channel_id: int, *, own: str) -> str:
        async with session_scope() as session:
            rows = list(
                reversed(
                    (
                        await session.scalars(
                            select(Message)
                            .where(Message.channel_id == channel_id)
                            .order_by(Message.created_at.desc())
                            .limit(5)
                        )
                    ).all()
                )
            )
            names = await name_map(session, {m.author_id for m in rows if not m.author_is_bot})
        return "\n".join(f"{speaker_name(m, names, own=own)}: {hang(m.content)}" for m in rows)

    async def _still_latest(self, channel_id: int, msg_id: int, author_id: int) -> bool:
        """Whether ``msg_id`` is still the message on the table: nothing newer in the channel
        but its own author adding to it ("wait, for mining" under "best ship?").

        One of those follow-ups being answered as addressed does count, since that reply
        is on its way and this one would go out beside it. So does anything more than a
        few messages on, which is a conversation that has moved on regardless."""
        async with session_scope() as session:
            newest = (
                await session.execute(
                    select(Message.message_id, Message.author_id, Message.author_is_bot)
                    .where(Message.channel_id == channel_id)
                    .order_by(Message.created_at.desc())
                    .limit(6)
                )
            ).all()
        for mid, aid, is_bot in newest:
            if mid == msg_id:
                return True
            if is_bot or aid != author_id or is_reply_pending(mid):
                return False
        return False

    async def _chime_in(
        self,
        guild_id: int,
        channel_id: int,
        msg_id: int,
        author_id: int,
        content: str,
        *,
        follow_up: bool = False,
    ) -> bool:
        channel = self.bot.get_channel(channel_id)
        if channel is None:
            return False
        try:
            trigger = await channel.fetch_message(msg_id)
        except Exception:
            trigger = None
        actions = MessageActions(self.bot, trigger) if trigger else BotActions(self.bot)

        room_name, room_topic = channel_identity(channel)
        async with session_scope() as session:
            display = (await name_map(session, {author_id})).get(author_id, "someone")
            async with composing(channel) as draft:
                reply = await generate_reply(
                    session,
                    guild_id=guild_id,
                    channel_id=channel_id,
                    current_message_id=msg_id,
                    bot_user_id=self.bot.user.id,
                    user_id=author_id,
                    display_name=display,
                    user_text=content,
                    actions=actions,
                    # Separately overridable, not one key for both: interrupting a
                    # conversation and continuing your own are different instructions,
                    # and a single override would silently collapse them.
                    runtime_note=(
                        prompt_overrides.follow_up_note(FOLLOW_UP_REPLY_NOTE)
                        if follow_up
                        else prompt_overrides.proactive_note(PROACTIVE_NOTE)
                    ),
                    channel_name=room_name,
                    channel_topic=room_topic,
                    addressed=False,
                )

        # No report button here, unlike the addressed paths: nobody asked Olisar anything,
        # so there is no prompt of theirs to report and no failure they'd recognize.
        # A chime that ended in a reaction is a chime that decided a reaction was the whole
        # contribution — which is the same outcome as the skip below, except something
        # visible came of it. Either way there is no message to send or to record.
        if reply.silent:
            log.info("proactive answered with %s ch=%s", reply.emoji, channel_id)
            return True
        # The operator's text for a blank or a rate limit. It explains itself to someone who
        # asked; here nobody did, and the failure is in the operator's logs.
        if reply.canned:
            log.info("proactive dropped ch=%s: no reply came out", channel_id)
            return False
        clean = (reply.text or "").strip()
        if not clean or clean.lower() in (SKIP_SENTINEL, "skip"):
            log.info("proactive self-skipped ch=%s", channel_id)
            return False
        # Writing the reply takes long enough for the room to move on: someone answers the
        # question, or asks Olisar something by name. Either way this reply is to a message
        # that's no longer the one on the table, so it doesn't go out. The asker adding a
        # line of their own isn't the room moving on, and used to drop it all the same.
        if not await self._still_latest(channel_id, msg_id, author_id):
            log.info("proactive dropped ch=%s: channel moved on while composing", channel_id)
            return False

        async def store(sent: discord.Message) -> None:
            await record_bot_messages(
                [sent], guild_id=guild_id, channel_id=channel_id, bot_user_id=self.bot.user.id,
                trigger="proactive", answering=msg_id,
            )

        # Chiming in unprompted almost always anchors: the message being answered has sat
        # for at least MIN_AGE and the room has usually moved on — which is exactly the case
        # the reply reference exists for. `anchor_for` still decides, so a chime into a
        # channel that went quiet the second before doesn't quote for no reason.
        await send_paced(
            channel, clean, reply_to=anchor_for(self.bot, trigger), typed=draft.typed, on_sent=store
        )
        return True


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Proactive(bot))
