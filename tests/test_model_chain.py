"""The fallback chain: what it starts on, and which errors move it along.

Run:  uv run python -m unittest tests.test_model_chain -v

Both behaviours come out of the blank-fallback incident. The chain started on an
auto-updating alias, so a provider-side change altered request validation under a
running bot; and a 400 was all-or-nothing, so there was no way to say "this model
can't do that" without also saying it about a request that is simply wrong.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import unittest

from google.genai import errors as genai_errors

from olisar.config import settings
from olisar.db.models import GuildConfig
from olisar.gemini.client import _MODEL_RETIRED, _is_capability_400
from olisar.gemini.models import (
    DEFAULT_CHAT_MODEL,
    DEFAULT_LITE_MODEL,
    DEFAULT_VISION_MODEL,
    IMAGE_RANKED_NAMES,
    LEGACY_DEFAULT_CHAT_MODEL,
    RANKED_NAMES,
    image_model_chain,
    model_chain,
)

# Retired upstream: generateContent answers 404 "no longer available". models.get still
# returns metadata for them, so only a real generation reveals it — which is how these sat
# in the chains unnoticed, one of them heading the vision chain.
RETIRED = ("gemini-2.0-flash", "gemini-2.0-flash-lite")

# How long a scripted model takes to answer when it's stuck: far past any test's timeout.
SLOW = 30.0


class _Err(genai_errors.APIError):
    """A real APIError — the chain's handler catches that type specifically — built
    without the SDK's response plumbing, since only code/message/details are read."""

    def __init__(self, code: int, message: str) -> None:
        Exception.__init__(self, message)  # bypass APIError's response parsing
        self.code = code
        self.message = message
        self.details = None
        self.status = None


class PinnedDefaultTests(unittest.TestCase):
    def test_no_alias_is_the_default_anywhere(self):
        """Four places used to spell this default; none of them may say `-latest`."""
        self.assertNotIn("latest", DEFAULT_CHAT_MODEL)
        self.assertNotIn("latest", DEFAULT_LITE_MODEL)
        self.assertNotIn("latest", settings.gemini_chat_model)
        self.assertNotIn("latest", settings.gemini_lite_model)
        self.assertNotIn("latest", GuildConfig.__table__.c.default_model.default.arg)

    def test_the_column_default_replies_as_the_constant(self):
        """A new server starts on Automatic, which replies exactly as DEFAULT_CHAT_MODEL
        does while model routing is off: the same chain from the same head."""
        from olisar.gemini.models import AUTO, model_chain

        self.assertEqual(GuildConfig.__table__.c.default_model.default.arg, AUTO)
        self.assertEqual(settings.gemini_chat_model, DEFAULT_CHAT_MODEL)
        self.assertEqual(model_chain(AUTO), model_chain(DEFAULT_CHAT_MODEL))

    def test_chain_starts_on_the_pinned_model(self):
        self.assertEqual(RANKED_NAMES[0], DEFAULT_CHAT_MODEL)

    def test_aliases_are_kept_but_demoted(self):
        """Still reachable — an alias resolves when a pinned model is retired — but never
        first, and always below the concrete model they shadow."""
        for alias, pinned in (
            ("gemini-flash-latest", "gemini-3.8-flash"),
            ("gemini-flash-lite-latest", "gemini-3.5-flash-lite"),
        ):
            with self.subTest(alias=alias):
                self.assertIn(alias, RANKED_NAMES)
                self.assertGreater(RANKED_NAMES.index(alias), RANKED_NAMES.index(pinned))

    def test_a_retired_model_starts_where_its_replacement_does(self):
        """A GEMINI_CHAT_MODEL or stored default naming a model Google is turning off
        must not keep it at the head of every reply."""
        from olisar.gemini.models import RETIRED

        for old, new in RETIRED.items():
            with self.subTest(retired=old):
                self.assertNotIn(old, RANKED_NAMES)
                self.assertIn(new, RANKED_NAMES)
                self.assertEqual(model_chain(old), model_chain(new))

    def test_legacy_default_is_still_a_real_chain_entry(self):
        """The migration moves guilds off it, so it has to remain selectable."""
        self.assertIn(LEGACY_DEFAULT_CHAT_MODEL, RANKED_NAMES)

    def test_chain_has_no_duplicates(self):
        self.assertEqual(len(RANKED_NAMES), len(set(RANKED_NAMES)))
        self.assertEqual(len(IMAGE_RANKED_NAMES), len(set(IMAGE_RANKED_NAMES)))

    def test_chain_from_the_default_covers_everything_below_it(self):
        self.assertEqual(model_chain(DEFAULT_CHAT_MODEL), RANKED_NAMES)

    def test_lite_default_starts_the_lite_half(self):
        chain = model_chain(DEFAULT_LITE_MODEL)
        self.assertEqual(chain[0], DEFAULT_LITE_MODEL)
        self.assertTrue(all("lite" in m for m in chain), chain)


class RetiredModelTests(unittest.TestCase):
    def test_no_chain_still_lists_a_retired_model(self):
        for name in RETIRED:
            with self.subTest(model=name):
                self.assertNotIn(name, RANKED_NAMES)
                self.assertNotIn(name, IMAGE_RANKED_NAMES)

    def test_the_vision_chain_does_not_start_on_a_retired_model(self):
        """It did, and because a 404 raised, every image description failed outright."""
        self.assertNotIn(DEFAULT_VISION_MODEL, RETIRED)
        self.assertEqual(image_model_chain()[0], DEFAULT_VISION_MODEL)
        self.assertEqual(settings.gemini_vision_model, DEFAULT_VISION_MODEL)

    def test_every_vision_model_is_reachable_from_the_rate_limiter(self):
        """rpm_for falls back to a default, but a vision model absent from the RPM table
        would silently get chat's throttle — worth catching if the chains drift apart."""
        from olisar.gemini.models import rpm_for

        for name in IMAGE_RANKED_NAMES:
            with self.subTest(model=name):
                self.assertGreater(rpm_for(name), 0)

    def test_a_retirement_is_its_own_status_code(self):
        """404 must not be lumped in with the transient 5xx or read as a capability gap —
        it needs a long cooldown, since retirement doesn't clear in fifteen seconds."""
        from olisar.gemini.client import _TRANSIENT_5XX

        self.assertEqual(_MODEL_RETIRED, 404)
        self.assertNotIn(_MODEL_RETIRED, _TRANSIENT_5XX)
        self.assertFalse(_is_capability_400(_Err(404, "no longer available")))


class Capability400Tests(unittest.TestCase):
    def test_the_role_bug_is_not_treated_as_a_capability_gap(self):
        """The regression that started all of this. Every model rejects it, so falling
        through the chain would spend nine requests and still return the blank fallback."""
        exc = _Err(400, (
            "Role 'tool' is not supported. Please use a valid role: SYSTEM, SYSTEM_1, "
            "USER, ASSISTANT, DEVELOPER, CONTEXT, USER_CONTEXT, MODEL, USER."
        ))
        self.assertFalse(_is_capability_400(exc))

    def test_other_request_shape_errors_still_raise(self):
        for msg in (
            "Invalid JSON payload received. Unknown name \"contents\".",
            "contents.parts must not be empty",
            "API key not valid. Please pass a valid API key.",
            "Please use a valid role",
        ):
            with self.subTest(msg=msg):
                self.assertFalse(_is_capability_400(_Err(400, msg)))

    def test_feature_gaps_fall_through(self):
        for msg in (
            "Search Grounding is not supported for this model.",
            "google_search is not supported for this model",
            "thinking_config is not supported by this model",
            "Setting thinking_budget is not supported",
            "code_execution is not enabled for this model",
            "response_schema is not supported",
            "response_mime_type application/json is unsupported here",
            "tool_config is not supported for this model",
            "url_context is not available for this model",
        ):
            with self.subTest(msg=msg):
                self.assertTrue(_is_capability_400(_Err(400, msg)))

    def test_only_400s_qualify(self):
        """A 429/503 mentioning a feature must keep its own handling, not this one."""
        for code in (429, 500, 503, 404):
            with self.subTest(code=code):
                self.assertFalse(_is_capability_400(_Err(code, "google_search is not supported")))

    def test_classification_is_case_insensitive(self):
        self.assertTrue(_is_capability_400(_Err(400, "GOOGLE_SEARCH IS NOT SUPPORTED")))

    def test_an_error_without_a_code_is_not_a_capability_gap(self):
        self.assertFalse(_is_capability_400(Exception("google_search is not supported")))


class ChainWalkTests(unittest.IsolatedAsyncioTestCase):
    """How _raw_generate actually reacts, walking a scripted chain."""

    @contextlib.contextmanager
    def _scripted(self, outcomes: dict[str, object], attempted: list[str], *, limiter=None):
        """A GeminiClient whose models each raise their scripted error, take SLOW seconds
        to answer, or answer. Each model it asks is added to ``attempted``."""
        from unittest.mock import AsyncMock, MagicMock, patch

        from olisar.gemini.client import GeminiClient

        async def fake_generate(*, model, contents, config):
            attempted.append(model)
            outcome = outcomes[model]
            if isinstance(outcome, Exception):
                raise outcome
            if isinstance(outcome, float):
                await asyncio.sleep(outcome)
            resp = MagicMock()
            resp.usage_metadata = None
            resp.function_calls = []
            resp.candidates = []
            resp.text = f"answer from {model}"
            resp.__served__ = model
            return resp

        client = GeminiClient()
        sdk = MagicMock()
        sdk.aio.models.generate_content = AsyncMock(side_effect=fake_generate)
        if limiter is None:
            limiter = MagicMock()
            limiter.state.return_value = "ok"

        with patch.object(GeminiClient, "aclient", AsyncMock(return_value=sdk)), patch(
            "olisar.gemini.client.get_rate_limiter", return_value=limiter
        ), patch("olisar.gemini.client.record_usage", new=AsyncMock()):
            yield client

    async def _walk(self, outcomes: dict[str, object], *, limiter=None, timeout: float | None = None, hedge_after: float | None = None):
        """Run the chain. Returns (served_model, attempted_models)."""
        from unittest.mock import MagicMock

        attempted: list[str] = []
        with self._scripted(outcomes, attempted, limiter=limiter) as client:
            resp = await client._raw_generate(
                contents=[], config=MagicMock(), model=RANKED_NAMES[0],
                chain=list(outcomes), thinking_budget=None, timeout=timeout,
                hedge_after=hedge_after,
            )
        return resp.__served__, attempted

    async def test_a_retired_model_hands_off_to_the_next_one(self):
        """The bug: this raised, so a dead entry killed the request instead of degrading."""
        served, attempted = await self._walk({
            "dead": _Err(404, "This model models/dead is no longer available."),
            "alive": None,
        })
        self.assertEqual(served, "alive")
        self.assertEqual(attempted, ["dead", "alive"])

    async def test_a_capability_400_hands_off_to_the_next_one(self):
        served, _ = await self._walk({
            "no-search": _Err(400, "google_search is not supported for this model"),
            "alive": None,
        })
        self.assertEqual(served, "alive")

    async def test_a_malformed_request_stops_at_the_first_model(self):
        """Every model would reject it, so nine more attempts help nobody."""
        with self.assertRaises(_Err):
            await self._walk({
                "first": _Err(400, "Role 'tool' is not supported. Please use a valid role"),
                "second": None,
            })

    async def test_the_preferred_model_is_used_when_it_works(self):
        served, attempted = await self._walk({"first": None, "second": None})
        self.assertEqual(served, "first")
        self.assertEqual(attempted, ["first"])

    async def test_a_model_that_doesnt_answer_in_time_hands_off_to_the_next_one(self):
        """Under load Google can take minutes to answer rather than refuse with a 503. A
        replay waited almost four minutes on one such answer."""
        served, attempted = await self._walk({"stuck": SLOW, "alive": None}, timeout=0.05)
        self.assertEqual(served, "alive")
        self.assertEqual(attempted, ["stuck", "alive"])

    async def test_without_a_timeout_a_slow_model_is_waited_for(self):
        served, _ = await self._walk({"slow": 0.05, "alive": None})
        self.assertEqual(served, "slow")

    async def test_google_never_answering_ends_the_request(self):
        """Through the real SDK, to a server that takes the request and says nothing. With no
        limit of its own, a call like this kept its place in line until a restart."""
        from unittest.mock import AsyncMock, patch

        from olisar.gemini.client import GeminiClient
        from olisar.gemini.rate_limiter import RateLimiter

        asked: list[str] = []

        async def say_nothing(reader, writer):
            with contextlib.suppress(asyncio.IncompleteReadError):
                asked.append((await reader.readuntil(b"\r\n\r\n")).decode().lower())
                await reader.read()
            writer.close()

        server = await asyncio.start_server(say_nothing, "127.0.0.1", 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        port = server.sockets[0].getsockname()[1]
        limiter = RateLimiter()
        client = GeminiClient()
        with patch.dict("os.environ", {"GOOGLE_GEMINI_BASE_URL": f"http://127.0.0.1:{port}"}), \
                patch("olisar.gemini.client.runtime_keys.gemini_api_key", AsyncMock(return_value="k")), \
                patch("olisar.gemini.client.tier.refresh_soon"), \
                patch("olisar.gemini.client.get_rate_limiter", return_value=limiter), \
                patch("olisar.gemini.client.REQUEST_TIMEOUT", 0.5):
            self.addAsyncCleanup(client.aclose)
            with self.assertRaisesRegex(TimeoutError, "also-stuck didn't answer within"):
                async with asyncio.timeout(5):
                    await client.generate(
                        contents=["hi"], system_instruction="", chain=["stuck", "also-stuck"],
                    )
        self.assertEqual(len(asked), 2)
        self.assertIn("x-server-timeout: 1\r\n", asked[0])  # Google is told in whole seconds

    async def test_a_model_waited_on_to_the_limit_isnt_asked_by_the_next_request(self):
        from olisar.gemini.rate_limiter import RateLimiter

        limiter = RateLimiter()
        served, _ = await self._walk({"stuck": TimeoutError(), "alive": None}, limiter=limiter)
        self.assertEqual(served, "alive")
        self.assertGreater(limiter.back_in("stuck"), 60)

    async def test_a_quick_task_moves_on_from_a_model_that_doesnt_answer(self):
        """Judging whether to join in, or picking a reaction, holds a place other servers are
        waiting for, and a member waits on a catch-up or a picture being described."""
        from unittest.mock import AsyncMock, MagicMock, patch

        from types import SimpleNamespace as NS

        from olisar import catchup, proactivity
        from olisar.gemini import client as client_mod

        said = NS(author_id=1, author_is_bot=False, author_name="Ana", content="hi", summary="hi")
        session = AsyncMock()
        session.scalar.return_value = None
        session.scalars.side_effect = lambda *_: MagicMock(**{"all.return_value": [said]})
        tasks = {
            "classify": (proactivity, "QUICK_TIMEOUT", lambda _c: proactivity.classify("hi")),
            "react": (proactivity, "QUICK_TIMEOUT", lambda _c: proactivity.pick_reaction_emoji("hi")),
            "catch-up": (catchup, "QUICK_TIMEOUT", lambda _c: catchup.generate_catchup(
                session, guild_id=1, channel_id=1, user_id=1)),
            "caption": (client_mod, "CAPTION_TIMEOUT",
                        lambda c: c.caption_images([(b"x", "image/png")], instruction="look")),
        }
        for name, (module, limit, ask) in tasks.items():
            with self.subTest(name):
                attempted: list[str] = []
                chain = ["stuck", "alive"]
                with self._scripted({"stuck": SLOW, "alive": None}, attempted) as client, \
                        patch.object(module, limit, 0.05), \
                        patch("olisar.gemini.client.model_chain", return_value=chain), \
                        patch("olisar.gemini.client.image_model_chain", return_value=chain), \
                        patch.object(proactivity, "get_gemini", return_value=client), \
                        patch.object(catchup, "get_gemini", return_value=client), \
                        patch.object(catchup, "name_map", AsyncMock(return_value={})), \
                        patch.object(catchup, "persona_name", AsyncMock(return_value="Olisar")):
                    await asyncio.wait_for(ask(client), 2)
                self.assertEqual(attempted, chain)

    async def test_a_search_that_doesnt_finish_costs_no_model(self):
        """A slow search says nothing about how the model does at replies, which use it too."""
        from unittest.mock import patch

        from olisar.gemini.models import SEARCH_FREE_CHAIN
        from olisar.gemini.rate_limiter import RateLimiter

        limiter = RateLimiter()
        attempted: list[str] = []
        with self._scripted(dict.fromkeys(SEARCH_FREE_CHAIN, SLOW), attempted, limiter=limiter) as client, \
                patch("olisar.gemini.client.SEARCH_TIMEOUT", 0.05):
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(client.search("q"), 2)
            self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(attempted, [SEARCH_FREE_CHAIN[0]])
        self.assertEqual(limiter.state(SEARCH_FREE_CHAIN[0]), "ok")

    async def test_a_chain_where_nobody_answers_in_time_says_so(self):
        with self.assertRaisesRegex(TimeoutError, "didn't answer within"):
            await self._walk({"stuck": SLOW, "also-stuck": SLOW}, timeout=0.05)

    async def test_an_overloaded_model_isnt_asked_again_by_its_alias(self):
        """gemini-flash-latest is gemini-3.8-flash under another name. A replay's judge
        fell back from one to the other after a 503 and waited three minutes on the same
        overload; the next model along answers instead."""
        from olisar.gemini.rate_limiter import RateLimiter

        for name, failure, timeout in (("503", _Err(503, "The model is overloaded."), None), ("timeout", SLOW, 0.05)):
            with self.subTest(name):
                served, attempted = await self._walk(
                    {"gemini-3.8-flash": failure, "gemini-flash-latest": None, "gemini-3.6-flash": None},
                    limiter=RateLimiter(), timeout=timeout,
                )
                self.assertEqual(served, "gemini-3.6-flash")
                self.assertEqual(attempted, ["gemini-3.8-flash", "gemini-3.6-flash"])

    async def test_a_model_that_timed_out_isnt_asked_by_the_next_reply(self):
        """It used to be skipped for 15 seconds, so on most servers the next message waited
        out the same slow model again."""
        from unittest.mock import patch

        from olisar.gemini.rate_limiter import RateLimiter

        limiter = RateLimiter()
        with patch("olisar.gemini.client._LONG_WAIT", 0.05):
            await self._walk({"stuck": SLOW, "alive": None}, limiter=limiter, timeout=0.05)
        self.assertGreater(limiter.back_in("stuck"), 60)

    async def test_a_quick_checks_timeout_rests_the_model_only_briefly(self):
        """Replies use the same models, and 5 seconds is an ordinary wait for one."""
        from olisar.gemini.rate_limiter import RateLimiter

        limiter = RateLimiter()
        await self._walk({"stuck": SLOW, "alive": None}, limiter=limiter, timeout=0.05)
        self.assertTrue(0 < limiter.back_in("stuck") <= 15)

    async def test_a_slow_model_is_overtaken_by_the_next(self):
        from olisar.gemini.rate_limiter import RateLimiter

        limiter = RateLimiter()
        served, attempted = await self._walk(
            {"slow": SLOW, "alive": None, "unneeded": None}, limiter=limiter, hedge_after=0.05,
        )
        self.assertEqual(served, "alive")
        self.assertEqual(attempted, ["slow", "alive"])
        self.assertGreater(limiter.back_in("slow"), 60)

    async def test_a_slow_model_that_answers_first_is_still_used(self):
        """And the model asked alongside it, which did nothing wrong, isn't rested."""
        from olisar.gemini.rate_limiter import RateLimiter

        limiter = RateLimiter()
        served, attempted = await self._walk(
            {"slowish": 0.3, "stuck": SLOW}, limiter=limiter, hedge_after=0.2,
        )
        self.assertEqual(served, "slowish")
        self.assertEqual(attempted, ["slowish", "stuck"])
        self.assertEqual(limiter.state("stuck"), "ok")
        self.assertEqual(limiter.state("slowish"), "ok")

    async def test_a_slow_model_isnt_raced_against_its_own_alias(self):
        """gemini-flash-latest is gemini-3.8-flash: asked alongside it, both hung."""
        served, attempted = await self._walk(
            {"gemini-3.8-flash": SLOW, "gemini-flash-latest": SLOW, "gemini-3.6-flash": None},
            hedge_after=0.05,
        )
        self.assertEqual(served, "gemini-3.6-flash")
        self.assertEqual(attempted, ["gemini-3.8-flash", "gemini-3.6-flash"])

    async def test_a_prompt_answer_asks_nobody_else(self):
        served, attempted = await self._walk({"quick": None, "spare": None}, hedge_after=0.5)
        self.assertEqual((served, attempted), ("quick", ["quick"]))

    async def test_a_hedge_that_fails_hands_on_to_the_next_model(self):
        served, attempted = await self._walk(
            {"slow": SLOW, "busy": _Err(503, "overloaded"), "alive": None}, hedge_after=0.05,
        )
        self.assertEqual(served, "alive")
        self.assertEqual(attempted, ["slow", "busy", "alive"])

    async def test_never_more_than_two_models_at_once(self):
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(self._walk(
                {"a": SLOW, "b": SLOW, "c": None}, hedge_after=0.05,
            ), 0.4)

    async def test_the_last_model_in_the_chain_is_waited_for(self):
        served, _ = await self._walk({"only": 0.15}, hedge_after=0.05)
        self.assertEqual(served, "only")

    async def test_a_rejection_by_the_second_model_leaves_the_first_to_answer(self):
        served, _ = await self._walk(
            {"slow": 0.3, "rejects": _Err(400, "Role 'tool' is not supported.")},
            hedge_after=0.05,
        )
        self.assertEqual(served, "slow")

    async def test_a_wrong_request_still_raises_when_neither_answers(self):
        with self.assertRaises(_Err) as raised:
            await self._walk(
                {
                    "slow": SLOW, "rejects": _Err(400, "Role 'tool' is not supported."),
                    "never asked": None,
                },
                hedge_after=0.05, timeout=0.3,
            )
        self.assertEqual(raised.exception.code, 400)

    async def test_a_reply_moves_on_from_a_model_that_doesnt_answer_in_time(self):
        """2026-11-09: Gemini 3.8 Flash took up to 6.5 minutes on each DM reply while 3.6
        Flash answered in seconds. A reply now gives each model REPLY_ATTEMPT_TIMEOUT."""
        from unittest.mock import patch

        from olisar.pipeline import _run_tool_loop
        from olisar.tools import ToolContext

        attempted: list[str] = []
        ctx = ToolContext(
            session=None, cfg_guild=0, channel_id=0, user_id=0, display_name="tester",
        )
        with self._scripted({"stuck": SLOW, "alive": None}, attempted) as client, patch(
            "olisar.pipeline.get_gemini", return_value=client
        ), patch("olisar.pipeline.REPLY_ATTEMPT_TIMEOUT", 0.05), patch(
            "olisar.gemini.client.model_chain", return_value=["stuck", "alive"]
        ):
            out = await _run_tool_loop([], "sys", "stuck", ctx, tools=[])
        self.assertEqual(out, "answer from alive")
        self.assertEqual(attempted, ["stuck", "alive"])


if __name__ == "__main__":
    unittest.main()
