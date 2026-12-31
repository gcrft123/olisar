"""Roster & role awareness.

Gives Olisar a profile (display name + current roles) for *every* member, not
just people who have spoken — synced on startup and kept fresh on join / role
change. The synthesized per-user persona (built from message history) is a
separate Phase 2 job; this cog only maintains the factual roster.

Each profile also carries when that member joined the server, as Discord reports it, so a
sync that sees everyone for the first time doesn't make them all look new. The guild row
records when the last full sync finished and how many members it found.

Requires the privileged ``members`` intent (enabled in client.py + the portal).
"""

from __future__ import annotations

import logging

import discord
from discord.ext import commands

from olisar import guild_approval
from olisar.db.engine import session_scope
from olisar.db.models import Guild, utcnow
from olisar.memory.writer import extract_roles, upsert_profile, upsert_roster
from olisar.peers import is_member_author

log = logging.getLogger("olisar.members")

# Members stored per transaction. SQLite takes one writer at a time, so a big server's roster
# goes in pieces that let a message being recorded in between.
BATCH = 500


def _profile(member: discord.Member) -> dict:
    return {
        "user_id": member.id,
        "display_name": member.display_name,
        "avatar": str(member.display_avatar.url),
        "roles": extract_roles(member),
        "joined_at": member.joined_at,
    }


class Members(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _sync_member(self, member: discord.Member) -> bool:
        """Store one member's profile. False when there's none to store: for a bot, or in a
        server waiting for the operator's approval."""
        if not is_member_author(member) or guild_approval.is_pending(member.guild.id):
            return False
        async with session_scope() as session:
            await upsert_profile(session, guild_id=member.guild.id, **_profile(member))
        return True

    async def _sync_guild(self, guild: discord.Guild) -> int:
        """Store every member's profile. Returns how many there are, bots left out."""
        # discord.py loads the full list before on_ready. It's fetched again only when that
        # came up short (a server too slow to send it).
        members = guild.members if guild.chunked else [m async for m in guild.fetch_members(limit=None)]
        people = [m for m in members if is_member_author(m)]
        for start in range(0, len(people), BATCH):
            async with session_scope() as session:
                await upsert_roster(session, guild.id, [_profile(m) for m in people[start:start + BATCH]])
        return len(people)

    async def _record_sync(self, guild_id: int, count: int) -> None:
        """Note a finished roster sync on the guild's row."""
        async with session_scope() as session:
            row = await session.get(Guild, guild_id)
            if row is not None:
                row.roster_synced_at = utcnow()
                row.roster_count = count

    async def _backfill(self, guild: discord.Guild) -> None:
        if guild.unavailable:
            return  # its roles aren't known, and would be stored as none; it's done once it's back
        if guild_approval.is_pending(guild.id):
            return  # nothing is stored there yet; it's done once it's approved
        try:
            count = await self._sync_guild(guild)
        except Exception:
            log.exception("member backfill failed for guild %s", guild.id)
            return
        try:
            await self._record_sync(guild.id, count)
        except Exception:  # noqa: BLE001 — the roster itself is already stored
            log.exception("couldn't record the roster sync for guild %s", guild.id)
        log.info("synced %d members for guild %s", count, guild.id)

    @commands.Cog.listener()
    async def on_provisioned(self) -> None:
        """Backfill the roster for every guild the bot is in, once connected and the guilds
        cog has recorded them (on every ``on_ready``)."""
        for guild in self.bot.guilds:
            await self._backfill(guild)

    @commands.Cog.listener()
    async def on_guild_provisioned(self, guild: discord.Guild) -> None:
        """The same for one the guilds cog recorded later: added, back up, or approved."""
        await self._backfill(guild)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await self._sync_member(member)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        # Only re-sync when the role set actually changed.
        if {r.id for r in before.roles} != {r.id for r in after.roles}:
            await self._sync_member(after)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Members(bot))
