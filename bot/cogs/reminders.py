"""Fires due reminders.

Reminders are created by the ``add_reminder`` tool ('remind me in 2h…') or
automatically from a time-bound ``event`` fact. A loop delivers each one when its time
comes — by DM, or in the channel where it was set if asked. It looks TICK_SECONDS ahead
and sleeps until the next one is due. State lives in the ``reminder`` table, so nothing
is lost across restarts.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import aiohttp
import discord
from discord.ext import commands, tasks
from sqlalchemy import ColumnElement, select, update

from bot.replies import chunk_text, send_with_policy
from olisar.db.engine import session_scope
from olisar.db.models import Reminder
from olisar.persona import strip_breaks

log = logging.getLogger("olisar.reminders")

TICK_SECONDS = 5  # a reminder set for sooner than this can be up to this late
RETRY_SECONDS = 30  # after a failure, which may be about to send the same ones again
BATCH = 20
GIVE_UP_AFTER = timedelta(days=1)  # how overdue one can be and still be retried when Discord refuses it


def _utc(dt: datetime) -> datetime:
    """SQLite hands back naive datetimes; every one stored is UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _same(r: Reminder) -> tuple[ColumnElement[bool], ...]:
    """Matches this reminder and not a newer one that was given its id, since SQLite reuses a
    deleted row's."""
    return Reminder.id == r.id, Reminder.scheduled_at == r.scheduled_at


def _worth_retrying(exc: Exception, r: Reminder) -> bool:
    # Never got through to Discord. No limit on this one: a machine that slept for two days
    # can wake before its network does.
    if isinstance(exc, (aiohttp.ClientError, OSError)):
        return True
    refused_for_now = isinstance(exc, (discord.RateLimited, discord.DiscordServerError)) or (
        isinstance(exc, discord.HTTPException) and exc.status == 429
    )
    return refused_for_now and datetime.now(timezone.utc) - _utc(r.scheduled_at) < GIVE_UP_AFTER


class Reminders(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # Dealt with, but the database wouldn't take the mark. Only the mark is retried. Keyed
        # by time as well, since SQLite reuses the id of a deleted row.
        self._unmarked: set[tuple[int, datetime]] = set()
        self.tick.start()

    def cog_unload(self) -> None:
        self.tick.cancel()

    @tasks.loop()
    async def tick(self) -> None:
        try:
            delay = await self._dispatch_due()
        except Exception:
            log.exception("reminder dispatch failed")
            delay = RETRY_SECONDS
        await asyncio.sleep(delay)

    @tick.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    async def _dispatch_due(self) -> float:
        """Deliver what's due. Returns the seconds until there may be more."""
        now = datetime.now(timezone.utc)
        retry = False
        async with session_scope() as session:
            upcoming = (
                await session.scalars(
                    select(Reminder)
                    .where(
                        Reminder.fired == False,  # noqa: E712
                        Reminder.scheduled_at <= now + timedelta(seconds=TICK_SECONDS),
                    )
                    .order_by(Reminder.scheduled_at.asc())
                    .limit(BATCH)
                )
            ).all()
        due = [r for r in upcoming if _utc(r.scheduled_at) <= now]
        for r in due:
            key = (r.id, r.scheduled_at)
            if key not in self._unmarked:
                if not await self._still_wanted(r):
                    continue
                try:
                    await self._deliver(r)
                except Exception as exc:
                    if _worth_retrying(exc, r):
                        log.warning("reminder %s will be tried again: %s", r.id, exc)
                        retry = True
                        continue
                    if isinstance(exc, (discord.Forbidden, discord.NotFound)):
                        log.warning("reminder %s can't be delivered: %s", r.id, exc)
                    else:
                        log.exception("reminder %s delivery failed", r.id)
            # Mark fired either way so a permanently-undeliverable one can't loop. Each in a
            # transaction of its own, so nothing that goes wrong later can undo it.
            try:
                async with session_scope() as session:
                    await session.execute(update(Reminder).where(*_same(r)).values(fired=True))
            except Exception:
                log.exception("couldn't mark reminder %s as sent", r.id)
                self._unmarked.add(key)
                retry = True
            else:
                self._unmarked.discard(key)
        if retry:
            return RETRY_SECONDS
        if len(due) == BATCH:
            return 0.0
        # Delivering took a while, so measure from now rather than from the query.
        next_at = (
            _utc(upcoming[len(due)].scheduled_at) if len(upcoming) > len(due)
            else now + timedelta(seconds=TICK_SECONDS)
        )
        return max(0.0, (next_at - datetime.now(timezone.utc)).total_seconds())

    async def _still_wanted(self, r: Reminder) -> bool:
        """False once it's cancelled or erased, which can happen while earlier ones go out."""
        async with session_scope() as session:
            fired = await session.scalar(select(Reminder.fired).where(*_same(r)))
        return fired is False

    async def _deliver(self, r: Reminder) -> None:
        # The reminder body is written by the model as a tool argument, so it can carry the
        # delivery marker.
        body = f"⏰ {strip_breaks(r.content or '')}"
        # The same for every attempt, so Discord drops the repeat when an attempt that looked
        # like a failure had got through.
        nonce = f"{r.id}-{_utc(r.scheduled_at):%y%m%d%H%M%S}"
        if r.target == "channel" and r.channel_id:
            channel = self.bot.get_channel(r.channel_id)
            if channel is not None:
                # Any member can set one, so it pings what the server lets Olisar ping.
                await send_with_policy(channel, f"<@{r.user_id}> {body}", nonce=nonce)
                log.info("reminder %s posted in channel %s", r.id, r.channel_id)
                return
        # Not BotActions.send_dm, which words a failure for the model instead of raising it.
        user = self.bot.get_user(r.user_id) or await self.bot.fetch_user(r.user_id)
        for i, chunk in enumerate(chunk_text(body)):
            await user.send(chunk, nonce=f"{nonce}-{i}")
        log.info("reminder %s sent to %s", r.id, r.user_id)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Reminders(bot))
