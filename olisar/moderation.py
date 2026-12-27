"""Global moderation — a small in-memory ban list synced from the marketplace registry.

A platform developer can ban a Discord id from the registry's developer console; every
bot pulls that blocklist on a short loop (see ``bot.cogs.moderation``) and refuses banned
users in chat and slash commands (enforced in ``bot.access.member_allowed``). The sync
interval is short so a ban takes effect within ~a minute — "checked constantly", not just
at startup. A failed refresh keeps whatever set we last had, so a transient registry
outage neither un-bans nor over-bans.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from olisar.config import settings

log = logging.getLogger("olisar.moderation")

_REFRESH_TIMEOUT = 10.0
# Longer than the time between syncs, so each one goes over the connection the last one opened
# instead of setting up TLS again. (A server that hangs up first just costs a new one.)
_KEEP_CONNECTION = 300.0
_banned: set[int] = set()
_client: httpx.AsyncClient | None = None
_client_loop: asyncio.AbstractEventLoop | None = None


def _http() -> httpx.AsyncClient:
    """The client the syncs share. A client belongs to the event loop it was first used on, so
    a new loop gets a new one."""
    global _client, _client_loop
    loop = asyncio.get_running_loop()
    if _client is None or _client.is_closed or _client_loop is not loop:
        _client = httpx.AsyncClient(
            timeout=_REFRESH_TIMEOUT, limits=httpx.Limits(max_connections=2, keepalive_expiry=_KEEP_CONNECTION)
        )
        _client_loop = loop
    return _client


async def close() -> None:
    """Drop the connection to the registry. The next sync opens another."""
    global _client
    client, _client = _client, None
    if client is not None and _client_loop is asyncio.get_running_loop():
        await client.aclose()


def is_banned(user_id: int | None) -> bool:
    """Whether this Discord user id is on the synced global ban list."""
    if user_id is None:
        return False
    try:
        return int(user_id) in _banned
    except (TypeError, ValueError):
        return False


def banned_ids() -> set[int]:
    return set(_banned)


async def sync_bans() -> bool:
    """Refresh the ban set from the registry. Returns True on a successful refresh; keeps
    the previous set untouched on any error (so an outage doesn't change enforcement)."""
    base = (settings.registry_url or "").rstrip("/")
    if not base:
        return False
    try:
        r = await _http().get(base + "/v1/moderation/bans")
        if r.status_code != 200:
            return False
        ids = r.json().get("bans") or []
    except Exception:  # noqa: BLE001 - transient; keep the last good set
        log.debug("ban-list sync failed", exc_info=True)
        return False
    new: set[int] = set()
    for x in ids:
        try:
            new.add(int(x))
        except (TypeError, ValueError):
            continue
    global _banned
    _banned = new
    return True
