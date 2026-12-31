"""Knowledge-base ingestion worker.

Owned by the bot process (single embed-quota owner). One pending source is
processed per call: claim it, gather chunks via network/extraction *outside* any
DB transaction (so crawls don't hold a write lock), then write chunks in a short
transaction. The chunks land with embedded=False; olisar.knowledge.index vectorizes
them. Re-ingest is idempotent (old chunks + vectors are replaced).

Re-reading is content-keyed rather than destructive: a passage whose text is unchanged keeps
its row, and therefore its embedding, so a scheduled re-read of a page that hasn't changed
costs nothing against the free embedding quota. See :func:`plan_chunk_sync`.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from pathlib import Path
from typing import NamedTuple

import trafilatura
from sqlalchemy import bindparam, delete, insert, or_, select, update

from olisar.db.engine import session_scope
from olisar.db.models import KBChunk, KBPage, KBSource, KBSourceType, KBStatus, utcnow
from olisar.knowledge.chunker import chunk_document
from olisar.knowledge.crawler import Page, crawl, fetch_page
from olisar.knowledge.extract import extract_document
from olisar.memory.vectors import delete_embedding
from olisar.memory.writer import estimate_tokens

log = logging.getLogger("olisar.knowledge.ingest")


# What turned a page's HTML into passages: the extraction library, and a number to raise when
# a change here, in the crawler or in the chunker alters the passages an unchanged page gives.
# Until its pages change, a source keeps the passages the last reader made of them.
READER = f"trafilatura {trafilatura.__version__}, 3"


async def _gather(
    stype: KBSourceType, uri: str, depth: int, max_pages: int, known: dict[str, Page] | None = None
) -> list[Page]:
    """Network/extraction only — no DB. Web sources are read from public addresses only,
    every one of them (see ``KBSource.public_only``). A page in ``known`` that hasn't changed
    comes back without its text."""
    if stype == KBSourceType.doc:
        # pypdf and python-docx can take seconds over a big file, and this runs on the
        # event loop the bot and the API share, so they get a worker thread.
        text = await asyncio.to_thread(extract_document, uri)
        return [Page(url=None, title=Path(uri).name, text=text)]
    if stype == KBSourceType.url:
        page = await fetch_page(uri, public_only=True, known=known)
        return [page] if page else []
    if stype == KBSourceType.website:
        return await crawl(
            uri, max_depth=depth, max_pages=max_pages, public_only=True, known=known
        )
    return []


def _records(pages: list[Page], stored: dict[str | None, list[str]]) -> list[dict]:
    """The passages of ``pages`` in order. ``stored`` is the ones already held, by page, which
    is what an unchanged page still says."""
    records: list[dict] = []
    for page in pages:
        chunks = stored.get(page.url, []) if page.text is None else chunk_document(page.text)
        records.extend({"text": c, "url": page.url, "title": page.title} for c in chunks)
    return records


async def _known_pages(session, source_id: int) -> dict[str, Page]:
    """The pages of a source that passages are held from. One read by this READER doesn't have
    to be parsed again if it hasn't changed. Of any other, only the address and title are
    given: it has to be read again, but its passages can be kept if it can't be."""
    held = await session.execute(
        select(KBChunk.page_url, KBChunk.heading_path)
        .where(KBChunk.source_id == source_id, KBChunk.page_url.is_not(None))
        .distinct()
    )
    pages = {url: Page(url=url, title=title, text=None) for url, title in held}
    rows = await session.scalars(
        select(KBPage).where(KBPage.source_id == source_id, KBPage.reader == READER)
    )
    for r in rows:
        if r.url in pages:
            pages[r.url] = Page(
                url=r.url, title=r.title, text=None, links=r.links,
                etag=r.etag, digest=r.digest,
            )
    return pages


async def _store_pages(session, source_id: int, pages: list[Page]) -> None:
    await session.execute(delete(KBPage).where(KBPage.source_id == source_id))
    rows = [
        {
            "source_id": source_id, "url": p.url, "title": p.title, "links": p.links,
            "etag": p.etag, "digest": p.digest, "reader": READER,
        }
        for p in pages
        if p.digest
    ]
    if rows:
        await session.execute(insert(KBPage), rows)


class ChunkPlan(NamedTuple):
    """What a re-read changes. ``reuse`` is ``(chunk_id, ordinal, url, title)``; ``insert`` is
    ``(ordinal, record)``; ``delete`` is the chunk ids no longer present upstream."""

    reuse: list[tuple[int, int, str | None, str | None]]
    insert: list[tuple[int, dict]]
    delete: list[int]


def plan_chunk_sync(existing: list[tuple[int, str]], records: list[dict]) -> ChunkPlan:
    """Match freshly-read passages against the ones already stored, by exact text.

    Pure, so the matching rules are testable without a schema. The point is the embedding: a
    ``kb_chunk`` row's id *is* its rowid in the ``kb_chunk_embedding`` vector table, so a row
    that survives a re-read keeps its vector and never has to be embedded again. Wiping and
    re-inserting every passage — which is what this used to do — re-embedded a whole site on
    every read, which is affordable once by hand and not at all on a schedule.

    Position is not identity: a page that gains a paragraph shifts every passage after it, so
    matching by ordinal would count the whole tail as new. Text is the key, and duplicate text
    is matched one-for-one so a page carrying the same boilerplate twice stays stable.
    """
    buckets: dict[str, deque[int]] = {}
    for chunk_id, content in existing:
        buckets.setdefault(content, deque()).append(chunk_id)

    reuse: list[tuple[int, int, str | None, str | None]] = []
    insert: list[tuple[int, dict]] = []
    for ordinal, rec in enumerate(records):
        bucket = buckets.get(rec["text"])
        if bucket:
            reuse.append((bucket.popleft(), ordinal, rec.get("url"), rec.get("title")))
        else:
            insert.append((ordinal, rec))

    delete = [chunk_id for bucket in buckets.values() for chunk_id in bucket]
    return ChunkPlan(reuse=reuse, insert=insert, delete=delete)


async def _apply_chunk_plan(session, source_id: int, guild_id: int, plan: ChunkPlan) -> None:
    """Write a :func:`plan_chunk_sync` result. Reused rows keep their id, and with it their
    embedding and ``embedded`` flag; only their position and page metadata move.

    One batch per kind of change rather than a statement per passage. This transaction holds
    SQLite's only write lock, and a big source that had changed throughout kept it past the
    5 seconds other writers wait for it."""
    if plan.reuse:
        moved = KBChunk.__table__
        await session.execute(
            update(moved)
            .where(
                moved.c.id == bindparam("chunk_id"),
                # Most of a re-read finds each passage where it was: leave those unwritten.
                or_(
                    moved.c.ordinal != bindparam("new_ordinal"),
                    moved.c.page_url.is_distinct_from(bindparam("new_url")),
                    moved.c.heading_path.is_distinct_from(bindparam("new_title")),
                ),
            )
            .values(
                ordinal=bindparam("new_ordinal"),
                page_url=bindparam("new_url"),
                heading_path=bindparam("new_title"),
            ),
            [
                {"chunk_id": cid, "new_ordinal": ordinal, "new_url": url, "new_title": title}
                for cid, ordinal, url, title in plan.reuse
            ],
        )

    if plan.delete:
        await delete_embedding(session, "kb_chunk_embedding", *plan.delete)
        await session.execute(
            delete(KBChunk.__table__).where(KBChunk.__table__.c.id == bindparam("chunk_id")),
            [{"chunk_id": cid} for cid in plan.delete],
        )

    if plan.insert:
        await session.execute(
            insert(KBChunk),
            [
                {
                    "source_id": source_id,
                    "guild_id": guild_id,
                    "ordinal": ordinal,
                    "content": rec["text"],
                    "token_count": estimate_tokens(rec["text"]),
                    "page_url": rec.get("url"),
                    "heading_path": rec.get("title"),
                    "embedded": False,
                }
                for ordinal, rec in plan.insert
            ],
        )


async def _claimed(session, source_id: int) -> KBSource | None:
    """The source this read claimed, or None once it's been removed. SQLite gives a removed
    source's id to the next one added, so the row can be another source, still waiting for its
    turn. Only one source is read at a time, so the one marked ``crawling`` is this read's."""
    src = await session.get(KBSource, source_id)
    return src if src is not None and src.status is KBStatus.crawling else None


async def _failed(source_id: int, why: str) -> None:
    async with session_scope() as session:
        src = await _claimed(session, source_id)
        if src is not None:
            src.status = KBStatus.error
            src.error = why[:500]


_CUT_OFF = "the bot stopped while reading this"


async def requeue_abandoned() -> int:
    """Queue every source whose read was cut off by the bot stopping. Returns how many. Only
    for when nothing is being read, before the first :func:`process_pending_sources`. One cut
    off twice running isn't queued again, since reading it may be what stops the bot."""
    cut_off = KBSource.status.in_((KBStatus.crawling, KBStatus.chunking))
    async with session_scope() as session:
        await session.execute(
            update(KBSource)
            .where(cut_off, KBSource.error == _CUT_OFF)
            .values(status=KBStatus.error, error="the bot stopped twice while reading this")
        )
        result = await session.execute(
            update(KBSource).where(cut_off).values(status=KBStatus.pending, error=_CUT_OFF)
        )
    if result.rowcount:
        log.info("reading %d source(s) again that a stop cut off", result.rowcount)
    return result.rowcount


async def process_pending_sources() -> bool:
    """Process one pending source from any guild. Returns True if a source was handled."""
    # Claim the oldest pending source in a short transaction. Deliberately NOT guild-scoped:
    # the console adds sources under whichever server the operator is viewing, and Discord
    # adds them under the server the command ran in — so filtering to one target guild would
    # strand every other server's sources on "pending" forever.
    async with session_scope() as session:
        src = await session.scalar(
            select(KBSource)
            .where(KBSource.status == KBStatus.pending)
            .order_by(KBSource.id)
            .limit(1)
        )
        if src is None:
            return False
        src.status = KBStatus.crawling
        # Stamped in the same transaction as the claim, so the two are never observed apart.
        # olisar.knowledge.refresh relies on that to tell an abandoned claim from a live one.
        src.last_checked_at = utcnow()
        sid, stype, uri = src.id, src.type, src.uri
        depth, max_pages, gid = src.crawl_depth, src.max_pages, src.guild_id
        known = await _known_pages(session, sid)

    # Gather outside any transaction (network-bound).
    try:
        pages = await _gather(stype, uri, depth, max_pages, known)
    except Exception as exc:
        log.exception("ingest failed for source %s", sid)
        await _failed(sid, str(exc))
        return True

    try:
        await _store(sid, gid, pages)
    except Exception as exc:
        log.exception("storing source %s failed", sid)
        # A database error's own text has the whole statement in it, passages included.
        await _failed(sid, f"couldn’t save what was read: {getattr(exc, 'orig', None) or exc}")
    return True


async def _store(sid: int, gid: int, pages: list[Page]) -> None:
    """Replace a source's passages with those of ``pages``, in a short transaction."""
    async with session_scope() as session:
        src = await _claimed(session, sid)
        if src is None:
            return
        existing: list[tuple[int, str]] = []
        stored: dict[str | None, list[str]] = {}
        for chunk_id, content, page_url in await session.execute(
            select(KBChunk.id, KBChunk.content, KBChunk.page_url)
            .where(KBChunk.source_id == sid)
            .order_by(KBChunk.ordinal)
        ):
            existing.append((chunk_id, content))
            stored.setdefault(page_url, []).append(content)
        records = _records(pages, stored)

        if not records:
            # A read that came back empty is a failed read, not an emptied source. This used
            # to delete every passage first and report the error afterwards, so one temporary
            # 502 — or a page that briefly rendered nothing — erased everything Olisar had
            # learned from that source. Harmless while re-reading was a manual act; on a
            # schedule it is a wipe waiting for a bad afternoon. Keep what we have and say so.
            src.status = KBStatus.error
            src.error = (
                f"couldn’t read it this time — keeping the {len(existing)} passages from the "
                "last successful read"
                if existing
                else "no content could be extracted"
            )
            log.warning("ingest for source %s read nothing (%d kept)", sid, len(existing))
            return

        plan = plan_chunk_sync(existing, records)
        await _apply_chunk_plan(session, sid, gid, plan)
        await _store_pages(session, sid, pages)
        src.status = KBStatus.ready
        src.last_ingested_at = utcnow()
        src.error = None

    log.info(
        "ingested source %s: %d passages (%d new, %d unchanged, %d dropped); "
        "%d of %d pages hadn't changed",
        sid, len(records), len(plan.insert), len(plan.reuse), len(plan.delete),
        sum(p.text is None for p in pages), len(pages),
    )
