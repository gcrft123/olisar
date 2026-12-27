"""Embedding of knowledge-base passages, which is what makes them searchable.

Passages used to share the memory worker's embedding pass, 50 of them every 20 seconds
whatever the key allowed, so a 100-page site took ten minutes to become searchable on a key
that could have embedded it in one. They're embedded here as fast as the background share of
the key's limit lets them.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from olisar.db.engine import session_scope
from olisar.db.models import KBChunk
from olisar.gemini.embeddings import BACKGROUND_SHARE, background_batch_size, embed_documents
from olisar.memory.vectors import store_embeddings

# Requests in flight at once. Each batch is stored as it arrives.
CONCURRENCY = 4


async def index_passages() -> int:
    """Embed one round of the passages waiting for it. Returns how many were waiting, 0 when
    there's nothing left to do. Raises what a failed batch raised, once the others are stored."""
    size = background_batch_size()
    async with session_scope() as session:
        rows = (
            await session.execute(
                select(KBChunk.id, KBChunk.content)
                .where(KBChunk.embedded.is_(False))
                .order_by(KBChunk.id)
                .limit(size * CONCURRENCY)
            )
        ).all()

    async def index(batch) -> None:
        # No transaction is open while Google answers: this can wait a minute for its turn.
        vectors = await embed_documents([content for _, content in batch], share=BACKGROUND_SHARE)
        async with session_scope() as session:
            await store_embeddings(
                session, "kb_chunk_embedding",
                [(row.id, row.content, vector) for row, vector in zip(batch, vectors)],
            )

    done = await asyncio.gather(
        *(index(rows[i : i + size]) for i in range(0, len(rows), size)), return_exceptions=True
    )
    for result in done:
        if isinstance(result, BaseException):
            raise result
    return len(rows)
