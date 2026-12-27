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

from discord.ext import commands, tasks
from sqlalchemy import select

from bot.actions import BotActions
from bot.replies import send_with_policy
from olisar.db.engine import session_scope
from olisar.db.models import Reminder
from olisar.persona import strip_breaks

log = logging.getLogger("olisar.reminders")

TICK_SECONDS = 5  # a reminder set for sooner than this can be up to this late
RETRY_SECONDS = 30  # after a failure, which may be about to send the same ones again
BATCH = 20


def _utc(dt: datetime) -> datetime:
    """SQLite hands back naive datetimes; every one stored is UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class Reminders(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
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
                try:
                    await self._deliver(r)
                except Exception:
                    log.exception("reminder %s delivery failed", r.id)
                # Mark fired either way so a permanently-undeliverable one can't loop.
                r.fired = True
        if len(due) == BATCH:
            return 0.0
        # Delivering took a while, so measure from now rather than from the query.
        next_at = (
            _utc(upcoming[len(due)].scheduled_at) if len(upcoming) > len(due)
            else now + timedelta(seconds=TICK_SECONDS)
        )
        return max(0.0, (next_at - datetime.now(timezone.utc)).total_seconds())

    async def _deliver(self, r: Reminder) -> None:
        # Folded here, not only on the DM branch. The reminder body is written by the model
        # as a tool argument, so it can carry the delivery marker, and send_dm below already
        # strips it (bot/actions.py) while the channel branch did not — the same asymmetry
        # that let "[[break]]" reach a live server through host.generate.
        body = f"⏰ {strip_breaks(r.content or '')}"
        if r.target == "channel" and r.channel_id:
            channel = self.bot.get_channel(r.channel_id)
            if channel is not None:
                # Any member can set one, so it pings what the server lets Olisar ping.
                await send_with_policy(channel, f"<@{r.user_id}> {body}")
                log.info("reminder %s posted in channel %s", r.id, r.channel_id)
                return
        result = await BotActions(self.bot).send_dm(r.user_id, body)
        log.info("reminder %s -> %s", r.id, result)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Reminders(bot))
