"""Thin async wrapper around the Gemini SDK.

Adds the things every call should have: rate limiting, fallback across the model
chain on transient/overload errors, usage accounting, and safe text extraction.
Tool/function calling is layered on in Phase 3.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from olisar import runtime_keys
from olisar.config import settings
from olisar.gemini import spend, tier, trace
from olisar.gemini.models import (
    RANKED_NAMES,
    SEARCH_FREE_CHAIN,
    aliases_of,
    image_model_chain,
    is_alias,
    model_chain,
    note_alias,
    quota_model,
    thinking_for,
)
from olisar.gemini.pricing import request_cost
from olisar.gemini.quota import next_reset, quota_day, read_refusal
from olisar.gemini.rate_limiter import (
    COOLDOWN_SECONDS,
    BudgetSpent,
    RateLimitExceeded,
    get_rate_limiter,
    key_id,
    mark_spent,
    record_usage,
)
from olisar.lazy import lazy

if TYPE_CHECKING:
    import aiohttp
    from google import genai
    from google.genai import errors as genai_errors
    from google.genai import types
else:
    aiohttp = lazy("aiohttp")
    genai = lazy("google.genai")
    genai_errors = lazy("google.genai.errors")
    types = lazy("google.genai.types")

log = logging.getLogger("olisar.gemini")

# Transient server / overload errors (most often 503 "model overloaded" under high
# demand). Like a 429, these make us fall back to the next model in the chain and
# briefly skip the failing one — rather than hammering an overloaded model.
_TRANSIENT_5XX = {500, 502, 503, 504}
_SERVER_ERROR_COOLDOWN = 15.0  # short skip of a model that just returned a 5xx
# A model that kept a request waiting this long is skipped for COOLDOWN_SECONDS. One that ran
# out a shorter timeout, like the 5 seconds a quick check allows, may only be a bit slow, and
# replies use the same models.
_LONG_WAIT = 15.0

# The longest any request to Google may take, whoever made it: the SDK sets no limit, and some
# were never answered. Longer than any limit set below or by a caller; the longest is the 120
# seconds a replay's judge gets.
REQUEST_TIMEOUT = 180.0
# How long each model gets for a line or two that a member or another server is waiting on,
# and to describe an image.
QUICK_TIMEOUT = 30.0
CAPTION_TIMEOUT = 60.0
# How long a whole web search gets, every model it asks included. One takes 30 to 60 seconds
# on a billed key.
SEARCH_TIMEOUT = 90.0


# How long an idle connection to Google is kept for the next request. The SDK's default is 15
# seconds, so on most servers every reply opened a new one. Measured on 2026-12-26: a request
# takes 217 ms at the median on a new connection and 69 ms on a kept one, and Google closes
# one that's been idle for about 240 seconds.
_KEEPALIVE_SECONDS = 180.0
# How long a replaced key's connections stay open, for requests still using them.
_OLD_SESSION_GRACE = 120.0


def _rest_overloaded(
    limiter, model: str, reason: str, seconds: float = _SERVER_ERROR_COOLDOWN
) -> None:
    """Briefly skip a model that's overloaded, and every name for it: a -latest alias and
    the model it points to are one model, so falling back from one to the other only meets
    the same overload again (a replay's judge did, and took three minutes)."""
    target = quota_model(model)
    for name in dict.fromkeys((model, target, *aliases_of(target))):
        limiter.penalize(name, seconds=seconds, reason=reason)


# A retired model: `404 ... is no longer available`. Unambiguously about that model and
# nothing else, so it must cost the next model rather than the whole request — a 404 used
# to raise, which is why a retired entry in the vision chain took image understanding down
# completely instead of degrading to the model behind it. Parked for an hour rather than
# seconds: retirement is permanent, and re-asking every call is a wasted round trip on
# every reply until someone ships a new list.
_MODEL_RETIRED = 404
_RETIRED_COOLDOWN = 3600.0

# How Google words a 404 for a model it still serves, just not to newer projects (the Gemini
# 2.5 pair). Not a retirement: nothing in the chain needs editing, and the model is left out
# of this key's day (RateLimiter.withhold) rather than retried every hour.
NOT_FOR_THIS_PROJECT = "no longer available to new users"

# Optional features whose support genuinely varies across the chain. A 400 naming one of
# these means "this model can't do that" and should cost us the next model; any other 400
# means the request itself is wrong and must fail loudly where it happened.
#
# The two cases arrive as the same status code and near-identical prose — "... is not
# supported" — so the wording can't separate them. What separates them is the *subject* of
# the complaint: an optional feature that varies by model, versus the shape of the
# conversation, which every model validates the same way. Hence a whitelist of features
# rather than a pattern for "unsupported".
#
# Erring permissive is expensive. `role="tool"` was rejected by every model in the chain;
# reading that as a capability gap would have re-sent the same malformed payload nine
# times, spent nine free-tier requests, and still returned the blank fallback — slower and
# harder to diagnose than failing at the first model. Unrecognised 400s keep raising.
#
# Note "tool" alone is deliberately absent: it appears in `Role 'tool' is not supported`,
# the exact bug this must not swallow.
_CAPABILITY_400_FEATURES = (
    "google_search", "google search", "search grounding", "grounding",
    "thinking_config", "thinking_budget", "thinking",
    "code_execution", "code execution",
    "response_schema", "responseschema",
    "response_mime_type", "responsemimetype",
    "tool_config", "toolconfig",
    "url_context", "urlcontext",
    "safety_settings", "safetysettings",
)


def _is_capability_400(exc: Exception) -> bool:
    """True when a 400 blames an optional feature this model lacks, rather than the
    request. See ``_CAPABILITY_400_FEATURES`` for why this is a whitelist."""
    if getattr(exc, "code", None) != 400:
        return False
    detail = _api_error_detail(exc).lower()
    return any(feature in detail for feature in _CAPABILITY_400_FEATURES)


class GroundingUnavailable(Exception):
    """Raised when Google Search grounding is unavailable: its allowance is spent, or the
    month's budget is."""


# A 429 that carries a retry delay is a *rate* (per-minute) limit — it clears on its own
# in seconds. One with no delay, or a long one, is the daily grounding quota, which won't
# clear until Google's day rolls over at midnight Pacific. Anything up to this is treated as the former.
_GROUNDING_SHORT_RETRY_MAX = 15 * 60.0
# Matches both shapes Google uses: `"retryDelay": "23s"` and `retry_delay { seconds: 7 }`
# — the first number after the key, whether or not a unit follows it.
_RETRY_DELAY_RE = re.compile(r"retry[_-]?delay\D{0,16}?(\d+(?:\.\d+)?)", re.IGNORECASE)


def _api_error_detail(exc: Exception) -> str:
    """Everything Google told us about a refusal, on one line — the message plus any
    structured details. Without this a 429 is indistinguishable from any other 429, and
    you can't tell a per-minute throttle from a spent daily quota."""
    parts = [str(getattr(exc, "message", None) or exc)]
    details = getattr(exc, "details", None)
    if details:
        parts.append(f"details={details!r}")
    status = getattr(exc, "status", None)
    if status:
        parts.append(f"status={status}")
    return " | ".join(" ".join(str(p).split()) for p in parts if p)


def _retry_after_seconds(exc: Exception) -> float | None:
    """The retryDelay Google attached to a 429, if any (``"retryDelay": "23s"`` or
    ``retry_delay { seconds: 23 }``). None means it didn't say — which is the signal
    that waiting a moment won't help."""
    match = _RETRY_DELAY_RE.search(_api_error_detail(exc))
    return float(match.group(1)) if match else None


@dataclass
class GenResult:
    text: str
    tokens: int


@dataclass
class JsonResult:
    data: dict | None   # None when the answer held no JSON object
    text: str
    model: str          # the model that answered
    input_tokens: int
    output_tokens: int


def parse_json_object(text: str) -> dict | None:
    """The JSON object in a model's answer: the whole text, or failing that the outermost
    ``{...}`` in it (a fenced block, a sentence before it)."""
    text = (text or "").strip()
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1] if "{" in text else ""):
        if not candidate:
            continue
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def token_split(resp) -> tuple[int, int, int]:
    """A response's (total, input, output) tokens, split the way Google prices them: the
    prompt and any search results in, the reply and the thinking behind it out."""
    usage = getattr(resp, "usage_metadata", None)
    if usage is None:
        return 0, 0, 0

    def count(name: str) -> int:
        value = getattr(usage, name, None)
        return value if isinstance(value, int) else 0

    input_tokens = count("prompt_token_count") + count("tool_use_prompt_token_count")
    output_tokens = count("candidates_token_count") + count("thoughts_token_count")
    return count("total_token_count"), input_tokens, output_tokens


def safe_text(resp) -> str:
    """Extract text from a response; `.text` raises if blocked/empty."""
    try:
        return (resp.text or "").strip()
    except Exception:
        return ""


def was_truncated(resp) -> bool:
    """True if the model stopped because it ran out of output budget
    (``finish_reason`` MAX_TOKENS) — i.e. the reply was cut off mid-thought and
    the caller should ask it to continue."""
    try:
        fr = resp.candidates[0].finish_reason
    except Exception:
        return False
    if fr is None:
        return False
    name = getattr(fr, "name", None) or str(fr)
    return "MAX_TOKENS" in str(name).upper()


# Models that answered a thinking_config with a 400 — remembered for the process so we
# only pay that discovery once. Name-matching can't be trusted here: the "-latest"
# aliases move between generations (gemini-flash-lite-latest became a Gemini 3 model,
# which rejects thinking_budget=0 outright), so the API's answer is the only reliable
# source. Cleared on restart, which is when an alias could have moved again.
#
# A rejected thinking_budget is kept under the model's name. A rejected thinking level is
# kept as "<model>|level:<level>", since a model that won't take one level may take another.
_THINKING_REJECTED: set[str] = set()


def _thinking_config(
    candidate: str, thinking_budget: int | None, thinking_level: str | None
) -> tuple[types.ThinkingConfig, str] | None:
    """The thinking_config to send ``candidate``, and the key a 400 for it is remembered
    under, or None to send none. A thinking level (model routing's tiers) wins over a
    budget; without one, the budget goes where it always has."""
    if thinking_level is not None:
        how = thinking_for(candidate, thinking_level)
        if how is not None:
            kind, value = how
            if kind == "budget":
                if candidate in _THINKING_REJECTED:
                    return None
                return types.ThinkingConfig(thinking_budget=value), candidate
            key = f"{candidate}|level:{value}"
            if key in _THINKING_REJECTED:
                return None
            return types.ThinkingConfig(thinking_level=types.ThinkingLevel(str(value).upper())), key
    if (
        thinking_budget is not None
        and _supports_thinking(candidate)
        and candidate not in _THINKING_REJECTED
    ):
        return types.ThinkingConfig(thinking_budget=thinking_budget), candidate
    return None


def _supports_thinking(model: str) -> bool:
    """Whether a model plausibly accepts ``thinking_config``. Thinking landed with
    Gemini 2.5; the 2.0/1.x fallbacks reject the field with a 400, so we don't set it
    for them. Everything else is a guess — a cheap pre-filter, not the authority. The
    ``-latest`` aliases have no version digit and drift between generations, so a model
    that *takes* the field may still reject a particular budget; ``_THINKING_REJECTED``
    records what the API actually said."""
    m = model.lower()
    return not any(v in m for v in ("2.0", "1.5", "1.0"))


class GeminiClient:
    def __init__(self) -> None:
        self._client: genai.Client | None = None
        self._key: str | None = None
        self._session: aiohttp.ClientSession | None = None  # what the SDK client sends through
        # When grounded search is refused, stop attempting it until this passes. Without
        # it every reply pays a full round trip (and up to a minute queued behind the
        # rate limiter) to rediscover the same refusal.
        self._grounding_blocked_until: datetime | None = None
        self._closing: set[asyncio.Task] = set()

    @property
    def grounding_blocked_until(self) -> datetime | None:
        """When web search will be tried again, or None while it's allowed."""
        until = self._grounding_blocked_until
        return until if until is not None and until > datetime.now(timezone.utc) else None

    async def aclient(self) -> genai.Client:
        """The underlying SDK client, built lazily and rebuilt when the effective
        API key changes (a dashboard edit overrides .env without a restart). Raises
        if no key is configured anywhere, so callers degrade rather than crash oddly.

        A new key is a new quota: the rate limiter un-parks the models the old key ran
        out on, and a web search block from the old key is lifted."""
        key = await runtime_keys.gemini_api_key()
        if not key:
            raise RuntimeError("no Gemini API key configured (set GEMINI_API_KEY or add one in the dashboard)")
        if self._client is None or key != self._key:
            if self._key is not None:
                self._grounding_blocked_until = None
            self._retire_session()
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(limit=0, keepalive_timeout=_KEEPALIVE_SECONDS),
                trust_env=True,
            )
            self._client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(
                    aiohttp_client=self._session, timeout=int(REQUEST_TIMEOUT * 1000),  # ms
                ),
            )
            self._key = key
        get_rate_limiter().use_key(key_id(key))
        tier.refresh_soon()
        return self._client

    def _retire_session(self) -> None:
        """Close the replaced key's connections, once requests still using them are done."""
        old, self._session = self._session, None
        if old is None or old.closed:
            return

        async def close() -> None:
            await asyncio.sleep(_OLD_SESSION_GRACE)
            await old.close()

        task = asyncio.create_task(close(), name="olisar-old-gemini-session")
        self._closing.add(task)  # the loop alone wouldn't keep it from being collected
        task.add_done_callback(self._closing.discard)

    async def aclose(self) -> None:
        """Close the connections to Google. The next request opens new ones."""
        session, self._session, self._client = self._session, None, None
        if session is not None and not session.closed:
            await session.close()

    async def _raw_generate(
        self, *, contents, config, model: str, chain: list[str] | None = None,
        thinking_budget: int | None = None, thinking_level: str | None = None,
        source: str = "other", grounding: int = 0, fall_back_on: tuple[int, ...] = (),
        timeout: float | None = None, hedge_after: float | None = None,
    ):
        """Generate, walking the model fallback chain. The first immediately
        available model is used; if it errors transiently — a 429 (rate limit) or a
        5xx (server/overload, e.g. 503 under high demand) — that model is briefly
        parked and we fall back to the next-best model rather than hammering it. A
        non-transient error (e.g. 400/404) is raised. If every model in the chain is
        unavailable, RateLimitExceeded is raised when quota had any part in it (chained
        from the last error), and otherwise the last error itself.

        Pass ``chain`` to override the default chat ranking (e.g. the vision
        chain); otherwise it's derived from ``model`` via ``model_chain``.

        ``thinking_level`` (minimal, low, medium or high; model routing's tiers) asks each
        candidate for that much thinking, sent as the nearest level it takes, or as a
        budget on a Gemini 2.5 model. It wins over ``thinking_budget``.

        ``fall_back_on`` adds status codes that should also move to the next model
        instead of raising — grounded search passes ``(400,)`` because not every model
        in the chat chain accepts the google_search tool, and "this one can't ground"
        should cost us the next model, not the whole request. ``grounding=1`` marks the
        call as a web search in the usage rollup.

        ``timeout`` gives each model that many seconds to answer before it's treated like a
        5xx: briefly skipped, and the next model asked. Background work that would rather
        have a lesser model's answer than wait out an overload passes it; None waits for
        REQUEST_TIMEOUT. After a timeout of _LONG_WAIT or more the skip is as long as after a
        429: at 15 seconds, a slow model was asked again, and waited out again, by nearly
        every reply.

        ``hedge_after`` is for a reply someone is waiting on: when a model hasn't answered in
        that many seconds, the next one is asked as well, and whichever answers first is used.
        At most two are asked at once. The one overtaken is skipped like one that timed out.
        If one says the request itself is wrong, the other can still answer it.

        On a billed key past its monthly budget (olisar.gemini.spend), this raises
        ``BudgetSpent`` if the operator chose to stop there, and otherwise answers on the
        cheapest models alone (spend.BUDGET_CHAIN). Web search is refused either way: it's a
        paid extra."""
        limiter = get_rate_limiter()
        chain = chain or model_chain(model)
        # Resolve the key before reading the chain's state: a key changed since the last
        # call un-parks the models the old one ran out on (see aclient).
        client = await self.aclient()
        kid = key_id(self._key)
        if limiter.paid and await spend.over_budget():
            if grounding or (await spend.budget()).action == spend.STOP:
                raise BudgetSpent(chain[0])
            chain = list(spend.BUDGET_CHAIN)
        last_error: Exception | None = None
        # Whether quota had a hand in this walk: a model refused with a 429, or skipped as
        # out for the day or full for the minute. Decides what an exhausted chain raises.
        out_of_quota = False
        # Which models we walked past, and why — reported with the model that finally
        # answered. This skip used to be silent, so "the reply came from a worse model"
        # and "the reply came from the preferred one" looked identical in the logs.
        skipped: list[str] = []

        async def ask(candidate: str, cfg):
            call = client.aio.models.generate_content(model=candidate, contents=contents, config=cfg)
            try:
                return await asyncio.wait_for(call, timeout)
            except TimeoutError:
                waited = timeout or REQUEST_TIMEOUT
                raise TimeoutError(f"{candidate} didn't answer within {waited:.0f}s") from None

        untried = iter(chain)
        # Models being asked now, oldest first: one, or two once the first is overdue.
        asked: dict[asyncio.Task, tuple[str, bool]] = {}

        def next_up() -> tuple[str, bool] | None:
            """The next model that can take a request now, and whether asking it is the hourly
            probe of a model that's out for the day. None at the end of the chain."""
            nonlocal out_of_quota
            for candidate in untried:
                if quota_model(candidate) in {quota_model(name) for name, _ in asked.values()}:
                    # Another name for a model that's already being slow (a -latest alias).
                    skipped.append(f"{candidate} (being asked)")
                    continue
                state = limiter.state(candidate)
                probing = state == "spent" and limiter.claim_probe(candidate)
                if probing:
                    # Out for the day, but it's been an hour: billing may have been turned on.
                    log.info("asking Google again whether %s is still out for today", candidate)
                    state = "ok"
                if state != "ok":
                    skipped.append(f"{candidate} ({state})")
                    # "cooldown" doesn't count: it can follow a 5xx or a retirement as well.
                    out_of_quota = out_of_quota or state in ("spent", "rpm_full")
                    continue  # busy or cooling down — fall back to the next model
                limiter.reserve(candidate)
                return candidate, probing
            return None

        async def attempt(candidate: str):
            """Ask one model. None when it can't answer and the next should be asked; raises
            when the request itself is wrong."""
            nonlocal last_error, out_of_quota
            try:
                # Per-candidate config: only the thinking-capable models in the chain
                # get thinking_config; the 2.0/1.x fallbacks would 400 on the field.
                cand_config = config
                thinking = _thinking_config(candidate, thinking_budget, thinking_level)
                if thinking is not None:
                    cand_config = config.model_copy(update={"thinking_config": thinking[0]})
                try:
                    resp = await ask(candidate, cand_config)
                except genai_errors.APIError as exc:
                    # A model that won't take our thinking_config — most often
                    # thinking_budget=0 on a model that can't switch thinking off.
                    # Retry it once with the field dropped, and remember if that works, so
                    # this costs one request per model per process instead of failing
                    # forever. A 400 about anything else fails both times.
                    if getattr(exc, "code", None) != 400 or thinking is None:
                        raise
                    log.warning(
                        "gemini %s rejected %s (%s); retrying without it, and omitting it "
                        "for this model from now on if that works",
                        candidate,
                        f"thinking level {thinking_level}" if "|level:" in thinking[1]
                        else f"thinking_budget={thinking[0].thinking_budget}",
                        _api_error_detail(exc),
                    )
                    resp = await ask(candidate, config)
                    _THINKING_REJECTED.add(thinking[1])
            except TimeoutError as exc:
                # Slow, not failed: most often the same overload a 503 reports, met before
                # Google gave up on the request.
                last_error = exc
                log.warning("gemini %s; falling back to next model", exc)
                long = (timeout or REQUEST_TIMEOUT) >= _LONG_WAIT
                _rest_overloaded(
                    limiter, candidate, "a timeout",
                    COOLDOWN_SECONDS if long else _SERVER_ERROR_COOLDOWN,
                )
                return None
            except genai_errors.APIError as exc:
                code = getattr(exc, "code", None)
                last_error = exc
                if code == 429:
                    out_of_quota = True
                    if "FreeTier" in _api_error_detail(exc):
                        tier.saw_free_tier(kid)
                    # A grounded call's daily refusal can be about the search allowance
                    # rather than the model's, and parking the model until midnight for
                    # that would cost every reply it could still give. search() keeps its
                    # own block for grounding.
                    #
                    # Nor is any grounded 429 a reason to park the model for chat: a model
                    # with no search allowance at all (every Gemini 3 model on a free key)
                    # answers a grounded request with a 429 while still taking ordinary ones.
                    refusal = read_refusal(exc)
                    if grounding:
                        pass
                    elif refusal.daily:
                        await mark_spent(candidate, refusal.limit, key=kid)
                        # Refused on another model's quota: a -latest alias, counted against
                        # the model it points to. That model is out for the day too.
                        if refusal.model and refusal.model != candidate and refusal.model in RANKED_NAMES:
                            note_alias(candidate, refusal.model)
                            await mark_spent(refusal.model, refusal.limit, key=kid)
                    else:
                        limiter.penalize(candidate, reason="a rate limit (429)")
                elif code in _TRANSIENT_5XX:
                    log.warning(
                        "gemini %s error code=%s; falling back to next model", candidate, code
                    )
                    _rest_overloaded(limiter, candidate, f"a {code} error")
                elif code == _MODEL_RETIRED and NOT_FOR_THIS_PROJECT in _api_error_detail(exc).lower():
                    log.info(
                        "gemini %s isn't served to this key's project; leaving it out of the "
                        "chain for this key", candidate,
                    )
                    limiter.withhold(candidate)
                elif code == _MODEL_RETIRED:
                    log.error(
                        "gemini %s is gone: %s | dropping it for now and trying the next "
                        "model — remove it from olisar/gemini/models.py",
                        candidate, _api_error_detail(exc),
                    )
                    limiter.penalize(
                        candidate, seconds=_RETIRED_COOLDOWN, reason="the model is retired"
                    )
                elif code in fall_back_on:
                    # Caller says this code means "this model can't do it" rather than
                    # "the request is bad" — e.g. a model that rejects the search tool.
                    log.warning(
                        "gemini %s rejected the request (code=%s): %s; trying the next model",
                        candidate, code, _api_error_detail(exc),
                    )
                elif _is_capability_400(exc):
                    # A feature this model lacks (see _CAPABILITY_400_FEATURES). Worth the
                    # next model; a 400 about the request itself still raises below.
                    log.warning(
                        "gemini %s lacks a feature this request needs: %s; trying the next model",
                        candidate, _api_error_detail(exc),
                    )
                else:
                    # Not transient, not a capability gap — the request is wrong, and every
                    # model in the chain will say so. Fail here, where the detail is, rather
                    # than nine models later with the last one's error.
                    if code == 400:
                        log.error(
                            "gemini %s rejected the request as malformed: %s | not falling "
                            "back — every model would reject this",
                            candidate, _api_error_detail(exc),
                        )
                    raise  # non-transient error — surface it, don't mask
                return None  # fall back to the next model in the chain
            return resp

        async def settle(candidate: str, probing: bool, resp, *, used: bool = True) -> None:
            """Count an answer. ``used`` is False for one that arrived together with the
            answer being used."""
            if is_alias(candidate):
                note_alias(candidate, getattr(resp, "model_version", None))
            tokens, input_tokens, output_tokens = token_split(resp)
            await record_usage(
                candidate, tokens, grounding=grounding, source=source,
                input_tokens=input_tokens, output_tokens=output_tokens,
            )
            reply_trace = trace.current.get()
            if reply_trace is not None and used:
                # Tokens counted before the split are input, as the spend total counts them.
                unsplit = max(0, tokens - input_tokens - output_tokens)
                thoughts = getattr(getattr(resp, "usage_metadata", None), "thoughts_token_count", 0)
                reply_trace.add(trace.Served(
                    model=candidate, source=source,
                    input_tokens=input_tokens + unsplit, output_tokens=output_tokens,
                    cost=request_cost(
                        candidate, quota_day(),
                        input_tokens=input_tokens + unsplit, output_tokens=output_tokens,
                    ),
                    thinking_tokens=thoughts if isinstance(thoughts, int) else 0,
                ))
            if probing:
                # A model Google had refused for the day took a request: billing was turned
                # on, most likely, so ask again rather than wait out the last answer.
                tier.recheck(kid)
            if not used:
                return
            # Always say which model answered, not only when it wasn't the preferred one.
            # Diagnosing the blank-fallback incident meant inferring the serving model from
            # the daily gemini_usage rollup, because a reply served by the head of the chain
            # left no trace at all. One line per generation is worth that.
            if candidate == chain[0]:
                log.info("gemini %s served %s", candidate, source)
            else:
                log.info(
                    "gemini %s served %s (fell back from %s%s)",
                    candidate, source, chain[0],
                    f", skipped {', '.join(skipped)}" if skipped else "",
                )

        # Requests that have gone hedge_after seconds without an answer.
        overdue: set[asyncio.Task] = set()
        rejected: BaseException | None = None  # one model's word that the request is wrong
        up = next_up()
        try:
            while up is not None or asked:
                if up is not None:
                    asked[asyncio.create_task(attempt(up[0]))] = up
                    up = None
                done, waiting = await asyncio.wait(
                    asked, return_when=asyncio.FIRST_COMPLETED,
                    timeout=hedge_after if asked.keys() - overdue else None,
                )
                if not done:
                    overdue |= waiting
                    if len(asked) == 1 and rejected is None:
                        slow = next(iter(asked.values()))[0]
                        up = next_up()
                        if up is not None:
                            log.warning(
                                "gemini %s hasn't answered in %.0fs; asking %s as well",
                                slow, hedge_after, up[0],
                            )
                    continue
                answers = []
                for task in [t for t in asked if t in done]:
                    name, probing = asked.pop(task)
                    if (exc := task.exception()) is not None:
                        rejected = rejected or exc
                    elif (resp := task.result()) is not None:
                        answers.append((name, probing, resp))
                if answers:
                    for task, (name, _) in asked.items():
                        if task in overdue:
                            _rest_overloaded(limiter, name, "being overtaken", COOLDOWN_SECONDS)
                    for i, answer in enumerate(answers):
                        await settle(*answer, used=i == 0)
                    return answers[0][2]
                if rejected is not None:
                    if not asked:
                        raise rejected
                elif not asked.keys() - overdue:
                    up = next_up()  # nothing left but, at most, a model that's already slow
        finally:
            for task in asked:
                task.cancel()
            if asked:
                await asyncio.gather(*asked, return_exceptions=True)

        # Every model in the chain was unavailable or erroring.
        log.warning(
            "gemini chain exhausted for %s: %d model(s), skipped %s",
            source, len(chain), ", ".join(skipped) or "none",
        )
        if last_error is None:
            raise RateLimitExceeded(chain[0], "all fallback models")
        # Quota is the reason whenever it had a hand in this, even if another model failed
        # differently (a 503, a retired model) along the way: those are what the chain exists
        # to step past, and it ran dry only because the rest of the chain was out of quota.
        # Waiting fixes that, so callers get the rate-limit reply rather than a blank and a
        # Report button. Raising the raw 429 used to send the first real quota exhaustion of
        # the day down the generic failure path. A walk with no quota refusal in it is a
        # malfunction and still surfaces as itself.
        #
        # Grounded calls keep the raw error: search() reads the 429's retryDelay to decide
        # how long to stop asking.
        if out_of_quota and not grounding:
            raise RateLimitExceeded(chain[0], "all fallback models") from last_error
        raise last_error

    async def generate(
        self,
        *,
        contents: list,
        system_instruction: str,
        model: str | None = None,
        chain: list[str] | None = None,
        temperature: float = 0.9,
        max_output_tokens: int = 1024,
        thinking_budget: int | None = 0,
        thinking_level: str | None = None,
        source: str = "other",
        timeout: float | None = None,
        hedge_after: float | None = None,
    ) -> GenResult:
        """``timeout`` bounds each model's attempt, and ``hedge_after`` asks a second one when
        the first is slow, as in ``_raw_generate``."""
        model = model or settings.gemini_chat_model
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
        resp = await self._raw_generate(
            contents=contents, config=config, model=model, chain=chain,
            thinking_budget=thinking_budget, thinking_level=thinking_level, source=source,
            timeout=timeout, hedge_after=hedge_after,
        )
        tokens = (
            resp.usage_metadata.total_token_count if resp.usage_metadata is not None else 0
        ) or 0
        return GenResult(text=safe_text(resp), tokens=tokens)

    async def generate_json(
        self,
        *,
        contents: list,
        system_instruction: str,
        model: str | None = None,
        chain: list[str] | None = None,
        temperature: float = 0.2,
        max_output_tokens: int = 2048,
        thinking_budget: int | None = 0,
        source: str = "other",
        timeout: float | None = None,
    ) -> JsonResult:
        """One request in JSON mode, for background work that reads an answer rather than
        showing one. Says which model answered and what it cost in tokens, so a caller
        running many of these can keep its own account. The answer is parsed here; a
        model that ignored JSON mode still counts if its text holds one object.
        ``timeout`` is per model, as in _raw_generate."""
        model = model or settings.gemini_chat_model
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_mime_type="application/json",
        )
        resp = await self._raw_generate(
            contents=contents, config=config, model=model, chain=chain,
            thinking_budget=thinking_budget, source=source, timeout=timeout,
        )
        _, input_tokens, output_tokens = token_split(resp)
        text = safe_text(resp)
        return JsonResult(
            data=parse_json_object(text),
            text=text,
            model=str(getattr(resp, "model_version", "") or (chain or model_chain(model))[0]),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    async def generate_with_tools(
        self,
        *,
        contents: list,
        system_instruction: str,
        tools: list,
        model: str | None = None,
        chain: list[str] | None = None,
        temperature: float = 0.9,
        max_output_tokens: int = 2048,
        force_text: bool = False,
        thinking_budget: int | None = 1024,
        thinking_level: str | None = None,
        source: str = "other",
        timeout: float | None = None,
        hedge_after: float | None = None,
    ):
        """One tool-enabled turn. Returns the raw response so the caller can read
        `.function_calls`. Automatic function calling is disabled — we run the
        loop ourselves so tools get our DB/Discord context. With ``force_text``
        the model is barred from calling tools (function-calling mode NONE), so it
        must answer in plain text — used to close out the loop without a blank.

        This is the conversational/reasoning path, so thinking is ON but *bounded*:
        ``thinking_budget`` is a cap, not a floor, so the model scales reasoning to
        task difficulty (little for "hi", more for a hard question). Crucially
        ``max_output_tokens`` (a combined ceiling over thinking + visible text) is set
        well above the thinking budget so reasoning can't starve the reply — the bug
        that made replies cut off after ~15 words. Pass ``thinking_budget=0`` to
        disable thinking for a cheap/short call.

        ``chain`` overrides the models to try, as in ``_raw_generate``. The self-test passes
        a single-model chain: it has to report on the model it named, and silently falling
        back would let a broken model pass because a healthy one answered for it.

        ``timeout`` bounds each model's attempt, and ``hedge_after`` asks a second one when the
        first is slow, as in ``_raw_generate``."""
        model = model or settings.gemini_chat_model
        tool_config = None
        if force_text:
            tool_config = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="NONE")
            )
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            tools=tools,
            tool_config=tool_config,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        return await self._raw_generate(
            contents=contents, config=config, model=model, chain=chain,
            thinking_budget=thinking_budget, thinking_level=thinking_level, source=source,
            timeout=timeout, hedge_after=hedge_after,
        )

    async def caption_images(
        self,
        images: list[tuple[bytes, str]],
        *,
        instruction: str,
        model: str | None = None,
        max_output_tokens: int = 220,
    ) -> str:
        """Describe one or more images in plain text, walking the vision fallback
        chain. ``images`` is a list of ``(data, mime_type)``. Returns the model's
        description (or '' if blocked). Raises RateLimitExceeded if every vision
        model is unavailable, so callers can degrade to filename-only."""
        if not images:
            return ""
        parts = [types.Part(text=instruction)]
        for data, mime in images:
            parts.append(types.Part(inline_data=types.Blob(mime_type=mime, data=data)))
        config = types.GenerateContentConfig(
            temperature=0.3, max_output_tokens=max_output_tokens
        )
        chain = image_model_chain(model or settings.gemini_vision_model)
        resp = await self._raw_generate(
            contents=[types.Content(role="user", parts=parts)],
            config=config,
            model=chain[0],
            chain=chain,
            source="vision",
            timeout=CAPTION_TIMEOUT,
        )
        return safe_text(resp)

    def _suppress_grounding(self, exc: Exception) -> None:
        """Record *why* Google refused, and stop asking for a while.

        A 429 carrying a retryDelay is a per-minute throttle: park grounding for that
        long. One without is the daily quota (or a key whose tier has no grounding at
        all), which no amount of retrying fixes before the day rolls over — that case
        used to retry on every single reply, forever, each attempt a wasted round trip.
        """
        now = datetime.now(timezone.utc)
        detail = _api_error_detail(exc)
        retry = _retry_after_seconds(exc)
        if retry is not None and retry <= _GROUNDING_SHORT_RETRY_MAX:
            until = now + timedelta(seconds=retry)
            why = f"Google asked for {retry:.0f}s"
        else:
            until = next_reset(now)
            why = (
                "no retryDelay — treating it as the daily grounding quota"
                if retry is None
                else f"retryDelay {retry:.0f}s is longer than a throttle"
            )
        self._grounding_blocked_until = until
        log.warning(
            "grounded search refused by Google: %s | %s | not asking again until %s",
            detail, why, until.isoformat(timespec="seconds"),
        )

    async def search(self, query: str, *, model: str | None = None) -> tuple[str, list[str]]:
        """Grounded web search via Google Search. Returns (answer, source titles).
        Raises GroundingUnavailable when Google refuses, or the month's budget is spent,
        so the caller can degrade rather than crash.

        Walks a fallback chain: grounding quota is per model, so a limit on the preferred
        model doesn't have to mean no web search at all. This used to be pinned to one
        model with no fallback, which is why a single exhausted model made every search
        fail while ordinary replies carried on. A billed key walks the chat chain. A free
        key walks only the Gemini 2.5 models, the only ones with a free search allowance
        (see SEARCH_FREE_CHAIN)."""
        blocked_until = self._grounding_blocked_until
        if blocked_until is not None:
            if datetime.now(timezone.utc) < blocked_until:
                log.info(
                    "grounded search skipped — suppressed until %s",
                    blocked_until.isoformat(timespec="seconds"),
                )
                raise GroundingUnavailable()
            self._grounding_blocked_until = None  # window passed — try again

        model = model or settings.gemini_chat_model
        config = types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())]
        )
        chain = model_chain(model) if get_rate_limiter().paid else list(SEARCH_FREE_CHAIN)
        try:
            # Over the whole search, not per model: a model that ran out its own timeout would
            # be skipped for replies too.
            async with asyncio.timeout(SEARCH_TIMEOUT):
                resp = await self._raw_generate(
                    contents=query,
                    config=config,
                    model=chain[0],
                    chain=chain,
                    source="grounding",
                    grounding=1,  # counts toward the per-guild grounding cap
                    fall_back_on=(400,),  # a model that won't take the search tool
                )
        except RateLimitExceeded as exc:
            # Every model in the chain was already parked — same user-visible outcome.
            log.warning("grounded search: no model in the chain was available (%s)", exc)
            raise GroundingUnavailable() from exc
        except genai_errors.APIError as exc:
            if getattr(exc, "code", None) == 429:
                self._suppress_grounding(exc)
                raise GroundingUnavailable() from exc
            raise

        sources: list[str] = []
        try:
            chunks = resp.candidates[0].grounding_metadata.grounding_chunks or []
            for ch in chunks:
                if ch.web and ch.web.uri:
                    sources.append(ch.web.title or ch.web.uri)
        except Exception:
            pass
        return safe_text(resp), sources


_gemini: GeminiClient | None = None


def get_gemini() -> GeminiClient:
    global _gemini
    if _gemini is None:
        _gemini = GeminiClient()
    return _gemini
