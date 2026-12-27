"""Images are made small enough to upload quickly before Gemini sees them.

Run:  uv run python -m unittest tests.test_image_shrinking -v

A 4.5 MB photo took 7.2 seconds to get an answer about as posted and 2.4 shrunk, for the
same tokens and the same text read back (measured 2026-12-26).
"""

from __future__ import annotations

import asyncio
import io
import os
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from PIL import Image

from bot import content
from olisar.gemini import vision


def _bytes(im: Image.Image, fmt: str, **kw) -> bytes:
    buf = io.BytesIO()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


def _noise(w: int, h: int, mode: str = "RGB") -> Image.Image:
    return Image.frombytes(mode, (w, h), os.urandom(w * h * len(mode)))


class ShrinkTests(unittest.TestCase):
    def test_a_big_photo_is_shrunk(self):
        data = _bytes(_noise(3000, 1500), "JPEG", quality=90)
        small, mime = vision.shrink_image(data, "image/jpeg")
        self.assertEqual(mime, "image/jpeg")
        self.assertLess(len(small), len(data) / 1.5)
        self.assertEqual(Image.open(io.BytesIO(small)).size, (2048, 1024))

    def test_a_long_screenshot_keeps_a_readable_width(self):
        small, _ = vision.shrink_image(_bytes(_noise(1200, 6000), "PNG"), "image/png")
        self.assertEqual(Image.open(io.BytesIO(small)).size, (1024, 5120))

    def test_a_16_bit_image_is_sent_as_posted(self):
        data = _bytes(Image.frombytes("I;16", (1000, 1000), os.urandom(2_000_000)), "PNG")
        self.assertEqual(vision.shrink_image(data, "image/png"), (data, "image/png"))

    def test_a_small_file_is_sent_as_posted(self):
        data = _bytes(_noise(100, 100), "PNG")
        self.assertEqual(vision.shrink_image(data, "image/png"), (data, "image/png"))

    def test_a_sideways_photo_is_turned_upright(self):
        im = _noise(1600, 1200)
        exif = im.getexif()
        exif[0x0112] = 6  # rotated a quarter turn
        small, _ = vision.shrink_image(_bytes(im, "JPEG", quality=95, exif=exif), "image/jpeg")
        self.assertEqual(Image.open(io.BytesIO(small)).size, (1200, 1600))

    def test_a_clear_background_turns_white_not_black(self):
        im = _noise(800, 800, "RGBA")
        im.paste((0, 0, 0, 0), (0, 0, 400, 400))
        small, mime = vision.shrink_image(_bytes(im, "PNG"), "image/png")
        self.assertEqual(mime, "image/jpeg")
        self.assertGreater(min(Image.open(io.BytesIO(small)).getpixel((100, 100))), 240)

    def test_a_canvas_too_big_to_decode_is_left_alone(self):
        data = _bytes(_noise(700, 700), "PNG")
        with patch.object(vision, "_SHRINK_MAX_PIXELS", 1000):
            self.assertEqual(vision.shrink_image(data, "image/png"), (data, "image/png"))

    def test_an_unreadable_file_is_left_alone(self):
        data = os.urandom(vision._SHRINK_OVER + 1)
        self.assertEqual(vision.shrink_image(data, "image/heic"), (data, "image/heic"))


class DownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_attachments_are_read_together_in_order(self):
        def att(i: int, delay: float):
            async def read():
                await asyncio.sleep(delay)
                return b"image %d" % i
            return NS(content_type="image/png", size=10, filename=f"{i}.png", read=read)

        broken = NS(content_type="image/png", size=10, filename="x", read=AsyncMock(side_effect=OSError))
        message = NS(id=1, attachments=[att(0, 0.3), broken, att(2, 0.2)], content="", embeds=[])
        start = time.monotonic()
        out = await content.download_images(message)
        self.assertLess(time.monotonic() - start, 0.45)
        self.assertEqual([d for d, _, _ in out], [b"image 0", b"image 2"])


if __name__ == "__main__":
    unittest.main()
