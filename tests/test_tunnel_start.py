"""Bringing remote access up beside the bot and the console, not ahead of them.

Run:  uv run python -m unittest tests.test_tunnel_start -v

A backend used to wait for the Tailscale helper before it started the bot or served the
console, so with Tailscale unreachable both were down for the 100 seconds it takes to give up.
It now comes up in the background, which means the console can ask for it, or turn it off,
while it's still starting. A server is the exception for its console: the control panel takes
the first healthy check as the sign that state.json holds this boot's outcome.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException

from api.routers import tunnel as tunnel_api
from api.schemas import TunnelRenameIn
from olisar.runtime import server
from olisar.runtime import tunnel as tunnel_mod
from olisar.runtime.tunnel import STOPPED, FunnelManager

REPO = Path(__file__).resolve().parent.parent
URL = "https://fake-node.example.ts.net"

# Notes that it started, then reports once the "go" file appears.
_HELPER = """\
import os, sys, time
from pathlib import Path
here = Path(__file__).parent
with (here / "started").open("a") as f:
    f.write(f"{os.getpid()}\\n")
while not (here / "go").exists():
    time.sleep(0.02)
print((here / "go").read_text(), flush=True)
time.sleep(600)
"""


def _alive(pid: int) -> bool:
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
    return bool(out.strip()) and not out.strip().startswith("Z")


class _WithHelper:
    def make_helper(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.helper = self.dir / "olisar-funnel"
        self.helper.write_text(f"#!{sys.executable}\n{_HELPER}")
        self.helper.chmod(0o755)
        self.addCleanup(self._kill_helpers)

    def pids(self) -> list[int]:
        path = self.dir / "started"
        return [int(p) for p in path.read_text().split()] if path.exists() else []

    def report(self, line: str = f"OLISAR_FUNNEL_URL={URL}") -> None:
        tmp = self.dir / "go.tmp"
        tmp.write_text(line)
        tmp.rename(self.dir / "go")

    def _kill_helpers(self) -> None:
        for pid in self.pids():
            if _alive(pid):
                os.kill(pid, signal.SIGKILL)


@unittest.skipIf(sys.platform == "win32", "uses ps and a script as the helper")
class ManagerTests(_WithHelper, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.make_helper()
        patcher = mock.patch.dict(os.environ, {"OLISAR_FUNNEL": str(self.helper)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.funnel = FunnelManager()

    async def asyncTearDown(self) -> None:
        await self.funnel.stop()

    def start(self) -> asyncio.Task:
        return asyncio.create_task(
            self.funnel.start("", "x", "http://127.0.0.1:1", str(self.dir / "state"))
        )

    async def helper_started(self, count: int = 1) -> None:
        async with asyncio.timeout(10):
            while len(self.pids()) < count:
                await asyncio.sleep(0.02)

    async def test_a_second_start_waits_for_the_first_and_gets_its_address(self) -> None:
        first = self.start()
        await self.helper_started()
        self.assertFalse(self.funnel.running, "nobody can reach it yet")
        self.assertTrue(self.funnel.starting)
        second = self.start()
        await asyncio.sleep(0.2)
        self.assertFalse(second.done())
        self.report()
        self.assertEqual(await asyncio.gather(first, second), [(True, URL), (True, URL)])
        self.assertEqual(len(self.pids()), 1)
        self.assertTrue(self.funnel.running)
        self.assertFalse(self.funnel.starting)

    async def test_stop_ends_a_start_under_way_and_those_waiting(self) -> None:
        first = self.start()
        await self.helper_started()
        second = self.start()
        await asyncio.sleep(0.1)
        await asyncio.wait_for(self.funnel.stop(), 10)
        results = await asyncio.wait_for(asyncio.gather(first, second), 10)
        self.assertEqual(results, [(False, STOPPED)] * 2)
        self.assertEqual(len(self.pids()), 1)
        self.assertFalse(_alive(self.pids()[0]))
        self.assertFalse(self.funnel.starting)

    async def test_stop_before_the_helper_is_launched(self) -> None:
        start = self.start()
        await asyncio.sleep(0)  # as far as looking for a helper left running
        await self.funnel.stop()
        self.assertEqual(await asyncio.wait_for(start, 10), (False, STOPPED))
        self.assertFalse(self.funnel.running)
        self.assertFalse([p for p in self.pids() if _alive(p)])

    async def test_it_can_be_started_again_after_a_stop(self) -> None:
        start = self.start()
        await self.helper_started()
        await self.funnel.stop()
        await start
        self.report()
        self.assertEqual(await self.start(), (True, URL))
        self.assertTrue(self.funnel.running)

    async def test_a_cancelled_start_leaves_no_helper_behind(self) -> None:
        start = self.start()
        await self.helper_started()
        start.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await start
        self.assertFalse(_alive(self.pids()[0]))
        self.assertFalse(tunnel_mod._live)

    async def test_a_waiting_start_tries_again_when_the_first_fails(self) -> None:
        first = self.start()
        await self.helper_started()
        second = self.start()
        await asyncio.sleep(0.1)
        self.report("OLISAR_FUNNEL_ERROR=key expired")
        self.assertEqual(await first, (False, "key expired"))
        self.assertEqual(await second, (False, "key expired"))
        self.assertEqual(len(self.pids()), 2)

    async def test_a_rename_overtaken_by_turning_it_off_leaves_it_off(self) -> None:
        self.report()
        self.assertEqual(await self.start(), (True, URL))
        (self.dir / "go").unlink()
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(tunnel=self.funnel)))
        with (
            mock.patch.object(tunnel_api.runtime_config, "tunnel_node", mock.AsyncMock(return_value="x")),
            mock.patch.object(tunnel_api.runtime_config, "tunnel_token", mock.AsyncMock(return_value="")),
            mock.patch.object(tunnel_api, "tailscale_state_dir", lambda: self.dir / "state"),
        ):
            rename = asyncio.create_task(tunnel_api.rename(TunnelRenameIn(hostname="y"), request))
            await self.helper_started(2)
            await self.funnel.stop()
            with self.assertRaises(HTTPException) as caught:
                await asyncio.wait_for(rename, 10)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertFalse(self.funnel.running)
        self.assertEqual(len(self.pids()), 2, "it was brought back up under the old name")


@unittest.skipIf(sys.platform == "win32", "uses ps and a script as the helper")
class RetryTests(_WithHelper, unittest.IsolatedAsyncioTestCase):
    """A server that boots before its network is up used to try once, and then had no public
    address until its container was restarted."""

    async def asyncSetUp(self) -> None:
        self.make_helper()
        self.enabled = mock.AsyncMock(return_value=True)
        self.written: dict = {}
        config = {
            "tunnel_enabled": self.enabled, "tunnel_token": mock.AsyncMock(return_value="tskey-auth-x"),
            "tunnel_node": mock.AsyncMock(return_value="x"), "listen_url": lambda: "http://127.0.0.1:1",
            "save": mock.AsyncMock(), "public_base_url": mock.AsyncMock(return_value=URL),
        }
        for patcher in (
            mock.patch.dict(os.environ, {"OLISAR_FUNNEL": str(self.helper)}),
            mock.patch.multiple(tunnel_api.runtime_config, **config),
            mock.patch.object(tunnel_api.settings, "headless", False),
            mock.patch.object(tunnel_api.state, "write", self.written.update),
            mock.patch("olisar.runtime.paths.tailscale_state_dir", lambda: self.dir / "state"),
            mock.patch.object(server, "TUNNEL_RETRY_AFTER", (0.2,)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.funnel = FunnelManager()
        self.addAsyncCleanup(self.funnel.stop)
        self.app = SimpleNamespace(state=SimpleNamespace(tunnel=self.funnel))

    async def fail_once(self, reason: str) -> None:
        self.report(f"OLISAR_FUNNEL_ERROR={reason}")
        server.start_tunnel(self.app)
        await asyncio.wait_for(self.app.state.tunnel_start, 10)
        self.assertEqual(self.written["tunnel_error"], reason)

    async def test_it_comes_up_once_tailscale_can_be_reached(self) -> None:
        await self.fail_once("couldn't join your tailnet: context deadline exceeded")
        self.report()
        with contextlib.suppress(asyncio.TimeoutError):
            async with asyncio.timeout(5):
                while not self.written.get("public_url"):
                    await asyncio.sleep(0.02)
        self.assertEqual(self.written, {"public_url": URL, "tunnel_error": ""})
        self.assertTrue(self.funnel.running)

    async def test_it_isnt_brought_back_after_it_was_stopped(self) -> None:
        """A move stops it with remote access still on, to copy the device it runs."""
        await self.fail_once("no network")
        await self.funnel.stop()
        self.report()
        await asyncio.sleep(0.5)
        self.assertEqual(len(self.pids()), 1)

    async def test_it_isnt_brought_up_once_remote_access_is_off(self) -> None:
        await self.fail_once("no network")
        self.enabled.return_value = False
        await asyncio.sleep(0.5)
        self.assertEqual(len(self.pids()), 1)

    async def test_a_key_tailscale_rejected_isnt_tried_again(self) -> None:
        await self.fail_once("tsnet.Up: backend: invalid key: API key does not exist")
        await asyncio.sleep(0.5)
        self.assertEqual(len(self.pids()), 1)


_ENABLE = """\
import asyncio, os
from olisar.runtime import paths
paths.bootstrap_env()
from olisar import runtime_config
from olisar.config import settings
from olisar.db import engine
from olisar.runtime import profiles
from scripts.init_db import create_schema
async def main():
    engine.pin_database(str(profiles.db_path_for(profiles.default_id())))
    await create_schema()
    await runtime_config.save(tunnel_enabled=True, tunnel_token="tskey-auth-x", tunnel_node="x")
asyncio.run(main())
"""


@unittest.skipIf(sys.platform == "win32", "uses ps and a script as the helper")
class BootTests(_WithHelper, unittest.TestCase):
    """A whole backend, with a helper that reports only when told to."""

    def setUp(self) -> None:
        self.make_helper()
        self.data = self.dir / "data"
        self.data.mkdir()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(self.dir), "PYTHONPATH": str(REPO),
            "OLISAR_NO_DOTENV": "1", "OLISAR_DATA_DIR": str(self.data),
            "OLISAR_FUNNEL": str(self.helper), "OLISAR_REGISTRY_URL": "http://127.0.0.1:1",
        }

    def boot(self, **env: str) -> subprocess.Popen:
        self.log = self.dir / "log"
        with self.log.open("w") as out:
            proc = subprocess.Popen(
                [sys.executable, "-m", "olisar.runtime", "--port", str(self.port)],
                cwd=self.dir, env={**self.env, **env}, stdout=out, stderr=subprocess.STDOUT,
            )
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait()))
        return proc

    def get(self, path: str) -> dict | None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=2) as r:
                return json.loads(r.read())
        except OSError:
            return None

    def until(self, check, what: str, timeout: float = 60.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if found := check():
                return found
            time.sleep(0.05)
        self.fail(f"never saw {what}; log:\n{self.log.read_text()[-3000:]}")

    def published(self) -> dict:
        found = list(self.data.rglob("state.json"))
        return json.loads(found[0].read_text()) if found else {}

    def bot_tried(self) -> bool:
        return "bot idle, awaiting setup" in self.log.read_text()

    def enable(self) -> None:
        subprocess.run([sys.executable, "-c", _ENABLE], cwd=self.dir, env=self.env, check=True, timeout=60)

    def test_a_desktop_console_is_served_while_the_funnel_starts(self) -> None:
        self.enable()
        proc = self.boot()
        self.until(lambda: self.get("/api/health"), "the console")
        self.assertTrue(self.bot_tried())
        status = self.until(lambda: (s := self.get("/api/tunnel/status")) and s["starting"] and s, "a start")
        self.assertFalse(status["running"])
        self.report()
        self.until(lambda: self.get("/api/tunnel/status")["running"], "the funnel")
        # Its address is saved just after it's up.
        status = self.until(lambda: (s := self.get("/api/tunnel/status"))["public_url"] == URL and s, "its address")
        self.assertFalse(status["starting"])
        self.until(lambda: self.published().get("public_url") == URL, "the published address")
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(20), 0)
        self.assertFalse(_alive(self.pids()[0]))

    def test_a_desktop_quit_while_the_funnel_starts(self) -> None:
        self.enable()
        proc = self.boot()
        self.until(lambda: self.get("/api/health"), "the console")
        self.until(self.pids, "the helper")
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(20), 0)
        self.assertFalse(_alive(self.pids()[0]))

    def test_a_server_starts_its_bot_first_but_answers_only_with_an_outcome(self) -> None:
        proc = self.boot(OLISAR_HEADLESS="true", TAILSCALE_AUTH="tskey-auth-x")
        self.until(self.pids, "the helper")
        self.until(self.bot_tried, "the bot")
        time.sleep(1)
        self.assertIsNone(self.get("/api/health"), "healthy with no Funnel outcome published")
        self.report("OLISAR_FUNNEL_ERROR=key expired")
        self.until(lambda: self.get("/api/health"), "the console")
        self.assertEqual(self.published().get("tunnel_error"), "key expired")
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(20), 0)

    def test_a_server_publishes_its_address_before_it_answers(self) -> None:
        self.report()
        self.boot(OLISAR_HEADLESS="true", TAILSCALE_AUTH="tskey-auth-x")
        self.until(lambda: self.get("/api/health"), "the console")
        self.assertEqual(self.published().get("public_url"), URL)
        self.assertNotIn("tunnel_error", self.published())

    def test_a_server_told_to_stop_while_the_funnel_starts(self) -> None:
        proc = self.boot(OLISAR_HEADLESS="true", TAILSCALE_AUTH="tskey-auth-x")
        self.until(self.pids, "the helper")
        self.until(self.bot_tried, "the bot")
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(20), 0)
        self.assertFalse(_alive(self.pids()[0]))


if __name__ == "__main__":
    unittest.main()
