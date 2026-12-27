"""Knowledge-base retrieval (KNN over kb_chunk vectors, with citations)."""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from olisar.db.models import KBChunk
from olisar.gemini.embeddings import embed_query
from olisar.gemini.rate_limiter import RateLimitExceeded
from olisar.memory.vectors import knn

log = logging.getLogger("olisar.knowledge")

# How long the query_knowledge tool waits for the embedding model. Longer than recall does:
# the person asked for something in the knowledge base, and nothing else can find it.
SEARCH_MAX_WAIT = 10.0
UNAVAILABLE = (
    "The knowledge base can't be searched right now (rate limited). That says nothing about "
    "what's in it: tell them you couldn't check, and that they can ask again later."
)


def _citation(chunk: KBChunk) -> str:
    return chunk.heading_path or chunk.page_url or "knowledge base"


async def kb_block_from_qvec(
    session: AsyncSession, guild_id: int, qvec: list[float], k: int = 4
) -> str:
    """Format the top-k KB chunks for a query vector. Empty string if none."""
    if not qvec:
        return ""
    hits = await knn(session, "kb_chunk_embedding", qvec, k=k, guild_ids=[guild_id])
    if not hits:
        return ""
    by_id = {
        c.id: c
        for c in (
            await session.scalars(
                select(KBChunk).where(
                    KBChunk.id.in_([rid for rid, _ in hits]),
                    KBChunk.guild_id == guild_id,
                )
            )
        ).all()
    }
    lines = []
    used = []
    for rid, _ in hits:
        chunk = by_id.get(rid)
        if chunk and chunk.content.strip():
            # The content goes to the model untagged (no inline citation — the bot
            # only cites web-search results); the citation is kept for the log only.
            lines.append(chunk.content.strip())
            used.append(f"#{rid} {_citation(chunk)}")
    if not lines:
        return ""
    log.info("knowledge base: %d chunk(s) used — %s", len(used), "; ".join(used))
    return "From the community knowledge base:\n- " + "\n- ".join(lines)


async def search_knowledge(
    session: AsyncSession, guild_id: int, query: str, k: int = 5
) -> str:
    """Embed a query and return matching KB chunks with citations (for the tool)."""
    try:
        qvec = await embed_query(query, max_wait=SEARCH_MAX_WAIT)
    except (RateLimitExceeded, TimeoutError) as exc:
        log.info("knowledge base: not searched, %s", str(exc) or "the embedding model timed out")
        return UNAVAILABLE
    return await kb_block_from_qvec(session, guild_id, qvec, k=k)
