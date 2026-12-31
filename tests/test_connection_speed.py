"""Signing in, reconnecting and syncing ask Discord and the database for no more than they need.

Run:  uv run python -m unittest tests.test_connection_speed -v

Startup put every server's slash commands up twice and every reconnect put them up again.
Discord takes 2 a minute, so the bot then sat out the rest of the minute with its startup
half done. Every member was fetched again after discord.py had just loaded them, and stored
in a transaction each. ``on_ready`` waited 2 seconds after the last server arrived, a new
session waited 5 seconds however long ago the last one began, and it came up with no status.
"""

from __future__ import annotations

import asyncio
import contextlib
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot import client as client_mod
from bot import command_sync as sync_mod
from bot.cogs import context_channels as channels_mod
from bot.cogs import guilds as guilds_mod
from bot.cogs import members as members_mod
from bot.cogs import presence as presence_mod
from bot.cogs import sdk_commands as sdk_mod
from olisar.db.models import (
    Base,
    BotActivity,
    Guild,
    GuildChannelInfo,
    GuildRole,
    MemoryOptOut,
    UserProfile,
)

GUILD, OTHER = 1001, 2002
JOINED = datetime(2024, 3, 1, tzinfo=timezone.utc)


class _Db(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{Path(tmp.name) / 'test.db'}")
        self.addAsyncCleanup(self.engine.dispose)
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.Session = async_sessionmaker(self.engine, expire_on_commit=False)
        self.writes: list[str] = []
        event.listen(self.engine.sync_engine, "before_cursor_execute", self._saw)
        for module in (sync_mod, channels_mod, guilds_mod, members_mod, presence_mod):
            patcher = patch.object(module, "session_scope", self.scope)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _saw(self, _conn, _cursor, statement, *_rest) -> None:
        if not statement.startswith(("SELECT", "PRAGMA")):
            self.writes.append(statement)

    @contextlib.asynccontextmanager
    async def scope(self):
        async with self.Session() as session:
            yield session
            await session.commit()

    async def rows(self, model) -> list:
        async with self.Session() as session:
            return list((await session.scalars(select(model))).all())


class _Discord:
    """The part of Discord's HTTP API that keeps each server's command list."""

    def __init__(self) -> None:
        self.lists: dict[int, list[dict]] = {}
        self.puts: list[int] = []
        self.gets: list[int] = []
        self._version = 0

    async def bulk_upsert_guild_commands(self, _app: int, guild_id: int, payload: list[dict]) -> list[dict]:
        self.puts.append(guild_id)
        await asyncio.sleep(0)
        self._version += 1
        self.lists[guild_id] = [
            {**c, "id": str(i), "version": str(self._version), "application_id": "1"}
            for i, c in enumerate(payload, 1)
        ]
        return self.lists[guild_id]

    async def get_guild_commands(self, _app: int, guild_id: int) -> list[dict]:
        self.gets.append(guild_id)
        await asyncio.sleep(0)
        return self.lists.get(guild_id, [])

    def names(self, guild_id: int) -> set[str]:
        return {c["name"] for c in self.lists[guild_id]}


def _command(name: str, description: str = "d") -> app_commands.Command:
    async def callback(interaction: discord.Interaction) -> None: ...

    return app_commands.Command(name=name, description=description, callback=callback)


class CommandSyncTests(_Db):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        async with self.scope() as session:
            session.add_all([Guild(id=GUILD, name="Home"), Guild(id=OTHER, name="Other")])
        self.discord = _Discord()
        self.start()

    def start(self, *names: str) -> None:
        """A freshly started bot (``ping`` and ``names`` in its tree) on the same database."""
        self.bot = commands.Bot(command_prefix="!", intents=discord.Intents.none(), application_id=1)
        self.bot.http.get_guild_commands = self.discord.get_guild_commands
        self.bot.http.bulk_upsert_guild_commands = self.discord.bulk_upsert_guild_commands
        for name in ("ping", *names):
            self.bot.tree.add_command(_command(name))
        self.sync = sync_mod.CommandSync(self.bot)

    async def go(self, *guild_ids: int) -> None:
        await self.sync.sync([discord.Object(g) for g in guild_ids or (GUILD,)])

    async def test_a_restart_with_the_same_commands_only_reads(self) -> None:
        await self.go(GUILD, OTHER)
        self.assertEqual(sorted(self.discord.puts), [GUILD, OTHER])
        self.start()
        await self.go(GUILD, OTHER)
        await self.go(GUILD, OTHER)  # and a reconnect
        self.assertEqual(len(self.discord.puts), 2)

    async def test_a_changed_command_is_put_up(self) -> None:
        await self.go()
        self.start("roll")
        await self.go()
        self.assertEqual(self.discord.names(GUILD), {"ping", "roll"})
        self.bot.tree.remove_command("ping")
        self.bot.tree.add_command(_command("ping", "says something else now"))
        await self.go()
        self.assertEqual(len(self.discord.puts), 3)

    async def test_a_removed_command_comes_down(self) -> None:
        """The tree kept its copy for the server, which stayed up until the bot restarted."""
        self.start("roll")
        await self.go()
        self.bot.tree.remove_command("roll")
        await self.go()
        self.assertEqual(self.discord.names(GUILD), {"ping"})

    async def test_a_list_that_changed_on_discord_is_put_up_again(self) -> None:
        await self.go()
        del self.discord.lists[GUILD]  # the bot was removed and added back while it was off
        await self.go()
        self.assertEqual(self.discord.names(GUILD), {"ping"})
        await self.discord.bulk_upsert_guild_commands(1, GUILD, [{"name": "ping", "type": 1}])  # another process
        await self.go()
        self.assertEqual(len(self.discord.puts), 4)
        self.assertEqual(self.discord.lists[GUILD][0]["description"], "d")

    async def test_a_failed_sync_doesnt_stop_the_others_and_is_tried_again(self) -> None:
        put = self.discord.bulk_upsert_guild_commands

        async def refuse(app: int, guild_id: int, payload: list[dict]) -> list[dict]:
            if guild_id == GUILD:
                raise RuntimeError("no")
            return await put(app, guild_id, payload)

        self.bot.http.bulk_upsert_guild_commands = refuse
        with self.assertLogs("olisar.command_sync", "ERROR"):
            await self.go(GUILD, OTHER)
        self.assertEqual(self.discord.puts, [OTHER])
        self.bot.http.bulk_upsert_guild_commands = put
        await self.go(GUILD, OTHER)
        self.assertEqual(self.discord.puts, [OTHER, GUILD])

    async def test_syncs_of_one_server_at_once_put_its_commands_up_once(self) -> None:
        await asyncio.gather(self.go(), self.go(), self.go())
        self.assertEqual(self.discord.puts, [GUILD])

    async def test_a_command_added_during_a_sync_isnt_missed(self) -> None:
        await self.go()
        read = self.discord.get_guild_commands

        async def slow(app: int, guild_id: int) -> list[dict]:
            self.bot.tree.add_command(_command("late"), override=True)
            return await read(app, guild_id)

        self.bot.http.get_guild_commands = slow
        self.bot.tree.add_command(_command("roll"))
        await self.go()
        self.bot.http.get_guild_commands = read
        await self.go()
        self.assertEqual(self.discord.names(GUILD), {"ping", "roll", "late"})


class ExtensionCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_extension_commands_are_in_the_tree_before_the_bot_connects(self) -> None:
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        cog = sdk_mod.SdkCommands(bot)
        cog._load_command_specs = AsyncMock(return_value=[("dice", {"name": "roll"})])
        await bot.add_cog(cog)
        self.assertIsNotNone(bot.tree.get_command("roll"))

    def test_they_load_after_every_cog_with_commands_of_its_own(self) -> None:
        self.assertEqual(client_mod.INITIAL_COGS[-1], "bot.cogs.sdk_commands")


def _member(uid: int, name: str = "Ada", *, bot: bool = False, roles: tuple = (), joined=JOINED):
    return NS(
        id=uid, bot=bot, display_name=name, joined_at=joined,
        roles=[NS(id=r, name=f"role {r}") for r in roles],
        display_avatar=NS(url=f"https://cdn.discordapp.com/avatars/{uid}/x.png"),
    )


class RosterTests(_Db):
    async def sync(self, members: list, *, chunked: bool = True) -> MagicMock:
        async def fetched(limit=None):
            for m in members:
                yield m

        guild = NS(id=GUILD, unavailable=False, chunked=chunked, members=members if chunked else [],
                   fetch_members=MagicMock(side_effect=fetched))
        await members_mod.Members(NS(guilds=[guild])).on_provisioned()
        return guild.fetch_members

    async def test_loaded_members_arent_fetched_again(self) -> None:
        async with self.scope() as session:
            session.add(Guild(id=GUILD, name="Home"))
        fetch = await self.sync([_member(i) for i in range(1, 1201)] + [_member(9999, "MEE6", bot=True)])
        fetch.assert_not_called()
        self.assertEqual({p.user_id for p in await self.rows(UserProfile)}, set(range(1, 1201)))
        [guild] = await self.rows(Guild)
        self.assertEqual(guild.roster_count, 1200)
        self.assertIsNotNone(guild.roster_synced_at)

    async def test_members_that_didnt_all_load_are_fetched(self) -> None:
        fetch = await self.sync([_member(1), _member(2, "Ben")], chunked=False)
        fetch.assert_called_once()
        self.assertEqual({p.display_name for p in await self.rows(UserProfile)}, {"Ada", "Ben"})

    async def test_a_sync_refreshes_profiles_and_leaves_the_rest_of_them_alone(self) -> None:
        old = datetime(2025, 1, 1, tzinfo=timezone.utc)
        async with self.scope() as session:
            session.add_all([
                UserProfile(user_id=1, guild_id=GUILD, display_name="Old", notes={"k": 1}, memory_opt_out=True,
                            persona_summary="keeps bees", joined_at=JOINED, last_seen=old),
                UserProfile(user_id=1, guild_id=OTHER, display_name="Elsewhere", last_seen=old),
                MemoryOptOut(user_id=2),
            ])
        await self.sync([_member(1, "Ada", roles=(7,), joined=None), _member(2, "Ben"), _member(3, "Cy")])
        got = {(p.guild_id, p.user_id): p for p in await self.rows(UserProfile)}
        ada = got[GUILD, 1]
        self.assertEqual((ada.display_name, ada.roles), ("Ada", [{"id": "7", "name": "role 7"}]))
        self.assertEqual((ada.notes, ada.memory_opt_out, ada.persona_summary), ({"k": 1}, True, "keeps bees"))
        self.assertEqual(ada.joined_at.replace(tzinfo=timezone.utc), JOINED)  # not known this time: kept
        self.assertGreater(ada.last_seen.replace(tzinfo=timezone.utc), old)
        self.assertEqual(got[OTHER, 1].display_name, "Elsewhere")
        # Someone who asked to be forgotten starts out opted out; anyone else doesn't.
        self.assertTrue(got[GUILD, 2].memory_opt_out)
        self.assertFalse(got[GUILD, 3].memory_opt_out)
        self.assertEqual((got[GUILD, 3].notes, got[GUILD, 3].dm_opt_out), ({}, False))


def _guild(gid: int = GUILD, *, unavailable: bool = False):
    channel = NS(id=gid + 1, name="general", category=None, topic="hi", position=0)
    role = NS(id=gid + 2, name="mod", color=NS(value=0xFF0000), position=1, is_default=lambda: False)
    return NS(id=gid, unavailable=unavailable, text_channels=[] if unavailable else [channel],
              forums=[], roles=[] if unavailable else [role])


class ChannelTests(_Db):
    async def tick(self, *guilds) -> None:
        cog = channels_mod.ContextChannels.__new__(channels_mod.ContextChannels)
        cog.bot = NS(guilds=list(guilds), user=NS(id=9))
        await channels_mod.ContextChannels.tick.coro(cog)

    async def test_a_tick_with_nothing_changed_writes_nothing(self) -> None:
        await self.tick(_guild())
        self.assertEqual(len(await self.rows(GuildChannelInfo)), 1)
        self.writes.clear()
        await self.tick(_guild())
        self.assertEqual(self.writes, [])

    async def test_a_change_is_stored(self) -> None:
        guild = _guild()
        await self.tick(guild)
        guild.text_channels[0].name, guild.roles[0].name = "lobby", "admin"
        await self.tick(guild)
        self.assertEqual([c.name for c in await self.rows(GuildChannelInfo)], ["lobby"])
        self.assertEqual([r.name for r in await self.rows(GuildRole)], ["admin"])

    async def test_a_server_thats_down_keeps_its_channels(self) -> None:
        """It has no channels to list, so its rows, and what was chosen on them, were dropped."""
        await self.tick(_guild())
        async with self.scope() as session:
            (await session.get(GuildChannelInfo, GUILD + 1)).index_enabled = False
        await self.tick(_guild(unavailable=True))
        [channel] = await self.rows(GuildChannelInfo)
        self.assertFalse(channel.index_enabled)


class GuildReadyTests(_Db):
    def cog(self, *guild_ids: int):
        bot = NS(user=NS(display_name="Olisar"), dispatch=MagicMock(), command_sync=NS(sync=AsyncMock()),
                 guilds=[NS(id=g, owner_id=7, name=f"g{g}", icon=None, me=None, unavailable=False)
                         for g in guild_ids])
        return guilds_mod.Guilds(bot), bot

    async def test_a_server_added_while_disconnected_is_recorded_on_reconnect(self) -> None:
        cog, bot = self.cog(GUILD)
        with patch.object(guilds_mod.guild_approval, "approved_on_arrival", AsyncMock(side_effect=[True, False])):
            await cog.on_ready()
            bot.guilds.append(NS(id=OTHER, owner_id=8, name="new", icon=None, me=None, unavailable=False))
            self.addCleanup(guilds_mod.guild_approval._pending.discard, OTHER)
            await cog.on_ready()
        self.assertEqual({g.id: g.approved for g in await self.rows(Guild)}, {GUILD: True, OTHER: False})
        self.assertTrue(guilds_mod.guild_approval.is_pending(OTHER))
        # A server waiting for approval gets no commands.
        self.assertEqual([g.id for g in bot.command_sync.sync.await_args.args[0]], [GUILD])

    async def test_members_sync_once_the_servers_are_recorded(self) -> None:
        cog, bot = self.cog(GUILD)
        recorded: list = []
        bot.dispatch.side_effect = lambda name: recorded.append((name, len(self.writes)))
        await cog.on_ready()
        [(name, writes)] = recorded
        self.assertEqual(name, "provisioned")
        self.assertGreater(writes, 0)

    async def test_a_server_joined_or_left_meanwhile_is_marked_right(self) -> None:
        """Recording the servers takes a while, and which ones the bot is in was read first."""
        cog, bot = self.cog(1, 2)
        provision = cog._provision

        async def meanwhile(guild):
            cog._provision = provision
            approved = await provision(guild)
            joined = NS(id=3, owner_id=7, name="new", icon=None, me=None, unavailable=False)
            bot.guilds = [bot.guilds[0], joined]
            await cog.on_guild_join(joined)
            await cog.on_guild_remove(NS(id=2))
            return approved

        cog._provision = meanwhile
        async with self.scope() as session:
            session.add(Guild(id=2, name="g2"))
        with patch.object(guilds_mod.guild_approval, "approved_on_arrival", AsyncMock(return_value=True)):
            await cog.on_ready()
        self.assertEqual({g.id: g.active for g in await self.rows(Guild)}, {1: True, 2: False, 3: True})

    async def test_one_server_failing_doesnt_stop_the_rest(self) -> None:
        cog, bot = self.cog(GUILD, OTHER)
        provision = cog._provision

        async def flaky(guild):
            if guild.id == GUILD:
                raise RuntimeError("no")
            return await provision(guild)

        cog._provision = flaky
        with self.assertLogs("olisar.guilds", "ERROR"):
            await cog.on_ready()
        self.assertEqual([g.id for g in bot.command_sync.sync.await_args.args[0]], [OTHER])


class _Gateway(_Db):
    """discord.py's own connection code, fed gateway events."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.bot = client_mod.OlisarBot()
        await self.bot._async_setup_hook()
        self.state = self.bot._connection
        self.state.chunker = AsyncMock(side_effect=self._send_members)

    async def _send_members(self, guild_id: int, **kw) -> None:
        asyncio.get_running_loop().call_soon(self.state.parse_guild_members_chunk, {
            "guild_id": str(guild_id), "members": [self._person(50), self._person(51)],
            "chunk_index": 0, "chunk_count": 1, "nonce": kw.get("nonce"),
        })

    @staticmethod
    def _person(uid: int) -> dict:
        return {"user": {"id": str(uid), "username": "u", "discriminator": "0", "avatar": None}, "roles": ["7"],
                "joined_at": None, "flags": 0, "deaf": False, "mute": False}

    def ready(self, *guild_ids: int) -> None:
        self.state.parse_ready({
            "user": {"id": "9", "username": "Olisar", "discriminator": "0", "avatar": None, "bot": True},
            "application": {"id": "9", "flags": 0},
            "guilds": [{"id": str(g), "unavailable": True} for g in guild_ids],
        })

    def arrive(self, gid: int, *, joined: bool = False) -> None:
        self.state.parse_guild_create({
            **({} if joined else {"unavailable": False}),
            "id": str(gid), "name": "g", "member_count": 2, "members": [],
            "roles": [{"id": str(gid), "name": "@everyone"}, {"id": "7", "name": "mod"}],
            "channels": [], "threads": [], "emojis": [], "stickers": [], "features": [], "presences": [],
            "voice_states": [], "stage_instances": [], "guild_scheduled_events": [], "soundboard_sounds": [],
        })


class SessionTests(_Gateway):
    async def is_ready(self, within: float) -> bool:
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self.bot.wait_until_ready(), within)
        return self.bot.is_ready()

    async def test_the_bot_is_ready_once_every_server_is_in_with_its_members(self) -> None:
        self.ready(GUILD, OTHER)
        self.arrive(GUILD)
        self.assertFalse(await self.is_ready(0.3))  # one still to come
        self.arrive(OTHER)
        self.assertTrue(await self.is_ready(0.5))
        self.assertTrue(all(g.chunked and len(g.members) == 2 for g in self.bot.guilds))

    async def test_servers_that_arrive_together_all_load_their_members(self) -> None:
        ids = range(1, 40)
        self.ready(*ids)
        for gid in ids:
            self.arrive(gid)
        self.assertTrue(await self.is_ready(1.0))
        self.assertTrue(all(g.chunked for g in self.bot.guilds))

    async def test_a_server_thats_down_is_given_the_usual_wait(self) -> None:
        self.state.guild_ready_timeout = 0.4
        self.ready(GUILD, OTHER)
        self.arrive(GUILD)
        self.assertFalse(await self.is_ready(0.2))
        self.assertTrue(await self.is_ready(1.0))

    async def test_a_bot_in_no_servers_is_ready_at_once(self) -> None:
        self.ready()
        self.assertTrue(await self.is_ready(0.5))

    async def test_identifies_are_five_seconds_apart_and_no_more(self) -> None:
        with patch.object(client_mod.asyncio, "sleep", AsyncMock()) as sleep:
            await self.bot.before_identify_hook(None, initial=True)
            sleep.assert_not_awaited()
            await self.bot.before_identify_hook(None)
            self.assertAlmostEqual(sleep.await_args.args[0], 5.0, delta=0.5)
            self.bot._identified_at = time.monotonic() - 3600
            await self.bot.before_identify_hook(None)
            self.assertEqual(sleep.await_args.args[0], 0.0)

    async def test_a_new_session_keeps_the_status(self) -> None:
        self.bot.ws = NS(change_presence=AsyncMock())
        await self.bot.change_presence(activity=discord.CustomActivity(name="watching the stars"))
        # What the gateway sends with the next identify.
        self.assertEqual(self.state._activity["state"], "watching the stars")
        self.assertEqual(self.state._status, "online")

    async def test_the_bot_connects_with_its_last_status(self) -> None:
        await presence_mod.Presence(self.bot).cog_load()
        self.assertIsNone(self.state._activity)  # a first start has none
        async with self.scope() as session:
            session.add_all([BotActivity(kind="status", text="old"), BotActivity(kind="status", text="newest"),
                             BotActivity(kind="image", text="a cat")])
        await presence_mod.Presence(self.bot).cog_load()
        self.assertEqual(self.state._activity["state"], "newest")


class LateServerTests(_Gateway):
    """A server that isn't there yet when the bot becomes ready: one it's added to while it
    runs, or one that's down or slow. Its members weren't stored until the next new session."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.approve = AsyncMock(return_value=True)
        patcher = patch.object(guilds_mod.guild_approval, "approved_on_arrival", self.approve)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(guilds_mod.guild_approval._pending.clear)
        self.bot.command_sync = NS(sync=AsyncMock())
        self.bot.http.get_members = AsyncMock(return_value=[self._person(50), self._person(51)])
        self.state.guild_ready_timeout = 0.1
        await self.bot.add_cog(guilds_mod.Guilds(self.bot))
        await self.bot.add_cog(members_mod.Members(self.bot))

    async def settle(self) -> None:
        for _ in range(3):
            await asyncio.sleep(0.05)
            while busy := [t for t in asyncio.all_tasks() if t.get_name().startswith("discord.py: ")]:
                await asyncio.wait(busy, timeout=5)

    async def stored(self, gid: int) -> tuple:
        """The server's name, how many members were counted, and the roles stored for each."""
        [row] = [g for g in await self.rows(Guild) if g.id == gid] or [NS(name=None, roster_count=None)]
        roles = {p.user_id: [r["name"] for r in p.roles] for p in await self.rows(UserProfile) if p.guild_id == gid}
        return row.name, row.roster_count, roles

    async def test_a_server_joined_while_running_gets_its_members(self) -> None:
        self.ready()
        await self.settle()
        self.arrive(GUILD, joined=True)
        await self.settle()
        self.assertEqual(await self.stored(GUILD), ("g", 2, {50: ["mod"], 51: ["mod"]}))

    async def test_a_server_waiting_for_approval_gets_them_once_approved(self) -> None:
        self.approve.return_value = False
        self.ready()
        await self.settle()
        self.arrive(GUILD, joined=True)
        await self.settle()
        self.bot.dispatch("provisioned")  # as every reconnect does
        self.bot.dispatch("member_join", self.bot.get_guild(GUILD).get_member(50))
        await self.settle()
        self.assertEqual(await self.stored(GUILD), ("g", None, {}))
        guilds_mod.guild_approval.set_pending(GUILD, False)
        await self.bot.get_cog("Guilds").approved(GUILD)
        await self.settle()
        self.assertEqual(await self.stored(GUILD), ("g", 2, {50: ["mod"], 51: ["mod"]}))

    async def test_a_new_server_thats_down_is_recorded_once_its_back(self) -> None:
        self.ready(GUILD)
        await self.settle()
        self.assertEqual(await self.rows(Guild), [])  # nothing is known of it yet, not even its owner
        self.arrive(GUILD)
        await self.settle()
        self.assertEqual(await self.stored(GUILD), ("g", 2, {50: ["mod"], 51: ["mod"]}))
        self.assertEqual([g.id for g in self.bot.command_sync.sync.await_args.args[0]], [GUILD])

    async def test_a_server_thats_down_at_startup_keeps_its_members_roles(self) -> None:
        """They were fetched anyway, and stored with no roles: those come with the server."""
        async with self.scope() as session:
            session.add_all([
                Guild(id=GUILD, name="Home"),
                UserProfile(user_id=50, guild_id=GUILD, display_name="Ada", roles=[{"id": "7", "name": "mod"}]),
            ])
        self.ready(GUILD)
        await self.settle()
        self.assertEqual(await self.stored(GUILD), ("Home", None, {50: ["mod"]}))
        [row] = await self.rows(Guild)
        self.assertTrue(row.active)

    async def test_a_server_that_went_down_and_came_back_is_synced_again(self) -> None:
        self.ready(GUILD)
        self.arrive(GUILD)
        await self.settle()
        async with self.scope() as session:
            (await session.get(Guild, GUILD)).roster_count = None
        self.state.parse_guild_delete({"id": str(GUILD), "unavailable": True})
        await self.settle()
        self.arrive(GUILD)
        await self.settle()
        self.assertEqual((await self.stored(GUILD))[1], 2)

    async def test_a_server_that_arrives_in_time_is_synced_once(self) -> None:
        self.ready(GUILD)
        self.arrive(GUILD)
        with patch.object(members_mod, "upsert_roster", wraps=members_mod.upsert_roster) as store:
            await self.settle()
        self.assertEqual(store.await_count, 1)


if __name__ == "__main__":
    unittest.main()
