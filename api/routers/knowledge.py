"""Knowledge-base management endpoints (list / add URL or site / delete).

Doc *uploads* go through the Discord `/olisar learn-doc` command for now;
multipart upload from the dashboard lands with the frontend (Phase 7)."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from api.auth.deps import GuildContext, require_guild_admin
from api.schemas import SourceIn, SourceScheduleIn
from olisar.audit import record_audit
from olisar.db.engine import session_scope
from olisar.db.models import (
    GuildChannelInfo,
    KBChunk,
    KBSource,
    Message,
    SearchMessage,
)
from olisar.knowledge import sources
from olisar.knowledge.refresh import REFRESHABLE_TYPES
from olisar.memory.writer import clear_search_index, dm_index_backlog, rearm_search_index

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


def _aware(value: datetime | None) -> datetime | None:
    """SQLite has no timezone type, so a ``DateTime(timezone=True)`` column reads back naive.
    Values were always written as UTC; this says so."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value: datetime | None) -> str | None:
    """A stored timestamp as an unambiguous ISO string. Sent bare — without the offset — the
    browser parses it as local time, and a source checked an hour ago renders hours away."""
    stamped = _aware(value)
    return stamped.isoformat() if stamped else None


@router.get("")
async def list_sources(gctx: GuildContext = Depends(require_guild_admin)):
    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(KBSource).where(KBSource.guild_id == gctx.guild_id).order_by(KBSource.id)
            )
        ).all()
        counts = dict(
            (
                await session.execute(
                    select(KBChunk.source_id, func.count())
                    .where(KBChunk.source_id.in_([r.id for r in rows]))
                    .group_by(KBChunk.source_id)
                )
            ).all()
        )
        out = []
        for r in rows:
            out.append(
                {
                    "id": r.id,
                    "type": r.type.value,
                    "uri": r.uri,
                    "title": r.title,
                    "status": r.status.value,
                    "error": r.error,
                    "chunks": counts.get(r.id, 0),
                    "crawl_depth": r.crawl_depth,
                    "max_pages": r.max_pages,
                    "refresh_hours": r.refresh_interval_hours,
                    # Serialized as ISO strings; SQLite hands these back naive, so stamp the
                    # UTC the column always held rather than letting the browser read them
                    # as local time.
                    "next_refresh_at": _iso(r.next_refresh_at),
                    "last_checked_at": _iso(r.last_checked_at),
                    "last_ingested_at": _iso(r.last_ingested_at),
                    "can_refresh": r.type in REFRESHABLE_TYPES,
                }
            )
    return out


@router.post("")
async def add_source(body: SourceIn, gctx: GuildContext = Depends(require_guild_admin)):
    if body.type not in ("url", "website"):
        raise HTTPException(status_code=400, detail="type must be 'url' or 'website'")
    if not body.uri.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="uri must be an http(s) URL")
    async with session_scope() as session:
        src = sources.new_source(
            guild_id=gctx.guild_id,
            type=body.type,
            uri=body.uri,
            # Bounds are enforced by SourceIn now, so a bad request is refused with a reason
            # rather than silently turned into a different one.
            crawl_depth=body.crawl_depth,
            max_pages=body.max_pages,
            refresh_hours=body.refresh_hours,
            added_by=gctx.admin.discord_user_id,
        )
        session.add(src)
        await session.flush()
        source_id = src.id
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="add_kb_source",
            target_type="kb_source", target_id=source_id,
            after={"uri": body.uri, "type": body.type, "refresh_hours": body.refresh_hours},
        )
    return {"id": source_id, "status": "pending"}


@router.post("/reindex")
async def reindex(gctx: GuildContext = Depends(require_guild_admin)):
    """Rebuild the server-wide message search index from each channel's history. Resets
    the backfill cursor on every channel; the background worker re-walks them. The index
    rows update in place (keyed by message id), so this is safe to run anytime."""
    async with session_scope() as session:
        await rearm_search_index(session, gctx.guild_id)
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="reindex_search",
            target_type="guild", target_id=gctx.guild_id,
        )
    return {"ok": True}


@router.post("/reindex/clear")
async def clear_index(gctx: GuildContext = Depends(require_guild_admin)):
    """Wipe the server-wide message search index and halt backfill. New posts are still
    indexed live; ``/olisar reindex`` (or Re-index all) rebuilds history."""
    async with session_scope() as session:
        removed = await clear_search_index(session, gctx.guild_id)
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="clear_search_index",
            target_type="guild", target_id=gctx.guild_id, after={"removed": removed},
        )
    return {"ok": True, "removed": removed}


@router.get("/reindex/status")
async def reindex_status(gctx: GuildContext = Depends(require_guild_admin)):
    """Per-channel backfill progress for the message search index."""
    async with session_scope() as session:
        # Only channels in the index — ones set to "not indexed" aren't part of it.
        chans = (
            await session.scalars(
                select(GuildChannelInfo)
                .where(
                    GuildChannelInfo.guild_id == gctx.guild_id,
                    GuildChannelInfo.index_enabled.is_(True),
                )
                .order_by(GuildChannelInfo.position)
            )
        ).all()
        counts = dict(
            (
                await session.execute(
                    select(SearchMessage.channel_id, func.count())
                    .where(SearchMessage.guild_id == gctx.guild_id)
                    .group_by(SearchMessage.channel_id)
                )
            ).all()
        )
        # DMs (guild 0) are surfaced as one aggregate category, regardless of the current
        # server, since they're bot-wide.
        dm_indexed = int(
            await session.scalar(
                select(func.count()).select_from(SearchMessage).where(SearchMessage.guild_id == 0)
            )
            or 0
        )
        dm_msgs = int(
            await session.scalar(
                select(func.count()).select_from(Message).where(
                    Message.guild_id == 0, Message.author_is_bot == False  # noqa: E712
                )
            )
            or 0
        )
        # Done is measured against what the DM backfill would still index, not every DM:
        # an image-only message or an opted-out author's is never indexed, so comparing
        # with dm_msgs left the row saying "indexing" forever.
        dm_pending = int(
            await session.scalar(
                select(func.count()).select_from(dm_index_backlog().subquery())
            )
            or 0
        )
    channels = []
    done = indexing = queued = 0
    for c in chans:
        if c.backfill_done:
            status = "done"
            done += 1
        elif c.last_indexed_message_id is not None:
            status = "indexing"
            indexing += 1
        else:
            status = "queued"
            queued += 1
        channels.append({
            "channel_id": str(c.channel_id),
            "name": c.name or str(c.channel_id),
            "kind": c.kind,
            "status": status,
            "indexed": int(counts.get(c.channel_id, 0)),
        })
    # One aggregate "Direct messages" row for all DM channels (shown once there's DM
    # activity). Its index is rebuilt from the message table by the DM backfill pass.
    if dm_msgs > 0:
        dm_status = "indexing" if dm_pending else "done"
        channels.append({
            "channel_id": "dm",
            "name": "Direct messages",
            "kind": "dm",
            "status": dm_status,
            "indexed": dm_indexed,
        })
        if dm_status == "done":
            done += 1
        else:
            indexing += 1
    return {
        "total": len(channels),
        "done": done,
        "indexing": indexing,
        "queued": queued,
        "running": (indexing + queued) > 0,
        "indexed_messages": int(sum(counts.values())) + dm_indexed,
        "channels": channels,
    }


# The per-source routes are declared after the /reindex ones on purpose. FastAPI matches in
# declaration order, so a "/{source_id}/…" pattern above them would be tried against
# "/reindex/clear" first — it only fails to match today because the literal second segment
# differs, which is not a property to leave load-bearing.


@router.patch("/{source_id}/schedule")
async def set_schedule(
    source_id: int, body: SourceScheduleIn, gctx: GuildContext = Depends(require_guild_admin)
):
    """Set how often a source re-reads itself. 0 turns the schedule off."""
    async with session_scope() as session:
        src = await session.get(KBSource, source_id)
        if src is None or src.guild_id != gctx.guild_id:
            raise HTTPException(status_code=404, detail="source not found")
        if body.refresh_hours and src.type not in REFRESHABLE_TYPES:
            # An uploaded document is a file in the operator's own data dir. Re-reading it
            # would re-extract identical text, or fail if the file has since gone — a Ready
            # source turning itself into an Error one on a timer. Say that, rather than
            # accepting a schedule it would never be a good idea to run.
            raise HTTPException(
                status_code=400,
                detail="uploaded documents don’t change on their own — upload the file "
                       "again to update it",
            )
        before = src.refresh_interval_hours
        sources.set_schedule(src, body.refresh_hours)
        next_at = _iso(src.next_refresh_at)
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="set_kb_refresh",
            target_type="kb_source", target_id=source_id,
            before={"refresh_hours": before}, after={"refresh_hours": body.refresh_hours},
        )
    return {"ok": True, "refresh_hours": body.refresh_hours, "next_refresh_at": next_at}


@router.post("/{source_id}/refresh")
async def refresh_now(source_id: int, gctx: GuildContext = Depends(require_guild_admin)):
    """Read a source again now. Re-queues the row in place — the passages it already has stay
    searchable until the new read replaces them, and unchanged ones are never re-embedded."""
    async with session_scope() as session:
        src = await session.get(KBSource, source_id)
        if src is None or src.guild_id != gctx.guild_id:
            raise HTTPException(status_code=404, detail="source not found")
        if src.status in sources.BUSY:
            raise HTTPException(status_code=409, detail="that source is already being read")
        sources.requeue(src)
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="refresh_kb_source",
            target_type="kb_source", target_id=source_id,
        )
    return {"ok": True, "status": "pending"}


@router.delete("/{source_id}")
async def delete_source(source_id: int, gctx: GuildContext = Depends(require_guild_admin)):
    async with session_scope() as session:
        src = await session.get(KBSource, source_id)
        if src is None or src.guild_id != gctx.guild_id:
            raise HTTPException(status_code=404, detail="source not found")
        removed = await sources.delete_source(session, src)
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="delete_kb_source",
            target_type="kb_source", target_id=source_id,
        )
    return {"ok": True, "removed_chunks": removed}
