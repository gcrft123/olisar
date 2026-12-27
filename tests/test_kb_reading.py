"""How a knowledge source is read: which pages, how fast, and how little of a re-read is redone.

Run:  uv run python -m unittest tests.test_kb_reading -v

A crawl fetched one page at a time with half a second between them, parsed each page three
times, and followed its links in Python's set order, which differs from one process to the
next. With more links than its page cap, a site re-read after a restart came back as mostly
other pages, whose passages were all embedded again. A re-read also downloaded and parsed
every page to find that nothing had changed.

The site is httpx's MockTransport and the database a temp file; nothing touches the network.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import func, select

from olisar import netguard
from olisar.db import engine
from olisar.db.engine import session_scope
from olisar.db.models import KBChunk, KBPage, KBSource, KBSourceType, KBStatus
from olisar.knowledge import crawler, ingest, sources

SITE = "http://public.test"


def _html(name: str, links: list[str] = (), extra: str = "") -> str:
    text = f"The {name} page says the hangar keys are kept in the blue locker. {extra}" * 4
    anchors = "".join(f'<p><a href="{link}">{link}</a></p>' for link in links)
    return f"<html><head><title>{name}</title></head><body><p>{text}</p>{anchors}</body></html>"


class _Site(unittest.IsolatedAsyncioTestCase):
    """A made-up site: ``pages`` maps a path to its HTML, ``answers`` to a function that
    answers instead. ``requests`` is what was asked for, in order."""

    etags = True

    async def asyncSetUp(self):
        self.pages: dict[str, str] = {}
        self.answers: dict = {}
        self.robots = ""
        self.requests: list[httpx.Request] = []
        self.latency = 0.0
        self.open = self.most_open = 0

        async def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            self.open += 1
            self.most_open = max(self.most_open, self.open)
            try:
                await asyncio.sleep(self.latency)
                return self.answer(request)
            finally:
                self.open -= 1

        transport = httpx.MockTransport(handle)
        for p in (
            patch.object(crawler, "_resolve", new=AsyncMock(return_value=["93.184.216.34"])),
            patch.object(netguard, "resolve_public", new=AsyncMock(return_value="93.184.216.34")),
            patch.object(netguard, "PinnedTransport", lambda host, address: transport),
            patch.object(crawler, "SPACING_SECONDS", 0),
            patch.object(crawler, "DELAY_SECONDS", 0),
        ):
            p.start()
            self.addCleanup(p.stop)

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text=self.robots)
        if path in self.answers:
            return self.answers[path](request)
        if path not in self.pages:
            return httpx.Response(404)
        body = self.pages[path]
        headers = {"content-type": "text/html"}
        if self.etags:
            headers["etag"] = f'"{hashlib.md5(body.encode()).hexdigest()}"'
            if request.headers.get("if-none-match") == headers["etag"]:
                return httpx.Response(304, headers=headers)
        return httpx.Response(200, headers=headers, text=body)

    def asked(self) -> list[str]:
        return [r.url.path for r in self.requests if r.url.path != "/robots.txt"]

    async def crawl(self, **kw) -> list[crawler.Page]:
        return await crawler.crawl(f"{SITE}/", public_only=True, **kw)


class WhichPages(_Site):
    async def test_pages_come_in_link_order_up_to_the_cap(self):
        self.pages = {"/": _html("home", [f"/{i}" for i in range(20)])}
        self.pages |= {f"/{i}": _html(str(i)) for i in range(20)}
        # The first ones answer last: arrival order must not decide.
        self.latency = 0.01
        pages = await self.crawl(max_pages=8)
        self.assertEqual([p.title for p in pages], ["home", *map(str, range(7))])
        self.assertEqual(len(self.asked()), 8)  # nothing past the cap was fetched

    async def test_an_empty_page_does_not_use_up_the_cap(self):
        self.pages = {"/": _html("home", ["/a", "/gone", "/b", "/c"])}
        self.pages |= {f"/{n}": _html(n) for n in "abc"}
        pages = await self.crawl(max_pages=3)
        self.assertEqual([p.title for p in pages], ["home", "a", "b"])

    async def test_depth_is_counted_from_the_start_page(self):
        self.pages = {"/": _html("home", ["/a"]), "/a": _html("a", ["/b", "/"]), "/b": _html("b")}
        self.assertEqual([p.title for p in await self.crawl(max_depth=1)], ["home", "a"])
        self.assertEqual([p.title for p in await self.crawl(max_depth=2)], ["home", "a", "b"])

    def test_link_order_is_the_same_in_every_process(self):
        script = (
            "from olisar.knowledge.crawler import _parse\n"
            "html='<html><body><p>hi</p>'+''.join(f'<a href=\"/p{i}\">x</a>' for i in range(60))"
            "+'</body></html>'\n"
            "print(_parse(html,'http://a.test/','a.test',links=True)[1])"
        )
        seen = {
            subprocess.run(
                [sys.executable, "-W", "ignore", "-c", script], check=True, text=True,
                capture_output=True, env={**os.environ, "PYTHONHASHSEED": seed},
            ).stdout
            for seed in ("1", "2")
        }
        self.assertEqual(len(seen), 1)

    def test_only_same_site_web_links_count(self):
        html = (
            '<html><head><title> T </title></head><body><p>hello there</p>'
            '<a href="/a#top">a</a><a href="/a">a</a><a href="mailto:x@a.test">m</a>'
            '<a href="javascript:void(0)">j</a><a href="#x">x</a><a href="">e</a>'
            '<a href="http://b.test/z">z</a><a href="http://[bad">bad</a>'
            '<a href="http://a.test/c?q=1">c</a></body></html>'
        )
        page, links = crawler._parse(html, "http://a.test/", "a.test", links=True)
        self.assertEqual(links, ["http://a.test/a", "http://a.test/c?q=1"])
        self.assertEqual(page.title, "T")

    def test_markup_too_thin_to_be_a_page_still_gives_its_links(self):
        for html, links in (("", []), ("words", []), ('<body><a href="/x">x</a></body>', ["/x"])):
            with self.subTest(html=html):
                page, found = crawler._parse(html, "http://a.test/", "a.test", links=True)
                self.assertIsNone(page)
                self.assertEqual(found, [f"http://a.test{link}" for link in links])


class Pace(_Site):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.pages = {"/": _html("home", [f"/{i}" for i in range(9)])}
        self.pages |= {f"/{i}": _html(str(i)) for i in range(9)}
        self.latency = 0.02

    async def test_a_few_pages_are_fetched_at_once(self):
        self.assertEqual(len(await self.crawl()), 10)
        self.assertGreater(self.most_open, 1)
        self.assertLessEqual(self.most_open, crawler.CONCURRENCY)

    async def test_a_crawl_delay_is_kept_one_page_at_a_time(self):
        self.robots = "User-agent: *\nCrawl-delay: 1\n"
        loop = asyncio.get_running_loop()
        started = loop.time()
        self.assertEqual(len(await self.crawl(max_pages=3)), 3)
        self.assertGreaterEqual(loop.time() - started, 1.9)
        self.assertEqual(self.most_open, 1)

    async def test_a_busy_site_is_asked_again_and_then_read_one_at_a_time(self):
        refusals = []

        def busy_once(request):
            if not refusals:
                refusals.append(1)
                return httpx.Response(429, headers={"retry-after": "0"})
            return httpx.Response(
                200, headers={"content-type": "text/html"}, text=self.pages["/0"]
            )

        self.answers["/0"] = busy_once
        pages = await self.crawl()
        self.assertEqual([p.title for p in pages], ["home", *map(str, range(9))])
        self.assertEqual(self.asked().count("/0"), 2)

    async def test_a_site_that_stays_busy_is_not_asked_forever(self):
        for i in range(9):
            self.answers[f"/{i}"] = lambda r: httpx.Response(503)
        self.assertEqual(len(await self.crawl()), 1)
        self.assertEqual(len(self.asked()), 10 + crawler.MAX_BUSY_WAITS)


class _Source(_Site):
    """A website source in a database of its own, copied from one made for the class."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.empty_db = Path(tmp.name) / "empty.db"

        async def make():
            from scripts.init_db import create_schema

            engine.pin_database(str(cls.empty_db))
            try:
                await create_schema()
            finally:
                await engine.reset_engine()
                engine.pin_database(None)

        with patch("builtins.print"):
            asyncio.run(make())

    async def asyncSetUp(self):
        await super().asyncSetUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine.pin_database(shutil.copy(self.empty_db, Path(tmp.name) / "bot.db"))
        self.addCleanup(engine.pin_database, None)
        self.parsed = 0
        parse = crawler._parse

        def counted(*args, **kw):
            self.parsed += 1
            return parse(*args, **kw)

        spy = patch.object(crawler, "_parse", counted)
        spy.start()
        self.addCleanup(spy.stop)
        self.pages = {"/": _html("home", ["/a", "/b"]), "/a": _html("a"), "/b": _html("b")}
        async with session_scope() as session:
            src = sources.new_source(
                guild_id=1, type="website", uri=f"{SITE}/", crawl_depth=1, max_pages=25,
                refresh_hours=0, added_by=None,
            )
            session.add(src)
            await session.flush()
            self.sid = src.id

    async def asyncTearDown(self):
        await engine.reset_engine()

    async def read(self) -> None:
        async with session_scope() as session:
            sources.requeue(await session.get(KBSource, self.sid))
        self.requests.clear()
        self.parsed = 0
        self.assertTrue(await ingest.process_pending_sources())

    async def passages(self) -> list[tuple]:
        """Every passage in order, all but its text being what a move changes."""
        async with session_scope() as session:
            rows = await session.execute(
                select(KBChunk.id, KBChunk.content, KBChunk.page_url, KBChunk.heading_path)
                .order_by(KBChunk.ordinal)
            )
            return [tuple(r) for r in rows]


class Rereads(_Source):
    async def test_an_unchanged_site_is_neither_downloaded_nor_parsed(self):
        await self.read()
        before = await self.passages()
        self.assertEqual((len(before), self.parsed), (3, 3))
        await self.read()
        self.assertEqual(self.asked(), ["/", "/a", "/b"])  # links came from the last read
        self.assertEqual(self.parsed, 0)
        self.assertEqual(await self.passages(), before)

    async def test_a_site_without_validators_is_not_parsed_again(self):
        self.etags = False
        await self.read()
        before = await self.passages()
        await self.read()
        self.assertEqual(self.parsed, 0)
        self.assertEqual(await self.passages(), before)

    async def test_only_the_page_that_changed_gets_new_passages(self):
        await self.read()
        before = {url: (id_, text) for id_, text, url, _ in await self.passages()}
        self.pages["/a"] = _html("a", extra="Ask Mara for the spare. ")
        await self.read()
        self.assertEqual(self.parsed, 1)
        after = {url: (id_, text) for id_, text, url, _ in await self.passages()}
        self.assertEqual(after[f"{SITE}/"], before[f"{SITE}/"])
        self.assertEqual(after[f"{SITE}/b"], before[f"{SITE}/b"])
        self.assertIn("Ask Mara", after[f"{SITE}/a"][1])
        self.assertEqual(len(after), 3)

    async def test_pages_that_appear_and_disappear_are_followed(self):
        await self.read()
        self.pages["/"] = _html("home", ["/c", "/b"])
        self.pages["/c"] = _html("c")
        await self.read()
        self.assertEqual([row[3] for row in await self.passages()], ["home", "c", "b"])
        await self.read()  # and the new list of links is the one remembered
        self.assertEqual(self.asked(), ["/", "/c", "/b"])
        self.assertEqual(self.parsed, 0)

    async def test_a_deeper_crawl_looks_for_links_it_had_no_use_for(self):
        self.pages["/a"] = _html("a", ["/deep"])
        self.pages["/deep"] = _html("deep")
        await self.read()
        async with session_scope() as session:
            (await session.get(KBSource, self.sid)).crawl_depth = 2
        await self.read()
        self.assertIn("deep", [row[3] for row in await self.passages()])

    async def test_a_new_reader_reads_every_page_again(self):
        await self.read()
        with patch.object(ingest, "READER", "another"):
            await self.read()
            self.assertEqual(self.parsed, 3)
            await self.read()
            self.assertEqual(self.parsed, 0)

    async def test_an_address_that_starts_redirecting_is_not_taken_for_unchanged(self):
        await self.read()
        moved = _html("moved")

        def elsewhere(request):
            if "if-none-match" in request.headers:  # a site that calls anything unchanged
                return httpx.Response(304)
            return httpx.Response(200, headers={"content-type": "text/html"}, text=moved)

        self.answers["/a"] = lambda r: httpx.Response(302, headers={"location": "/new"})
        self.answers["/new"] = elsewhere
        await self.read()
        self.assertIn("moved", [row[3] for row in await self.passages()])

    async def test_a_failed_read_keeps_the_passages_and_what_is_known(self):
        await self.read()
        before = await self.passages()
        self.answers["/"] = lambda r: httpx.Response(502)
        await self.read()
        self.assertEqual(await self.passages(), before)
        del self.answers["/"]
        await self.read()
        self.assertEqual((self.parsed, await self.passages()), (0, before))

    async def test_deleting_a_source_leaves_nothing(self):
        await self.read()
        async with session_scope() as session:
            removed = await sources.delete_source(session, await session.get(KBSource, self.sid))
        self.assertEqual(removed, 3)
        async with session_scope() as session:
            for model in (KBSource, KBChunk, KBPage):
                self.assertEqual(
                    await session.scalar(select(func.count()).select_from(model)), 0
                )


class Moves(_Source):
    async def test_a_passage_that_moves_keeps_its_row(self):
        await self.read()
        before = {text: id_ for id_, text, *_ in await self.passages()}
        self.pages["/"] = _html("home", ["/b", "/a"])
        await self.read()
        after = await self.passages()
        self.assertEqual([row[3] for row in after], ["home", "b", "a"])
        self.assertEqual({text: id_ for id_, text, *_ in after}, before)

    async def test_a_status_other_than_pending_is_left_alone(self):
        async with session_scope() as session:
            src = await session.get(KBSource, self.sid)
            src.status, src.type = KBStatus.ready, KBSourceType.website
        self.assertFalse(await ingest.process_pending_sources())


if __name__ == "__main__":
    unittest.main()
