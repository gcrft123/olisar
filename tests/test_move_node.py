"""A move takes the bot's Tailscale device with it, so its console keeps its address.

Run:  uv run python -m unittest tests.test_move_node -v

A device that joins on its own can't have the old one's name: Tailscale calls it olisar-1, and
the console's address, its Discord redirect and everyone's bookmarks point at the old one.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from olisar import runtime_config
from olisar.runtime import migrate, paths, remote
from tests import test_native_server as native_tests
from tests import test_owned_server as owned
from tests import test_vm_download as vm

STATE = {"_machinekey": "bQ==", "_current-profile": "cHJvZmlsZS1hYQ==", "profile-aa": "e30="}


def make_node(where: Path, state: object = None, host: str = "olisar.tail.ts.net") -> None:
    (where / "certs").mkdir(parents=True)
    (where / "tailscaled.state").write_text(json.dumps(STATE if state is None else state))
    (where / "certs" / f"{host}.crt").write_text("cert")
    (where / "olisar-funnel.pid").write_text("123")
    (where / "tailscaled.log1.txt").write_text("log")


def files(where: Path) -> list[str]:
    return sorted(str(p.relative_to(where)) for p in where.rglob("*") if p.is_file())


MOVED = ["certs/olisar.tail.ts.net.crt", "tailscaled.state"]


class StagingTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_only_the_device_is_copied(self) -> None:
        make_node(self.root / "tailscale")
        migrate._copy_node(self.root / "tailscale", self.root / "to" / "tailscale")
        self.assertEqual(files(self.root / "to" / "tailscale"), MOVED)
        migrate._copy_node(self.root / "nothing", self.root / "none")
        self.assertFalse((self.root / "none").exists())

    def test_a_device_that_cant_be_read_is_dropped(self) -> None:
        self.assertFalse(migrate._stage_node(self.root))
        make_node(self.root / "tailscale")
        self.assertTrue(migrate._stage_node(self.root))
        for bad in ("{", "[]", "{}"):
            with self.subTest(bad), self.assertLogs(migrate.log, "WARNING"):
                (self.root / "tailscale").mkdir(exist_ok=True)
                (self.root / "tailscale" / "tailscaled.state").write_text(bad)
                self.assertFalse(migrate._stage_node(self.root))
                self.assertFalse((self.root / "tailscale").exists())


class DockerCopyTests(unittest.IsolatedAsyncioTestCase):
    """The scripts the helper container runs, with its mounts swapped for folders here."""

    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("v", "in", "out"):
            (self.root / name).mkdir()

    async def script(self, step) -> None:
        ran: list[str] = []

        async def run(conn, cmd, *, timeout=0.0) -> str:
            ran.append(cmd)
            return "olisar_olisar-data\n" if "volume ls" in cmd else ""

        with mock.patch.object(remote, "_run", run):
            await step(None, "olisar")
        (body,) = [re.search(r"sh -c '(set -e.*)'$", c)[1] for c in ran if "sh -c 'set -e" in c]
        body = re.sub(r"(?<![\w/$])/(v|in|out)\b", lambda m: str(self.root / m[1]), body)
        # Not root here, and a Mac's stat has other options, so these two only say what they'd do.
        stubs = self.root / "bin"
        stubs.mkdir(exist_ok=True)
        for name, does in (("stat", "echo 10001:10001"), ("chown", 'echo "$*" >> "$CHOWNED"')):
            (stubs / name).write_text(f"#!/bin/sh\n{does}\n")
            (stubs / name).chmod(0o755)
        env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}", "CHOWNED": str(self.root / "chowned")}
        subprocess.run(["sh", "-c", body], check=True, env=env)

    async def test_out_of_the_volume(self) -> None:
        make_node(self.root / "v" / "tailscale")
        (self.root / "v" / "olisar.db").write_text("db")
        await self.script(remote._Linux.stop_for_export)
        self.assertEqual(files(self.root / "out"), ["olisar.db", *(f"tailscale/{f}" for f in MOVED)])

    async def test_out_of_a_volume_without_one(self) -> None:
        (self.root / "v" / "olisar.db").write_text("db")
        await self.script(remote._Linux.stop_for_export)
        self.assertEqual(files(self.root / "out"), ["olisar.db"])

    async def test_into_the_volume(self) -> None:
        make_node(self.root / "v" / "tailscale", {"old": "device"}, "olisar-1.tail.ts.net")
        (self.root / "in" / "olisar.db").write_text("db")
        await self.script(remote._Linux.load_import)
        self.assertIn("tailscale/olisar-funnel.pid", files(self.root / "v"), "a move without a device kept this one")

        make_node(self.root / "in" / "tailscale")
        (self.root / "in" / "tailscale" / "olisar-funnel.pid").unlink()
        (self.root / "in" / "tailscale" / "tailscaled.log1.txt").unlink()
        await self.script(remote._Linux.load_import)
        self.assertEqual(files(self.root / "v" / "tailscale"), MOVED)
        self.assertEqual(json.loads((self.root / "v" / "tailscale" / "tailscaled.state").read_text()), STATE)
        self.assertFalse((self.root / "in" / "tailscale").exists(), "its keys were left lying around")
        # Tailscale won't start on a folder it can't make its own.
        node = self.root / "v" / "tailscale"
        self.assertEqual((self.root / "chowned").read_text().splitlines()[-1], f"-R 10001:10001 {node}")
        self.assertEqual({oct(p.stat().st_mode & 0o777) for p in (node, node / "certs")}, {"0o700"})
        self.assertEqual({oct((node / f).stat().st_mode & 0o777) for f in MOVED}, {"0o600"})


class DownloadTests(vm.ExportTests):
    async def test_the_device_comes_back_as_plain_files(self) -> None:
        N = vm._Node
        await self.export({
            "olisar.db": N("file", b"DB"),
            "tailscale": N("dir", children={
                "tailscaled.state": N("file", b"{}"),
                "olisar-funnel.pid": N("file", b"1"),
                "certs": N("dir", children={"a.crt": N("file", b"c"), "b.key": N("link", target=str(self.secret))}),
            }),
        })
        self.assertEqual(files(self.dest / "tailscale"), ["certs/a.crt", "tailscaled.state"])
        self.assertEqual(self.symlinks(), [])


class NativeImportTests(native_tests.ServerToolTests):
    def test_an_import_brings_the_device(self) -> None:
        make_node(self.bot.data / "tailscale", {"old": "device"})
        for moved in (False, True):
            new = self.bot.dir / "import"
            new.mkdir()
            native_tests.make_db(new / "olisar.db")
            if moved:
                migrate._copy_node(self.source(), new / "tailscale")
            self.assertTrue(self.bot.import_data()["ok"])
            state = json.loads((self.bot.data / "tailscale" / "tailscaled.state").read_text())
            self.assertEqual(state, STATE if moved else {"old": "device"})
        self.assertEqual(files(self.bot.data / "tailscale"), MOVED)

    def source(self) -> Path:
        where = self.bot.dir.parent / "source"
        make_node(where)
        return where


class MoveTests(owned.OwnedServerTests):
    """Moves against the SSH server and the fake Docker of ``test_owned_server``."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        data = self.home.parent / "data"
        patches = [
            mock.patch.dict("os.environ", OLISAR_DATA_DIR=str(data)),
            mock.patch("olisar.runtime.server.stop_bot", mock.AsyncMock()),
            mock.patch("olisar.runtime.server.start_bot", mock.AsyncMock()),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.tunnel = SimpleNamespace(stop=mock.AsyncMock(), start=mock.AsyncMock(return_value=(True, "https://olisar.tail.ts.net")), running=False, stops=0)
        self.app = SimpleNamespace(state=SimpleNamespace(tunnel=self.tunnel))
        self.authorize()
        self.group.touch()
        self.envs: list[str] = []  # the .env at each start
        real = remote._Linux.start_release

        async def start_release(conn, app_dir, tag):
            self.envs.append((self.home / app_dir / ".env").read_text())
            return await real(conn, app_dir, tag)

        for p in (
            mock.patch.object(remote._Linux, "start_release", staticmethod(start_release)),
            mock.patch.object(remote, "_volume_name", mock.AsyncMock(return_value="olisar_olisar-data")),
        ):
            p.start()
            self.addCleanup(p.stop)

    async def here(self) -> None:
        make_node(paths.tailscale_state_dir())
        await runtime_config.save(
            discord_token="t", discord_client_id="111", hosting_mode="local", configured=True,
            tunnel_enabled=True, tunnel_hostname="olisar.tail.ts.net", tunnel_node="olisar", tunnel_token="tskey-auth-x",
        )

    async def go(self) -> dict:
        return await migrate.move(self.app, "server", "127.0.0.1", "sam", port=self.port)

    async def test_to_a_server(self) -> None:
        await self.here()
        # Another bot there already asked for the name. The device keeps the one it has.
        other = self.home / "olisar-kim"
        other.mkdir()
        (other / ".env").write_text("DISCORD_CLIENT_ID=222\nOLISAR_FUNNEL_HOSTNAME=olisar\n")
        (other / "docker-compose.yml").write_text("services: {}\n")
        got = await self.go()
        self.assertTrue(got["ok"], got)
        self.tunnel.stop.assert_awaited_once()  # before the server's copy comes up
        cfg = await remote._load()
        self.assertEqual((cfg.tunnel_enabled, cfg.tunnel_hostname), (False, ""), "the tray would offer to bring it up here")
        self.assertFalse(paths.tailscale_state_dir().exists(), "this computer could still run the server's device")
        app_dir = self.home / cfg.server_app_dir
        self.assertEqual(files(app_dir / "import" / "tailscale"), MOVED)
        (first,) = self.envs
        self.assertEqual(remote.parse_env(first).get("TAILSCALE_AUTH", ""), "", "it joined as a second device")
        env = remote.parse_env((app_dir / ".env").read_text())
        self.assertEqual((env["TAILSCALE_AUTH"], env["OLISAR_FUNNEL_HOSTNAME"]), ("tskey-auth-x", "olisar"))
        self.assertEqual((app_dir / ".env").stat().st_mode & 0o777, 0o600)

    async def test_without_a_device_the_server_joins_with_the_key(self) -> None:
        await self.here()
        (paths.tailscale_state_dir() / "tailscaled.state").unlink()
        got = await self.go()
        self.assertTrue(got["ok"], got)
        self.assertEqual(remote.parse_env(self.envs[0])["TAILSCALE_AUTH"], "tskey-auth-x")
        self.assertFalse((self.home / "olisar" / "import" / "tailscale").exists())

    async def test_a_failed_move_puts_remote_access_back(self) -> None:
        await self.here()
        with mock.patch.object(remote, "import_data", mock.AsyncMock(side_effect=RuntimeError("disk full"))):
            got = await self.go()
        self.assertEqual((got["ok"], got["error"]), (False, "disk full"), got)
        await self.app.state.tunnel_start
        self.tunnel.start.assert_awaited_once()
        self.assertTrue((await remote._load()).tunnel_enabled)
        self.assertEqual(files(paths.tailscale_state_dir())[0], MOVED[0])

    async def test_a_move_cut_off_leaves_one_bot_with_the_data(self) -> None:
        """The app quit, crashed or lost power partway. Until its data is on the server the
        bot is still this computer's, and the next launch runs it here. From then on it's the
        server's, which has only to be started."""

        class Died(BaseException):
            pass

        await self.here()
        with mock.patch.object(remote._Linux, "stop_for_import", mock.AsyncMock(side_effect=Died())), self.assertRaises(Died):
            await self.go()
        cfg = await remote._load()
        self.assertEqual((cfg.hosting_mode, cfg.server_host, cfg.tunnel_enabled), ("local", "", True))

        with mock.patch.object(remote._Linux, "power", mock.AsyncMock(side_effect=Died())), self.assertRaises(Died):
            await self.go()
        cfg = await remote._load()
        self.assertEqual((cfg.hosting_mode, cfg.server_host, cfg.tunnel_enabled), ("server", "127.0.0.1", False))
        self.assertIn("/import:/in:z", self.docker_calls()[-1], "its data wasn't there yet")

    async def test_a_server_that_wont_start_the_bot_gives_it_back(self) -> None:
        await self.here()
        with mock.patch.object(remote._Linux, "power", mock.AsyncMock(side_effect=RuntimeError("no space left on device"))):
            got = await self.go()
        self.assertEqual((got["ok"], got.get("error")), (False, "no space left on device"), got)
        cfg = await remote._load()
        self.assertEqual(
            (cfg.hosting_mode, cfg.server_host, cfg.tunnel_enabled, cfg.tunnel_hostname),
            ("local", "", True, "olisar.tail.ts.net"),
        )
        await self.app.state.tunnel_start
        self.tunnel.start.assert_awaited_once()
        self.assertEqual(files(paths.tailscale_state_dir())[0], MOVED[0])

    async def test_nothing_starts_the_bot_here_while_it_s_on_its_way(self) -> None:
        """Stopped for the copy, the bot is still this computer's until its data is on the
        server. Started from the console then, or its device from the tray, it would run
        beside the server's."""
        from fastapi import HTTPException

        from api.routers import bot as bot_api
        from api.routers import tunnel as tunnel_api
        from api.schemas import TunnelEnableIn

        await self.here()
        supervisor = SimpleNamespace(start=mock.AsyncMock(), running=False, bot=None, error=None)
        self.app.state.bot_supervisor = supervisor
        request = SimpleNamespace(app=self.app)
        operator = SimpleNamespace(is_allowlisted=True, discord_user_id=1)
        upload, refused = remote.import_data, []

        async def uploading(*args, **kwargs) -> None:
            for ask in (
                bot_api.power(bot_api.PowerIn(on=True), request, operator),
                bot_api.reconnect(request, operator),
                tunnel_api.enable(TunnelEnableIn(), request),
            ):
                with self.assertRaises(HTTPException) as no:
                    await ask
                refused.append((no.exception.status_code, no.exception.detail))
            await upload(*args, **kwargs)

        with mock.patch.object(remote, "import_data", uploading):
            got = await self.go()
        self.assertTrue(got["ok"], got)
        self.assertEqual(refused, [(409, "This bot is being moved. Try again when the move has finished.")] * 3)
        supervisor.start.assert_not_awaited()
        self.tunnel.start.assert_not_awaited()

    async def test_a_reconnect_from_just_before_a_move_doesnt_start_the_bot(self) -> None:
        """Reading the app's intents back from Discord takes long enough for a move to begin."""
        from fastapi import HTTPException

        from api.routers import bot as bot_api
        from olisar.runtime import migrate

        supervisor = SimpleNamespace(restart=mock.AsyncMock(), running=False, bot=None, error=None)
        self.app.state.bot_supervisor = supervisor

        async def asking(_token) -> dict:
            moving = mock.patch.object(migrate, "_moving", True)
            moving.start()
            self.addCleanup(moving.stop)
            return {"intents_missing": [], "id": "1"}

        with (
            mock.patch.object(bot_api.discord_app, "prepare", asking),
            self.assertRaises(HTTPException) as no,
        ):
            await bot_api.reconnect(
                SimpleNamespace(app=self.app), SimpleNamespace(is_allowlisted=True, discord_user_id=1)
            )
        self.assertEqual(no.exception.status_code, 409)
        supervisor.restart.assert_not_awaited()

    async def test_back_to_this_computer(self) -> None:
        make_node(paths.tailscale_state_dir(), {"old": "device"}, "olisar-1.tail.ts.net")
        async with self.coming_home():
            export = remote.export_data

            async def with_node(src, staging, app_dir) -> None:
                await export(src, staging, app_dir)
                migrate._copy_node(self.node(), staging / "tailscale")

            with mock.patch.object(remote, "export_data", with_node):
                got = await migrate.move(self.app, "local", "", "")
            self.assertTrue(got["ok"], got)
            self.assertEqual(files(paths.tailscale_state_dir()), MOVED)
            state = json.loads((paths.tailscale_state_dir() / "tailscaled.state").read_text())
            self.assertEqual(state["_machinekey"], STATE["_machinekey"])
            self.assertFalse((await remote._load()).tunnel_enabled)

    def node(self) -> Path:
        where = self.home.parent / "theirs"
        make_node(where)
        return where


# Only what's written here: the classes borrowed for their setup run in their own modules.
def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for case in (StagingTests, DockerCopyTests, DownloadTests, NativeImportTests, MoveTests):
        suite.addTests(case(n) for n in vars(case) if n.startswith("test_"))
    return suite
