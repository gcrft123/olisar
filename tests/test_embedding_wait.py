"""A reply never sits out the embedding model's rest.

A 429 parks the embedding model for two minutes, and indexing can use up a minute's requests
in one go. Whoever spoke next used to wait for all of it before the chat model was asked
anything. A query now gives up after a couple of seconds, and recall carries on with what
needs no embedding."""

from __future__ import annotations

import asyncio
import contextlib
import gc
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from olisar.config import settings
from olisar.db.models import Base, Guild, GuildFact
from olisar.gemini import embeddings
from olisar.gemini.rate_limiter import RateLimiter, RateLimitExceeded
from olisar.knowledge import retrieval
from olisar.memory import retriever

MODEL = settings.gemini_embed_model
GUILD, USER, CHANNEL = 10, 42, 100


class _Google:
    """Stands in for the SDK's embed_content: counts the texts, and can be slow or fail."""

    def __init__(self, delay: float = 0.0, error: Exception | None = None) -> None:
        self.texts: list[str] = []
        self.delay, self.error = delay, error
        self.aio = SimpleNamespace(models=SimpleNamespace(embed_content=self._embed))

    async def _embed(self, *, model, contents, config):
        self.texts += contents
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[3.0, 4.0]) for _ in contents])


class _Embedding(unittest.IsolatedAsyncioTestCase):
    google_args: dict = {}

    def setUp(self) -> None:
        self.google = _Google(**self.google_args)
        self.limiter = RateLimiter()
        for p in (
            patch.object(embeddings, "get_gemini", lambda: SimpleNamespace(
                aclient=AsyncMock(return_value=self.google))),
            patch.object(embeddings, "get_rate_limiter", lambda: self.limiter),
            patch.object(embeddings, "record_usage", AsyncMock()),
        ):
            p.start()
            self.addCleanup(p.stop)
        embeddings._QUERY_CACHE.clear()
        self.addCleanup(embeddings._QUERY_CACHE.clear)

    @contextlib.contextmanager
    def quickly(self, seconds: float = 1.0):
        started = time.monotonic()
        yield
        self.assertLess(time.monotonic() - started, seconds)


class Waiting(_Embedding):
    async def test_a_parked_model_is_refused_at_once(self):
        self.limiter.penalize(MODEL)
        with self.quickly(), self.assertRaises(RateLimitExceeded):
            await embeddings.embed_query("hello")
        self.assertEqual(self.google.texts, [])

    async def test_a_full_minute_is_refused_at_once(self):
        await self.limiter.acquire(MODEL, n=100)
        with self.quickly(), self.assertRaises(RateLimitExceeded):
            await embeddings.embed_query("hello")

    async def test_a_short_rest_is_waited_out(self):
        self.limiter.penalize(MODEL, seconds=0.2)
        self.assertEqual(await embeddings.embed_query("hello"), [0.6, 0.8])

    async def test_without_a_limit_it_still_waits(self):
        """Indexing has nobody waiting on it, so it sleeps through a rest as before."""
        self.limiter.penalize(MODEL)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(embeddings.embed_documents(["stored"]), 0.2)

    async def test_a_script_can_wait_as_long_as_it_takes(self):
        self.limiter.penalize(MODEL, seconds=0.3)
        with patch.object(embeddings, "QUERY_MAX_WAIT", 0.0), \
                patch.object(embeddings, "QUERY_TIMEOUT", 0.0):
            self.assertEqual(await embeddings.embed_query("hello", max_wait=None), [0.6, 0.8])

    async def test_a_remembered_vector_is_the_one_read_back(self):
        embeddings.remember_query_vector("hello", [1.0])
        self.assertEqual(embeddings.cached_query_vector("hello"), [1.0])
        self.assertEqual(await embeddings.embed_query("hello"), [1.0])
        self.assertEqual(self.google.texts, [])

    async def test_indexing_leaves_requests_for_a_query(self):
        batches = 0
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(0.5):
                while True:
                    await embeddings.embed_documents(["stored"] * embeddings.BATCH_SIZE)
                    batches += 1
        self.assertEqual(batches, 2)
        self.assertEqual(await embeddings.embed_query("hello"), [0.6, 0.8])

    async def test_the_same_words_are_embedded_once(self):
        await embeddings.embed_query("hello")
        await embeddings.embed_query("hello")
        self.assertEqual(self.google.texts, ["hello"])
        self.assertEqual(embeddings.cached_query_vector("hello"), [0.6, 0.8])


class Sharing(_Embedding):
    google_args = {"delay": 0.05}

    async def test_a_prefetch_is_what_the_query_waits_for(self):
        embeddings.prefetch_query("hello")
        self.assertEqual(await embeddings.embed_query("hello"), [0.6, 0.8])
        embeddings.prefetch_query("hello")  # cached by now
        await asyncio.sleep(0.01)
        self.assertEqual(self.google.texts, ["hello"])

    async def test_nothing_to_embed_asks_nothing(self):
        embeddings.prefetch_query("  ")
        await asyncio.sleep(0.01)
        self.assertEqual(self.google.texts, [])

    async def test_giving_up_leaves_the_answer_for_the_others(self):
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(embeddings.embed_query("hello"), 0.01)
        self.assertEqual(await embeddings.embed_query("hello"), [0.6, 0.8])
        self.assertEqual(self.google.texts, ["hello"])


    async def test_each_caller_waits_as_long_as_it_would_alone(self):
        """Joining another caller's request doesn't mean taking on its limit."""
        self.limiter.penalize(MODEL, seconds=0.3)
        brief, patient = await asyncio.gather(
            embeddings.embed_query("hello", max_wait=0.1),
            embeddings.embed_query("hello", max_wait=5.0),
            return_exceptions=True,
        )
        self.assertIsInstance(brief, RateLimitExceeded)
        self.assertEqual(patient, [0.6, 0.8])

    async def test_a_brief_caller_doesnt_wait_out_a_patient_one(self):
        self.limiter.penalize(MODEL, seconds=1.5)
        patient = asyncio.create_task(embeddings.embed_query("hello", max_wait=5.0))
        await asyncio.sleep(0.01)
        with patch.object(embeddings, "QUERY_TIMEOUT", 0.1), self.assertRaises(TimeoutError):
            await embeddings.embed_query("hello", max_wait=0.1)
        self.assertFalse(patient.done())
        self.assertEqual(await patient, [0.6, 0.8])


class FailingGoogle(_Embedding):
    google_args = {"error": RuntimeError("boom")}

    async def test_a_failed_prefetch_is_asked_again(self):
        """And is quiet about it: asyncio reports a task whose error nobody read."""
        loop = asyncio.get_running_loop()
        unread: list = []
        loop.set_exception_handler(lambda _loop, context: unread.append(context))
        embeddings.prefetch_query("hello")
        await asyncio.sleep(0.01)
        gc.collect()
        self.assertEqual(unread, [])
        with self.assertRaises(RuntimeError):
            await embeddings.embed_query("hello")
        self.assertEqual(self.google.texts, ["hello", "hello"])


class SlowGoogle(_Embedding):
    google_args = {"delay": 30.0}

    async def test_a_query_gives_up_on_a_slow_answer(self):
        with patch.object(embeddings, "QUERY_TIMEOUT", 0.05), self.quickly():
            with self.assertRaises(RateLimitExceeded):
                await embeddings.embed_query("hello")


class Degrading(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{Path(self._tmp.name) / 't.db'}")
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.Session = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.Session() as s:
            s.add(Guild(id=GUILD, name="Home"))
            s.add(GuildFact(guild_id=GUILD, subject="ICA", fact="ICA is Ironclad Assault"))
            await s.commit()

    async def asyncTearDown(self):
        await self.engine.dispose()
        self._tmp.cleanup()

    async def _recall(self, error: Exception, **kwargs) -> str:
        async def readable(ids):
            return ids

        with patch.object(retriever, "embed_query", AsyncMock(side_effect=error)):
            async with self.Session() as s:
                return await retriever.recall(
                    s, cfg_guild=GUILD, user_id=USER, query_text="what's ICA?",
                    recent_ids=set(), channel_id=CHANNEL, readable=readable, **kwargs,
                )

    async def test_recall_keeps_the_glossary_whatever_went_wrong(self):
        for error in (RateLimitExceeded(MODEL, "cooldown"), TimeoutError(), RuntimeError("boom")):
            with self.subTest(error=error):
                self.assertIn("Ironclad Assault", await self._recall(error))

    async def test_the_memory_tool_says_it_couldnt_look(self):
        out = await self._recall(TimeoutError(), asked=True)
        self.assertIn(retriever.UNSEARCHED, out)
        self.assertIn("Ironclad Assault", out)
        self.assertNotIn(retriever.UNSEARCHED, await self._recall(TimeoutError()))

    async def test_the_knowledge_tool_says_it_couldnt_look(self):
        """Not that it found nothing, which the model would pass on as fact."""
        for error in (RateLimitExceeded(MODEL, "cooldown"), TimeoutError()):
            with patch.object(retrieval, "embed_query", AsyncMock(side_effect=error)):
                async with self.Session() as s:
                    out = await retrieval.search_knowledge(s, GUILD, "docking rules")
            self.assertEqual(out, retrieval.UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
