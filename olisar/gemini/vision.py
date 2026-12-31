"""Image understanding via the Gemini vision fallback chain.

Two callers:
* the live conversation cog, which captions images people post so the index can
  find them later ("what was that car someone screenshotted?"), and
* the search backfill, which captions historical images a few at a time.

Both want the same thing: a short, factual, search-oriented description. For a live
post it's best-effort: when every vision model is rate-limited this returns '' rather
than raising, so ingestion never blocks on captioning — the filename is already indexed.
The backfill asks for the error instead, because its images can wait.

A small semaphore bounds captioning so a burst of image posts can't fan out into a
thundering herd of vision calls.
"""

from __future__ import annotations

import asyncio
import io
import logging

from google.genai import errors as genai_errors

from olisar import runtime_keys
from olisar.gemini.client import get_gemini
from olisar.gemini.rate_limiter import RateLimitExceeded

log = logging.getLogger("olisar.vision")

_PROMPT = (
    "You are captioning images for a searchable chat index. In 1–2 plain "
    "sentences, describe the image(s) factually: the main subjects, anything "
    "happening, and — verbatim — any visible text, usernames, handles, links, or "
    "logos (these are often what people search for). No preamble, no markdown."
)

# An image over this many bytes is shrunk before it's sent. The upload is most of the wait on
# a home connection, and it's paid again on every tool round of the reply. Measured on
# 2026-12-26 with a 4.5 MB photo: 7.2 s at the median as posted and 2.4 s shrunk, for the same
# prompt tokens (Gemini scales images itself) and the same small print read back.
_SHRINK_OVER = 1_000_000
_SHRINK_TO = 2048  # longest side, in pixels
# The shortest side is never shrunk below this, so the text in a long screenshot stays legible.
_SHRINK_SHORT_SIDE = 1024
# The largest image worth decoding to shrink. A file states its size in its first bytes,
# whatever its length, so a small one can claim a canvas that takes gigabytes to decode.
_SHRINK_MAX_PIXELS = 50_000_000


def shrink_image(data: bytes, mime: str) -> tuple[bytes, str]:
    """``data`` re-encoded small enough to upload quickly, or as it came when it's small
    already, animated, too big a canvas to decode, or unreadable. CPU work: call it in a
    thread."""
    if len(data) <= _SHRINK_OVER:
        return data, mime
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > _SHRINK_MAX_PIXELS or getattr(im, "is_animated", False):
                return data, mime
            if im.mode[0] in "IF":
                return data, mime  # 16 bits or more a pixel, which JPEG would clip to white
            scale = max(_SHRINK_TO / max(im.size), _SHRINK_SHORT_SIDE / min(im.size))
            size = tuple(round(side * min(1, scale)) for side in im.size)
            im.draft("RGB", size)  # a JPEG decodes straight to near this size
            im.thumbnail(size)
            still = ImageOps.exif_transpose(im)
            if still.has_transparency_data:
                # JPEG has no transparency, and dropping it can turn a clear background black.
                rgba = still.convert("RGBA")
                still = Image.new("RGB", rgba.size, "white")
                still.paste(rgba, mask=rgba.getchannel("A"))
            buf = io.BytesIO()
            still.convert("RGB").save(buf, format="JPEG", quality=85)
    except Exception:
        log.debug("couldn't shrink an image; sending it as posted")
        return data, mime
    small = buf.getvalue()
    return (small, "image/jpeg") if len(small) < len(data) else (data, mime)


# Bound concurrent vision calls; the rate limiter does the rest.
_semaphore = asyncio.Semaphore(4)


async def cant_describe_now(exc: Exception) -> bool:
    """Whether ``exc``, from ``describe_images``, is Gemini being unusable for now (out of
    quota, overloaded, a missing or refused key) rather than a fault in the images."""
    if isinstance(exc, genai_errors.APIError):
        # Google says INVALID_ARGUMENT to an image it can't read, and to a bad key too.
        return exc.status != "INVALID_ARGUMENT" or "api key" in (exc.message or "").lower()
    return isinstance(exc, RateLimitExceeded) or not await runtime_keys.gemini_api_key()


async def describe_images(images: list[tuple[bytes, str, str]], *, raises: bool = False) -> str:
    """Best-effort one-shot description of ``(data, mime, note)`` images. ``note`` (e.g.
    'first frame of an animated GIF') is folded into the instruction so the caption names
    the medium. Returns '' on empty input, rate-limit exhaustion, or any failure — never
    raises, unless ``raises`` asks for the failures."""
    if not images:
        return ""
    instruction = _PROMPT
    notes = list(dict.fromkeys(n for *_, n in images if n))
    if notes:
        instruction += " Note that " + "; ".join(notes) + "."
    pairs = [(data, mime) for data, mime, _ in images]
    async with _semaphore:
        try:
            text = await get_gemini().caption_images(pairs, instruction=instruction)
        except RateLimitExceeded:
            if raises:
                raise
            return ""  # every vision model parked; filename stays searchable
        except Exception:
            if raises:
                raise
            log.exception("image description failed")
            return ""
    return " ".join(text.split()).strip()
