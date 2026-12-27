"""Puts the bot's slash commands up in a server, asking Discord to change them only when
they're different.

Discord takes 2 overwrites of a server's command list a minute and holds the next one until
the minute is up, while reading the list back is as good as unlimited (1000 a second). So the
server's row keeps a digest of the commands last put up and of the list Discord then had. A
sync that finds both unchanged is one read. Discord gives a command a new version whenever
anything rewrites it, so a list changed by another process, or gone because the bot was
removed and added back, doesn't match and is put up again.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Iterable

import discord
from discord.ext import commands

from olisar.db.engine import session_scope
from olisar.db.models import Guild

log = logging.getLogger("olisar.command_sync")

# Servers synced at once.
_CONCURRENCY = 8


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class CommandSync:
    """One per bot. Syncs of the same server wait for each other."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._locks: dict[int, asyncio.Lock] = {}
        self._slots = asyncio.Semaphore(_CONCURRENCY)

    def _wanted(self, guild: discord.abc.Snowflake) -> str:
        """Bring the tree's list for ``guild`` up to date and digest it."""
        tree = self.bot.tree
        tree.clear_commands(guild=guild)  # copy_global_to never drops a command that's gone
        tree.copy_global_to(guild=guild)
        payload = [command.to_dict(tree) for command in tree.get_commands(guild=guild)]
        return _digest(sorted(payload, key=lambda c: (c["type"], c["name"])))

    async def _live(self, guild: discord.abc.Snowflake) -> str:
        """Digest the list Discord has for ``guild``."""
        listed = await self.bot.http.get_guild_commands(self.bot.application_id, guild.id)
        return _digest(sorted((c["id"], c["version"]) for c in listed))

    async def _sync(self, guild: discord.abc.Snowflake) -> None:
        async with session_scope() as session:
            row = await session.get(Guild, guild.id)
            synced = dict(row.commands_synced or {}) if row is not None else {}
        if synced.get("wanted") == self._wanted(guild) and synced.get("live") == await self._live(guild):
            return
        # Digested again: the tree may have changed during the read. sync() builds what it
        # sends before it first waits, so this is the digest of exactly that.
        wanted = self._wanted(guild)
        await self.bot.tree.sync(guild=guild)
        live = await self._live(guild)
        async with session_scope() as session:
            row = await session.get(Guild, guild.id)
            if row is not None:
                row.commands_synced = {"wanted": wanted, "live": live}
        log.info("put up the slash commands in guild %s", guild.id)

    async def sync(self, guilds: Iterable[discord.abc.Snowflake]) -> None:
        """Sync each server's commands. One that fails is logged and doesn't stop the rest."""
        async def one(guild: discord.abc.Snowflake) -> None:
            async with self._locks.setdefault(guild.id, asyncio.Lock()), self._slots:
                try:
                    await self._sync(guild)
                except Exception:
                    log.exception("command sync failed for guild %s", guild.id)

        await asyncio.gather(*(one(guild) for guild in guilds))
