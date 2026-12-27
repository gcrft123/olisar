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

import math
from collections import OrderedDict

from google.genai import errors as genai_errors
from google.genai import types

from olisar.config import settings
from olisar.gemini.client import get_gemini
from olisar.gemini.models import rpm_for
from olisar.gemini.quota import read_refusal
from olisar.gemini import spend
from olisar.gemini.rate_limiter import (
    BudgetSpent,
    RateLimitExceeded,
    get_rate_limiter,
    mark_spent,
    record_usage,
)

BATCH_SIZE = 50  # texts per request
# The part of the per-minute limit indexing the knowledge base may fill. Recall embeds every
# message Olisar answers, and waits its turn behind whatever filled the minute. Half also keeps
# knowledge-base passages, the longest texts embedded (about 450 tokens each), inside the
# tokens a minute Google allows an embedding key: 30,000 free, 1,000,000 with billing on.
BACKGROUND_SHARE = 0.5


def _normalize(values: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


def background_batch_size() -> int:
    """Texts to put in one background request: a fifth of what a minute allows it, so a free
    key's small allowance is used as it frees up rather than waited for whole."""
    limiter = get_rate_limiter()
    minute = rpm_for(settings.gemini_embed_model, limiter.paid) * BACKGROUND_SHARE
    return max(1, min(BATCH_SIZE, int(minute / 5)))


async def _embed(texts: list[str], task_type: str, *, share: float = 1.0) -> list[list[float]]:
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
        await get_rate_limiter().acquire(model, n=len(batch), share=share)
        try:
            resp = await client.aio.models.embed_content(
                model=model,
                contents=batch,
                config=types.EmbedContentConfig(
                    task_type=task_type, output_dimensionality=settings.embed_dim
                ),
            )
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
                get_rate_limiter().penalize(model, reason="a rate limit (429)")
                raise RateLimitExceeded(model, "rpm") from exc
            raise
        # Embeddings don't report token counts. About four characters a token is close
        # enough to price them, and they're the cheapest thing Olisar sends.
        await record_usage(
            model, 0, source="embed", input_tokens=sum(len(t) for t in batch) // 4,
            requests=len(batch),
        )
        out.extend(_normalize(e.values) for e in resp.embeddings)
    return out


async def embed_documents(texts: list[str], *, share: float = 1.0) -> list[list[float]]:
    """Embed stored content (messages, summaries, chunks) for retrieval. ``share`` as for
    ``RateLimiter.acquire``."""
    return await _embed(texts, "RETRIEVAL_DOCUMENT", share=share)


# The last few query vectors, by text. Recall embeds every incoming message, and model
# routing (olisar.routing) reads the same vector afterwards rather than paying a second
# request for it.
_QUERY_CACHE: OrderedDict[str, list[float]] = OrderedDict()
_QUERY_CACHE_SIZE = 64


async def embed_query(text: str) -> list[float]:
    """Embed a single query string; returns one normalized vector. Text embedded recently
    ("thanks", "lol") is answered from the last time, without a request."""
    cached = _QUERY_CACHE.get(text)
    if cached:
        _QUERY_CACHE.move_to_end(text)
        return cached
    result = await _embed([text], "RETRIEVAL_QUERY")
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
