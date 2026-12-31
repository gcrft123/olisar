"""Background memory worker: embeds new content and runs summary/persona passes.

Runs every ~20s, off the reply path, so embedding and Flash-Lite synthesis never
slow down a response. Everything it does is resumable — it works off `embedded`
flags and threshold counters, so a restart just picks up where it left off.

The knowledge base has two loops of its own, one reading sources and one embedding what
they read, so a long crawl holds up neither the memory passes nor the passages already read.
"""

from __future__ import annotations

import asyncio
import logging

from discord.ext import commands, tasks

from olisar.gemini.rate_limiter import RateLimitExceeded
from olisar.knowledge.index import index_passages
from olisar.knowledge.ingest import process_pending_sources, requeue_abandoned
from olisar.knowledge.refresh import queue_due_refreshes
from olisar.memory.maintenance import (
    embed_pending,
    run_glossary,
    run_personas,
    run_summaries,
)

log = logging.getLogger("olisar.memory_worker")

# How long each knowledge loop rests once it has nothing to do. Finding that out is one
# indexed query, and this is all a source waits to be picked up.
KNOWLEDGE_POLL_SECONDS = 2
# How long indexing rests after Google refuses it or a batch fails, before trying again.
INDEX_RETRY_SECONDS = 20


class MemoryWorker(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.tick.start()
        self.read_sources.start()
        self.index_sources.start()

    def cog_unload(self) -> None:
        self.tick.cancel()
        self.read_sources.cancel()
        self.index_sources.cancel()

    @tasks.loop(seconds=20)
    async def tick(self) -> None:
        try:
            embedded = await embed_pending()
            if embedded:
                log.info("embedded %d items", embedded)
            await run_summaries()
            await run_glossary()
            await run_personas()
        except Exception:
            log.exception("memory worker tick failed")

    @tasks.loop(seconds=KNOWLEDGE_POLL_SECONDS)
    async def read_sources(self) -> None:
        """Read every queued knowledge source, one at a time, oldest first."""
        try:
            await queue_due_refreshes()  # re-queue sources whose schedule came due
            while await process_pending_sources():
                pass
        except Exception:
            log.exception("reading knowledge sources failed")

    @tasks.loop(seconds=KNOWLEDGE_POLL_SECONDS)
    async def index_sources(self) -> None:
        """Embed the passages read_sources stored, until none are waiting."""
        try:
            while indexed := await index_passages():
                log.info("indexed %d knowledge passages", indexed)
        except RateLimitExceeded:
            log.info("knowledge indexing deferred: embed rate limit reached")
            await asyncio.sleep(INDEX_RETRY_SECONDS)
        except Exception:
            log.exception("knowledge indexing failed")
            await asyncio.sleep(INDEX_RETRY_SECONDS)

    @tick.before_loop
    @index_sources.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    @read_sources.before_loop
    async def _before_reading(self) -> None:
        await self.bot.wait_until_ready()
        try:
            await requeue_abandoned()
        except Exception:  # anything raised here would end the loop for good
            log.exception("re-queuing the reads a stop cut off failed")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(MemoryWorker(bot))
