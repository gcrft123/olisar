"""Dispatch gateway events to SDK extensions that declare an event handler.

An extension's manifest can declare ``event_handlers`` (e.g. ``["memberJoin"]``); when the
matching Discord event fires we run that handler in the sandbox, passing a small data
context plus a bridge that can post to a channel (``host.discord.send``).

Event handlers are **trusted-only**: we dispatch to built-in / locally-authored extensions
only — never imported or marketplace code — mirroring how host secrets and host.generate
are gated. This replaces the bespoke Python welcome cog: Welcome is now a pure-SDK
extension that reacts to ``memberJoin`` (see olisar/extensions/sdk_builtins/welcome.js).
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any

import discord
from discord.ext import commands
from sqlalchemy import func, select

from bot.cogs.sdk_commands import _build_view, _to_discord_files, _to_embed
from bot.replies import BREAK_PAUSE, _pace, chunk_text, typing_seconds
from olisar import guild_approval
from olisar.db.engine import session_scope
from olisar.db.models import ExtensionPackage
from olisar.extensions import enabled_keys
from olisar.peers import is_member_author
from olisar.sandbox import run_event
from olisar.sandbox.capabilities import BlobRecord

log = logging.getLogger("olisar.cogs.sdk_events")


class _EventBridge:
    """DiscordBridge for an event handler: post to a channel in the event's guild via
    ``host.discord.send``. Interaction-bound methods (reply/modal/buttons) aren't available.

    An array is posted the way the bot posts a reply in beats (``send_paced``): a typing
    indicator before each message, held for about as long as it would take to type."""

    def __init__(self, guild: discord.Guild, ext_key: str) -> None:
        self.guild = guild
        self.ext_key = ext_key
        self.blobs: dict[str, BlobRecord] = {}

    @staticmethod
    def _unpack(payload: Any) -> dict:
        return {"content": payload} if isinstance(payload, str) else (payload or {})

    async def send(self, channel_id: str, payload: Any) -> None:
        try:
            cid = int(channel_id)
        except (TypeError, ValueError):
            return
        channel = self.guild.get_channel(cid)
        if channel is None:
            try:
                channel = await self.guild.fetch_channel(cid)
            except discord.HTTPException:
                channel = None
        if channel is None or not hasattr(channel, "send"):
            log.info("event send: channel %s not usable in guild %s", channel_id, self.guild.id)
            return
        sent = await self._deliver(channel, payload)
        if sent:
            log.info(
                "event send: %s posted %d message(s) to #%s in guild %s",
                self.ext_key, sent, cid, self.guild.id,
            )
        else:
            log.info("event send: %s had nothing to post to #%s", self.ext_key, cid)

    async def _deliver(self, channel: Any, payload: Any) -> int:
        """Post ``payload`` and return how many Discord messages that took."""
        sent = 0
        if isinstance(payload, list):
            for i, piece in enumerate(payload):
                if i:
                    await asyncio.sleep(random.uniform(*BREAK_PAUSE))
                await _pace(channel, typing_seconds(piece))
                for chunk in chunk_text(piece):
                    await channel.send(content=chunk)
                    sent += 1
            return sent
        p = self._unpack(payload)
        embed = _to_embed(p.get("embed"))
        view = _build_view(list(p.get("components") or []), ext_key=self.ext_key) if p.get("components") else None
        try:
            files = _to_discord_files(p.get("files"), blobs=self.blobs)
        except ValueError as exc:
            log.warning("event send: bad files from %s: %s", self.ext_key, exc)
            files = []
        content = p.get("content")
        # Chunk defensively under Discord's 2000-char limit; embed + components + files ride
        # the first chunk so persistent buttons keep working across restarts.
        # Blank content chunks to nothing, which would drop the embed riding on it too.
        chunks = (chunk_text(str(content)) if content else []) or [None]
        first = True
        for chunk in chunks:
            kwargs: dict = {}
            if chunk is not None:
                kwargs["content"] = chunk
            if first and embed is not None:
                kwargs["embed"] = embed
            if first and view is not None:
                kwargs["view"] = view
            if first and files:
                kwargs["files"] = files
            if kwargs:
                await channel.send(**kwargs)
                sent += 1
            first = False
        return sent

    async def reply(self, payload: Any) -> None:
        raise RuntimeError("reply() isn't available in an event handler — use host.discord.send(channelId, …)")

    async def follow_up(self, payload: Any) -> None:
        raise RuntimeError("followUp() isn't available in an event handler")

    async def modal(self, spec: Any) -> dict:
        raise RuntimeError("a modal can't open from an event handler")

    async def await_component(self, opts: Any) -> dict:
        raise RuntimeError("awaitComponent isn't available in an event handler")

    async def update(self, payload: Any) -> None:
        raise RuntimeError("update() isn't available in an event handler")

    async def defer_update(self) -> None:
        raise RuntimeError("deferUpdate() isn't available in an event handler")

    async def fetch_attachment_bytes(
        self, option_name: str,
    ) -> tuple[bytes, str, str | None]:
        raise RuntimeError(
            "host.files.read/ingest is only available from a slash-command handler"
        )


async def _targets_for(guild_id: int, event_name: str) -> list[tuple[str, str, list[str]]]:
    """Enabled, trusted (built-in/local) extensions whose manifest declares ``event_name``.
    Returns ``(key, compiled_js, permissions)`` tuples."""
    p = ExtensionPackage
    async with session_scope() as session:
        rows = (await session.execute(select(p.key, p.manifest, p.origin))).all()
        keys = [
            key for key, manifest, origin in rows
            if event_name in ((manifest or {}).get("event_handlers") or [])
            and (origin or "local") == "local"  # event hooks are first-party only
        ]
        if not keys:
            return []
        enabled = await enabled_keys(session, guild_id)
        found = (await session.execute(
            select(p.key, p.compiled_js, p.permissions).where(
                p.key.in_(enabled.intersection(keys)), func.coalesce(p.origin, "local") == "local",
            )
        )).all()
    code = {key: (key, compiled, list(perms or [])) for key, compiled, perms in found}
    return [code[key] for key in keys if key in code]


async def _dispatch(guild: discord.Guild, event_name: str, ctx: dict) -> None:
    """Run every matching extension's handler. One failing extension can't stop the others."""
    if guild_approval.is_pending(guild.id):
        return
    for ext_key, compiled, perms in await _targets_for(guild.id, event_name):
        bridge = _EventBridge(guild, ext_key)
        try:
            async with session_scope() as session:
                await run_event(
                    ext_key=ext_key, compiled_js=compiled, permissions=perms,
                    handler_name=event_name, event_ctx=ctx, guild_id=guild.id,
                    session=session, discord=bridge, trusted=True,
                )
        except Exception:  # noqa: BLE001
            log.exception("sdk event %s/%s failed", ext_key, event_name)
        else:
            # With the send line above, this tells "posted" from "ran and chose not to"
            # (Welcome with no channel or prompt set), which used to look identical.
            log.info("sdk event %s/%s ran in guild %s", ext_key, event_name, guild.id)


class SdkEvents(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if not is_member_author(member) or member.guild is None:
            return
        await _dispatch(member.guild, "memberJoin", {
            "event": "memberJoin",
            "guildId": str(member.guild.id),
            "member": {
                "id": str(member.id), "displayName": member.display_name,
                "username": member.name, "mention": member.mention, "bot": member.bot,
            },
        })


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SdkEvents(bot))
