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
from typing import TYPE_CHECKING

from olisar.config import settings
from olisar.gemini.client import get_gemini, _retry_after_seconds
from olisar.gemini.models import rpm_for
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
from olisar.lazy import lazy

if TYPE_CHECKING:
    from google.genai import errors as genai_errors
    from google.genai import types
else:
    genai_errors = lazy("google.genai.errors")
    types = lazy("google.genai.types")

# How many of a minute's slots indexing leaves for live queries. A reply embeds its message
# before it can recall anything, and indexing used to take the whole minute, so whoever spoke
# next waited for it to pass.
QUERY_SLOTS = 10
# Texts per request. Two of these fit the free key's 100 a minute next to QUERY_SLOTS.
BATCH_SIZE = 45

# How long a query waits for a slot, and then for Google. Someone is waiting on the answer,
# and every caller has something to fall back on, so a query that can't be embedded soon isn't
# worth the wait: a cooldown lasts two minutes, and a full minute up to one.
QUERY_MAX_WAIT = 2.0
QUERY_TIMEOUT = 5.0
_QUERY_REST = 15.0  # how long the model is skipped after it failed or took too long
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


async def _embed(
    texts: list[str], task_type: str, *,
    max_wait: float | None = None, timeout: float | None = None, spare: int = 0,
    share: float = 1.0,
) -> list[list[float]]:
    """``max_wait``, ``spare`` and ``share`` are RateLimiter.acquire's; ``timeout`` is how long Google
    gets to answer each request."""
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
        await get_rate_limiter().acquire(
            model, n=len(batch), max_wait=max_wait, spare=spare, share=share
        )
        try:
            async with asyncio.timeout(timeout):
                resp = await client.aio.models.embed_content(
                    model=model,
                    contents=batch,
                    config=types.EmbedContentConfig(
                        task_type=task_type, output_dimensionality=settings.embed_dim
                    ),
                )
        except TimeoutError as exc:
            if timeout is None:  # the network's, with nobody waiting on this
                raise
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
            if timeout is not None and (getattr(exc, "code", None) or 0) >= 500:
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


async def embed_documents(texts: list[str], *, share: float = 1.0) -> list[list[float]]:
    """Embed stored content (messages, summaries, chunks) for retrieval. ``share`` as for
    ``RateLimiter.acquire``."""
    return await _embed(texts, "RETRIEVAL_DOCUMENT", spare=QUERY_SLOTS, share=share)


# The last few query vectors, by model and text. Recall embeds every incoming message, and
# model routing (olisar.routing) and a search for the same words read the same vector
# afterwards rather than paying a second request for it.
_QUERY_CACHE: OrderedDict[tuple[str, str], list[float]] = OrderedDict()
_QUERY_CACHE_SIZE = 64
# Queries being embedded right now. A second caller with the same words waits for the first
# one's answer.
_IN_FLIGHT: dict[tuple[str, str], asyncio.Task[list[float]]] = {}


async def embed_query(text: str, *, max_wait: float | None = QUERY_MAX_WAIT) -> list[float]:
    """Embed a single query string; returns one normalized vector.

    Raises RateLimitExceeded rather than keeping the caller waiting, when the embedding model
    can't take a request within ``max_wait`` seconds or Google doesn't answer within
    QUERY_TIMEOUT; TimeoutError when the two together ran out. A ``max_wait`` of None waits
    as long as both take, for a script with nobody waiting on it."""
    key = (settings.gemini_embed_model, text)
    cached = _QUERY_CACHE.get(key)
    if cached is not None:
        _QUERY_CACHE.move_to_end(key)
        return cached
    joined = key in _IN_FLIGHT
    task = _start_query(key, max_wait)
    try:
        # Shielded, so a caller that gives up doesn't take the answer away from the others.
        async with asyncio.timeout(None if max_wait is None else max_wait + QUERY_TIMEOUT):
            return await asyncio.shield(task)
    except RateLimitExceeded:
        if not joined:
            raise
    # That was as long as whoever started it would wait. This caller may have longer.
    return await embed_query(text, max_wait=max_wait)


def prefetch_query(text: str) -> None:
    """Start embedding ``text`` without waiting for it, so ``embed_query`` has less left to
    wait for. A failure is raised there, not here."""
    key = (settings.gemini_embed_model, text)
    if text.strip() and key not in _QUERY_CACHE:
        _start_query(key, QUERY_MAX_WAIT)


def _start_query(key: tuple[str, str], max_wait: float | None) -> asyncio.Task[list[float]]:
    task = _IN_FLIGHT.get(key)
    if task is None:
        task = _IN_FLIGHT[key] = asyncio.create_task(_fetch_query(key, max_wait))
        task.add_done_callback(lambda done: _query_done(key, done))
    return task


async def _fetch_query(key: tuple[str, str], max_wait: float | None) -> list[float]:
    timeout = None if max_wait is None else QUERY_TIMEOUT
    result = await _embed([key[1]], "RETRIEVAL_QUERY", max_wait=max_wait, timeout=timeout)
    vector = result[0] if result else []
    if vector:
        remember_query_vector(key[1], vector)
    return vector


def remember_query_vector(text: str, vector: list[float]) -> None:
    """Keep ``vector`` as the one for ``text``, as if ``embed_query`` had just made it."""
    key = (settings.gemini_embed_model, text)
    _QUERY_CACHE[key] = vector
    _QUERY_CACHE.move_to_end(key)
    while len(_QUERY_CACHE) > _QUERY_CACHE_SIZE:
        _QUERY_CACHE.popitem(last=False)


def _query_done(key: tuple[str, str], task: asyncio.Task) -> None:
    _IN_FLIGHT.pop(key, None)
    if not task.cancelled():
        task.exception()  # read, or asyncio logs a prefetch nobody came back for


def cached_query_vector(text: str) -> list[float] | None:
    """The vector ``embed_query`` made for ``text`` recently, or None. Never asks Google."""
    return _QUERY_CACHE.get((settings.gemini_embed_model, text))
