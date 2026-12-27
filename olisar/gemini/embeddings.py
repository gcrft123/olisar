"""Text embeddings via gemini-embedding-001.

Two things worth knowing:
* We request 768 dims (Matryoshka truncation) to keep the vector DB small. At
  reduced dims the model does NOT return unit vectors, so we L2-normalize here —
  important because sqlite-vec ranks by L2 distance, which only matches cosine
  similarity for normalized vectors.
* A single request embeds a whole batch, but Google counts every text in it against the
  per-minute and daily limits (100 a minute and 1,000 a day on a free key, as Google named
  them in refusals on 2026-10-10). So a batch takes one rate-limiter slot per text and is
  recorded as that many requests; it used to count as one, which let indexing run past the
  per-minute limit and showed memory search a fiftieth of its real use.
"""

from __future__ import annotations

import asyncio
import math
from collections import OrderedDict

from google.genai import errors as genai_errors
from google.genai import types

from olisar.config import settings
from olisar.gemini.client import get_gemini, _retry_after_seconds
from olisar.gemini.quota import read_refusal
from olisar.gemini import spend
from olisar.gemini.rate_limiter import (
    COOLDOWN_SECONDS,
    BudgetSpent,
    RateLimitExceeded,
    get_rate_limiter,
    mark_spent,
    record_usage,
)

# Slots a minute that indexing leaves for replies, out of a free key's 100. Without them,
# indexing 100 messages held the next reply's recall for a minute.
QUERY_HEADROOM = 10
BATCH_SIZE = 45  # texts per request: two fill what QUERY_HEADROOM leaves of a free minute

# A query has a person waiting on the reply it's for, and both callers cope without it:
# recall falls back to what it can find by other means, and search to keywords. So it's never
# waited for the way indexing is. Measured on 2026-12-26: 0.23 s at the median, 1.1 s at worst.
QUERY_MAX_WAIT = 1.0  # for a rate-limiter slot
QUERY_TIMEOUT = 5.0  # for Google's answer
_QUERY_REST = 15.0  # how long the model is skipped after it failed or took too long


def _normalize(values: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


async def _embed(texts: list[str], task_type: str, *, max_wait: float | None = None) -> list[list[float]]:
    """``max_wait`` is for a query (see QUERY_MAX_WAIT); without it, as for indexing, a busy
    model is waited out."""
    if not texts:
        return []
    model = settings.gemini_embed_model
    client = await get_gemini().aclient()
    # A billed key past a budget that stops there: memory search and indexing wait for the
    # month too. Answering on the cheapest model changes nothing here; there's one model.
    if get_rate_limiter().paid and await spend.over_budget():
        if (await spend.budget()).action == spend.STOP:
            raise BudgetSpent(model)
    out: list[list[float]] = []
    for start in range(0, len(texts), BATCH_SIZE):
        batch = texts[start : start + BATCH_SIZE]
        querying = max_wait is not None
        await get_rate_limiter().acquire(
            model, n=len(batch), headroom=0 if querying else QUERY_HEADROOM, max_wait=max_wait
        )
        call = client.aio.models.embed_content(
            model=model,
            contents=batch,
            config=types.EmbedContentConfig(
                task_type=task_type, output_dimensionality=settings.embed_dim
            ),
        )
        try:
            resp = await (asyncio.wait_for(call, QUERY_TIMEOUT) if querying else call)
        except TimeoutError as exc:
            get_rate_limiter().penalize(model, seconds=_QUERY_REST, reason="a timeout")
            raise RateLimitExceeded(model, "response time") from exc
        except genai_errors.APIError as exc:
            # Unlike the chat path, embeddings have no fallback chain — one model. On a 429
            # we must PARK it (penalize → cooldown) so acquire() backs off, instead of
            # re-hitting the exhausted quota on every message/index tick (that's what spammed
            # 429s in the log). Raise the typed error callers already defer on. A spent
            # daily quota parks it until Google's reset, and acquire() then refuses at once
            # rather than waiting out the day.
            if getattr(exc, "code", None) == 429:
                refusal = read_refusal(exc)
                if refusal.daily:
                    await mark_spent(model, refusal.limit)
                    raise RateLimitExceeded(model, "daily") from exc
                # With no other model to fall back to, rest it only as long as Google asks.
                asked = _retry_after_seconds(exc)
                rest = COOLDOWN_SECONDS if asked is None else min(COOLDOWN_SECONDS, max(5.0, asked))
                get_rate_limiter().penalize(model, seconds=rest, reason="a rate limit (429)")
                raise RateLimitExceeded(model, "rpm") from exc
            if querying and (getattr(exc, "code", None) or 0) >= 500:
                get_rate_limiter().penalize(model, seconds=_QUERY_REST, reason=f"a {exc.code} error")
                raise RateLimitExceeded(model, "availability") from exc
            raise
        # Embeddings don't report token counts. About four characters a token is close
        # enough to price them, and they're the cheapest thing Olisar sends.
        await record_usage(
            model, 0, source="embed", input_tokens=sum(len(t) for t in batch) // 4,
            requests=len(batch),
        )
        out.extend(_normalize(e.values) for e in resp.embeddings)
    return out


async def embed_documents(texts: list[str]) -> list[list[float]]:
    """Embed stored content (messages, summaries, chunks) for retrieval."""
    return await _embed(texts, "RETRIEVAL_DOCUMENT")


# The last few query vectors, by text. Recall embeds every incoming message, and model
# routing (olisar.routing) reads the same vector afterwards rather than paying a second
# request for it.
_QUERY_CACHE: OrderedDict[str, list[float]] = OrderedDict()
_QUERY_CACHE_SIZE = 64


async def embed_query(text: str) -> list[float]:
    """Embed a single query string; returns one normalized vector. A text embedded recently
    is answered from the cache. Raises RateLimitExceeded within a few seconds when the model
    is busy, parked or slow, rather than waiting it out."""
    cached = cached_query_vector(text)
    if cached is not None:
        _QUERY_CACHE.move_to_end(text)
        return cached
    result = await _embed([text], "RETRIEVAL_QUERY", max_wait=QUERY_MAX_WAIT)
    vector = result[0] if result else []
    if vector:
        _QUERY_CACHE[text] = vector
        _QUERY_CACHE.move_to_end(text)
        while len(_QUERY_CACHE) > _QUERY_CACHE_SIZE:
            _QUERY_CACHE.popitem(last=False)
    return vector


def cached_query_vector(text: str) -> list[float] | None:
    """The vector ``embed_query`` made for ``text`` recently, or None. Never asks Google."""
    return _QUERY_CACHE.get(text)
