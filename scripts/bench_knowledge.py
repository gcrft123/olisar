"""Time the knowledge base end to end and stage by stage, for this checkout or another one.

    uv run python scripts/bench_knowledge.py fetch                  # once: save 40 public pages
    uv run python scripts/bench_knowledge.py e2e --key paid --reread
    uv run python scripts/bench_knowledge.py e2e --key free --tokens-per-minute 30000
    uv run python scripts/bench_knowledge.py stages

``--tree DIR`` measures the code in another checkout, to compare two versions. ``e2e`` adds a
25-page site to the bot's own memory worker and waits until every passage is searchable. The
site is served from this machine out of the saved pages and Gemini is a stand-in, each with
the latency given, so it needs no key and touches no bot. ``stages`` times the parts alone.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import io
import json
import logging
import os
import random
import re
import sqlite3
import statistics
import struct
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

PAGES = Path(tempfile.gettempdir()) / "olisar-bench-pages"
SEEDS = {
    "python": "https://docs.python.org/3/library/index.html",
    "mdn": "https://developer.mozilla.org/en-US/docs/Web/HTTP",
    "wikipedia": "https://en.wikipedia.org/wiki/Web_crawler",
    "sqlite": "https://www.sqlite.org/docs.html",
}
GUILD = 77


def fetch() -> None:
    """Ten pages from each site, one request at a time."""
    PAGES.mkdir(exist_ok=True)
    index = []
    for site, seed in SEEDS.items():
        host, queue, seen, saved = urllib.parse.urlparse(seed).netloc, [seed], set(), 0
        while queue and saved < 10:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            time.sleep(0.5)
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (page sampler)"})
            try:
                with urllib.request.urlopen(request, timeout=15) as resp:
                    body, kind = resp.read(), resp.headers.get("content-type", "")
            except OSError as exc:
                print(f"skipped {url}: {exc}")
                continue
            if "text/html" not in kind:
                continue
            (PAGES / f"{site}-{saved}.html").write_bytes(body)
            index.append({"file": f"{site}-{saved}.html", "url": url})
            saved += 1
            if saved == 1:
                hrefs = re.findall(r'href="([^"#?]+)"', body.decode("utf-8", "replace"))
                found = [urllib.parse.urlparse(urllib.parse.urljoin(url, h)) for h in hrefs]
                found = [
                    p.geturl() for p in found
                    if p.netloc == host and ":" not in p.path
                    and not re.search(r"\.(css|js|png|svg|ico|xml|json|pdf|zip)$", p.path)
                ]
                queue = found[len(found) // 4:]
    (PAGES / "index.json").write_text(json.dumps(index))
    print(f"{len(index)} pages in {PAGES}")


def saved_pages() -> list[tuple[str, str, bytes]]:
    if not (PAGES / "index.json").exists():
        sys.exit("no saved pages: run `fetch` first")
    index = json.loads((PAGES / "index.json").read_text())
    return [(row["file"], row["url"], (PAGES / row["file"]).read_bytes()) for row in index]


def report(name: str, runs: list[float], note: str = "") -> None:
    print(
        f"{name:32s} median {statistics.median(runs):8.1f} ms   "
        f"range {min(runs):.1f}-{max(runs):.1f}   n={len(runs)}   {note}", flush=True,
    )


async def make_db() -> str:
    from olisar.db import engine
    from scripts.init_db import create_schema

    path = str(Path(os.environ["OLISAR_DATA_DIR"]) / "bot.db")
    engine.pin_database(path)
    with contextlib.redirect_stdout(io.StringIO()):
        await create_schema()
    return path


# ── stages ────────────────────────────────────────────────────────────────────


def parse_stage() -> None:
    from olisar.knowledge import crawler

    pages = [(url, body.decode("utf-8", "replace"), name) for name, url, body in saved_pages()]
    for site in SEEDS:
        mine = [p for p in pages if p[2].startswith(site)]
        runs = []
        for _ in range(5):
            start = time.process_time()
            for url, html, _name in mine:
                crawler._parse(html, url, urllib.parse.urlparse(url).netloc, links=True)
            runs.append((time.process_time() - start) * 1000 / len(mine))
        report(f"parse a {site} page (CPU)", runs)


async def storage_stages(passages: int, reps: int) -> None:
    import sqlite_vec

    from api.routers import knowledge as router
    from olisar.db.engine import session_scope
    from olisar.db.models import KBSource
    from olisar.knowledge import crawler, ingest, retrieval, sources

    con = sqlite3.connect(await make_db(), isolation_level=None)
    con.enable_load_extension(True)
    sqlite_vec.load(con)
    rng = random.Random(1)
    vectors = [struct.pack("768f", *(rng.gauss(0, 1) for _ in range(768))) for _ in range(64)]
    next_id = iter(range(1, 10**6))

    def count(sql: str) -> int:
        return con.execute(sql).fetchall()[0][0]

    def seed(chunks: int) -> int:
        """A ready source with ``chunks`` embedded passages."""
        sid = next(next_id)
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "INSERT INTO kb_source(id, guild_id, type, uri, title, status, crawl_depth, max_pages,"
            " public_only, refresh_interval_hours, created_at)"
            " VALUES (?, ?, 'website', 'http://x', 't', 'ready', 1, 25, 1, 0, '2026-01-01 00:00:00')",
            (sid, GUILD),
        )
        con.executemany(
            "INSERT INTO kb_chunk(source_id, guild_id, ordinal, content, token_count, page_url,"
            " heading_path, embedded) VALUES (?, ?, ?, ?, 500, 'http://x/p', 't', 1)",
            [(sid, GUILD, i, text) for i, text in enumerate(texts("a", chunks))],
        )
        ids = [r[0] for r in con.execute("SELECT id FROM kb_chunk WHERE source_id = ?", (sid,))]
        con.executemany(
            "INSERT INTO kb_chunk_embedding(rowid, guild_id, embedding) VALUES (?, ?, ?)",
            [(i, GUILD, vectors[i % 64]) for i in ids],
        )
        con.execute("COMMIT")
        return sid

    def texts(tag: str, n: int) -> list[str]:
        return [f"{tag} passage {i} " + "lorem ipsum " * 150 + "end" for i in range(n)]

    async def timed(coro) -> tuple[float, object]:
        start = time.perf_counter()
        result = await coro
        return (time.perf_counter() - start) * 1000, result

    async def ingest_texts(sid: int, wanted: list[str]) -> float:
        """The ingest worker over ``wanted``, with only the network read replaced."""
        con.execute("UPDATE kb_source SET status = 'pending' WHERE id = ?", (sid,))
        page = crawler.Page(url="http://x/p", title="t", text="\n\n".join(wanted))
        if hasattr(ingest, "READER"):
            gathered = [page]
        else:  # before pages were remembered, _gather returned passages
            gathered = [{"text": t, "url": page.url, "title": page.title} for t in wanted]
        with (
            patch.object(ingest, "_gather", AsyncMock(return_value=gathered)),
            patch.object(ingest, "chunk_document", lambda _text: wanted),
        ):
            ms, handled = await timed(ingest.process_pending_sources())
        stored = [
            r[0] for r in con.execute(
                "SELECT content FROM kb_chunk WHERE source_id = ? ORDER BY ordinal", (sid,)
            )
        ]
        assert handled and stored == wanted, "the stored passages aren't the ones read"
        return ms

    async def delete(sid: int) -> int:
        async with session_scope() as session:
            return await sources.delete_source(session, await session.get(KBSource, sid))

    first, same, changed, deleted = [], [], [], []
    for _ in range(reps):
        first.append(await ingest_texts(seed(0), texts("n", passages)))
        sid = seed(passages)
        same.append(await ingest_texts(sid, texts("a", passages)))
        changed.append(await ingest_texts(sid, texts("b", passages)))
        sid = seed(passages)
        ms, removed = await timed(delete(sid))
        assert removed == passages
        assert count(f"SELECT count(*) FROM kb_chunk WHERE source_id = {sid}") == 0
        deleted.append(ms)
    orphans = "SELECT count(*) FROM kb_chunk_embedding WHERE rowid NOT IN (SELECT id FROM kb_chunk)"
    assert count(orphans) == 0
    report(f"store {passages} new passages", first)
    report(f"re-read {passages}, none changed", same)
    report(f"re-read {passages}, all changed", changed)
    report(f"delete a source of {passages}", deleted)

    for table in ("kb_source", "kb_chunk", "kb_chunk_embedding"):
        con.execute(f"DELETE FROM {table}")
    for _ in range(30):
        seed(200)
    runs = [await timed(router.list_sources(SimpleNamespace(guild_id=GUILD))) for _ in range(20)]
    assert [s["chunks"] for s in runs[0][1]] == [200] * 30
    report("GET /api/knowledge, 30 sources", [ms for ms, _ in runs])

    query = list(struct.unpack("768f", vectors[3]))

    async def search() -> str:
        async with session_scope() as session:
            return await retrieval.kb_block_from_qvec(session, GUILD, query, k=4)

    runs = [await timed(search()) for _ in range(30)]
    assert runs[0][1].count("a passage") == 4
    report("search 6,000 passages", [ms for ms, _ in runs])
    con.close()


# ── end to end ────────────────────────────────────────────────────────────────


async def end_to_end(args) -> None:
    from aiohttp import web
    from google.genai import errors as genai_errors

    from bot.cogs.memory_worker import MemoryWorker
    from olisar import netguard
    from olisar.db.engine import session_scope
    from olisar.db.models import KBSource, KBSourceType, KBStatus
    from olisar.gemini import embeddings, rate_limiter
    from olisar.knowledge import crawler

    names = saved_pages()
    linked = [body for name, _url, body in names if not name.endswith("-0.html")]
    random.Random(4).shuffle(linked)
    files = {f"/p{i}": body for i, body in enumerate(linked[: args.pages - 1])}
    files["/"] = (
        "<html><head><title>Home</title></head><body><article><p>"
        + "Welcome to the handbook, start with any page below. " * 12 + "</p>"
        + "".join(f'<p><a href="{path}">{path}</a></p>' for path in files)
        + "</article></body></html>"
    ).encode()

    asked, failures, embedded, refused = [], [], [], []

    async def serve(request: web.Request) -> web.Response:
        asked.append(request.path)
        await asyncio.sleep(args.page_latency)
        body = files.get(request.path)
        if body is None:
            raise web.HTTPNotFound
        etag = f'"{hashlib.md5(body).hexdigest()}"'
        if request.headers.get("if-none-match") == etag:
            return web.Response(status=304, headers={"ETag": etag})
        return web.Response(
            body=body, content_type="text/html", charset="utf-8", headers={"ETag": etag}
        )

    async def embed_content(*, model, contents, config):
        now, tokens = time.monotonic(), sum(map(len, contents)) // 4
        minute = sum(t for at, _n, _task, t in embedded if now - at < 60)
        if args.tokens_per_minute and minute + tokens > args.tokens_per_minute:
            refused.append(now)
            raise genai_errors.ClientError(429, {"error": {"code": 429, "message": "tokens"}})
        embedded.append((now, len(contents), config.task_type, tokens))
        await asyncio.sleep(args.embed_latency)
        values = []
        for content in contents:
            rng = random.Random(content)
            values.append(SimpleNamespace(values=[rng.gauss(0, 1) for _ in range(768)]))
        return SimpleNamespace(embeddings=values)

    class Failures(logging.Handler):
        def emit(self, record):
            failures.append(self.format(record))

    logging.getLogger().addHandler(Failures(logging.ERROR))

    path = await make_db()
    limiter = rate_limiter.get_rate_limiter()
    limiter.use_key("bench")
    limiter.set_paid("bench", args.key == "paid")
    app = web.Application()
    app.router.add_get("/{path:.*}", serve)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    models = SimpleNamespace(embed_content=embed_content)
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    gemini = SimpleNamespace(aclient=AsyncMock(return_value=client))
    for p in (
        patch.object(crawler, "_resolve", AsyncMock(return_value=["93.184.216.34"])),
        patch.object(netguard, "resolve_public", AsyncMock(return_value="127.0.0.1")),
        patch.object(embeddings, "get_gemini", lambda: gemini),
        patch.object(embeddings.spend, "over_budget", AsyncMock(return_value=False)),
    ):
        p.start()

    # Never blocks on a lock: whoever holds one needs this event loop to let go of it.
    con = sqlite3.connect(path, isolation_level=None, timeout=0)

    def one(sql: str):
        return con.execute(sql).fetchall()[0][0]

    # The worker's loops have already gone round once, as on a bot that's been up a while.
    MemoryWorker(SimpleNamespace(wait_until_ready=AsyncMock()))
    await asyncio.sleep(3)
    lags, waits = [], []

    async def watch_loop() -> None:
        while True:
            start = time.perf_counter()
            await asyncio.sleep(0.01)
            lags.append((time.perf_counter() - start - 0.01) * 1000)

    async def members_talking() -> None:
        """A message every 5 seconds, embedded the way recall does before Olisar answers."""
        n = 0
        while True:
            n += 1
            start = time.monotonic()
            with contextlib.suppress(rate_limiter.RateLimitExceeded):
                await embeddings.embed_query(f"question {n}")
            waits.append(time.monotonic() - start)
            await asyncio.sleep(5)

    background = [asyncio.create_task(watch_loop()), asyncio.create_task(members_talking())]

    async def follow(label: str) -> None:
        requests, batches, cpu = len(asked), len(embedded), time.process_time()
        start, read = time.monotonic(), None
        while True:
            if read is None and one("SELECT status FROM kb_source") in ("ready", "error"):
                read = time.monotonic() - start
            if read is not None and not one("SELECT count(*) FROM kb_chunk WHERE embedded = 0"):
                break
            await asyncio.sleep(0.05)
        done, cpu = time.monotonic() - start, time.process_time() - cpu
        passages = sorted(r[0] for r in con.execute("SELECT content FROM kb_chunk"))
        vectors = one("SELECT count(*) FROM kb_chunk_embedding_rowids")
        assert one("SELECT status FROM kb_source") == "ready" and vectors == len(passages)
        texts = sum(n for _at, n, task, _t in embedded[batches:] if task == "RETRIEVAL_DOCUMENT")
        print(
            f"{label:8s} read {read:6.1f} s   searchable {done:6.1f} s   CPU {cpu:5.1f} s   "
            f"{len(asked) - requests} requests, {len(passages)} passages "
            f"({hashlib.md5('|'.join(passages).encode()).hexdigest()[:8]}), {texts} embedded",
            flush=True,
        )

    async with session_scope() as session:
        session.add(KBSource(
            guild_id=GUILD, type=KBSourceType.website, uri=f"http://site.test:{port}/", title="",
            status=KBStatus.pending, crawl_depth=1, max_pages=args.pages,
        ))
    await follow("first")
    if args.reread:
        while True:
            try:
                con.execute("UPDATE kb_source SET status = 'pending'")
                break
            except sqlite3.OperationalError:
                await asyncio.sleep(0.01)
        await follow("re-read")
    for task in background:
        task.cancel()
    lags.sort()
    print(
        f"         event loop late by {lags[len(lags) // 2]:.1f} ms p50, "
        f"{lags[len(lags) * 99 // 100]:.1f} p99, {lags[-1]:.0f} max   "
        f"message embedding {statistics.median(waits):.1f} s median, {max(waits):.1f} worst "
        f"(n={len(waits)})   {len(refused)} refusals, {len(failures)} errors", flush=True,
    )
    for failure in failures[:2]:
        print(failure[-800:])


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=("fetch", "e2e", "stages"))
    parser.add_argument("--tree", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--key", choices=("free", "paid"), default="paid")
    parser.add_argument("--pages", type=int, default=25)
    parser.add_argument("--reread", action="store_true")
    parser.add_argument("--page-latency", type=float, default=0.2)
    parser.add_argument("--embed-latency", type=float, default=0.5)
    parser.add_argument("--tokens-per-minute", type=int, default=0, help="0 for no limit")
    parser.add_argument("--passages", type=int, default=500)
    parser.add_argument("--reps", type=int, default=5)
    args = parser.parse_args()
    if args.command == "fetch":
        return fetch()

    tree = str(Path(args.tree).resolve())
    sys.path[0] = tree  # this script's folder, which would shadow nothing useful
    os.environ["OLISAR_DATA_DIR"] = tempfile.mkdtemp(prefix="olisar-bench-")
    import olisar

    assert olisar.__file__.startswith(tree), f"measuring {olisar.__file__}, not {tree}"
    if args.command == "stages":
        parse_stage()
        asyncio.run(storage_stages(args.passages, args.reps))
    else:
        asyncio.run(end_to_end(args))
    sys.stdout.flush()
    os._exit(0)  # the worker's loops and pooled connections don't end by themselves


if __name__ == "__main__":
    main()
