"""Host-side capability dispatch for the extension sandbox.

Every ``host.*`` call from sandboxed JS lands here as ``dispatch(inv, cap, method,
args)``. We run on the **main asyncio loop** (the runner bridges the worker thread
here), so DB sessions and httpx behave normally.

Two invariants:
* **Nothing runs without permission.** Each method checks ``inv.permissions`` first;
  an ungranted call raises, which the engine turns into a JS exception the author can
  catch — matching the existing "tool degrades politely" convention.
* **No ambient reach.** ``fetch`` blocks loopback/private/link-local targets (SSRF),
  caps size/time/method; secrets resolve by *reference* only; KB/glossary writes are
  idempotent and scoped to the invocation's guild.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import socket  # noqa: F401 (tests patch capabilities.socket.getaddrinfo)
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete as sa_delete
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from olisar import netguard, runtime_keys
from olisar.db.models import ExtensionKV, ExtensionState, KBSource, KBSourceType, KBStatus, utcnow
from olisar.memory.facts import upsert_facts
from olisar.message_links import ChannelFilter
from olisar.persona import MAX_MESSAGE_PIECES, split_messages, strip_breaks

log = logging.getLogger("olisar.sandbox.capabilities")

# File / fetch size caps.
# * BASE64 path (host.files.read, FileOut text/contentB64, fetch body text): 20 MB —
#   balances Discord's bot upload limit with sandbox memory (base64 inflates ~33%).
# * BLOB path (host.files.ingest / from, fetch bodyBlobId / responseBlob, FileOut blobId):
#   25 MB — Discord's normal bot attachment ceiling; bytes never enter QuickJS.
MAX_SDK_BASE64_BYTES = 20 * 1024 * 1024
MAX_SDK_BLOB_BYTES = 25 * 1024 * 1024
_MAX_BLOBS_PER_INV = 8
_MAX_BLOB_TOTAL_BYTES = 50 * 1024 * 1024  # sum of host-held blobs for one handler run
_MAX_ATTACHMENT_OPS = 5  # ingest + read calls against slash attachments per run

# host.fetch limits.
_FETCH_TIMEOUT = 15.0
_FETCH_BLOB_TIMEOUT = 90.0  # large bodyBlobId / responseBlob transfers
_FETCH_MAX_BYTES = MAX_SDK_BASE64_BYTES
_FETCH_BLOB_MAX_BYTES = MAX_SDK_BLOB_BYTES
_FETCH_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"}
_FETCH_MAX_CALLS = 30  # per invocation

# Secret refs an extension may request (permission "secret:<ref>"). Reference only —
# the author never sees the value at authoring time, only at runtime if granted.
_SECRET_GETTERS = {
    "uex_api_key": runtime_keys.uex_api_key,
    "gemini_api_key": runtime_keys.gemini_api_key,
    "cloudflare_account_id": runtime_keys.cloudflare_account_id,
    "cloudflare_api_token": runtime_keys.cloudflare_api_token,
}

# host.discord.send rate limit (per extension, per guild). A sliding window so a
# third-party extension can't blast a channel; generous enough that built-ins (which
# post rarely) never hit it. Runtime guardrail that bounds an opened-up capability.
_SEND_WINDOW_SECONDS = 60.0
_SEND_MAX_PER_WINDOW = 5
_send_history: dict[tuple[str, int], deque[float]] = {}


def _send_rate_ok(ext_key: str, guild_id: int) -> bool:
    """True if this (extension, guild) is under the post limit; records the post if so."""
    now = time.monotonic()
    dq = _send_history.setdefault((ext_key, guild_id), deque())
    while dq and now - dq[0] > _SEND_WINDOW_SECONDS:
        dq.popleft()
    if len(dq) >= _SEND_MAX_PER_WINDOW:
        return False
    dq.append(now)
    return True


class DiscordBridge(Protocol):
    """Implemented by the slash-command cog for the lifetime of one interaction."""
    async def reply(self, payload: Any) -> None: ...
    async def follow_up(self, payload: Any) -> None: ...
    async def modal(self, spec: Any) -> dict: ...
    async def await_component(self, opts: Any) -> dict: ...
    # Persistent-component handlers (button/select clicks) only:
    async def update(self, payload: Any) -> None: ...
    async def defer_update(self) -> None: ...
    # Event handlers only (no interaction to reply to) — post to a channel by id. A list
    # payload is the messages of one turn, already capped by _as_messages:
    async def send(self, channel_id: str, payload: Any) -> None: ...
    # Slash-command attachment → raw bytes (command bridge only; never JSON-settled):
    async def fetch_attachment_bytes(
        self, option_name: str,
    ) -> tuple[bytes, str, str | None]: ...


@dataclass
class BlobRecord:
    """Host-held file bytes for one handler run. Opaque to the sandbox (only blobId)."""
    data: bytes
    filename: str
    content_type: str | None = None


@dataclass
class Invocation:
    """Everything a capability needs for one handler run."""
    ext_key: str
    permissions: set[str]
    guild_id: int
    session: AsyncSession | None = None
    discord: DiscordBridge | None = None
    fetch_calls: int = field(default=0)
    # First-party (built-in or locally-authored) vs. third-party (imported/marketplace).
    # Third-party code is barred from the host's configured secrets regardless of grants.
    trusted: bool = False
    # For a run someone set off (a slash command, a button click, a tool in a reply to
    # them): which channels that person can open, the same check message search uses
    # (olisar.message_links.channel_filter). None for runs nobody invoked, such as a
    # member-join hook.
    readable: ChannelFilter | None = None
    # A tool running in a reply to a DM.
    in_dm: bool = False
    # Host-side blob store (shared with the Discord bridge for FileOut blobId resolution).
    blobs: dict[str, BlobRecord] = field(default_factory=dict)
    blob_seq: int = 0
    blob_total_bytes: int = 0
    attachment_ops: int = 0
    # When the run's wall budget runs out (time.monotonic()), set by runner._invoke. A host
    # call still going then is cancelled and the run killed, so a capability that can be slow
    # sizes itself to what's left. None outside a sandbox run.
    deadline: float | None = None
    # Open connections to the hosts this run has fetched from, by (host, vetted address).
    transports: dict[tuple[str, str], netguard.PinnedTransport] = field(default_factory=dict)

    async def aclose(self) -> None:
        """Close what the run left open. The runner calls it when the run ends."""
        while self.transports:
            await self.transports.popitem()[1].aclose()


class PermissionError_(Exception):
    pass


def _require(inv: Invocation, perm: str) -> None:
    if perm not in inv.permissions:
        raise PermissionError_(
            f"this extension isn't allowed to use '{perm}' — add it to the permissions list."
        )


async def _commit_before_waiting(inv: Invocation) -> None:
    """Commit what the run has written so far. Called ahead of anything that waits on a
    person or the network: a modal, a one-off button, a fetch, the model, an attachment.

    SQLite has one writer at a time, and the run's session holds that lock from the first
    write it sends (a kv.delete, or any call after a kv.set) until it commits. Left to the
    end of the handler, that was through a modal someone left open, up to
    engine.COMMAND_WALL_SECONDS in which every other write in the bot waited 5 s and failed
    with "database is locked". A quick call (a reply, a post, more kv) doesn't commit, so a
    handler that throws before it waits on anything still loses all its writes together."""
    session = inv.session
    if session is None or not session.in_transaction():
        return
    try:
        await session.commit()
    except Exception:
        await session.rollback()
        raise


async def dispatch(inv: Invocation, cap: str, method: str, args: list) -> Any:
    args = args or []
    if cap == "log":
        log.info("ext[%s]: %s", inv.ext_key, args[0] if args else "")
        return None
    if cap == "fetch":
        return await _fetch(inv, *args)
    if cap == "secret":
        return await _secret(inv, args[0] if args else "")
    if cap == "kv":
        return await _kv(inv, method, args)
    if cap == "settings":
        return await _settings(inv, method, args)
    if cap == "kb":
        return await _kb_add_source(inv, args[0] if args else {})
    if cap == "glossary":
        return await _glossary_add(inv, args[0] if args else {})
    if cap == "discord":
        return await _discord(inv, method, args)
    if cap == "files":
        return await _files(inv, method, args)
    if cap == "generate":
        return await _generate(inv, args[0] if args else {})
    raise ValueError(f"unknown capability: {cap}")


# ── host blobs (opaque file handles; never enter QuickJS as bytes) ───────────
def _safe_blob_filename(name: str) -> str:
    base = re.sub(r"[\\/]+", "/", str(name or "file")).rsplit("/", 1)[-1]
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._") or "file"
    return cleaned[:200]


def store_blob(
    inv: Invocation,
    data: bytes,
    *,
    filename: str = "file",
    content_type: str | None = None,
    max_bytes: int = MAX_SDK_BLOB_BYTES,
) -> dict:
    """Put bytes in the invocation blob store; return JSON-safe metadata + blobId."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("blob data must be bytes")
    data = bytes(data)
    if len(data) > max_bytes:
        raise ValueError(
            f"file too large (max {max_bytes // (1024 * 1024)} MB)"
        )
    if len(inv.blobs) >= _MAX_BLOBS_PER_INV:
        raise RuntimeError(f"too many blobs in one run (max {_MAX_BLOBS_PER_INV})")
    if inv.blob_total_bytes + len(data) > _MAX_BLOB_TOTAL_BYTES:
        raise RuntimeError(
            f"total blob storage for this run exceeds "
            f"{_MAX_BLOB_TOTAL_BYTES // (1024 * 1024)} MB"
        )
    inv.blob_seq += 1
    blob_id = f"b{inv.blob_seq}"
    fname = _safe_blob_filename(filename)
    inv.blobs[blob_id] = BlobRecord(
        data=data, filename=fname, content_type=content_type,
    )
    inv.blob_total_bytes += len(data)
    return {
        "blobId": blob_id,
        "filename": fname,
        "size": len(data),
        "contentType": content_type,
    }


def get_blob(inv: Invocation, blob_id: str) -> BlobRecord:
    rec = inv.blobs.get(str(blob_id or ""))
    if rec is None:
        raise ValueError(f"unknown blobId {blob_id!r}")
    return rec


# ── fetch (with SSRF guard) ──────────────────────────────────────────────────
_REDIRECTS = {301, 302, 303, 307, 308}
_FETCH_MAX_REDIRECTS = 5


def _is_public_host(host: str) -> bool:
    return netguard.is_public_host(host)


class _KeptOpen(httpx.AsyncBaseTransport):
    """Lends a run's transport to one client, which would otherwise close it when it's done."""

    def __init__(self, transport: httpx.AsyncBaseTransport) -> None:
        self._transport = transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._transport.handle_async_request(request)


async def _vetted_client(
    inv: Invocation, url: httpx.URL, timeout: float, cookies: httpx.Cookies,
) -> httpx.AsyncClient:
    """A client that can only reach ``url``'s host, at an address checked to be public. The
    host is checked every time; the run's connection to that address is reused if it has one.

    Every hop is vetted on its own: redirects aren't followed by httpx, since a public
    host answering 307 to 127.0.0.1 would otherwise carry the request, method and body
    included, to the operator's own loopback routes."""
    if url.scheme not in ("http", "https"):
        raise ValueError("only http(s) URLs are allowed")
    host = url.raw_host.decode("ascii")
    if not host:
        raise ValueError("that URL has no host")
    try:
        address = await netguard.resolve_public(host)
    except netguard.NonPublicHost:
        raise ValueError("that host isn't allowed (private/loopback addresses are blocked)") from None
    transport = inv.transports.get((host, address))
    if transport is None:
        transport = inv.transports[host, address] = netguard.PinnedTransport(host, address)
    return httpx.AsyncClient(
        timeout=timeout, follow_redirects=False, trust_env=False, cookies=cookies,
        transport=_KeptOpen(transport),
    )


async def _fetch(inv: Invocation, url: str, init: dict | None = None) -> dict:
    _require(inv, "fetch")
    init = init or {}
    inv.fetch_calls += 1
    if inv.fetch_calls > _FETCH_MAX_CALLS:
        raise RuntimeError("too many network calls in one run")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ValueError("only http(s) URLs are allowed")
    method = str(init.get("method") or "GET").upper()
    if method not in _FETCH_METHODS:
        raise ValueError(f"method {method} not allowed")
    headers = {str(k): str(v) for k, v in (init.get("headers") or {}).items()}

    # Request body: plain string, or host-held blob (no base64 through the sandbox).
    body_blob_id = init.get("bodyBlobId")
    body: bytes | str | None
    if body_blob_id:
        body = get_blob(inv, str(body_blob_id)).data
    else:
        body = init.get("body")

    response_blob = bool(init.get("responseBlob"))
    max_bytes = _FETCH_BLOB_MAX_BYTES if response_blob else _FETCH_MAX_BYTES
    timeout = _FETCH_BLOB_TIMEOUT if (body_blob_id or response_blob) else _FETCH_TIMEOUT

    await _commit_before_waiting(inv)
    target = httpx.URL(url)
    request: httpx.Request | None = None
    cookies = httpx.Cookies()
    for hop in range(_FETCH_MAX_REDIRECTS + 1):
        async with await _vetted_client(inv, target, timeout, cookies) as c:
            if request is None:
                request = c.build_request(method, target, headers=headers, content=body)
            resp = await c.send(request, stream=True)
            cookies = c.cookies
            try:
                if resp.status_code in _REDIRECTS and resp.next_request is not None:
                    if hop == _FETCH_MAX_REDIRECTS:
                        raise ValueError(f"too many redirects (max {_FETCH_MAX_REDIRECTS})")
                    request = resp.next_request
                    target = request.url
                    continue
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(
                            f"response too large (max {max_bytes // (1024 * 1024)} MB"
                            + ("; use responseBlob: false for smaller text APIs"
                               if response_blob else
                               "; use responseBlob: true to store as a host blob")
                            + ")"
                        )
                    chunks.append(chunk)
                raw = b"".join(chunks)
                status = resp.status_code
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                content_type = resp_headers.get("content-type")
                encoding = resp.encoding
                break
            finally:
                await resp.aclose()

    if response_blob:
        # Prefer Content-Disposition filename when present.
        fname = "download"
        cd = resp_headers.get("content-disposition") or ""
        m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd, re.I)
        if m:
            fname = m.group(1).strip()
        ref = store_blob(
            inv, raw, filename=fname, content_type=content_type,
            max_bytes=_FETCH_BLOB_MAX_BYTES,
        )
        return {
            "status": status,
            "headers": resp_headers,
            "body": "",
            "blobId": ref["blobId"],
            "size": ref["size"],
            "contentType": content_type,
        }

    return {
        "status": status,
        "headers": resp_headers,
        "body": raw.decode(encoding or "utf-8", errors="replace"),
        "blobId": None,
        "size": len(raw),
    }


# ── secret (by reference) ────────────────────────────────────────────────────
async def _secret(inv: Invocation, ref: str) -> str | None:
    _require(inv, f"secret:{ref}")
    getter = _SECRET_GETTERS.get(ref)
    if getter is None:
        raise ValueError(f"unknown secret reference: {ref}")
    # Host-configured keys (Gemini/Cloudflare/UEX) are infrastructure the operator pays
    # for. First-party extensions (built-in or locally-authored) may use them once granted;
    # imported/marketplace code must NOT — even if the operator clicked "grant" at install —
    # so a third-party extension can never exfiltrate the host's keys. (A per-extension
    # secret vault for third-party code can come later; for now they get none.)
    if not inv.trusted:
        raise PermissionError_(
            f"'{ref}' is a host secret — imported or marketplace extensions can't use it"
        )
    return (await getter()) or None


# ── kv (per extension + guild) ───────────────────────────────────────────────
# What one extension may keep in one server. The store lives in the bot's own database, and
# any handler a member can set off could otherwise write megabytes a call until the disk
# filled. The shipped extensions keep a member directory, a tag list, a poll or an event in
# one key each, far inside these.
_KV_MAX_KEY_CHARS = 128  # the column's width
_KV_MAX_VALUE_BYTES = 1024 * 1024  # as stored, i.e. the value's JSON
_KV_MAX_KEYS = 10_000
_KV_MAX_TOTAL_BYTES = 32 * 1024 * 1024


async def _kv_room(inv: Invocation, key: str, row: ExtensionKV | None, size: int) -> None:
    """Refuse a write that would take this extension past its share of the store. The query
    flushes the session first, so writes earlier in the same run count too."""
    others, used = (await inv.session.execute(
        select(func.count(), func.coalesce(func.sum(func.length(ExtensionKV.v)), 0)).where(
            ExtensionKV.ext_key == inv.ext_key,
            ExtensionKV.guild_id == inv.guild_id,
            ExtensionKV.k != key,
        )
    )).one()
    if row is None and others >= _KV_MAX_KEYS:
        raise ValueError(f"host.kv is full: an extension can keep {_KV_MAX_KEYS} keys per server")
    if used + size > _KV_MAX_TOTAL_BYTES:
        raise ValueError(
            f"host.kv is full: an extension can keep {_KV_MAX_TOTAL_BYTES // (1024 * 1024)} MB "
            "per server"
        )


async def _kv(inv: Invocation, method: str, args: list) -> Any:
    _require(inv, "kv")
    if inv.session is None:
        raise RuntimeError("no storage available in this context")
    key = str(args[0]) if args else ""
    if len(key) > _KV_MAX_KEY_CHARS:
        raise ValueError(f"host.kv keys can be at most {_KV_MAX_KEY_CHARS} characters")
    pk = (inv.ext_key, inv.guild_id, key)
    if method == "get":
        row = await inv.session.get(ExtensionKV, pk)
        return row.v if row is not None else None
    if method == "set":
        value = args[1] if len(args) > 1 else None
        size = len(json.dumps(value))
        if size > _KV_MAX_VALUE_BYTES:
            raise ValueError(
                f"that value is too large for host.kv (max {_KV_MAX_VALUE_BYTES // (1024 * 1024)} MB "
                "as JSON)"
            )
        row = await inv.session.get(ExtensionKV, pk)
        await _kv_room(inv, key, row, size)
        if row is None:
            inv.session.add(ExtensionKV(ext_key=inv.ext_key, guild_id=inv.guild_id, k=key, v=value))
        else:
            row.v = value
            row.updated_at = utcnow()
        return None
    if method == "delete":
        await inv.session.execute(
            sa_delete(ExtensionKV).where(
                ExtensionKV.ext_key == inv.ext_key,
                ExtensionKV.guild_id == inv.guild_id,
                ExtensionKV.k == key,
            )
        )
        return None
    raise ValueError(f"unknown kv method: {method}")


# ── settings (read-only view of the extension's per-guild config) ────────────
async def _settings(inv: Invocation, method: str, args: list) -> Any:
    """Read what an admin entered in this extension's settings pane (stored per-guild
    in ExtensionState.settings). Read-only and ungated — it's the extension's own
    operator-provided config. ``get()`` returns the whole object; ``get(key)`` one value."""
    if method != "get":
        raise ValueError(f"unknown settings method: {method}")
    if inv.session is None:
        raise RuntimeError("no settings available in this context")
    row = await inv.session.get(ExtensionState, (inv.guild_id, inv.ext_key))
    settings = (row.settings if row is not None else None) or {}
    if args and args[0] is not None:
        return settings.get(str(args[0]))
    return settings


# ── knowledge base + glossary (idempotent, guild-scoped) ─────────────────────
async def _kb_add_source(inv: Invocation, seed: dict) -> bool:
    _require(inv, "kb.write")
    if inv.session is None:
        raise RuntimeError("no storage available in this context")
    uri = str(seed.get("uri") or "").strip()
    if not uri:
        raise ValueError("kb.addSource needs a uri")
    existing = await inv.session.scalar(
        select(KBSource).where(KBSource.guild_id == inv.guild_id, KBSource.uri == uri)
    )
    if existing is not None:
        return False  # idempotent — already queued/ingested
    kind = str(seed.get("type") or "url").lower()
    kb_type = KBSourceType.website if kind == "website" else KBSourceType.url
    inv.session.add(KBSource(
        guild_id=inv.guild_id, type=kb_type, uri=uri,
        title=str(seed.get("title") or uri)[:200], status=KBStatus.pending,
    ))
    log.info("ext[%s] queued KB source %s for guild %s", inv.ext_key, uri, inv.guild_id)
    return True


async def _glossary_add(inv: Invocation, item: dict) -> int:
    _require(inv, "glossary.write")
    if inv.session is None:
        raise RuntimeError("no storage available in this context")
    return await upsert_facts(
        inv.session, guild_id=inv.guild_id, channel_id=None,
        items=[{"subject": item.get("subject"), "fact": item.get("fact")}],
    )


# ── discord (slash-command flows) ────────────────────────────────────────────
async def _discord(inv: Invocation, method: str, args: list) -> Any:
    if inv.discord is None:
        raise RuntimeError("Discord actions aren't available here")
    payload = args[0] if args else {}
    if method == "reply":
        _require(inv, "discord.reply")
        return await inv.discord.reply(payload)
    if method == "followUp":
        _require(inv, "discord.reply")
        return await inv.discord.follow_up(payload)
    if method == "modal":
        _require(inv, "discord.modal")
        await _commit_before_waiting(inv)
        return await inv.discord.modal(payload)
    if method == "awaitComponent":
        _require(inv, "discord.components")
        await _commit_before_waiting(inv)
        return await inv.discord.await_component(payload)
    if method == "update":  # edit the source message of a persistent component
        _require(inv, "discord.components")
        return await inv.discord.update(payload)
    if method == "deferUpdate":  # ack a component click with no visible change
        _require(inv, "discord.components")
        return await inv.discord.defer_update()
    if method == "send":  # post to a channel from a tool/event handler (no interaction)
        # Operator-grantable for any extension (third-party included); risk is bounded by
        # install-time consent + the no-@mentions guard on the post + this rate limit.
        _require(inv, "discord.send")
        channel_id = str(args[0]) if args else ""
        body = args[1] if len(args) > 1 else {}
        if isinstance(body, list):
            body = _as_messages(body)
            if not body:
                return "nothing to post"
        if not _send_rate_ok(inv.ext_key, inv.guild_id):
            return ("I'm posting too frequently right now — that channel post was rate-limited. "
                    "Try again in a moment.")
        return await inv.discord.send(channel_id, body)
    raise ValueError(f"unknown discord method: {method}")


def _as_messages(items: list) -> list[str]:
    """An array payload for host.discord.send as the messages to post: one per string,
    blank ones dropped, at most MAX_MESSAGE_PIECES. The rest join the last one rather than
    being sent, the same cap split_messages puts on a reply, so an array costs one post
    against the rate limit and can't stand in for a burst of them."""
    if not all(isinstance(item, str) for item in items):
        raise ValueError("host.discord.send takes an array of strings, one per message")
    pieces = [text for item in items if (text := item.strip())]
    if len(pieces) > MAX_MESSAGE_PIECES:
        pieces = pieces[: MAX_MESSAGE_PIECES - 1] + ["\n".join(pieces[MAX_MESSAGE_PIECES - 1 :])]
    return pieces


# ── files (slash attachments + host blobs) ───────────────────────────────────
async def _load_attachment(inv: Invocation, option_name: str) -> tuple[bytes, str, str | None]:
    if inv.discord is None:
        raise RuntimeError(
            "file access isn't available here — host.files.read/ingest only work "
            "inside a slash-command handler"
        )
    if not option_name:
        raise ValueError("needs the attachment option name")
    inv.attachment_ops += 1
    if inv.attachment_ops > _MAX_ATTACHMENT_OPS:
        raise RuntimeError(
            f"too many attachment operations in one command (max {_MAX_ATTACHMENT_OPS})"
        )
    await _commit_before_waiting(inv)
    return await inv.discord.fetch_attachment_bytes(option_name)


async def _files(inv: Invocation, method: str, args: list) -> Any:
    """File capabilities:

    * ``read(optionName)`` — base64 into the sandbox (≤ 20 MB). Fine for small files.
    * ``ingest(optionName)`` — store on the host as a blobId (≤ 25 MB). Prefer for
      API pipelines so bytes never enter QuickJS.
    * ``from({ name, text|contentB64 })`` — create a host blob from sandbox data.
    """
    if method == "read":
        option_name = str(args[0]) if args else ""
        data, filename, ctype = await _load_attachment(inv, option_name)
        if len(data) > MAX_SDK_BASE64_BYTES:
            raise ValueError(
                f"file too large for host.files.read "
                f"(max {MAX_SDK_BASE64_BYTES // (1024 * 1024)} MB) — "
                "use host.files.ingest(optionName) and pass blobId to fetch/reply"
            )
        return {
            "filename": filename,
            "contentType": ctype,
            "size": len(data),
            "contentB64": base64.b64encode(data).decode("ascii"),
        }
    if method == "ingest":
        option_name = str(args[0]) if args else ""
        data, filename, ctype = await _load_attachment(inv, option_name)
        return store_blob(
            inv, data, filename=filename, content_type=ctype,
            max_bytes=MAX_SDK_BLOB_BYTES,
        )
    if method == "from":
        # Create a blob from sandbox-provided text/base64 (still size-capped).
        spec = args[0] if args else {}
        if not isinstance(spec, dict):
            raise ValueError("host.files.from needs { name, text|contentB64 }")
        name = str(spec.get("name") or "file")
        ctype = spec.get("contentType")
        ctype_s = str(ctype) if ctype is not None else None
        if spec.get("text") is not None:
            data = str(spec["text"]).encode("utf-8")
        elif spec.get("contentB64") is not None:
            try:
                data = base64.b64decode(str(spec["contentB64"]), validate=False)
            except Exception as exc:  # noqa: BLE001
                raise ValueError("invalid contentB64") from exc
        else:
            raise ValueError("host.files.from needs text or contentB64")
        if len(data) > MAX_SDK_BASE64_BYTES:
            raise ValueError(
                f"payload too large for host.files.from "
                f"(max {MAX_SDK_BASE64_BYTES // (1024 * 1024)} MB)"
            )
        return store_blob(
            inv, data, filename=name, content_type=ctype_s,
            max_bytes=MAX_SDK_BASE64_BYTES,
        )
    raise ValueError(f"unknown files method: {method}")


# ── model generation (spends the installing operator's own model quota) ──────
_GENERATE_MAX_TOKENS = 1200  # hard ceiling regardless of what the extension asks for
# host.generate's time limits. Without them, a model Google never answered held the call
# until the sandbox killed the run: on 2026-11-02 a welcome message hung past an event
# hook's 60s budget (engine.EVENT_WALL_SECONDS) and nothing was posted, not even an error
# the extension could catch. A normal extension generation takes a second or two.
#
# The call may use this share of the time the run has left, and returns an error the
# extension can catch when it's spent; the rest is the extension's, to post what it got or
# handle the failure. Each model gets at most _GENERATE_ATTEMPT_TIMEOUT, and never more than
# _GENERATE_ATTEMPT_SHARE of the call, so a stalled first model always leaves a second one a
# full attempt.
_GENERATE_RUN_SHARE = 2 / 3
_GENERATE_ATTEMPT_SHARE = 0.45
_GENERATE_ATTEMPT_TIMEOUT = 20.0
_GENERATE_MIN_SECONDS = 1.0  # less than this left isn't worth starting a request


def _generate_limits(inv: Invocation) -> tuple[float | None, float]:
    """``(seconds the whole call may take or None, seconds per model)`` for this run."""
    if inv.deadline is None:
        return None, _GENERATE_ATTEMPT_TIMEOUT
    total = (inv.deadline - time.monotonic()) * _GENERATE_RUN_SHARE
    if total < _GENERATE_MIN_SECONDS:
        raise TimeoutError("there isn't enough time left in this run to generate text")
    return total, min(_GENERATE_ATTEMPT_TIMEOUT, total * _GENERATE_ATTEMPT_SHARE)


async def _persona_system(inv: Invocation) -> str:
    """The guild's persona as a system instruction, so generated text stays in character.
    Falls back to the default persona when the guild hasn't customised it."""
    from olisar.db.models import Persona
    from olisar.persona import (
        DEFAULT_PERSONA_NAME,
        DEFAULT_SYSTEM_PROMPT,
        DEFAULT_TONE_NOTES,
        build_system_prompt,
    )

    persona = await inv.session.get(Persona, inv.guild_id) if inv.session is not None else None
    if persona is None:
        return build_system_prompt(
            persona_name=DEFAULT_PERSONA_NAME, system_prompt=DEFAULT_SYSTEM_PROMPT,
            tone_notes=DEFAULT_TONE_NOTES,
        )
    return build_system_prompt(
        persona_name=persona.name, system_prompt=persona.system_prompt,
        tone_notes=persona.tone_notes,
    )


_CHANNEL_REF = re.compile(r"<#(\d+)>|(\d+)")


async def _guild_channel(inv: Invocation, ref: str) -> tuple[int, str, str]:
    """``(id, name, topic)`` of a channel in the invocation's own server, given its id or a
    ``<#id>`` mention. Read from the roster the bot mirrors (``GuildChannelInfo``), which
    is also what the settings pane's channel picker offers. A thread reports its own name
    and its parent's topic, as ``bot.content.channel_identity`` does for a live reply."""
    from olisar.db.models import GuildChannelInfo

    m = _CHANNEL_REF.fullmatch(str(ref or "").strip())
    if m is None:
        raise ValueError("channelId must be a channel id or a <#id> mention")
    row = await inv.session.get(GuildChannelInfo, int(m.group(1) or m.group(2)))
    # Another server's channel is refused exactly like one that doesn't exist, so an
    # extension can't use the error to learn what the bot can see elsewhere.
    if row is None or row.guild_id != inv.guild_id:
        raise ValueError(f"there's no channel {ref} in this server")
    topic = row.topic or ""
    if row.kind == "thread" and row.parent_id:
        parent = await inv.session.get(GuildChannelInfo, row.parent_id)
        topic = (parent.topic if parent is not None else "") or ""
    return row.channel_id, row.name or "", topic


# A mention the model made up from a name: "welcome to rni <@xachilles1x>". Discord only
# resolves <@digits>, so the server sees the brackets printed around the name. Welcome hit
# it on a "roast {user} on their username" prompt, where the task names the member by
# display name and username and the model wrapped the username to ping them. The name is
# kept as plain text; real <@id>, <@!id> and <@&id> mentions don't match.
_FAKE_MENTION = re.compile(r"<@(?![!&]?[0-9]+>)[!&]?([^<>\n]{1,64})>")


def _unmention(text: str) -> str:
    return _FAKE_MENTION.sub(lambda m: m.group(1).strip(), text)


async def _generate(inv: Invocation, opts: dict) -> str | list[str]:
    """Generate text in the server's persona voice. Spends the *installing operator's* own
    model quota (their Gemini key), so it's operator-grantable for any extension — they
    consent to the cost at install. Bounded by _GENERATE_MAX_TOKENS and the model rate
    limiter. (Unlike host.secret, which stays first-party — it would leak the host's keys.)

    ``channelId`` writes as if the bot had been called in that channel: the prompt is built
    by ``pipeline.channel_task_prompt`` from the channel's transcript, name and topic and
    the server's standing memory. That is first-party only, like host.secret. The model
    will repeat what it was shown if asked, so a third-party extension holding ``fetch``
    could have it read out a staff channel and send the text anywhere.

    For the same reason, when someone set the run off (a command, a button, a tool in a
    reply to them) the channel has to be one they can open, and a DM can't name one: a
    member mustn't get a staff channel read back to them by asking for it. A hook nobody
    invoked, like Welcome's member join, writes for the channel the operator configured.

    ``split`` returns the text as the messages a reply would go out as, for an extension
    that posts it with ``host.discord.send`` (see the fold at the bottom)."""
    _require(inv, "model.generate")
    opts = opts or {}
    task = str(opts.get("task") or "").strip()
    if not task:
        raise ValueError("host.generate needs a task")
    try:
        max_tokens = int(opts.get("maxTokens") or 600)
    except (TypeError, ValueError):
        max_tokens = 600
    max_tokens = max(1, min(max_tokens, _GENERATE_MAX_TOKENS))
    note = str(opts.get("systemNote") or "").strip()
    channel_ref = str(opts.get("channelId") or "").strip()

    from google.genai import types

    from olisar.gemini.client import get_gemini

    if channel_ref:
        if not inv.trusted:
            raise PermissionError_(
                "host.generate can't take a channelId here — writing from a channel's "
                "conversation is limited to built-in and locally-authored extensions"
            )
        if inv.in_dm:
            raise PermissionError_("host.generate can't take a channelId in a DM")
        if inv.session is None:
            raise RuntimeError("channel context isn't available here")
        from olisar.pipeline import channel_task_prompt

        channel_id, name, topic = await _guild_channel(inv, channel_ref)
        # Refused like a channel that doesn't exist, so asking can't confirm one is there.
        if inv.readable is not None and channel_id not in await inv.readable({channel_id}):
            raise ValueError(f"there's no channel {channel_ref} in this server")
        system, contents = await channel_task_prompt(
            inv.session, guild_id=inv.guild_id, channel_id=channel_id,
            channel_name=name, channel_topic=topic, task=task, runtime_note=note,
        )
    else:
        system = await _persona_system(inv)
        if note:
            system = system + "\n\n── For this generation ──\n" + note
        contents = [types.Content(role="user", parts=[types.Part(text=task)])]

    total, per_model = _generate_limits(inv)
    await _commit_before_waiting(inv)
    try:
        result = await asyncio.wait_for(
            get_gemini().generate(
                contents=contents,
                system_instruction=system, max_output_tokens=max_tokens,
                source="extension", timeout=per_model,
            ),
            total,
        )
    except TimeoutError as exc:
        # _raw_generate's own message names the model when the chain ran out first.
        raise TimeoutError(str(exc) or f"no model answered within {total:.0f}s") from None
    # The delivery marker never leaves the host. The generation runs on the persona system
    # prompt, which teaches the model to separate beats with SPLIT_MARKER for bot/replies.py
    # to turn into consecutive messages — but an extension has no idea the marker means
    # anything. welcome.js passed one straight to host.discord.send and "[[break]]"
    # appeared verbatim in the server.
    #
    # By default it's folded, because the text may go somewhere that can't be several
    # messages at all: an embed body, a button label, a settings field. A newline is the
    # honest rendering of a beat break in a single string. An extension that is posting it
    # as chat asks for ``split`` and gets the pieces split_messages would send, which
    # host.discord.send takes as an array. Folding first and splitting the newlines later
    # isn't the same: four beats folded read as a four-line block, which stays whole.
    text = _unmention((result.text or "").strip())
    return split_messages(text) if opts.get("split") else strip_breaks(text)
