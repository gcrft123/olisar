"""What a reply waits for in the embedding model, and what it doesn't.

Run:  uv run python -m unittest tests.test_embedding_waits -v

Every reply embeds its message for recall. That request used to queue like background
indexing does: up to two minutes behind a 429, and up to one behind a batch of freshly
indexed messages, with the member waiting. Also covered: a daily refusal recorded from
inside a caller's own transaction, and the connection kept open to Google.
"""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from google.genai import errors as genai_errors
from sqlalchemy import select, text

from olisar.config import settings
from olisar.db import engine
from olisar.db.models import Base, GeminiUsage
from olisar.gemini import embeddings
from olisar.gemini import rate_limiter as rl
from olisar.gemini.client import _KEEPALIVE_SECONDS, GeminiClient
from olisar.gemini.rate_limiter import RateLimiter, RateLimitExceeded

MODEL = settings.gemini_embed_model


def _error(code: int, retry: str | None = None):
    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry}] if retry else []
    return genai_errors.APIError(
        code, {"error": {"code": code, "message": "no", "status": "X", "details": details}}
    )


class QueryWaitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.limiter = RateLimiter()
        self.asked: list[list[str]] = []
        self.outcome: Exception | float | None = None
        embeddings._QUERY_CACHE.clear()
        self.addCleanup(embeddings._QUERY_CACHE.clear)

        async def embed_content(*, model, contents, config):
            self.asked.append(list(contents))
            if isinstance(self.outcome, Exception):
                raise self.outcome
            if self.outcome:
                await asyncio.sleep(self.outcome)
            return NS(embeddings=[NS(values=[3.0, 4.0]) for _ in contents])

        sdk = NS(aio=NS(models=NS(embed_content=embed_content)))
        for target, new in (
            ("get_gemini", lambda: NS(aclient=AsyncMock(return_value=sdk))),
            ("get_rate_limiter", lambda: self.limiter),
            ("record_usage", AsyncMock()),
        ):
            patcher = patch.object(embeddings, target, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def _refused_quickly(self):
        start = time.monotonic()
        with self.assertRaises(RateLimitExceeded):
            await asyncio.wait_for(embeddings.embed_query("hi"), 3)
        self.assertLess(time.monotonic() - start, 2)

    async def test_a_parked_model_isnt_waited_out(self):
        self.limiter.penalize(MODEL)
        await self._refused_quickly()
        self.assertEqual(self.asked, [])

    async def test_a_full_minute_isnt_waited_out(self):
        await self.limiter.acquire(MODEL, n=100)
        await self._refused_quickly()

    async def test_indexing_leaves_room_for_a_reply(self):
        """Two batches used to fill a free key's minute."""
        await embeddings.embed_documents(["x"] * embeddings.BATCH_SIZE)
        await embeddings.embed_documents(["x"] * embeddings.BATCH_SIZE)
        with self.assertRaises(asyncio.TimeoutError):  # a third waits, as indexing may
            await asyncio.wait_for(embeddings.embed_documents(["x"]), 0.2)
        self.assertEqual(await asyncio.wait_for(embeddings.embed_query("hi"), 1), [0.6, 0.8])

    async def test_a_slow_answer_is_given_up_on_and_the_next_reply_doesnt_repeat_it(self):
        self.outcome = 30.0
        with patch.object(embeddings, "QUERY_TIMEOUT", 0.05):
            await self._refused_quickly()
        await self._refused_quickly()
        self.assertEqual(len(self.asked), 1)

    async def test_an_outage_reads_as_unavailable(self):
        """recall drops only the semantic part for this; any other error loses it all."""
        self.outcome = _error(503)
        await self._refused_quickly()

    async def test_a_bad_request_still_surfaces(self):
        self.outcome = _error(400)
        with self.assertRaises(genai_errors.APIError):
            await embeddings.embed_query("hi")

    async def test_a_429_rests_the_model_as_long_as_google_asked(self):
        self.outcome = _error(429, "20s")
        await self._refused_quickly()
        self.assertTrue(15 < self.limiter.back_in(MODEL) <= 20)

    async def test_a_429_that_asks_for_no_wait_rests_it_briefly(self):
        self.outcome = _error(429, "0s")
        await self._refused_quickly()
        self.assertLessEqual(self.limiter.back_in(MODEL), 5)

    async def test_a_429_without_a_delay_rests_it_as_before(self):
        self.outcome = _error(429)
        await self._refused_quickly()
        self.assertGreater(self.limiter.back_in(MODEL), 100)

    async def test_the_same_text_is_embedded_once(self):
        first = await embeddings.embed_query("gm")
        self.limiter.penalize(MODEL)
        self.assertEqual(await embeddings.embed_query("gm"), first)
        self.assertEqual(self.asked, [["gm"]])


class RefusalInsideATransactionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine.pin_database(str(Path(self.tmp.name) / "olisar.db"))
        self.addCleanup(engine.pin_database, None)
        async with engine.get_engine().begin() as conn:
            await conn.run_sync(Base.metadata.create_all, tables=[
                t for t in Base.metadata.sorted_tables if not t.name.endswith("_embedding")
            ])
        patcher = patch.object(rl, "_rate_limiter", RateLimiter())
        patcher.start()
        self.addCleanup(patcher.stop)

    async def asyncTearDown(self):
        await engine.reset_engine()

    async def test_a_refusal_neither_waits_on_its_callers_lock_nor_is_lost(self):
        """It wrote on a second connection while the caller held SQLite's write lock: five
        seconds of busy_timeout, then "database is locked" and no record."""
        async with engine.session_scope() as session:
            await session.execute(text("INSERT INTO usage_minute_peak (day, peak_tpm) VALUES ('2026-01-01', 1)"))
            start = time.monotonic()
            await rl.mark_spent("gemini-3.8-flash", 20)
            self.assertLess(time.monotonic() - start, 1)
            self.assertIsNotNone(rl.get_rate_limiter().spent_at("gemini-3.8-flash"))
        async with engine.session_scope() as session:
            row = await session.scalar(select(GeminiUsage))
        self.assertEqual((row.model, row.quota_limit), ("gemini-3.8-flash", 20))


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_sdk_sends_through_the_kept_session(self):
        client = GeminiClient()
        with patch("olisar.gemini.client.runtime_keys.gemini_api_key", AsyncMock(return_value="k")), patch(
            "olisar.gemini.client.tier.refresh_soon"
        ):
            sdk = await client.aclient()
            session = await sdk._api_client._get_aiohttp_session()
        self.assertIs(session, client._session)
        self.assertEqual(session.connector._keepalive_timeout, _KEEPALIVE_SECONDS)
        await client.aclose()
        self.assertTrue(session.closed)

    async def test_a_new_key_leaves_requests_on_the_old_one_running(self):
        client = GeminiClient()
        with patch("olisar.gemini.client.runtime_keys.gemini_api_key", AsyncMock(side_effect=["a", "b"])), patch(
            "olisar.gemini.client.tier.refresh_soon"
        ):
            await client.aclient()
            old = client._session
            await client.aclient()
        self.assertFalse(old.closed)
        self.assertIsNot(old, client._session)
        await old.close()
        await client.aclose()


if __name__ == "__main__":
    unittest.main()
