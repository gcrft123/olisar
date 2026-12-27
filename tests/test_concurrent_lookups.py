"""Lookups the model asks for in one turn run at the same time.

Run:  uv run python -m unittest tests.test_concurrent_lookups -v

They used to run one after another, so three five-second web searches took fifteen. The rest
of a turn's calls still run in the order the model gave, and running at once doesn't let a
server past its search cap."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from google.genai import types

from olisar import pipeline, runtime_config, runtime_keys, tools
from olisar.db import engine
from olisar.db.engine import session_scope
from olisar.db.models import GuildConfig
from olisar.gemini.quota import quota_day
from olisar.guild_setup import ensure_guild_defaults
from scripts.init_db import create_schema

GUILD = 10


def _turn(*calls: tuple[str, dict]):
    parts = [types.Part(function_call=types.FunctionCall(name=n, args=a)) for n, a in calls]
    return types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=parts), finish_reason="STOP")])


def _text(text: str):
    return types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=[types.Part(text=text)]), finish_reason="STOP")])


class _Search:
    """get_gemini().search, recording how many ran at once."""

    def __init__(self, delay: float = 0.05) -> None:
        self.now = self.most = self.ran = 0
        self.delay = delay
        self.together: asyncio.Barrier | None = None  # wait here for this many to be running

    async def __call__(self, query):
        self.now += 1
        self.ran += 1
        self.most = max(self.most, self.now)
        try:
            if self.together is not None:
                async with asyncio.timeout(10):
                    await self.together.wait()
            await asyncio.sleep(self.delay)
            if query == "boom":
                raise RuntimeError("boom")
            return f"about {query}", []
        finally:
            self.now -= 1


class ConcurrentLookups(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine.pin_database(str(Path(tmp.name) / "bot.db"))
        runtime_config.invalidate()
        await create_schema()
        await self._cap(50)
        self.search = _Search()
        for p in (
            patch.object(tools, "get_gemini", lambda: SimpleNamespace(search=self.search)),
            patch.object(tools, "get_rate_limiter", lambda: SimpleNamespace(paid=False)),
        ):
            p.start()
            self.addCleanup(p.stop)

    async def asyncTearDown(self) -> None:
        for path in list(engine._engines):
            await engine.reset_engine(path)
        engine.pin_database(None)
        runtime_config.invalidate()
        runtime_keys.invalidate()

    async def _cap(self, n: int) -> None:
        async with session_scope() as s:
            await ensure_guild_defaults(s, GUILD, name="Home")
            cfg = await s.get(GuildConfig, GUILD)
            cfg.grounding_enabled, cfg.grounding_daily_cap = True, n

    async def _reply(self, *calls, **ctx_args) -> list[str]:
        """Run a reply whose first turn makes ``calls``; what each was answered with."""
        contents: list = []
        client = SimpleNamespace(
            generate_with_tools=AsyncMock(side_effect=[_turn(*calls), _text("done")]))
        async with session_scope() as s:
            self.ctx = tools.ToolContext(
                session=s, cfg_guild=GUILD, channel_id=1, user_id=2, display_name="Ann",
                in_guild=True, **ctx_args,
            )
            with patch.object(pipeline, "get_gemini", lambda: client):
                await pipeline._run_tool_loop(contents, "", None, self.ctx)
        parts = [p.function_response for c in contents if c.role == "user" for p in c.parts]
        self.assertEqual([p.name for p in parts], [name for name, _ in calls])
        return [p.response["result"] for p in parts]

    async def _used(self) -> int:
        async with session_scope() as s:
            return await tools._searches_used(s, GUILD, quota_day())

    async def test_searches_in_one_turn_overlap_and_answer_in_order(self):
        self.search.together = asyncio.Barrier(3)
        out = await self._reply(*[("web_search", {"query": q}) for q in "abc"])
        self.assertEqual(self.search.most, 3)
        self.assertEqual(out, ["about a", "about b", "about c"])
        self.assertEqual(self.ctx.tools_run, ["web_search"] * 3)
        self.assertEqual(await self._used(), 3)

    async def test_no_connection_is_held_while_google_searches(self):
        """The reply's session and each search's used to keep theirs, so eight replies with
        three searches each ran the pool dry and waited 30 seconds for it."""
        held = []
        all_searching = asyncio.Barrier(3)

        async def search(query):
            async with asyncio.timeout(10):
                if await all_searching.wait() == 0:
                    held.append(engine.get_engine().pool.checkedout())
                await all_searching.wait()  # none finishes, and counts itself, before that
            return "found", []

        with patch.object(tools, "get_gemini", lambda: SimpleNamespace(search=search)):
            async with session_scope() as s:
                await s.get(GuildConfig, GUILD)
                self.assertEqual(engine.get_engine().pool.checkedout(), 1)
                ctx = tools.ToolContext(session=s, cfg_guild=GUILD, channel_id=1, user_id=2,
                                        display_name="Ann", in_guild=True)
                calls = [types.FunctionCall(name="web_search", args={"query": q}) for q in "abc"]
                await pipeline._run_calls(calls, ctx)
        self.assertEqual(held, [0])

    async def test_the_cap_on_calls_per_reply_still_holds(self):
        out = await self._reply(*[("web_search", {"query": q}) for q in "abcde"])
        self.assertEqual(self.search.ran, pipeline.LOOKUP_CALL_CAP)
        self.assertEqual(out[:3], ["about a", "about b", "about c"])
        self.assertTrue(all("about" not in o for o in out[3:]))

    async def test_the_servers_search_cap_holds_with_room_for_one(self):
        await self._cap(1)
        out = await self._reply(*[("web_search", {"query": q}) for q in "abc"])
        self.assertEqual(self.search.ran, 1)
        self.assertEqual(out[0], "about a")
        self.assertEqual(await self._used(), 1)

    async def test_nothing_is_left_counted_as_running(self):
        await self._reply(("web_search", {"query": "boom"}), ("web_search", {"query": "a"}))
        self.assertEqual(tools._searching[GUILD], 0)
        self.assertEqual(await self._used(), 1)

    async def test_actions_keep_their_place_between_lookups(self):
        order: list[str] = []

        async def run(name, args, ctx):
            order.append(f"start {args['n']}")
            await asyncio.sleep(0.02)
            order.append(f"end {args['n']}")
            return args["n"]

        with patch.object(pipeline, "execute_tool", run):
            out = await self._reply(
                ("web_search", {"n": "1"}), ("search_messages", {"n": "2"}),
                ("react", {"n": "3"}), ("react", {"n": "4"}), ("recall_memory", {"n": "5"}),
            )
        self.assertEqual(out, list("12345"))
        self.assertEqual(order, [
            "start 1", "start 2", "end 1", "end 2",
            "start 3", "end 3", "start 4", "end 4", "start 5", "end 5",
        ])

    async def test_each_lookup_has_a_session_to_itself(self):
        seen = []

        async def run(name, args, ctx):
            seen.append(ctx.session)
            await asyncio.sleep(0.01)
            return "ok"

        with patch.object(pipeline, "execute_tool", run):
            await self._reply(("web_search", {}), ("recall_memory", {}))
        self.assertEqual(len({id(s) for s in [*seen, self.ctx.session]}), 3)

    async def test_a_tool_behind_the_pin_or_an_extension_runs_alone(self):
        self.search.delay = 0.02
        calls = [("web_search", {"query": q}) for q in "ab"]
        with patch.object(pipeline.toolpin, "gated_tools", lambda: frozenset({"web_search"})), \
                patch.object(tools.toolpin, "gate", AsyncMock(return_value="")):
            await self._reply(*calls)
        self.assertEqual(self.search.most, 1)

        async def handler(args, ctx):
            return await self.search(args["query"])

        await self._reply(*calls, extension_tools={"web_search": handler})
        self.assertEqual(self.search.most, 1)

    async def test_no_lookup_is_covered_by_a_pin_action(self):
        """_runs_alongside only looks at OLISAR_PIN_GATED_TOOLS."""
        for covered in pipeline.toolpin.ACTIONS.values():
            self.assertFalse(covered & tools.LOOKUP_TOOLS)

    async def test_a_failure_waits_for_the_others(self):
        finished = []

        async def run(name, args, ctx):
            if args["n"] == 1:
                raise RuntimeError("boom")
            await asyncio.sleep(0.03)
            finished.append(args["n"])
            return "ok"

        with patch.object(pipeline, "execute_tool", run), self.assertRaises(RuntimeError):
            await self._reply(("web_search", {"n": 1}), ("recall_memory", {"n": 2}))
        self.assertEqual(finished, [2])


if __name__ == "__main__":
    unittest.main()
