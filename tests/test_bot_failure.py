"""Coverage for the bot saying why Discord refused it, and the way back.

Run:  uv run python -m unittest tests.test_bot_failure -v

A crash used to be a log line and nothing else, so every status surface called the bot
"offline". These pin what it says instead: which intents are off (Discord's refusal doesn't
name them), that the reason outlives the crash until a later attempt gets through, and that
reconnecting only restarts a bot Discord will now let in.
"""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from olisar.runtime.server import BotSupervisor, _describe_failure


class BotFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_intents_are_named_from_the_application(self) -> None:
        app = {"id": "1500", "intents_missing": ["message_content"]}
        with patch("olisar.discord_app.inspect", AsyncMock(return_value=app)):
            out = await _describe_failure(discord.PrivilegedIntentsRequired(None), "tok")
        self.assertEqual(out, {"kind": "intents", "missing": ["message_content"], "app_id": "1500"})

    async def test_every_intent_is_named_when_discord_cant_be_asked(self) -> None:
        with patch("olisar.discord_app.inspect", AsyncMock(side_effect=OSError("offline"))), \
                patch("olisar.config.settings.enable_presence_intent", False):
            out = await _describe_failure(discord.PrivilegedIntentsRequired(None), "tok")
        self.assertEqual(out["missing"], ["message_content", "members"])

    async def test_other_failures(self) -> None:
        self.assertEqual(await _describe_failure(discord.LoginFailure("bad"), "tok"), {"kind": "token"})
        out = await _describe_failure(RuntimeError("boom"), "tok")
        self.assertEqual(out, {"kind": "other", "message": "boom"})

    def test_the_error_clears_once_a_later_attempt_is_ready(self) -> None:
        sup = BotSupervisor()
        sup._error = {"kind": "token"}
        sup._bot = SimpleNamespace(is_ready=lambda: False)
        self.assertEqual(sup.error, {"kind": "token"})  # still connecting: keep the reason
        sup._bot = SimpleNamespace(is_ready=lambda: True)
        self.assertIsNone(sup.error)


class ReconnectTests(unittest.IsolatedAsyncioTestCase):
    def _request(self, sup):
        return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(bot_supervisor=sup)))

    async def _reconnect(self, missing: list[str], *, operator: bool = True):
        from api.routers import bot as bot_router

        sup = SimpleNamespace(restart=AsyncMock(), running=False, bot=None, error=None)
        app = {"id": "1500", "intents_missing": missing}
        with patch.object(bot_router.runtime_config, "discord_token", AsyncMock(return_value="tok")), \
                patch("olisar.discord_app.prepare", AsyncMock(return_value=app)):
            out = await bot_router.reconnect(self._request(sup), SimpleNamespace(is_allowlisted=operator, discord_user_id=1))
        return out, sup

    async def test_restarts_once_nothing_is_missing(self) -> None:
        out, sup = await self._reconnect([])
        sup.restart.assert_awaited_once()
        self.assertEqual(out["intents_missing"], [])

    async def test_leaves_the_bot_alone_while_an_intent_is_still_off(self) -> None:
        # Discord would only refuse it again. The operator gets the switch to flip instead.
        out, sup = await self._reconnect(["message_content"])
        sup.restart.assert_not_awaited()
        self.assertEqual((out["intents_missing"], out["app_id"]), (["message_content"], "1500"))

    async def test_only_the_operator(self) -> None:
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            await self._reconnect([], operator=False)
        self.assertEqual(ctx.exception.status_code, 403)


class ConnectWatchdogTests(unittest.IsolatedAsyncioTestCase):
    """Discord can answer a bot asking for an intent it doesn't have with an invalid session
    rather than the 4014 close, and discord.py then identifies again every few seconds,
    forever. The watchdog is what stops that."""

    async def _watch(self, missing: list[str], *, ready: bool = False):
        sup = BotSupervisor()
        sup.connect_grace = 0
        bot = SimpleNamespace(is_ready=lambda: ready, is_closed=lambda: False, close=AsyncMock())
        inspect = AsyncMock(return_value={"id": "1500", "intents_missing": missing})
        with patch("olisar.discord_app.inspect", inspect):
            await sup._watch_connect(bot, "tok")
        return sup, bot, inspect

    async def test_stops_a_bot_missing_an_intent_and_says_why(self) -> None:
        sup, bot, _ = await self._watch(["members"])
        bot.close.assert_awaited_once()
        self.assertEqual(sup._error, {"kind": "intents", "missing": ["members"], "app_id": "1500"})

    async def test_leaves_a_slow_start_alone(self) -> None:
        sup, bot, _ = await self._watch([])
        bot.close.assert_not_awaited()
        self.assertIsNone(sup._error)

    async def test_doesnt_ask_about_a_bot_that_got_in(self) -> None:
        sup, bot, inspect = await self._watch(["members"], ready=True)
        inspect.assert_not_awaited()
        bot.close.assert_not_awaited()

    async def test_asks_again_when_discord_cant_answer(self) -> None:
        """One failed lookup (rate limited, a 5xx, a blip) used to end the watch, and the
        bot went on identifying until Discord reset its token."""
        sup = BotSupervisor()
        sup.connect_grace = 0
        sup.ask_again_after = (0, 0)
        bot = SimpleNamespace(is_ready=lambda: False, is_closed=lambda: False, close=AsyncMock())
        inspect = AsyncMock(side_effect=[
            OSError("429"), RuntimeError("502"), OSError("reset"),
            {"id": "1500", "intents_missing": ["members"]},
        ])
        with patch("olisar.discord_app.inspect", inspect):
            await asyncio.wait_for(sup._watch_connect(bot, "tok"), 5)
        self.assertEqual(inspect.await_count, 4)
        bot.close.assert_awaited_once()
        self.assertEqual(sup._error["missing"], ["members"])

    async def test_stops_asking_once_the_bot_is_in_or_stopped(self) -> None:
        for field in ("ready", "closed"):
            sup = BotSupervisor()
            sup.connect_grace = 0
            sup.ask_again_after = (0,)
            state = {"ready": False, "closed": False}
            bot = SimpleNamespace(
                is_ready=lambda: state["ready"], is_closed=lambda: state["closed"], close=AsyncMock(),
            )

            async def unavailable(_token, field=field):
                state[field] = True  # it gets there while Discord can't be asked
                raise OSError("503")

            with patch("olisar.discord_app.inspect", unavailable):
                await asyncio.wait_for(sup._watch_connect(bot, "tok"), 5)
            bot.close.assert_not_awaited()
            self.assertIsNone(sup._error, field)


class _FakeBot:
    """``OlisarBot`` as the supervisor sees it. ``outcomes`` holds one entry per attempt: what
    ``start`` raises, or None for one that connects and stays up until it's closed."""

    ws = None

    def __init__(self, outcomes: list, made: list) -> None:
        self._outcome = outcomes[len(made)] if len(made) < len(outcomes) else outcomes[-1]
        self._ready = False
        self._closed = asyncio.Event()
        made.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.close()

    def is_ready(self) -> bool:
        return self._ready

    def is_closed(self) -> bool:
        return self._closed.is_set()

    async def close(self) -> None:
        self._ready = False
        self._closed.set()

    async def start(self, _token: str) -> None:
        if self._outcome is None:
            self._ready = True
        elif not isinstance(self._outcome, _ClosedWhileSigningIn):
            raise self._outcome
        await self._closed.wait()
        if self._outcome is not None:
            raise self._outcome


class _ClosedWhileSigningIn(RuntimeError):
    """What discord.py raises when it's closed before it has connected."""


def _http_error(status: int, kind=discord.HTTPException) -> discord.HTTPException:
    return kind(SimpleNamespace(status=status, reason="no"), "no")


class StartingWithoutDiscordTests(unittest.IsolatedAsyncioTestCase):
    """A server that boots before its network is up used to try Discord once and then sit
    there, up and healthy, with its bot offline until somebody started it by hand."""

    async def asyncSetUp(self) -> None:
        self.made: list[_FakeBot] = []
        self.hosting = AsyncMock(return_value="local")
        for patcher in (
            patch("olisar.runtime.server._load_bot_libraries"),
            patch("olisar.runtime.server._apply_runtime_config", AsyncMock()),
            patch("olisar.runtime.server._resolve_token", AsyncMock(return_value="tok")),
            patch("olisar.runtime.server.publish_bot_running", AsyncMock()),
            patch("olisar.runtime_config.hosting_mode", self.hosting),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def start(self, *outcomes, retry_after=(0,)) -> BotSupervisor:
        patcher = patch("bot.client.OlisarBot", lambda: _FakeBot(list(outcomes), self.made))
        patcher.start()
        self.addCleanup(patcher.stop)
        sup = BotSupervisor()
        sup.retry_after = retry_after
        self.addAsyncCleanup(sup.stop)
        await sup.start()
        return sup

    async def until(self, check) -> None:
        async with asyncio.timeout(5):
            while not check():
                await asyncio.sleep(0.01)

    async def test_it_keeps_trying_until_discord_can_be_reached(self) -> None:
        sup = await self.start(OSError("no route to host"), _http_error(503, discord.DiscordServerError), None)
        await self.until(lambda: not sup.running or (sup.bot and sup.bot.is_ready()))
        self.assertTrue(sup.running)
        self.assertEqual(len(self.made), 3)  # discord.py can't start a client twice
        self.assertIsNone(sup.error)

    async def test_a_gateway_that_cant_be_reached_is_tried_again(self) -> None:
        """discord.py's own retry of a first connection that failed raises an AttributeError."""
        client = discord.Client(intents=discord.Intents.none())
        with (
            patch("discord.client.DiscordWebSocket.from_client", AsyncMock(side_effect=OSError("no route"))),
            patch("discord.client.ExponentialBackoff.delay", return_value=0),
            self.assertLogs("discord.client", "ERROR"),
            self.assertRaises(AttributeError) as failed,
        ):
            await client.connect()
        sup = await self.start(failed.exception, retry_after=(60,))
        await self.until(lambda: sup.error or not sup.running)
        self.assertEqual(sup.error, {"kind": "other", "message": "no route", "retrying": True})

    async def test_a_gateway_that_hangs_up_at_once_is_tried_again(self) -> None:
        """discord.py takes a close before the gateway's hello as a cue to reconnect, and trips
        over the same missing socket doing it."""
        client = discord.Client(intents=discord.Intents.none())
        closed = discord.gateway.ReconnectWebSocket(None)
        with (
            patch("discord.client.DiscordWebSocket.from_client", AsyncMock(side_effect=closed)),
            self.assertRaises(AttributeError) as failed,
        ):
            await client.connect()
        with self.assertLogs("olisar.runtime", "WARNING") as logs:
            sup = await self.start(failed.exception, None)
            await self.until(lambda: not sup.running or (sup.bot and sup.bot.is_ready()))
        self.assertIn("Discord closed the connection before it was ready", logs.output[0])
        self.assertTrue(sup.running)
        self.assertEqual(len(self.made), 2)

    async def test_it_says_why_while_it_waits(self) -> None:
        sup = await self.start(OSError("no route to host"), retry_after=(60,))
        await self.until(lambda: sup.error)
        self.assertTrue(sup.running)
        self.assertEqual(sup.error, {"kind": "other", "message": "no route to host", "retrying": True})

    async def test_a_refusal_or_a_bug_isnt_tried_again(self) -> None:
        for outcome, error in (
            (discord.LoginFailure("bad"), {"kind": "token"}),
            (RuntimeError("boom"), {"kind": "other", "message": "boom"}),
        ):
            self.made.clear()
            with self.assertLogs("olisar.runtime", "ERROR"):
                sup = await self.start(outcome)
                await self.until(lambda: not sup.running)
            self.assertEqual((len(self.made), sup.error), (1, error))

    async def test_a_token_reset_while_it_runs_is_a_rejected_token(self) -> None:
        """Discord closes the connection with 4004, which was shown as a raw close code."""
        from bot.client import OlisarBot

        closed = discord.ConnectionClosed(SimpleNamespace(close_code=4004), shard_id=None)
        ws = SimpleNamespace(open=False, close=AsyncMock(), poll_event=AsyncMock(side_effect=closed))
        with patch.object(OlisarBot, "login", AsyncMock()), \
                patch("discord.client.DiscordWebSocket.from_client", AsyncMock(return_value=ws)), \
                self.assertLogs("olisar.runtime", "ERROR"):
            sup = BotSupervisor()
            await sup.start()
            await self.until(lambda: not sup.running)
        self.assertEqual(sup.error, {"kind": "token"})

    async def test_a_refusal_after_a_retry_is_final(self) -> None:
        with self.assertLogs("olisar.runtime", "ERROR"):
            sup = await self.start(OSError("offline"), discord.LoginFailure("bad"))
            await self.until(lambda: not sup.running)
        self.assertEqual((len(self.made), sup.error), (2, {"kind": "token"}))

    async def test_switching_it_off_ends_the_wait(self) -> None:
        sup = await self.start(OSError("offline"), retry_after=(0.05,))
        await self.until(lambda: sup.error)
        await sup.stop()
        tried = len(self.made)
        await asyncio.sleep(0.15)
        self.assertEqual(len(self.made), tried)
        self.assertFalse(sup.running)
        self.assertIsNone(sup.error, "it was switched off, so it isn't trying")

    async def test_switching_it_off_mid_sign_in_isnt_a_failure(self) -> None:
        sup = await self.start(_ClosedWhileSigningIn("Session is closed"))
        await self.until(lambda: self.made)
        await sup.stop()
        await asyncio.sleep(0.05)
        self.assertEqual((len(self.made), sup.error), (1, None))

    async def test_a_bot_that_moved_to_a_server_meanwhile_stays_off_here(self) -> None:
        sup = await self.start(OSError("offline"), retry_after=(0.05,))
        await self.until(lambda: sup.error)
        self.hosting.return_value = "server"
        await self.until(lambda: not sup.running)
        self.assertEqual((len(self.made), sup.error), (1, None))

    async def test_the_watchdogs_reason_outlives_the_close_it_causes(self) -> None:
        app = {"id": "1500", "intents_missing": ["members"]}
        with patch("olisar.discord_app.inspect", AsyncMock(return_value=app)), \
                patch.object(BotSupervisor, "connect_grace", 0):
            sup = await self.start(_ClosedWhileSigningIn("Session is closed"))
            await self.until(lambda: not sup.running)
        self.assertEqual(sup.error, {"kind": "intents", "missing": ["members"], "app_id": "1500"})
        self.assertEqual(len(self.made), 1)


if __name__ == "__main__":
    unittest.main()
