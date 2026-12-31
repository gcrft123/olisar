"""Passages become searchable as fast as the key allows, without crowding out replies.

Run:  uv run python -m unittest tests.test_kb_indexing -v

Passages were embedded 50 per 20-second tick whatever the key's limit, by the same pass that
reads sources, so a crawl held up indexing and indexing held up the next crawl. They have a
loop of their own now, which works through everything waiting inside a share of the limit.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import delete, func, select, text

from bot.cogs import memory_worker
from olisar.db import engine
from olisar.db.engine import session_scope
from olisar.db.models import KBChunk, KBSource, KBSourceType, KBStatus
from olisar.gemini import embeddings
from olisar.gemini.rate_limiter import RateLimiter, RateLimitExceeded
from olisar.knowledge import index
from olisar.memory.vectors import knn

MODEL = "gemini-embedding-001"


def _vector(content: str) -> list[float]:
    """A different direction for each passage number."""
    vector = [0.0] * 768
    vector[int(content.split()[1])] = 1.0
    return vector


class Indexing(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        from scripts.init_db import create_schema

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine.pin_database(str(Path(tmp.name) / "bot.db"))
        self.addCleanup(engine.pin_database, None)
        with patch("builtins.print"):
            await create_schema()
        self.asked: list[list[str]] = []

        async def embed(texts, *, share):
            self.assertEqual(share, embeddings.BACKGROUND_SHARE)
            self.asked.append(list(texts))
            return [_vector(t) for t in texts]

        self.embed = AsyncMock(side_effect=embed)
        for p in (
            patch.object(index, "embed_documents", self.embed),
            patch.object(index, "background_batch_size", lambda: 10),
        ):
            p.start()
            self.addCleanup(p.stop)

    async def asyncTearDown(self) -> None:
        await engine.reset_engine()

    async def add(self, numbers) -> None:
        async with session_scope() as session:
            src = await session.scalar(select(KBSource))
            if src is None:
                src = KBSource(guild_id=1, type=KBSourceType.url, uri="u", status=KBStatus.ready)
                session.add(src)
                await session.flush()
            session.add_all(
                KBChunk(source_id=src.id, guild_id=1, content=f"passage {n}") for n in numbers
            )

    async def waiting(self) -> int:
        async with session_scope() as session:
            return await session.scalar(
                select(func.count()).select_from(KBChunk).where(KBChunk.embedded.is_(False))
            )

    async def found(self, n: int) -> str:
        """The passage a search for passage ``n`` puts first."""
        async with session_scope() as session:
            hits = await knn(
                session, "kb_chunk_embedding", _vector(f"passage {n}"), k=1, guild_ids=[1]
            )
            return await session.scalar(select(KBChunk.content).where(KBChunk.id == hits[0][0]))

    async def test_everything_waiting_is_indexed_under_its_own_vector(self) -> None:
        await self.add(range(95))
        while await index.index_passages():
            pass
        self.assertEqual(await self.waiting(), 0)
        self.assertEqual(sorted(len(batch) for batch in self.asked), [5] + [10] * 9)
        for n in (0, 41, 94):
            self.assertEqual(await self.found(n), f"passage {n}")

    async def test_a_failed_batch_does_not_lose_the_others(self) -> None:
        await self.add(range(40))

        async def embed(texts, *, share=1.0):
            if "passage 0" in texts:
                raise RateLimitExceeded(MODEL, "rpm")
            return [_vector(t) for t in texts]

        self.embed.side_effect = embed
        with self.assertRaises(RateLimitExceeded):
            await index.index_passages()
        self.assertEqual(await self.waiting(), 10)

    async def test_a_passage_replaced_while_google_answers_is_not_given_its_vector(self) -> None:
        await self.add([1])

        async def replaced_meanwhile(texts, *, share=1.0):
            async with session_scope() as session:
                before = await session.scalar(select(KBChunk.id))
                await session.execute(delete(KBChunk))
            self.embed.side_effect = None
            await self.add([2])
            async with session_scope() as session:  # SQLite hands the freed id out again
                self.assertEqual(await session.scalar(select(KBChunk.id)), before)
            return [_vector(t) for t in texts]

        self.embed.side_effect = replaced_meanwhile
        await index.index_passages()
        self.assertEqual(await self.waiting(), 1)
        async with session_scope() as session:
            stored = await session.scalar(text("SELECT count(*) FROM kb_chunk_embedding"))
        self.assertEqual(stored, 0)


class Share(unittest.IsolatedAsyncioTestCase):
    async def test_background_work_stops_at_its_share_and_a_reply_does_not_wait(self) -> None:
        limiter = RateLimiter()  # a free key: 100 a minute
        for _ in range(5):
            await limiter.acquire(MODEL, 10, share=0.5)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(limiter.acquire(MODEL, 10, share=0.5), 0.05)
        await asyncio.wait_for(limiter.acquire(MODEL), 0.05)

    async def test_messages_do_not_use_up_the_share(self) -> None:
        limiter = RateLimiter()
        await limiter.acquire(MODEL, 40)
        for _ in range(5):
            await asyncio.wait_for(limiter.acquire(MODEL, 10, share=0.5), 0.05)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(limiter.acquire(MODEL, 10, share=0.5), 0.05)

    async def test_the_share_does_not_go_past_the_whole_limit(self) -> None:
        limiter = RateLimiter()
        await limiter.acquire(MODEL, 95)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(limiter.acquire(MODEL, 10, share=0.5), 0.05)

    async def test_batches_suit_the_key(self) -> None:
        limiter = RateLimiter()
        limiter.use_key("k")
        with patch.object(embeddings, "get_rate_limiter", return_value=limiter):
            self.assertEqual(embeddings.background_batch_size(), 10)
            limiter.set_paid("k", True)
            self.assertEqual(embeddings.background_batch_size(), embeddings.BATCH_SIZE)


class QueryCache(unittest.IsolatedAsyncioTestCase):
    async def test_the_same_text_is_only_embedded_once(self) -> None:
        embed = AsyncMock(side_effect=lambda texts, task, **_: [[1.0, 0.0]])
        with (
            patch.object(embeddings, "_embed", embed),
            patch.dict(embeddings._QUERY_CACHE, clear=True),
        ):
            first = await embeddings.embed_query("thanks")
            self.assertEqual(await embeddings.embed_query("thanks"), first)
            await embeddings.embed_query("thanks!")
        self.assertEqual(embed.await_count, 2)


class Loops(unittest.IsolatedAsyncioTestCase):
    async def test_reading_does_not_hold_up_indexing_or_the_memory_pass(self) -> None:
        reading, release = asyncio.Event(), asyncio.Event()
        ran: list[str] = []

        async def slow_read() -> bool:
            reading.set()
            await release.wait()
            return False

        async def indexed() -> int:
            ran.append("index")
            return 0

        async def memory() -> int:
            ran.append("memory")
            return 0

        with (
            patch.object(memory_worker, "requeue_abandoned", AsyncMock(return_value=0)),
            patch.object(memory_worker, "queue_due_refreshes", AsyncMock(return_value=0)),
            patch.object(memory_worker, "process_pending_sources", slow_read),
            patch.object(memory_worker, "index_passages", indexed),
            patch.object(memory_worker, "embed_pending", memory),
            patch.object(memory_worker, "run_summaries", AsyncMock()),
            patch.object(memory_worker, "run_glossary", AsyncMock()),
            patch.object(memory_worker, "run_personas", AsyncMock()),
        ):
            worker = memory_worker.MemoryWorker(SimpleNamespace(wait_until_ready=AsyncMock()))
            try:
                await asyncio.wait_for(reading.wait(), 5)
                await asyncio.sleep(0.1)
                self.assertEqual(sorted(set(ran)), ["index", "memory"])
            finally:
                release.set()
                worker.cog_unload()
                await asyncio.sleep(0)


if __name__ == "__main__":
    unittest.main()
