"""Live catalog of SDK extensions (operator-authored + seeded built-ins).

Reads ``ExtensionPackage`` rows and builds runtime ``Extension`` objects, cached in
process with a short TTL (mirrors ``olisar.runtime_keys``) so the synchronous catalog
helpers in ``base`` can union it and an authoring save is picked up live — the API
calls ``invalidate()`` after every mutation. ``cached()`` returns the last snapshot
without a DB round-trip for the rare sync caller. Once the TTL is up, only the packages
that changed in the database are read and built again.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from sqlalchemy import func, select

from olisar.db.models import ExtensionPackage
from olisar.extensions import sdk_loader

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from olisar.extensions.base import Extension

log = logging.getLogger("olisar.extensions.user_registry")

_CACHE_TTL = 5.0
_cache: dict[str, "Extension"] | None = None
_cache_at = 0.0
_stamps: dict[str, tuple] = {}  # each cached package's row as of its build; see _stamp_query


def cached() -> dict[str, "Extension"]:
    """The last-loaded snapshot (possibly empty if never loaded). Sync."""
    return _cache or {}


def _stamp_query():
    """One small row per package that changes when the package does. ``updated_at`` moves on
    every ORM write, which is how Olisar writes them; the rest catches most edits made to the
    database by hand."""
    p = ExtensionPackage
    return select(
        p.key, p.updated_at, p.version, p.origin, p.content_hash,
        func.length(p.compiled_js), func.length(p.manifest), func.length(p.permissions),
    )


async def load(session: "AsyncSession") -> dict[str, "Extension"]:
    """Build (or return cached) Extensions for every stored package."""
    global _cache, _cache_at, _stamps
    now = time.monotonic()
    if _cache is not None and (now - _cache_at) < _CACHE_TTL:
        return _cache
    stamps = {key: tuple(rest) for key, *rest in (await session.execute(_stamp_query())).all()}
    known = _cache or {}
    changed = [key for key, stamp in stamps.items() if key not in known or _stamps.get(key) != stamp]
    built: dict[str, "Extension"] = {}
    if changed:
        rows = await session.scalars(select(ExtensionPackage).where(ExtensionPackage.key.in_(changed)))
        for pkg in rows.all():
            try:
                built[pkg.key] = sdk_loader.build_extension(pkg)
            except Exception:
                log.exception("failed to build extension %s", pkg.key)
    # In the table's order, whichever were rebuilt: it's the order the model sees the tools in.
    out = {
        key: built[key] if key in built else known[key]
        for key in stamps if key in built or (key in known and key not in changed)
    }
    _cache, _cache_at, _stamps = out, now, stamps
    return _cache


def invalidate() -> None:
    """Drop the cache so the next load re-queries the DB (call after a save)."""
    global _cache
    _cache = None
