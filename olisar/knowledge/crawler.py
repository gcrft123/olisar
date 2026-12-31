"""Polite website crawler for the knowledge base.

Same-domain breadth-first crawl with a depth and page cap, honoring robots.txt (its
Crawl-delay too) and sending a clear User-Agent. A few pages are fetched at once, and a site
that answers 429 or 503 is read one page at a time from then on. Main content is extracted
with trafilatura (strips nav/boilerplate); links and the title come from the same parse.

Ingestion crawls every source ``public_only``: every request, redirects included, has to
go to a host that resolves only to public addresses, and connects to the address that was
checked (see :mod:`olisar.netguard`). Olisar runs inside someone's network, and without
that anyone who can add a source could have it read a router's admin page or a cloud
metadata endpoint into the knowledge base and then ask about it.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import math
import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, replace
from urllib.parse import urljoin, urlparse, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import trafilatura
from lxml import html as lxml_html
from lxml.etree import LxmlError

from olisar import netguard
from olisar.netguard import NonPublicHost

log = logging.getLogger("olisar.knowledge.crawler")

USER_AGENT = "OlisarBot/1.0 (Discord community knowledge crawler)"
TIMEOUT = 15.0
# Pages fetched at once, and the least time between the starts of two requests.
CONCURRENCY = 4
SPACING_SECONDS = 0.1
# The spacing once a site has said it's busy, when pages are also read one at a time.
DELAY_SECONDS = 0.5
# The longest Crawl-delay and Retry-After waited out, and how many times a crawl waits for a
# busy site before it takes the refusals as they come.
MAX_CRAWL_DELAY = 10.0
MAX_RETRY_AFTER = 30.0
MAX_BUSY_WAITS = 3
# No page is started after this long. A site can link to any number of addresses that turn out
# not to be pages, which the page cap doesn't count, and each one waits out the Crawl-delay.
CRAWL_DEADLINE = 3600.0
# Answers that say a page can't be had right now, not that it's gone or closed to the crawler.
# Any 5xx says so too.
UNAVAILABLE = frozenset({408, 425, 429})
MAX_REDIRECTS = 10
# TIMEOUT bounds each wait on the server, not a whole response, so a server sending a byte
# every few seconds could hold a crawl forever. A request, redirects included, gets this long.
REQUEST_DEADLINE = 20.0
# A page is held in memory to be parsed, so no more than this is read of one: 10 MB, the
# largest document the knowledge base takes as an upload. The rest is never downloaded.
MAX_PAGE_BYTES = 10 * 1024 * 1024
# RFC 9309 has crawlers read at least the first 500 KiB of a robots.txt; that's all we read.
MAX_ROBOTS_BYTES = 500 * 1024


async def _resolve(host: str) -> list[str]:
    """Every address ``host`` resolves to."""
    return await netguard.lookup(host)


async def non_public_reason(url: str) -> str:
    """Why ``url`` mustn't be fetched for a ``public_only`` source, or "" when its host
    resolves only to public addresses. The addresses are what's checked, not the name: a
    public-looking name can point anywhere. This answers whoever is adding the source; a
    crawl still resolves, checks and pins every request it makes."""
    try:
        host = urlparse(url).hostname
    except ValueError:  # e.g. "https://[bad"
        return "it isn't a valid address"
    if not host:
        return "it has no host"
    try:
        netguard.public_address(host, await _resolve(host))
    except NonPublicHost as exc:
        return str(exc)
    return ""


@dataclass
class _Response:
    status: int
    url: str = ""  # where a 200 came from, which a redirect makes another address
    text: str | None = None  # None unless it's a 200 (and HTML, when that was asked for)
    retry_after: float = 0.0
    # What to send back to ask whether it changed. None after a redirect: it'd describe
    # wherever that led this time, and the address may lead somewhere else next time.
    etag: str | None = None


class _Fetcher:
    """The GETs of one crawl.

    Redirects are followed here, a hop at a time, rather than by httpx. For a
    ``public_only`` crawl each hop's host is resolved and checked before it's contacted,
    and the connection goes to the address that was checked, so neither a redirect nor a
    name that answers differently the second time it's looked up (DNS rebinding) can point
    the crawler at the LAN. A client per host lasts the whole crawl, so a site's pages
    share connections and the site is resolved once."""

    def __init__(self, *, public_only: bool) -> None:
        self._public_only = public_only
        self._clients: dict[str, httpx.AsyncClient] = {}
        self._opening = asyncio.Lock()  # or two reads at once would each open a host's client

    async def __aenter__(self) -> _Fetcher:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        for client in self._clients.values():
            await client.aclose()

    async def _client(self, url: httpx.URL) -> httpx.AsyncClient:
        host = url.raw_host.decode("ascii") if self._public_only else ""
        async with self._opening:
            client = self._clients.get(host)
            if client is None:
                pinned = {}
                if self._public_only:
                    address = await netguard.resolve_public(host)
                    pinned["transport"] = netguard.PinnedTransport(host, address)
                client = httpx.AsyncClient(
                    headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, **pinned
                )
                self._clients[host] = client
        return client

    async def get(
        self, url: str, *, limit: int, html_only: bool = False, headers: dict | None = None
    ) -> _Response:
        """The answer to a GET of ``url``. A body is only read from a 200 (and, with
        ``html_only``, only from HTML), and only its first ``limit`` bytes. The request has
        REQUEST_DEADLINE to finish, redirects included (TimeoutError past it). ``headers``
        go to ``url`` itself and not to where it redirects."""
        target = httpx.URL(url)
        async with asyncio.timeout(REQUEST_DEADLINE):
            for hop in range(MAX_REDIRECTS + 1):
                client = await self._client(target)
                sent = headers if hop == 0 else None
                async with client.stream("GET", target, headers=sent) as resp:
                    if resp.next_request is not None:
                        target = resp.next_request.url
                        continue
                    if resp.status_code != 200:
                        return _Response(resp.status_code, retry_after=_retry_after(resp))
                    if html_only and "text/html" not in resp.headers.get("content-type", ""):
                        return _Response(resp.status_code)
                    body = await _read(resp, limit)
                    text = body.decode(resp.encoding or "utf-8", errors="replace")
                    etag = None if hop else resp.headers.get("etag")
                    source = _address(str(target)) if hop else url
                    return _Response(resp.status_code, source, text, etag=etag)
        raise httpx.TooManyRedirects(f"more than {MAX_REDIRECTS} redirects", request=resp.request)


def _retry_after(resp: httpx.Response) -> float:
    """Retry-After in seconds. 0 when it's absent or a date, which few servers send."""
    try:
        return min(max(float(resp.headers.get("retry-after", 0)), 0.0), MAX_RETRY_AFTER)
    except ValueError:
        return 0.0


async def _read(resp: httpx.Response, limit: int) -> bytearray:
    body = bytearray()
    async for chunk in resp.aiter_bytes():
        body += chunk[: limit - len(body)]
        if len(body) >= limit:
            log.info("read only the first %d bytes of %s", limit, resp.url)
            break
    return body


@dataclass
class Page:
    url: str
    title: str | None
    text: str | None  # None when the page hasn't changed since the read it was ``known`` from
    links: list[str] | None = None  # None when they weren't looked for
    etag: str | None = None
    digest: str = ""

    def validators(self) -> dict[str, str]:
        """The header that asks a site to send the page only if it has changed. Only an ETag is
        trusted with that: a Last-Modified can be the date of a template whose content comes
        from somewhere else, and such a page would never be read again."""
        return {"If-None-Match": self.etag} if self.etag else {}


class _Pace:
    """How fast one crawl may send requests: ``width`` at once, ``spacing`` seconds apart."""

    def __init__(self, crawl_delay: float | None) -> None:
        self.width = CONCURRENCY
        self._spacing = SPACING_SECONDS
        self._next = 0.0
        self._busy_waits = 0
        self.keep(crawl_delay)

    def keep(self, crawl_delay: float | None) -> None:
        """Hold to a robots.txt's Crawl-delay, counted from the last request too."""
        if crawl_delay:
            self.width = 1
            spacing = max(self._spacing, min(float(crawl_delay), MAX_CRAWL_DELAY))
            self._next += spacing - self._spacing
            self._spacing = spacing

    async def turn(self) -> int:
        """Wait until the next request may go out. Returns how many times the site had been
        busy by then, for ``back_off``."""
        clock = asyncio.get_running_loop().time
        while (wait := self._next - clock()) > 0:
            await asyncio.sleep(wait)
        self._next = clock() + self._spacing
        return self._busy_waits

    def back_off(self, turn: int, seconds: float) -> bool:
        """The site refused the request that went out on ``turn`` because it's busy: hold every
        request for ``seconds``, and read one page at a time from here on. False once it has
        said so too often to be worth asking again. Requests that were out together and are
        refused together count as one time."""
        if turn == self._busy_waits:  # nothing sent since the last wait has been refused yet
            if self._busy_waits == MAX_BUSY_WAITS:
                return False
            self._busy_waits += 1
        self.width = 1
        self._spacing = max(self._spacing, DELAY_SECONDS)
        hold = asyncio.get_running_loop().time() + max(seconds, self._spacing)
        self._next = max(self._next, hold)
        return True


async def _load_robots(fetcher: _Fetcher, start_url: str) -> RobotFileParser:
    rp = RobotFileParser()
    try:
        resp = await fetcher.get(urljoin(start_url, "/robots.txt"), limit=MAX_ROBOTS_BYTES)
        # The parser drops a Crawl-delay that isn't a whole number, so round it up to one.
        text = re.sub(
            r"(?im)^(\s*crawl-delay\s*:\s*)(\d*\.\d+)",
            lambda m: f"{m[1]}{math.ceil(float(m[2]))}",
            resp.text or "",
        )
        rp.parse(text.splitlines())
    except Exception:
        rp.parse([])  # no robots reachable -> allow
    return rp


def _address(url: str) -> str:
    """``url`` written one way, so that a page linked to as ``https://Ex.test:443`` and as
    ``https://ex.test/#top`` is read once. ValueError when it can't be read as a URL."""
    parts = urlsplit(url)
    user, at, host = parts.netloc.rpartition("@")
    host = host.lower().removesuffix({"http": ":80", "https": ":443"}.get(parts.scheme, ""))
    return parts._replace(netloc=user + at + host, path=parts.path or "/", fragment="").geturl()


def _links(tree: lxml_html.HtmlElement, base_url: str, root_netloc: str) -> list[str]:
    """The same-site links on a page, each once, in the order the page has them. The order
    decides which pages a crawl reaches before its page cap, so it has to be the same on
    every read: a set's isn't from one process to the next, and a re-read after a restart
    used to swap most of a big site's passages for those of other pages."""
    out: dict[str, None] = {}
    for anchor in tree.iter("a"):
        href = (anchor.get("href") or "").strip()
        if not href or href.startswith(("mailto:", "javascript:", "tel:", "#")):
            continue
        try:
            full = _address(urljoin(base_url, href))
            parsed = urlparse(full)
        except ValueError:  # e.g. "http://[bad"
            continue
        if parsed.scheme in ("http", "https") and parsed.netloc == root_netloc:
            out[full] = None
    return list(out)


def _title(tree: lxml_html.HtmlElement) -> str | None:
    title = tree.find(".//title")
    return ((title.text or "").strip() or None) if title is not None else None


def _parse(
    html: str, url: str, root_netloc: str, *, links: bool
) -> tuple[Page | None, list[str]]:
    """The page's main text and title (None when there's no text), and the same-site links
    on it when ``links``. A big page takes a while to parse, so the crawl runs this in a
    worker thread rather than on the event loop the bot and the API share."""
    tree = trafilatura.load_html(html)
    if tree is None:  # not enough of a page to have a text, but it may still link to some
        with contextlib.suppress(LxmlError, ValueError):
            tree = lxml_html.document_fromstring(html)
        return None, _links(tree, url, root_netloc) if links and tree is not None else []
    # Before extract(), which is free to change the tree it's given.
    found = _links(tree, url, root_netloc) if links else []
    title = _title(tree)
    text = trafilatura.extract(tree, include_comments=False, include_tables=True) or ""
    return (Page(url=url, title=title, text=text) if text.strip() else None), found


async def crawl(
    start_url: str,
    *,
    max_depth: int = 1,
    max_pages: int = 25,
    public_only: bool = False,
    known: Mapping[str, Page] | None = None,
) -> list[Page]:
    """The pages of a site, breadth first from ``start_url``. ``known`` is what an earlier
    read found, by address: a page that's still the same comes back with no ``text``, and so
    does one that can't be read this time, so that a bad moment isn't taken for a page that
    was removed. The start page is the exception: without it, nothing was read."""
    known = known or {}
    try:
        address = _address(start_url)
    except ValueError:  # e.g. "https://[bad"
        address = ""
    root_netloc = urlparse(address).netloc
    if not root_netloc:
        raise ValueError(f"invalid URL: {start_url}")
    start_url = address
    if public_only:
        # Checked up front as well, so a refused start page is the source's error rather
        # than an empty read.
        reason = await non_public_reason(start_url)
        if reason:
            raise NonPublicHost(f"not read: {reason}")

    pages: list[Page] = []
    seen: set[str] = set()
    queue: deque[tuple[str, int]] = deque([(start_url, 0)])
    parsing = asyncio.Lock()  # parsing holds the GIL, so two at once would only starve the bot

    async with _Fetcher(public_only=public_only) as fetcher:
        robots = await _load_robots(fetcher, start_url)
        pace = _Pace(robots.crawl_delay(USER_AGENT))
        clock = asyncio.get_running_loop().time
        deadline = clock() + CRAWL_DEADLINE

        async def fetch(url: str, prior: Page | None) -> _Response:
            while True:
                turn = await pace.turn()
                resp = await fetcher.get(
                    url, limit=MAX_PAGE_BYTES, html_only=True,
                    headers=prior.validators() if prior else None,
                )
                if resp.status not in (429, 503) or not pace.back_off(turn, resp.retry_after):
                    return resp

        async def settle(landing: str) -> bool:
            """Crawl on from where the start page was found, when all that changed is a
            ``www.``: the site's full links have that host. Any other host is another site.
            False when the new host's robots.txt keeps the page from being read."""
            nonlocal root_netloc, robots
            there, asked = urlparse(landing), urlparse(start_url)
            if there.netloc == root_netloc or (
                there.hostname.removeprefix("www.") != asked.hostname.removeprefix("www.")
            ):
                return True
            root_netloc = there.netloc
            robots = await _load_robots(fetcher, landing)
            pace.keep(robots.crawl_delay(USER_AGENT))
            return robots.can_fetch(USER_AGENT, landing)

        # A read gives the page, its links, its depth and the address it was found at.
        def unread(url: str, depth: int) -> tuple[Page | None, list[str], int, str]:
            page = known.get(url) if depth else None
            links = page.links if page is not None and depth < max_depth else None
            return page and replace(page, text=None), links or [], depth, url

        async def read(url: str, depth: int) -> tuple[Page | None, list[str], int, str]:
            if clock() > deadline:
                return unread(url, depth)
            deeper = depth < max_depth
            prior = known.get(url)
            if prior is not None and deeper and prior.links is None:
                prior = None  # its links are wanted now, and weren't then
            try:
                resp = await fetch(url, prior)
            except (httpx.TransportError, TimeoutError):
                return unread(url, depth)
            except Exception:
                return None, [], depth, url
            if resp.status in UNAVAILABLE or resp.status >= 500:
                return unread(url, depth)
            if resp.status == 304 and prior is not None:
                page = replace(prior, text=None)
                links = prior.links
            elif resp.text is None:
                return None, [], depth, url
            elif depth == 0 and not await settle(resp.url):
                log.info("robots.txt disallows %s", resp.url)
                return None, [], depth, url
            else:
                digest = hashlib.sha256(resp.text.encode("utf-8", "replace")).hexdigest()
                if prior is not None and prior.digest == digest:
                    page = replace(prior, text=None, etag=resp.etag)
                    links = prior.links
                else:
                    # Links are relative to where the page was found. If that's another site,
                    # they're still taken from the address asked for: a site whose every page
                    # redirects to a new name is read that way.
                    here = urlparse(resp.url).netloc == root_netloc
                    async with parsing:
                        page, links = await asyncio.to_thread(
                            _parse, resp.text, resp.url if here else url, root_netloc, links=deeper
                        )
                    if page is not None:
                        page.url = url  # what the next read asks for
                        page.links = links if deeper else None
                        page.etag, page.digest = resp.etag, digest
            # A known page can have links from when it was nearer the start than it is now.
            return page, (links or []) if deeper else [], depth, resp.url or url

        # Reads run side by side but are taken in queue order, and no more are started than
        # pages are still wanted, so the crawl reads what a one-at-a-time crawl would.
        reads: deque[asyncio.Task] = deque()
        found_at: set[str] = set()  # one page can have several addresses redirect to it
        stopped = False
        try:
            while len(pages) < max_pages:
                if queue and not stopped and clock() > deadline:
                    log.warning("stopped reading %s after %d pages: out of time", start_url, len(pages))
                    stopped = True  # what's left of the queue only gives pages already known
                while queue and len(reads) < min(pace.width, max_pages - len(pages)):
                    url, depth = queue.popleft()
                    if url in seen or url in found_at:
                        continue
                    seen.add(url)
                    if not robots.can_fetch(USER_AGENT, url):
                        log.info("robots.txt disallows %s", url)
                        continue
                    reads.append(asyncio.create_task(read(url, depth)))
                if not reads:
                    break
                page, links, depth, address = await reads.popleft()
                if page is not None and address not in found_at:
                    found_at.add(address)
                    pages.append(page)
                queue.extend((link, depth + 1) for link in links if link not in seen)
        finally:
            for task in reads:
                task.cancel()
            await asyncio.gather(*reads, return_exceptions=True)

    return pages


async def fetch_page(
    url: str, *, public_only: bool = False, known: Mapping[str, Page] | None = None
) -> Page | None:
    """Fetch and extract a single page (KB source type 'url'). ``known`` as for ``crawl``."""
    pages = await crawl(url, max_depth=0, max_pages=1, public_only=public_only, known=known)
    return pages[0] if pages else None
