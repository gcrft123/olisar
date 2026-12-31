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
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import OperationalError

from bot.cogs import memory_worker
from olisar import netguard
from olisar.db import engine
from olisar.db.engine import session_scope
from olisar.db.models import KBChunk, KBPage, KBSource, KBSourceType, KBStatus
from olisar.knowledge import crawler, ingest, sources
from olisar.memory.vectors import store_embeddings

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
        self.statuses: list[int] = []
        self.latency = 0.0
        self.slow: dict[str, float] = {}  # a path's own latency
        self.open = self.most_open = 0

        async def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            self.open += 1
            self.most_open = max(self.most_open, self.open)
            try:
                await asyncio.sleep(self.slow.get(request.url.path, self.latency))
                response = self.answer(request)
                self.statuses.append(response.status_code)
                return response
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
        # Each group of four answers in reverse: arrival order must not decide.
        self.slow = {f"/{i}": 0.02 * (4 - i % 4) for i in range(20)}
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

    async def test_the_home_page_is_read_once_however_its_address_is_written(self):
        self.pages = {"/": _html("home", ["/", SITE, "/a"]), "/a": _html("a", ["/"])}
        for start in (SITE, f"{SITE}/", f"{SITE}/#news", f"{SITE}#news"):
            with self.subTest(start=start):
                self.requests.clear()
                pages = await crawler.crawl(start, max_depth=2, public_only=True)
                self.assertEqual([p.title for p in pages], ["home", "a"])
                self.assertEqual(self.asked(), ["/", "/a"])

    async def test_a_host_is_the_same_in_any_case_and_with_its_usual_port(self):
        self.pages = {"/": _html("home", [f"{SITE}/a", "http://PUBLIC.test:80/b"])}
        self.pages |= {f"/{n}": _html(n) for n in "ab"}
        for start in ("http://Public.test/", "http://public.test:80/", f"{SITE}/"):
            with self.subTest(start=start):
                pages = await crawler.crawl(start, public_only=True)
                self.assertEqual([p.title for p in pages], ["home", "a", "b"])

    async def test_an_address_that_makes_no_sense_is_refused_by_name(self):
        for start in ("https://[bad", "https://"):
            with self.subTest(start=start), self.assertRaisesRegex(ValueError, "invalid URL"):
                await crawler.crawl(start, public_only=True)

    async def test_links_remembered_from_a_deeper_crawl_are_not_followed_past_the_depth(self):
        self.pages = {"/": _html("home", ["/a"]), "/a": _html("a", ["/b"]), "/b": _html("b")}
        for self.etags in (True, False):
            known = {page.url: page for page in await self.crawl(max_depth=2)}
            again = await self.crawl(max_depth=1, known=known)
            self.assertEqual([p.title for p in again], ["home", "a"])

    async def test_a_crawl_that_runs_out_of_time_keeps_what_it_has(self):
        self.pages = {"/": _html("home", ["/a"]), "/a": _html("a")}
        with patch.object(crawler, "CRAWL_DEADLINE", -1), self.assertLogs(crawler.log, "WARNING"):
            self.assertEqual(await self.crawl(), [])
        self.slow["/"] = 0.1
        with patch.object(crawler, "CRAWL_DEADLINE", 0.05), self.assertLogs(crawler.log, "WARNING"):
            self.assertEqual([p.title for p in await self.crawl()], ["home"])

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


class Redirects(_Site):
    """``moved`` maps a host to the one every address of it redirects to."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.moved: dict[str, str] = {}
        self.host_robots: dict[str, str] = {}

    def answer(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host in self.moved:
            return httpx.Response(301, headers={"location": f"{self.moved[host]}{path}"})
        if path == "/robots.txt" and host in self.host_robots:
            return httpx.Response(200, text=self.host_robots[host])
        return super().answer(request)

    def fetched(self) -> list[str]:
        """The pages that were answered with, not redirected."""
        return [
            str(r.url) for r, status in zip(self.requests, self.statuses, strict=True)
            if status == 200 and r.url.path != "/robots.txt"
        ]

    async def test_a_site_that_moves_to_www_is_crawled_there_and_back(self):
        www = "http://www.public.test"
        for start, home in ((SITE, www), (www, SITE)):
            with self.subTest(start=start):
                self.requests.clear()
                self.statuses.clear()
                self.moved = {httpx.URL(start).host: home}
                self.pages = {"/": _html("home", [f"{home}/", f"{home}/a", "/b"])}
                self.pages |= {f"/{n}": _html(n) for n in "ab"}
                pages = await crawler.crawl(f"{start}/", public_only=True)
                self.assertEqual([p.title for p in pages], ["home", "a", "b"])
                self.assertEqual(self.fetched(), [f"{home}/", f"{home}/a", f"{home}/b"])
                self.assertEqual(pages[0].url, f"{start}/")  # or a re-read wouldn't know it

    async def test_the_robots_txt_of_the_host_it_moves_to_is_honored(self):
        self.answers["/"] = lambda r: httpx.Response(
            301, headers={"location": "http://www.public.test/"}
        ) if r.url.host == "public.test" else httpx.Response(
            200, headers={"content-type": "text/html"},
            text=_html("home", ["/a", "/private", "/b"]),
        )
        self.pages = {f"/{n}": _html(n) for n in ("a", "private", "b")}
        self.host_robots["www.public.test"] = "User-agent: *\nDisallow: /private\nCrawl-delay: 1\n"
        started = asyncio.get_running_loop().time()
        self.assertEqual([p.title for p in await self.crawl()], ["home", "a", "b"])
        self.assertGreaterEqual(asyncio.get_running_loop().time() - started, 1.9)
        self.host_robots["www.public.test"] = "User-agent: *\nDisallow: /\n"
        self.assertEqual(await self.crawl(), [])

    async def test_relative_links_start_from_where_a_page_was_found(self):
        self.answers["/docs"] = lambda r: httpx.Response(301, headers={"location": "/docs/"})
        self.pages = {"/docs/": _html("docs", ["a", "sub"]), "/docs/a": _html("a")}
        self.answers["/docs/sub"] = lambda r: httpx.Response(302, headers={"location": "sub/"})
        self.pages |= {"/docs/sub/": _html("sub", ["b"]), "/docs/sub/b": _html("b")}
        pages = await crawler.crawl(f"{SITE}/docs", max_depth=2, public_only=True)
        self.assertEqual([p.title for p in pages], ["docs", "a", "sub", "b"])

    async def test_a_page_found_at_two_addresses_counts_once(self):
        self.answers["/docs"] = lambda r: httpx.Response(301, headers={"location": "/docs/"})
        self.pages = {"/docs/": _html("docs"), "/a": _html("a")}
        for links in (["/docs", "/docs/", "/a"], ["/docs/", "/docs", "/a"], ["/docs", "/a", "/docs/"]):
            with self.subTest(links=links):
                self.pages["/"] = _html("home", links)
                pages = await self.crawl(max_pages=3)
                self.assertEqual(sorted(p.title for p in pages), ["a", "docs", "home"])

    async def test_a_site_that_moves_to_another_name_does_not_take_the_crawl_with_it(self):
        self.moved = {"public.test": "http://parked.test"}
        self.pages = {"/": _html("parked", ["http://parked.test/a"]), "/a": _html("a")}
        self.assertEqual([p.title for p in await self.crawl()], ["parked"])

    async def test_a_site_whose_every_page_moved_to_another_name_is_still_read(self):
        self.moved = {"public.test": "http://new-name.test"}
        self.pages = {"/": _html("home", ["/a"]), "/a": _html("a")}
        self.assertEqual([p.title for p in await self.crawl()], ["home", "a"])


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

    async def test_a_fractional_crawl_delay_is_kept_too(self):
        self.robots = "User-agent: *\nCrawl-delay: 0.5\n"
        await self.crawl(max_pages=3)
        async with crawler._Fetcher(public_only=True) as fetcher:
            robots = await crawler._load_robots(fetcher, f"{SITE}/")
        self.assertEqual(robots.crawl_delay(crawler.USER_AGENT), 1)
        self.assertEqual(self.most_open, 1)

    def refuse(self, path: str, times: int) -> None:
        """Have ``path`` say the site is busy this many times before it answers."""
        left = [times]

        def answer(request):
            if left[0]:
                left[0] -= 1
                return httpx.Response(429, headers={"retry-after": "0"})
            return httpx.Response(200, headers={"content-type": "text/html"}, text=self.pages[path])

        self.answers[path] = answer

    async def test_a_busy_site_is_asked_again_and_then_read_one_page_at_a_time(self):
        self.refuse("/", 1)
        pages = await self.crawl()
        self.assertEqual([p.title for p in pages], ["home", *map(str, range(9))])
        self.assertEqual(self.asked()[:2], ["/", "/"])
        self.assertEqual(self.most_open, 1)

    async def test_pages_refused_together_are_all_asked_again(self):
        for i in range(4):
            self.refuse(f"/{i}", 1)
        pages = await self.crawl()
        self.assertEqual([p.title for p in pages], ["home", *map(str, range(9))])

    async def test_a_page_is_asked_until_the_waits_run_out(self):
        self.refuse("/0", crawler.MAX_BUSY_WAITS)
        self.assertEqual(len(await self.crawl()), 10)
        self.refuse("/0", crawler.MAX_BUSY_WAITS + 1)
        self.assertEqual(len(await self.crawl()), 9)

    async def test_a_site_that_stays_busy_is_not_asked_forever(self):
        for i in range(9):
            self.answers[f"/{i}"] = lambda r: httpx.Response(503)
        self.assertEqual(len(await self.crawl()), 1)
        # The four pages out together can each use every wait; the rest are asked once.
        most = 10 + crawler.CONCURRENCY * crawler.MAX_BUSY_WAITS
        self.assertLessEqual(len(self.asked()), most)

    async def test_pages_read_at_once_share_a_connection_to_a_host_they_redirect_to(self):
        for i in range(4):
            self.answers[f"/{i}"] = lambda r: httpx.Response(
                302, headers={"location": f"http://other.test{r.url.path}"}
            ) if r.url.host == "public.test" else httpx.Response(
                200, headers={"content-type": "text/html"}, text=self.pages[r.url.path]
            )
        resolved = []

        async def resolve(host):
            resolved.append(host)
            await asyncio.sleep(0.01)
            return "93.184.216.34"

        with patch.object(netguard, "resolve_public", new=resolve):
            self.assertEqual(len(await self.crawl()), 10)
        self.assertEqual(resolved, ["public.test", "other.test"])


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
        self.statuses.clear()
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
        self.assertEqual(self.statuses, [200, 304, 304, 304])  # the 200 is robots.txt
        self.assertEqual(self.parsed, 0)
        self.assertEqual(await self.passages(), before)

    async def test_a_site_without_validators_is_not_parsed_again(self):
        self.etags = False
        await self.read()
        before = await self.passages()
        await self.read()
        self.assertEqual(self.parsed, 0)
        self.assertEqual(await self.passages(), before)

    async def test_a_page_whose_date_never_changes_is_still_read(self):
        def dated(request):
            if "if-modified-since" in request.headers:
                return httpx.Response(304)
            return httpx.Response(
                200, text=self.pages["/a"], headers={
                    "content-type": "text/html", "last-modified": "Thu, 01 Jan 2026 00:00:00 GMT",
                },
            )

        self.answers["/a"] = dated
        await self.read()
        self.pages["/a"] = _html("a, rewritten")
        await self.read()
        self.assertIn("a, rewritten", [row[3] for row in await self.passages()])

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

    async def test_an_unchanged_site_that_moves_to_www_keeps_its_passages(self):
        www = "http://www.public.test"
        self.pages = {"/": _html("home", [f"{www}/a"]), "/a": _html("a", [f"{www}/"])}
        answer = self.answer
        self.answer = lambda r: answer(r) if r.url.host == "www.public.test" else httpx.Response(
            301, headers={"location": f"{www}{r.url.path}"}
        )
        await self.read()
        before = await self.passages()
        self.assertEqual([row[3] for row in before], ["home", "a"])
        await self.read()
        self.assertEqual((self.parsed, await self.passages()), (0, before))

    async def test_a_failed_read_keeps_the_passages_and_what_is_known(self):
        await self.read()
        before = await self.passages()
        self.answers["/"] = lambda r: httpx.Response(502)
        await self.read()
        self.assertEqual(await self.passages(), before)
        self.assertIs(await self.status(), KBStatus.error)
        del self.answers["/"]
        await self.read()
        self.assertEqual((self.parsed, await self.passages()), (0, before))

    async def status(self) -> KBStatus:
        async with session_scope() as session:
            return (await session.get(KBSource, self.sid)).status

    async def test_a_page_that_fails_for_now_keeps_its_passages(self):
        def timeout(request):
            raise httpx.ReadTimeout("too slow", request=request)

        await self.read()
        before = await self.passages()
        for answer in (timeout, *(lambda r, s=s: httpx.Response(s) for s in (429, 500, 503))):
            self.answers["/a"] = answer
            await self.read()
            self.assertEqual(await self.passages(), before)
            self.assertIs(await self.status(), KBStatus.ready)
        del self.answers["/a"]
        await self.read()
        self.assertEqual((self.parsed, await self.passages()), (0, before))

    async def test_a_failing_page_from_an_older_version_keeps_its_passages(self):
        await self.read()
        before = await self.passages()
        async with session_scope() as session:  # what a database from 2.1 looks like
            await session.execute(delete(KBPage))
        self.answers["/a"] = lambda r: httpx.Response(500)
        await self.read()
        self.assertEqual(await self.passages(), before)
        self.pages["/a"] = _html("a", extra="Ask Mara for the spare. ")
        del self.answers["/a"]
        await self.read()
        self.assertIn("Ask Mara", (await self.passages())[1][1])

    async def test_a_failing_page_keeps_the_pages_it_links_to(self):
        self.pages["/a"] = _html("a", ["/deep"])
        self.pages["/deep"] = _html("deep")
        async with session_scope() as session:
            (await session.get(KBSource, self.sid)).crawl_depth = 2
        await self.read()
        before = await self.passages()
        self.assertEqual(len(before), 4)
        self.answers["/a"] = lambda r: httpx.Response(500)
        await self.read()
        self.assertEqual(await self.passages(), before)

    async def test_a_page_that_is_gone_or_closed_off_loses_its_passages(self):
        for status in (404, 410, 401, 403):
            with self.subTest(status=status):
                self.answers.clear()
                await self.read()
                self.assertEqual(len(await self.passages()), 3)
                self.answers["/a"] = lambda r, s=status: httpx.Response(s)
                await self.read()
                self.assertEqual([row[3] for row in await self.passages()], ["home", "b"])

    async def test_running_out_of_time_keeps_the_pages_not_reached(self):
        await self.read()
        before = await self.passages()
        self.slow["/"] = 0.1
        with patch.object(crawler, "CRAWL_DEADLINE", 0.05), self.assertLogs(crawler.log, "WARNING"):
            await self.read()
        self.assertEqual(self.asked(), ["/"])
        self.assertEqual(await self.passages(), before)

    async def test_deleting_a_source_leaves_nothing(self):
        await self.read()
        async with session_scope() as session:
            await store_embeddings(
                session, "kb_chunk_embedding",
                [(id_, text_, [1.0] + [0.0] * 767) for id_, text_, *_ in await self.passages()],
            )
        async with session_scope() as session:
            removed = await sources.delete_source(session, await session.get(KBSource, self.sid))
        self.assertEqual(removed, 3)
        async with session_scope() as session:
            for model in (KBSource, KBChunk, KBPage):
                self.assertEqual(
                    await session.scalar(select(func.count()).select_from(model)), 0
                )
            vectors = await session.scalar(text("SELECT count(*) FROM kb_chunk_embedding"))
        self.assertEqual(vectors, 0)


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


class Interrupted(_Source):
    async def source(self) -> tuple:
        async with session_scope() as session:
            src = await session.get(KBSource, self.sid)
            return src.status, src.error

    async def test_a_read_the_bot_stopped_in_is_done_again_when_it_starts(self):
        with (
            patch.object(ingest, "_gather", AsyncMock(side_effect=asyncio.CancelledError)),
            self.assertRaises(asyncio.CancelledError),
        ):
            await self.read()
        self.assertEqual(await self.source(), (KBStatus.crawling, None))
        with (
            patch.object(memory_worker, "embed_pending", AsyncMock(return_value=0)),
            patch.object(memory_worker, "run_summaries", AsyncMock()),
            patch.object(memory_worker, "run_glossary", AsyncMock()),
            patch.object(memory_worker, "run_personas", AsyncMock()),
            patch.object(memory_worker, "index_passages", AsyncMock(return_value=0)),
        ):
            worker = memory_worker.MemoryWorker(SimpleNamespace(wait_until_ready=AsyncMock()))
            try:
                for _ in range(100):
                    if (await self.source())[0] is KBStatus.ready:
                        break
                    await asyncio.sleep(0.05)
            finally:
                worker.cog_unload()
                await asyncio.sleep(0)
        self.assertEqual(await self.source(), (KBStatus.ready, None))
        self.assertEqual([row[3] for row in await self.passages()], ["home", "a", "b"])

    async def test_a_read_that_keeps_stopping_the_bot_is_given_up_on(self):
        async def stop_partway() -> None:
            with (
                patch.object(ingest, "_gather", AsyncMock(side_effect=asyncio.CancelledError)),
                self.assertRaises(asyncio.CancelledError),
            ):
                await ingest.process_pending_sources()

        await stop_partway()
        self.assertEqual(await ingest.requeue_abandoned(), 1)
        await stop_partway()
        self.assertEqual(await ingest.requeue_abandoned(), 0)
        self.assertEqual(
            await self.source(), (KBStatus.error, "the bot stopped twice while reading this")
        )
        await self.read()  # as Refresh does
        self.assertEqual(await self.source(), (KBStatus.ready, None))

    async def test_passages_that_cannot_be_stored_are_the_sources_error(self):
        await self.read()
        before = await self.passages()
        self.pages["/a"] = _html("a", extra="Ask Mara for the spare. ")
        locked = OperationalError("INSERT", {}, sqlite3.OperationalError("database is locked"))
        with (
            patch.object(ingest, "_store_pages", AsyncMock(side_effect=locked)),
            self.assertLogs(ingest.log, "ERROR"),
        ):
            await self.read()
        status, error = await self.source()
        self.assertIs(status, KBStatus.error)
        self.assertIn("database is locked", error)
        self.assertNotIn("INSERT", error)
        self.assertEqual(await self.passages(), before)
        await self.read()
        self.assertEqual(await self.source(), (KBStatus.ready, None))


class Replaced(_Source):
    """The source being read is removed and another added, which SQLite gives the same id."""

    async def read_while_replacing(self, *, fails: bool = False) -> None:
        gather = ingest._gather

        async def slow(*args):
            pages = await gather(*args)
            async with session_scope() as session:
                await sources.delete_source(session, await session.get(KBSource, self.sid))
            async with session_scope() as session:
                src = sources.new_source(
                    guild_id=2, type="website", uri=f"{SITE}/b", crawl_depth=1, max_pages=25,
                    refresh_hours=0, added_by=None,
                )
                session.add(src)
                await session.flush()
                self.assertEqual(src.id, self.sid)
            if fails:
                raise RuntimeError("the old site is down")
            return pages

        with patch.object(ingest, "_gather", slow):
            await self.read()

    async def replacement(self) -> tuple:
        async with session_scope() as session:
            src = await session.get(KBSource, self.sid)
            return src.status, src.error

    async def test_the_new_source_does_not_get_the_old_ones_passages(self):
        await self.read_while_replacing()
        self.assertEqual(await self.replacement(), (KBStatus.pending, None))
        self.assertEqual(await self.passages(), [])
        self.assertTrue(await ingest.process_pending_sources())
        self.assertEqual([row[3] for row in await self.passages()], ["b"])

    async def test_the_new_source_does_not_get_the_old_ones_error(self):
        with self.assertLogs(ingest.log, "ERROR"):
            await self.read_while_replacing(fails=True)
        self.assertEqual(await self.replacement(), (KBStatus.pending, None))


if __name__ == "__main__":
    unittest.main()
