"""Unprompted activity happens on time, and looking for it costs the same at any size.

Run:  uv run python -m unittest tests.test_unprompted_timing -v

The chime and reaction scans ran on 25 and 30 second clocks and reminders on a 30 second
one, so a message waited 12 to 14 seconds on average past the age it could be judged at,
and a reminder went out up to 30 seconds late. Each tick also asked the database about
every channel of every server in turn: 32 statements for two servers of 12 channels, with
nobody talking.

A reminder that came due while Discord was unreachable was marked sent anyway, so nobody
ever got it. Up to 20 due ones were also marked in one transaction after the last had gone
out, so when it failed or was cut off, all of them were sent again.
"""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import aiohttp
import discord
from discord.ext import tasks
from sqlalchemy import delete, event, select, update

import bot.cogs.proactive as proactive
import bot.cogs.reminders as reminders
from bot.replies import reply_pending
from olisar.db import engine
from olisar.db.engine import get_engine, session_scope
from olisar.db.models import (
    ChannelAllowlist,
    ChannelMode,
    Guild,
    Message,
    ProactivityConfig,
    ProactivityLevel,
    Reminder,
    utcnow,
)
from olisar.tools import ToolContext, execute_tool

SERVERS, CHANNELS = 3, 4
QUESTION, CHEER = "anyone know when the patch drops?", "gg we finally shipped it lol"


class _DbCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        from scripts.init_db import create_schema

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine.pin_database(str(Path(tmp.name) / "bot.db"))
        await create_schema()

    async def asyncTearDown(self) -> None:
        for path in list(engine._engines):
            await engine.reset_engine(path)
        engine.pin_database(None)

    @contextlib.contextmanager
    def _statements(self):
        seen: list[str] = []

        def capture(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
            seen.append(statement)

        sync_engine = get_engine().sync_engine
        event.listen(sync_engine, "before_cursor_execute", capture)
        try:
            yield seen
        finally:
            event.remove(sync_engine, "before_cursor_execute", capture)


class ScanTimingTest(_DbCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        async with session_scope() as s:
            for g in range(1, SERVERS + 1):
                s.add(Guild(id=g))
                await s.flush()
                s.add(ProactivityConfig(
                    guild_id=g, enabled=True, level=ProactivityLevel.high,
                    global_cooldown_sec=0, channel_cooldown_sec=0, user_cooldown_sec=0,
                    reaction_enabled=True, reaction_cooldown_sec=0,
                ))
                for c in range(CHANNELS):
                    s.add(ChannelAllowlist(guild_id=g, channel_id=g * 10 + c, mode=ChannelMode.both))
        self.channel = NS(
            fetch_message=AsyncMock(),
            get_partial_message=lambda mid: NS(add_reaction=self.add_reaction),
        )
        self.add_reaction = AsyncMock()
        with patch.object(tasks.Loop, "start"):
            self.cog = proactive.Proactive(NS(
                guilds=[NS(id=g) for g in range(1, SERVERS + 1)],
                get_guild=lambda _gid: None, get_channel=lambda _cid: self.channel,
            ))
        self.classify = AsyncMock(return_value=(False, 0.0, ""))
        self.pick = AsyncMock(return_value=None)
        for name, stub in (("classify", self.classify), ("pick_reaction_emoji", self.pick)):
            p = patch.object(proactive, name, stub)
            p.start()
            self.addCleanup(p.stop)

    async def _post(self, message_id: int, channel_id: int, *, age: float, text: str = QUESTION,
                    bot: bool = False) -> None:
        async with session_scope() as s:
            s.add(Message(
                guild_id=channel_id // 10, channel_id=channel_id, message_id=message_id,
                author_id=5, author_is_bot=bot, content=text,
                created_at=utcnow() - timedelta(seconds=age),
            ))

    async def _settled(self, wake: float) -> float:
        """Let the servers' turns finish, so a test can look at what they did."""
        while self.cog._turns:
            await asyncio.gather(*self.cog._turns.values())
        return wake

    async def _scan(self) -> float:
        return await self._settled(await self.cog._scan_once())

    async def _react(self) -> float:
        return await self._settled(await self.cog._react_once())

    def _wait(self, wake: float) -> float:
        return wake - time.monotonic()

    async def test_a_quiet_scan_costs_the_same_however_many_servers(self) -> None:
        await self._post(1, 20, age=5000)  # too old
        with self._statements() as seen:
            await self._scan()
            await self._react()
        self.assertEqual(len(seen), 2, seen)

        for g in range(1, SERVERS + 1):
            await self._post(g + 1, g * 10, age=2)  # too young to judge
        with self._statements() as seen:
            await self._scan()
            await self._react()
        self.assertEqual(len(seen), 4, seen)

    async def test_a_server_with_it_off_is_never_looked_at(self) -> None:
        async with session_scope() as s:
            pconf = await s.get(ProactivityConfig, 1)
            pconf.enabled = pconf.reaction_enabled = False
        await self._post(1, 10, age=12)
        with patch.object(self.cog, "_scan_guild", AsyncMock(__name__="_scan_guild")) as scan_guild:
            wait = self._wait(await self._scan())
        scan_guild.assert_not_awaited()
        self.assertGreater(wait, 10.0)  # nor woken up for

    async def test_it_wakes_when_the_message_is_old_enough(self) -> None:
        await self._post(1, 10, age=11)
        await self._post(2, 20, age=6)
        wait = self._wait(await self._scan())
        self.classify.assert_not_awaited()
        self.assertAlmostEqual(wait, 4.0, delta=0.5)

    async def test_a_new_message_can_never_come_of_age_between_scans(self) -> None:
        self.assertLessEqual(self._wait(await self._scan()), proactive.MIN_AGE)
        self.assertLessEqual(self._wait(await self._react()), proactive.REACT_MIN_AGE)

    async def test_every_server_gets_its_turn_in_one_scan(self) -> None:
        for g in range(1, SERVERS + 1):
            await self._post(g, g * 10, age=20)
        self.classify.return_value = (True, 0.9, "open question")
        with patch.object(self.cog, "_chime_in", AsyncMock(return_value=True)) as chime:
            await self._scan()
        self.assertEqual(sorted(c.args[0] for c in chime.await_args_list), [1, 2, 3])

    async def test_one_server_failing_leaves_the_rest_judged(self) -> None:
        for g in range(1, SERVERS + 1):
            await self._post(g, g * 10, age=20)
        self.classify.side_effect = [RuntimeError("model call failed"), (False, 0, ""), (False, 0, "")]
        with self.assertLogs("olisar.proactive", "ERROR"):
            wait = self._wait(await self._scan())
        self.assertEqual(self.classify.await_count, 3)
        self.assertGreater(wait, 1.0)

    async def test_a_server_is_judged_no_more_often_than_before(self) -> None:
        """Each classifier call comes off the day's quota, so scanning on time mustn't
        turn into calling more often."""
        await self._post(1, 10, age=20)
        await self._post(2, 11, age=20)
        await self._scan()
        self.assertEqual(self.classify.await_count, 1)
        await self._scan()
        self.assertEqual(self.classify.await_count, 1)

        self.cog._judged[1] -= proactive.JUDGE_SECONDS - 3
        self.assertAlmostEqual(self._wait(await self._scan()), 3.0, delta=0.5)
        self.cog._judged[1] -= 3
        await self._scan()
        self.assertEqual(self.classify.await_count, 2)

    async def test_a_message_being_answered_is_left_for_later(self) -> None:
        await self._post(1, 10, age=20)
        with reply_pending(1):
            await self._scan()
        self.classify.assert_not_awaited()
        await self._scan()
        self.classify.assert_awaited_once()

    async def test_a_bot_speaking_last_closes_the_channel(self) -> None:
        await self._post(1, 10, age=20)
        await self._post(2, 10, age=1, bot=True)
        await self._scan()
        self.classify.assert_not_awaited()

    async def test_a_reaction_takes_one_request_to_discord(self) -> None:
        await self._post(1, 10, age=10, text=CHEER)
        self.pick.return_value = "🎉"
        await self._react()
        self.add_reaction.assert_awaited_once_with("🎉")
        self.channel.fetch_message.assert_not_awaited()

    async def test_a_failed_scan_backs_off(self) -> None:
        with patch.object(self.cog, "_scan_once", AsyncMock(side_effect=RuntimeError("locked"))), \
                patch.object(proactive.asyncio, "sleep", AsyncMock()) as sleep, \
                self.assertLogs("olisar.proactive", "ERROR"):
            await self.cog.scan.coro(self.cog)
        self.assertAlmostEqual(sleep.await_args.args[0], proactive.RETRY_SECONDS, delta=0.5)

    async def test_a_slow_reply_holds_up_only_its_own_server(self) -> None:
        stuck = asyncio.Event()

        async def chime(guild_id: int, *_args, **_kwargs) -> bool:
            if guild_id == 1:
                await stuck.wait()
            return True

        self.classify.return_value = (True, 0.9, "open question")
        with patch.object(self.cog, "_chime_in", AsyncMock(side_effect=chime)) as chimed:
            await self._post(1, 10, age=20)
            await self.cog._scan_once()
            while not chimed.await_count:
                await asyncio.sleep(0.01)

            self.cog._judged.clear()
            await self._post(2, 11, age=20)  # the same server: waits its turn
            await self._post(3, 20, age=20)
            await self.cog._scan_once()
            while chimed.await_count < 2:
                await asyncio.sleep(0.01)
            self.assertEqual([c.args[0] for c in chimed.await_args_list], [1, 2])
            while ("_scan_guild", 2) in self.cog._turns:  # it has a little to record afterwards
                await asyncio.sleep(0.01)
            self.assertEqual(list(self.cog._turns), [("_scan_guild", 1)])

            stuck.set()
            await self._settled(0)
            self.assertEqual(chimed.await_count, 2)

    async def test_unloading_stops_a_reply_in_progress(self) -> None:
        self.classify.side_effect = lambda *_a, **_k: asyncio.Event().wait()
        await self._post(1, 10, age=20)
        await self.cog._scan_once()
        (turn,) = self.cog._turns.values()
        self.cog.cog_unload()
        with self.assertRaises(asyncio.CancelledError):
            await turn


class ReminderTimingTest(_DbCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        with patch.object(tasks.Loop, "start"):
            self.cog = reminders.Reminders(NS())
        p = patch.object(self.cog, "_deliver", AsyncMock())
        self.deliver = p.start()
        self.addCleanup(p.stop)

    async def _remind(self, *due_in: float, fired: bool = False) -> None:
        async with session_scope() as s:
            for d in due_in:
                s.add(Reminder(guild_id=1, user_id=1, content="x", fired=fired,
                               scheduled_at=utcnow() + timedelta(seconds=d)))

    async def test_it_wakes_when_the_next_one_is_due(self) -> None:
        await self._remind(-1, 3, 4, 900)
        self.assertAlmostEqual(await self.cog._dispatch_due(), 3.0, delta=0.5)
        self.deliver.assert_awaited_once()

    async def test_only_what_was_due_is_marked_fired(self) -> None:
        await self._remind(-1, 3)
        await self.cog._dispatch_due()
        async with session_scope() as s:
            fired = (await s.scalars(select(Reminder.fired).order_by(Reminder.scheduled_at))).all()
        self.assertEqual(fired, [True, False])

    async def test_nothing_due_soon_checks_again_shortly(self) -> None:
        await self._remind(900)
        await self._remind(-5, fired=True)
        self.assertAlmostEqual(await self.cog._dispatch_due(), reminders.TICK_SECONDS, delta=0.5)
        self.deliver.assert_not_awaited()

    async def test_a_backlog_goes_out_without_waiting(self) -> None:
        await self._remind(*[-1] * (reminders.BATCH + 5))
        self.assertEqual(await self.cog._dispatch_due(), 0.0)
        self.assertGreater(await self.cog._dispatch_due(), 0.0)
        self.assertEqual(self.deliver.await_count, reminders.BATCH + 5)

    async def test_a_failure_backs_off(self) -> None:
        with patch.object(self.cog, "_dispatch_due", AsyncMock(side_effect=RuntimeError("full"))), \
                patch.object(reminders.asyncio, "sleep", AsyncMock()) as sleep, \
                self.assertLogs("olisar.reminders", "ERROR"):
            await self.cog.tick.coro(self.cog)
        sleep.assert_awaited_once_with(reminders.RETRY_SECONDS)


def _refusal(cls: type[discord.HTTPException], status: int) -> discord.HTTPException:
    return cls(NS(status=status, reason="refused"), "refused")


class ReminderDeliveryTest(_DbCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.send = AsyncMock()
        user = NS(send=self.send)
        with patch.object(tasks.Loop, "start"):
            self.cog = reminders.Reminders(NS(get_user=lambda _uid: user))

    async def _remind(self, *contents: str, overdue: float = 1) -> None:
        async with session_scope() as s:
            for i, content in enumerate(contents):
                s.add(Reminder(guild_id=1, user_id=1, content=content,
                               scheduled_at=utcnow() - timedelta(seconds=overdue - i / 1000)))

    async def _fired(self) -> list[bool]:
        async with session_scope() as s:
            return list(await s.scalars(select(Reminder.fired).order_by(Reminder.scheduled_at)))

    def _sent(self) -> list[str]:
        return [c.args[0] for c in self.send.await_args_list]

    async def test_one_due_while_offline_goes_out_once_back(self) -> None:
        await self._remind("a")
        self.send.side_effect = aiohttp.ClientConnectionError("no route")
        with self.assertLogs("olisar.reminders", "WARNING"):
            self.assertEqual(await self.cog._dispatch_due(), reminders.RETRY_SECONDS)
        self.assertEqual(await self._fired(), [False])

        self.send.reset_mock(side_effect=True)
        await self.cog._dispatch_due()
        self.assertEqual(self._sent(), ["⏰ a"])
        self.assertEqual(await self._fired(), [True])

    async def test_an_outage_with_a_full_batch_waits_before_retrying(self) -> None:
        await self._remind(*["x"] * reminders.BATCH)
        self.send.side_effect = aiohttp.ClientConnectionError("no route")
        with self.assertLogs("olisar.reminders", "WARNING"):
            self.assertEqual(await self.cog._dispatch_due(), reminders.RETRY_SECONDS)

    async def test_one_failing_leaves_the_rest_sent(self) -> None:
        await self._remind("a", "b")
        self.send.side_effect = [_refusal(discord.DiscordServerError, 503), None]
        with self.assertLogs("olisar.reminders", "WARNING"):
            await self.cog._dispatch_due()
        self.assertEqual(await self._fired(), [False, True])

    async def test_closed_dms_are_not_retried(self) -> None:
        await self._remind("a")
        self.send.side_effect = _refusal(discord.Forbidden, 403)
        with self.assertLogs("olisar.reminders", "WARNING"):
            await self.cog._dispatch_due()
        self.assertEqual(await self._fired(), [True])

    async def test_discord_refusing_for_a_day_is_the_end_of_it(self) -> None:
        for exc in (_refusal(discord.DiscordServerError, 503), _refusal(discord.HTTPException, 429)):
            with self.subTest(status=exc.status):
                await self._remind("a", overdue=90_000)
                self.send.side_effect = exc
                with self.assertLogs("olisar.reminders", "WARNING"):
                    await self.cog._dispatch_due()
                self.assertTrue(all(await self._fired()))

    async def test_a_locked_database_doesnt_send_them_again(self) -> None:
        await self._remind("a", "b", "c")
        async with get_engine().connect() as conn:  # don't sit out the 5 s busy timeout
            await conn.exec_driver_sql("PRAGMA busy_timeout=50")
        writer = sqlite3.connect(engine.current_db_path())
        self.addCleanup(writer.close)
        writer.execute("BEGIN IMMEDIATE")
        with self.assertLogs("olisar.reminders", "ERROR"):
            self.assertEqual(await self.cog._dispatch_due(), reminders.RETRY_SECONDS)
        self.assertEqual(self._sent(), ["⏰ a", "⏰ b", "⏰ c"])
        self.assertEqual(await self._fired(), [False] * 3)

        writer.rollback()
        await self.cog._dispatch_due()
        self.assertEqual(self._sent(), ["⏰ a", "⏰ b", "⏰ c"])
        self.assertEqual(await self._fired(), [True] * 3)

    async def test_stopping_partway_keeps_what_was_sent(self) -> None:
        await self._remind("a", "b", "c")
        self.send.side_effect = [None, asyncio.CancelledError()]
        with self.assertRaises(asyncio.CancelledError):
            await self.cog._dispatch_due()
        self.assertEqual(await self._fired(), [True, False, False])

    async def test_a_new_reminder_with_a_deleted_ones_id_waits_for_its_own_time(self) -> None:
        await self._remind("a", "b")
        later = datetime.now(timezone.utc) + timedelta(days=1)

        async def send(content: str, **_kwargs) -> None:
            async with session_scope() as s:  # what /forget-me and a new reminder come to
                await s.execute(
                    update(Reminder).where(Reminder.content == "b").values(content="new", scheduled_at=later)
                )

        self.send.side_effect = send
        await self.cog._dispatch_due()
        self.assertEqual(self._sent(), ["⏰ a"])
        self.assertEqual(await self._fired(), [True, False])

    async def test_one_deleted_or_cancelled_during_the_batch_is_not_sent(self) -> None:
        await self._remind("a", "b", "c", "d")

        async def send(content: str, **_kwargs) -> None:
            if content == "⏰ a":
                async with session_scope() as s:
                    await s.execute(delete(Reminder).where(Reminder.content == "b"))
                    await s.execute(update(Reminder).where(Reminder.content == "c").values(fired=True))

        self.send.side_effect = send
        await self.cog._dispatch_due()
        self.assertEqual(self._sent(), ["⏰ a", "⏰ d"])
        self.assertEqual(await self._fired(), [True] * 3)


class ReminderTimeTest(_DbCase):
    """The model is asked for UTC, but can write the time with an offset. The offset was
    dropped when the time was stored."""

    async def _set(self, at_iso: str) -> str:
        async with session_scope() as s:
            ctx = ToolContext(session=s, cfg_guild=1, channel_id=1, user_id=1, display_name="Ada")
            return await execute_tool("add_reminder", {"content": "x", "at_iso": at_iso}, ctx)

    async def _stored(self) -> list[datetime]:
        async with session_scope() as s:
            return list(await s.scalars(select(Reminder.scheduled_at)))

    async def test_an_offset_is_converted(self) -> None:
        self.assertIn("2077-06-01 23:30 UTC", await self._set("2077-06-01T18:30:00-05:00"))
        self.assertEqual(await self._stored(), [datetime(2077, 6, 1, 23, 30)])

    async def test_a_time_without_one_is_utc(self) -> None:
        await self._set("2077-06-01T18:30:00")
        await self._set("2077-06-01T18:30:00Z")
        self.assertEqual(await self._stored(), [datetime(2077, 6, 1, 18, 30)] * 2)

    async def test_a_time_past_the_calendars_end_is_refused(self) -> None:
        self.assertIn("I need a time", await self._set("9999-12-31T23:00:00-05:00"))
        self.assertEqual(await self._stored(), [])


if __name__ == "__main__":
    unittest.main()
