"""A message's images are read at the same time, and still arrive in order.

Run:  uv run python -m unittest tests.test_message_images -v
"""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from bot import content


class DownloadImages(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.now = self.most = 0
        self.read: list[str] = []

    async def _fetch(self, name: str, delay: float, fails: bool = False):
        self.now += 1
        self.most = max(self.most, self.now)
        self.read.append(name)
        await asyncio.sleep(delay)
        self.now -= 1
        if fails:
            raise OSError("gone")
        return name.encode()

    def _upload(self, name: str, delay: float = 0.01, fails: bool = False) -> NS:
        return NS(content_type="image/png", size=10, filename=f"{name}.png",
                  read=lambda: self._fetch(name, delay, fails))

    async def _images(self, uploads: list, links: list[str] = []) -> list[bytes]:
        async def still(url):
            return await self._fetch(url, 0.01), "image/png", "a GIF"

        with patch.object(content, "_gif_urls_in", lambda _m: links), \
                patch.object(content, "_fetch_gif_still", still):
            out = await content.download_images(NS(id=1, attachments=uploads))
        return [data for data, _, _ in out]

    async def test_all_at_once_in_the_order_posted(self):
        out = await self._images(
            [self._upload("a", 0.03), self._upload("b", 0.02), self._upload("c")])
        self.assertEqual(out, [b"a", b"b", b"c"])
        self.assertEqual(self.most, 3)

    async def test_one_that_fails_is_made_up_from_the_links(self):
        out = await self._images(
            [self._upload("a"), self._upload("b", fails=True), self._upload("c")], ["d", "e"])
        self.assertEqual(out, [b"a", b"c", b"d"])
        self.assertNotIn("e", self.read)

    async def test_a_link_that_isnt_an_address_is_passed_over(self):
        """A Markdown link titled with a bare domain, and a placeholder in brackets. Both
        raised, and the message got no reply."""
        for text in (
            "[https://example.com](https://example.com)",
            "(source: [https://example.com])",
            "https://[your-domain]/callback",
        ):
            with self.subTest(text):
                message = NS(id=1, attachments=[], embeds=[], content=text)
                self.assertEqual(await content.download_images(message), [])
                message.content = f"{text} https://tenor.com/view/cat-1"
                self.assertEqual(content._gif_urls_in(message), ["https://tenor.com/view/cat-1"])


if __name__ == "__main__":
    unittest.main()
