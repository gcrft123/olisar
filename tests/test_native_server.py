"""A bot on a Mac or a Windows PC that's its server, where there's no Docker.

Run:  uv run python -m unittest tests.test_native_server -v

What runs there is real: the supervisor script, ``--server-run`` and ``--server-tool``, over a
throwaway home folder, with a release whose backend is this checkout's server tool around a tiny
web server. ``MacTests`` drives it as the app does, through ``olisar.runtime.remote`` and an
in-process SSH server, with the commands that would change this Mac (sudo, launchctl) faked.
``WindowsTests`` has no Windows: it checks what's sent to one and what's made of its answers.
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import contextlib
import functools
import hashlib
import json
import os
import plistlib
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import asyncssh

from olisar import runtime_config
from olisar.db import engine
from olisar.runtime import native, remote, server_tool
from olisar.runtime.server_tool import Install
from tests import test_owned_server as owned
from tests import test_shared_server as shared

REPO = Path(__file__).resolve().parents[1]
SUPERVISOR = REPO / "olisar" / "runtime" / "supervise.sh"
PASSWORD = owned.PASSWORD
ENV = "DISCORD_TOKEN=t0k3n\nDISCORD_CLIENT_ID=111\nTAILSCALE_AUTH=tskey-auth-x\nOLISAR_FUNNEL_HOSTNAME=olisar\n"

# Stands in for olisar-backend: the real server tool, around a backend that starts at once.
# ``mode`` in the release decides how that behaves: ``slow`` isn't up until ``go`` is there.
FAKE_BACKEND = r"""
import asyncio, json, os, sys, types
from pathlib import Path
bundle, args = Path(sys.argv[1]).resolve(), sys.argv[2:]
sys.path.insert(0, os.environ.get("OLISAR_TEST_REPO") or @REPO@)
from olisar.runtime import server_tool
if args[0] == "--server-tool":
    sys.exit(server_tool.main(args[1:]))
mode = (bundle / "mode").read_text()
server = types.ModuleType("olisar.runtime.server")
server.SHUTDOWN_DEADLINE, server._exit_now = 20, lambda: os._exit(0)
async def run(host, port, *, sock, stop):
    if mode == "broken":
        sys.exit("it broke")
    while mode == "slow" and not (bundle / "go").exists() and not stop.is_set():
        await asyncio.sleep(0.05)
    seen = {k: os.environ.get(k) for k in ("DISCORD_TOKEN", "OLISAR_DATA_DIR", "OLISAR_HEADLESS", "OLISAR_FUNNEL", "DATABASE_PATH")}
    data = Path(os.environ["OLISAR_DATA_DIR"])
    data.mkdir(exist_ok=True)
    (data / "local-token").write_text("sesame")
    (data / "seen.json").write_text(json.dumps(seen))
    (data / "state.json").write_text(json.dumps({"public_url": "https://olisar.tail.ts.net", "bot_running": True}))
    async def answer(reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        body = b'{"running": true}' if "/api/bot/local" in head and "sesame" in head else b'{"vec": true}'
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s" % (len(body), body))
        await writer.drain(); writer.close()
    async with await asyncio.start_server(answer, sock=sock):
        while mode == "stuck" or not stop.is_set():
            await asyncio.sleep(0.05)
server.run = run
sys.modules["olisar.runtime.server"] = server
server_tool._bundle = lambda: bundle
import logging
from logging.handlers import RotatingFileHandler
server_tool.serve(args[1], lambda f: logging.basicConfig(level=20, handlers=[RotatingFileHandler(f)]))
""".replace("@REPO@", repr(str(REPO)))


def make_release(where: Path, mode: str = "fine") -> None:
    (where / "backend").mkdir(parents=True)
    (where / "mode").write_text(mode)
    (where / "backend" / "fake.py").write_text(FAKE_BACKEND)
    (where / "olisar-funnel").write_text("")
    exe = where / "backend" / "olisar-backend"
    exe.write_text(f'#!/bin/sh\nhere="$(dirname "$0")"\nexec "{sys.executable}" "$here/fake.py" "$here/.." "$@"\n')
    exe.chmod(0o755)


def make_db(path: Path, *docs: str) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE kb_source (id INTEGER PRIMARY KEY, type TEXT, uri TEXT)")
    con.executemany("INSERT INTO kb_source (type, uri) VALUES ('doc', ?)", [(d,) for d in docs])
    con.commit()
    con.close()


def docs_of(path: Path) -> list[str]:
    con = sqlite3.connect(path)
    try:
        return [u for (u,) in con.execute("SELECT uri FROM kb_source ORDER BY id")]
    finally:
        con.close()


def wait_for(what, timeout: float = 15) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.1)
    return False


@unittest.skipIf(os.name == "nt", "the supervisor here is the Mac's")
class ServerToolTests(unittest.TestCase):
    """The tool and the supervisor, with the supervisor's waits cut from seconds to instants."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "José's home"  # what a home folder can be called
        (self.home / ".olisar-server").mkdir(parents=True)
        script = SUPERVISOR.read_text().replace("-lt 10 ]", "-lt 1 ]").replace("pause 2", "pause 0.2")
        self.script = self.home / ".olisar-server" / "supervise.sh"
        self.script.write_text(script)
        self.bot = self.install("olisar", v1="fine")
        self.supervisor = None
        self.supervise()
        self.addCleanup(self.end)
        for name, value in (("HEALTH_TIMEOUT", 20), ("UP_TIMEOUT", 6), ("STOP_TIMEOUT", 3)):
            patcher = mock.patch.object(server_tool, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def supervise(self) -> None:
        self.supervisor = subprocess.Popen(
            ["/bin/bash", str(self.script)], start_new_session=True, stdin=subprocess.DEVNULL,
            env={"HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
        )

    def end(self) -> None:
        if self.supervisor and self.supervisor.poll() is None:
            self.supervisor.terminate()
            try:
                self.supervisor.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(self.supervisor.pid, signal.SIGKILL)
                self.supervisor.wait()

    def install(self, name: str, **releases: str) -> Install:
        path = self.home / name
        path.mkdir()
        (path / ".env").write_text(ENV)
        for tag, mode in releases.items():
            make_release(path / "app" / tag, mode)
        return Install(path)

    def tool(self, bot: Install, tag: str, *args: str) -> dict:
        """Through the command line, as over SSH."""
        exe = bot.dir / "app" / tag / "backend" / "olisar-backend"
        out = subprocess.run([str(exe), "--server-tool", args[0], str(bot.dir), *args[1:]], capture_output=True, text=True, timeout=60)
        self.assertTrue(out.stdout.startswith(server_tool.MARK), out)
        return json.loads(out.stdout.removeprefix(server_tool.MARK))

    def updating(self, tag: str, mode: str) -> subprocess.Popen:
        """An update to a new release ``tag`` by a tool of its own, as the app starts one, once
        it has moved the bot and is waiting for it."""
        make_release(self.bot.dir / "app" / tag, mode)
        exe = self.bot.dir / "app" / tag / "backend" / "olisar-backend"
        tool = subprocess.Popen(
            [str(exe), "--server-tool", "apply", str(self.bot.dir), "--tag", tag],
            start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self.cut_off, tool)
        self.assertTrue(wait_for(lambda: self.bot.config()["tag"] == tag))
        return tool

    @staticmethod
    def cut_off(tool: subprocess.Popen) -> None:
        """Ended where it stands, as the computer losing power ends it."""
        with contextlib.suppress(OSError):
            os.killpg(tool.pid, signal.SIGKILL)
        tool.wait()

    def test_a_first_deploy_then_stop_start_and_restart(self) -> None:
        got = self.bot.apply("v1", start=True)
        self.assertEqual((got["ok"], got["status"], got["updated"]), (True, "updated", True), got)
        self.assertEqual(json.loads((self.bot.dir / "last-update.json").read_text())["tag"], "v1")
        seen = json.loads((self.bot.data / "seen.json").read_text())
        self.assertEqual(seen, {
            "DISCORD_TOKEN": "t0k3n", "OLISAR_DATA_DIR": str(self.bot.data), "OLISAR_HEADLESS": "1",
            "OLISAR_FUNNEL": str(self.bot.dir / "app" / "v1" / "olisar-funnel"), "DATABASE_PATH": str(self.bot.data / "olisar.db"),
        })
        got = self.tool(self.bot, "v1", "status")
        self.assertEqual((got["state"], got["health"], got["version"]), ("running", "healthy", "v1"), got)
        self.assertRegex(got["started_at"], r"^\d{4}-\d\d-\d\dT[\d:]{8}\.\d{3}Z$")
        self.assertEqual(self.tool(self.bot, "v1", "bot-on"), {"ok": True, "running": True})

        first = self.bot.run_info()
        (self.bot.dir / ".env").write_text(ENV.replace("t0k3n", "new"))
        self.assertTrue(self.tool(self.bot, "v1", "power", "restart")["ok"])
        self.assertNotEqual(self.bot.run_info()["pid"], first["pid"])
        self.assertTrue(wait_for(lambda: json.loads((self.bot.data / "seen.json").read_text())["DISCORD_TOKEN"] == "new"))

        self.assertTrue(self.tool(self.bot, "v1", "power", "stop")["ok"])
        self.assertFalse(self.bot.running())
        time.sleep(1)
        self.assertFalse(self.bot.running(), "a stopped bot was started again")
        self.assertEqual(self.bot.status()["state"], "exited")
        self.assertIn("not running", self.bot.bot_on()["error"])
        self.assertTrue(self.tool(self.bot, "v1", "power", "up")["ok"])
        self.assertTrue(self.bot.running())

    def test_a_crash_is_started_again_and_a_second_copy_never_runs(self) -> None:
        self.bot.apply("v1", start=True)
        pid = self.bot.run_info()["pid"]
        exe = self.bot.dir / "app" / "v1" / "backend" / "olisar-backend"
        twin = subprocess.run([str(exe), "--server-run", str(self.bot.dir)], capture_output=True, text=True, timeout=30)
        self.assertIn("already running", twin.stdout)
        self.assertEqual(self.bot.run_info()["pid"], pid)
        os.kill(pid, signal.SIGKILL)
        self.assertTrue(wait_for(lambda: self.bot.running() and self.bot.run_info()["pid"] != pid))

    def test_an_update_keeps_the_release_before_it(self) -> None:
        self.bot.apply("v1", start=True)
        for tag in ("v1.1", "v1.2"):
            make_release(self.bot.dir / "app" / tag)
            (self.bot.data / "updating.json").write_text("{}")
            got = self.bot.apply(tag)
            self.assertEqual((got["ok"], got["status"], got["updated"]), (True, "updated", True), got)
            self.assertFalse((self.bot.data / "updating.json").exists())
        self.assertEqual(self.bot.run_info()["tag"], "v1.2")
        self.assertEqual({p.name for p in (self.bot.dir / "app").iterdir()}, {"v1.1", "v1.2"})
        cfg = self.bot.config()
        self.assertEqual((cfg["tag"], cfg["previous"], cfg["port"]), ("v1.2", "v1.1", 8790))

        got = self.bot.apply("v1.1")  # never backwards
        self.assertEqual((got["ok"], got["status"], got["updated"]), (True, "server-ahead", False), got)
        run = self.bot.run_info()
        self.assertEqual(self.bot.apply("v1.2")["status"], "up-to-date")
        self.assertEqual(self.bot.run_info(), run)
        self.assertEqual(self.bot.apply("v1.2", start=True)["status"], "up-to-date")  # a redeploy
        self.assertNotEqual(self.bot.run_info()["pid"], run["pid"])

    def test_a_release_that_wont_start_is_rolled_back(self) -> None:
        self.bot.apply("v1", start=True)
        make_release(self.bot.dir / "app" / "v2", "broken")
        began = time.monotonic()
        got = self.bot.apply("v2")
        self.assertEqual((got["ok"], got["status"], got["rolled_back"]), (False, "rolled-back", True), got)
        self.assertLess(time.monotonic() - began, 18, "three crashes are enough to tell")
        self.assertIn("it broke", got["log"])
        self.assertEqual((self.bot.run_info()["tag"], self.bot.config()["tag"], self.bot.status()["health"]), ("v1", "v1", "healthy"))
        self.assertEqual([p.name for p in (self.bot.dir / "app").iterdir()], ["v1"])

        # As the app runs it, from the release being tried: Windows can't delete that one whole.
        v2 = self.bot.dir / "app" / "v2"
        make_release(v2, "broken")
        with mock.patch.object(server_tool, "_bundle", return_value=v2):
            self.assertEqual(self.bot.apply("v2")["status"], "rolled-back")
        self.assertTrue((v2 / "backend" / "olisar-backend").exists())

    def test_why_it_crashed_is_told_during_the_next_try(self) -> None:
        make_release(self.bot.dir / "app" / "v2", "broken")
        self.bot.save(tag="v2")
        console, before = self.bot.logs / "console.log", self.bot.logs / "console-before.log"
        self.assertTrue(wait_for(lambda: before.exists() and "it broke" in before.read_text()))
        self.end()
        crash = before.read_text()
        for mid_try in ("", crash[:4], crash):
            console.write_text(mid_try)
            for log in (self.bot.status()["logs"], self.bot.read_logs("bot", 50)["logs"]):
                self.assertEqual(log.count("it broke"), 1, log)
        self.bot.off.touch()  # stopped partway through a try
        console.write_text(crash[:4])
        self.assertIn("it broke", self.bot.status()["logs"])
        before.write_text("a run that went well, and printed more than the crash after it\n")
        console.write_text(crash)
        self.assertIn("it broke", self.bot.status()["logs"])

    def test_a_bot_stopped_during_an_update_stays_stopped(self) -> None:
        """A move that failed stops the bot it had started, whatever the server is still doing."""
        self.bot.apply("v1", start=True)
        for step, tag, status in (("the new release", "v2", "stopped"), ("going back", "v3", "rolled-back")):
            with self.subTest(step), concurrent.futures.ThreadPoolExecutor() as pool:
                self.bot.power("up")
                make_release(self.bot.dir / "app" / tag, "broken")
                update = pool.submit(self.bot.apply, tag)
                self.assertTrue(wait_for(lambda tag=tag: self.bot.config()["tag"] == tag))
                if step == "going back":
                    self.assertTrue(wait_for(lambda: self.bot.config()["tag"] == "v1", 20))
                Install(self.bot.dir).stop()
                self.assertEqual(update.result(30)["status"], status)
                time.sleep(1.5)
                self.assertFalse(self.bot.running())
                self.bot.save(tag="v1", previous="")

    def test_an_update_that_was_cut_off_is_finished_by_the_next(self) -> None:
        """Nothing was left to go back from a release that didn't start: the server said it was
        on that release already, so no later update did anything."""
        self.bot.apply("v1", start=True)
        (self.bot.data / "updating.json").write_text("{}")
        self.cut_off(self.updating("v2", "broken"))
        self.assertEqual(self.bot.status()["applying"], "v2")
        got = self.bot.apply("v2")
        self.assertEqual((got["ok"], got["status"], got["rolled_back"]), (False, "rolled-back", True), got)
        self.assertIn("it broke", got["log"])
        status = self.bot.status()
        self.assertEqual((self.bot.config()["tag"], status["version"], status["health"], status["applying"]), ("v1", "v1", "healthy", ""))
        self.assertFalse((self.bot.data / "updating.json").exists())
        # The release is left whole, as it is after an update that went back by itself (its
        # tool ran from it), and can be tried again.
        (self.bot.dir / "app" / "v2" / "mode").write_text("fine")
        self.assertEqual(self.bot.apply("v2")["status"], "updated")

    def test_only_one_update_waits_at_a_time(self) -> None:
        """A second one would start the bot again, and the first would take that for a release
        that doesn't start. A bot that's coming up isn't started again to finish an update either."""
        self.bot.apply("v1", start=True)
        tool = self.updating("v2", "slow")
        self.assertTrue(wait_for(lambda: self.bot.running() and self.bot.run_info()["tag"] == "v2"))
        run = self.bot.run_info()
        self.assertEqual(self.bot.status()["applying"], "", "it's still being finished")
        for start in (False, True):
            self.assertEqual(self.bot.apply("v2", start=start), {"ok": False, "error": server_tool.BUSY})
        self.cut_off(tool)
        self.assertEqual(self.bot.status()["applying"], "v2")
        with concurrent.futures.ThreadPoolExecutor() as pool:
            finishing = pool.submit(self.bot.apply, "v2")
            time.sleep(2)
            self.assertFalse(finishing.done())
            self.assertEqual(Install(self.bot.dir).apply("v2"), {"ok": False, "error": server_tool.BUSY})
            (self.bot.dir / "app" / "v2" / "go").touch()
            got = finishing.result(30)
        self.assertEqual((got["ok"], got["status"], got["updated"]), (True, "updated", True), got)
        self.assertEqual(self.bot.run_info(), run)
        self.assertEqual(self.bot.status()["applying"], "")
        self.assertEqual({p.name for p in (self.bot.dir / "app").iterdir()}, {"v1", "v2"})

    def test_a_release_that_started_is_never_taken_back(self) -> None:
        """The bot says so itself once it's healthy, with nobody left waiting for it. Whatever
        stops it later is not the update's doing, and the release before may be weeks old."""
        self.bot.apply("v1", start=True)
        self.cut_off(self.updating("v2", "fine"))
        self.assertTrue(wait_for(lambda: self.bot.status()["health"] == "healthy"))
        self.assertTrue(wait_for(lambda: not (self.bot.dir / "applying.json").exists()))
        run = self.bot.run_info()
        self.assertEqual((self.bot.status()["applying"], self.bot.apply("v2")["status"]), ("", "up-to-date"))
        self.assertEqual(self.bot.run_info(), run)
        (self.bot.dir / "app" / "v2" / "mode").write_text("broken")
        os.kill(run["pid"], signal.SIGKILL)
        got = self.bot.apply("v2", start=True)
        self.assertEqual((got["status"], got["rolled_back"], self.bot.config()["tag"]), ("unhealthy", False, "v2"), got)
        self.assertEqual((self.bot.apply("v2")["status"], self.bot.config()["tag"]), ("up-to-date", "v2"))

    def test_a_cut_off_update_leaves_a_stopped_bot_and_a_dead_service_alone(self) -> None:
        self.bot.apply("v1", start=True)
        self.cut_off(self.updating("v2", "broken"))
        self.assertTrue(wait_for(lambda: self.bot.run_info()["tag"] == "v2"))
        self.end()  # with the service down nothing starts, so nothing more is learned about v2
        got = self.bot.apply("v2")
        self.assertEqual((got["ok"], got["reason"], self.bot.config()["tag"]), (False, server_tool.SERVICE_DOWN, "v2"), got)
        self.assertEqual(self.bot.status()["applying"], "v2")
        self.supervise()
        self.bot.stop()
        got = self.bot.apply("v2")
        self.assertEqual((got["status"], self.bot.config()["tag"], self.bot.status()["applying"]), ("stopped", "v2", ""), got)
        self.assertFalse(self.bot.running())

    def test_a_first_release_that_wont_start_has_nothing_to_go_back_to(self) -> None:
        make_release(self.bot.dir / "app" / "v2", "broken")
        got = self.bot.apply("v2", start=True)
        self.assertEqual((got["ok"], got["status"], got["rolled_back"]), (False, "unhealthy", False), got)

    def test_a_stopped_bot_is_moved_but_not_started(self) -> None:
        self.bot.apply("v1", start=True)
        self.bot.stop()
        make_release(self.bot.dir / "app" / "v2")
        got = self.bot.apply("v2")
        self.assertEqual((got["ok"], got["status"], got["updated"]), (True, "staged", True), got)
        self.assertFalse(self.bot.running())
        self.assertTrue(self.bot.power("up")["ok"])
        # It counts as running just before it writes what it's running.
        self.assertTrue(wait_for(lambda: self.bot.run_info()["tag"] == "v2"), self.bot.run_info())

    def test_without_the_supervisor_it_says_so(self) -> None:
        self.bot.apply("v1", start=True)
        pid = self.bot.run_info()["pid"]
        self.end()
        with self.assertRaises(ProcessLookupError):  # it takes its bots with it
            os.kill(pid, 0)
        time.sleep(0.1)
        self.assertIn("service isn't running", self.bot.power("up")["error"])
        got = self.bot.apply("v1", start=True)
        self.assertEqual((got["ok"], got["reason"]), (False, server_tool.SERVICE_DOWN))
        self.supervise()
        self.assertTrue(self.bot.power("up")["ok"])

    def test_a_bot_that_wont_exit_is_killed(self) -> None:
        make_release(self.bot.dir / "app" / "v3", "stuck")
        self.assertTrue(self.bot.apply("v3", start=True)["ok"])
        self.bot.stop()
        self.assertFalse(self.bot.running())

    def test_two_bots_side_by_side_and_a_port_someone_took(self) -> None:
        other = self.install("olisar-kim", v1="fine")
        (self.home / "olisar-notes").mkdir()  # not one: it has no server.json
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            self.bot.save(tag="", port=port)
            self.assertTrue(self.bot.apply("v1", start=True)["ok"])
            self.assertTrue(other.apply("v1", start=True)["ok"])
            self.assertNotIn(port, (self.bot.run_info()["port"], other.run_info()["port"]))
            self.assertNotEqual(self.bot.run_info()["port"], other.run_info()["port"])
            other.stop()
            self.assertTrue(self.bot.running())
            shutil.rmtree(self.bot.dir / "app")  # someone deletes it, server.json and all
            (self.bot.dir / "server.json").unlink()
            self.assertTrue(wait_for(lambda: not self.bot.running()))

    def test_an_import_replaces_the_data(self) -> None:
        self.bot.apply("v1", start=True)
        (self.bot.data / "kb_uploads").mkdir()
        (self.bot.data / "kb_uploads" / "old.pdf").write_text("old")
        (self.bot.data / "olisar.db-wal").write_text("stale")
        self.assertFalse(self.bot.import_data()["ok"])  # nothing was uploaded
        self.assertTrue(self.bot.running())
        new = self.bot.dir / "import"
        (new / "kb_uploads").mkdir(parents=True)
        (new / "kb_uploads" / "a b.pdf").write_text("new")
        make_db(new / "olisar.db", "/var/lib/olisar/kb_uploads/a b.pdf", r"C:\Users\Olí\olisar\data\kb_uploads\c.pdf")
        self.bot.stop()
        self.assertTrue(self.tool(self.bot, "v1", "import")["ok"])
        kb = self.bot.data / "kb_uploads"
        self.assertEqual(docs_of(self.bot.data / "olisar.db"), [f"{kb}/a b.pdf", f"{kb}/c.pdf"])
        self.assertEqual([p.name for p in kb.iterdir()], ["a b.pdf"])
        self.assertFalse(new.exists() or (self.bot.data / "olisar.db-wal").exists())
        self.assertFalse(self.bot.running(), "only the app, once it has the answer, starts it")

    def test_logs_leave_out_the_sign_in_link(self) -> None:
        self.bot.logs.mkdir()
        (self.bot.logs / "olisar.log").write_text("one\nolisar.tunnel: up\nhttp://127.0.0.1:1/auth/local?token=abc\nlast\n")
        self.assertEqual(self.bot.read_logs("bot", 2)["logs"], "olisar.tunnel: up\nlast")
        self.assertEqual(self.bot.read_logs("funnel", 9)["logs"], "olisar.tunnel: up")


@unittest.skipIf(os.name == "nt", "it runs the real backend from a shell script")
class RealBackendTests(unittest.TestCase):
    def test_server_run_serves_and_stops_when_told(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bot = Install(Path(tmp) / "olisar")
            bot.dir.mkdir()
            (bot.dir / ".env").write_text("DISCORD_CLIENT_ID=1\n")
            with socket.socket() as free:  # not the usual one, which other tests' bots take too
                free.bind(("127.0.0.1", 0))
                bot.save(tag="v1", port=free.getsockname()[1])
            env = {k: v for k, v in os.environ.items() if not k.startswith(("OLISAR_", "DISCORD_", "TAILSCALE_"))}
            proc = subprocess.Popen(
                [sys.executable, "-m", "olisar.runtime", "--server-run", str(bot.dir)], cwd=REPO, env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            try:
                # It publishes its state just after it starts to answer.
                up = wait_for(lambda: bot.running() and bot.answers() and bot.status()["published"], 90)
                self.assertTrue(up, bot.status()["logs"])
                got = bot.status()
                self.assertEqual((got["health"], got["published"]["headless"]), ("healthy", True))
                self.assertIn("listening on http://127.0.0.1:", got["logs"])
                self.assertNotIn("token=", got["logs"])
                with mock.patch.dict(os.environ):
                    self.assertEqual(bot.bot_on(), {"ok": True, "running": False})  # it has no Discord token
                bot.off.touch()
                self.assertEqual(proc.wait(30), 0, proc.stdout.read())
                self.assertFalse(bot.running())
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.communicate()


# ── through the app ──────────────────────────────────────────────────────────────

_MAC_STUBS = {
    "uname": '#!/bin/sh\n[ "$1" = -m ] && echo arm64 || echo Darwin\n',
    "sw_vers": "#!/bin/sh\necho 15.6.1\n",
    "sysctl": "#!/bin/sh\necho 1\n",
    "id": '#!/bin/sh\ncase "$1" in -un) echo sam ;; -Gn) cat "$GROUPS_FILE" ;; *) echo 501 ;; esac\n',
    "fdesetup": "#!/bin/sh\necho 'FileVault is On.'\n",
    "pmset": "#!/bin/sh\necho \"Now drawing from 'AC Power'\"; echo ' -InternalBattery-0 (id=1) 100%; charged'\n",
    "df": "#!/bin/sh\necho 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
          "echo 'map auto home 99999999 1 40000000 1% /System/Volumes/Data'\n",
    "sudo": owned.SUDO_STUB.replace("[sudo] password for sam: ", "Password:"),
    "chown": "#!/bin/sh\n[ \"$1\" = root:wheel ]\n",
    # Being the system: bootstrap starts what the plist names, and print finds it running.
    "launchctl": """#!/bin/bash
echo "$*" >> "$LAUNCHD/calls"
case "$1" in
  print) [ -f "$LAUNCHD/pid" ] ;;
  enable) [ -n "$AS_ROOT" ] ;;
  bootout) [ -f "$LAUNCHD/pid" ] && kill "$(cat "$LAUNCHD/pid")" && rm "$LAUNCHD/pid" ;;
  bootstrap)
    [ -n "$AS_ROOT" ] && [ -f "$3" ] || exit 1
    env -i HOME="$HOME" PATH="$PATH" nohup /bin/bash "$HOME/.olisar-server/supervise.sh" </dev/null >/dev/null 2>&1 &
    echo $! > "$LAUNCHD/pid" ;;
esac
""",
}


class _Files(asyncssh.SFTPServer):
    """SFTP that starts in the home folder, which this process's own directory isn't."""

    def __init__(self, chan, *, home: Path) -> None:
        super().__init__(chan)
        self.home = os.fsencode(home)

    def map_path(self, path: bytes) -> bytes:
        return os.path.join(self.home, path)

    def realpath(self, path: bytes) -> bytes:
        return os.path.realpath(self.map_path(path))


class _AppTests(unittest.IsolatedAsyncioTestCase):
    """The app on this side, an SSH server over a throwaway home folder on the other."""

    VERSION: dict = {}

    async def asyncSetUp(self) -> None:
        from tests.schema import create_schema

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.asks, self.takes_keys, self.connections = "password", True, 0  # as owned._Machine reads them
        self.group = self.root / "nobody"
        self.commands: list[str] = []
        self.passwords: list[str] = []
        self.server = await asyncssh.create_server(
            lambda: owned._Machine(self), "127.0.0.1", 0, server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")],
            process_factory=self.on_command, **self.VERSION,
            sftp_factory=functools.partial(_Files, home=self.home),
        )
        self.port = self.server.sockets[0].getsockname()[1]
        self.release = "v9.9"

        async def newest_release(chan=None):
            return {"tag": self.release, "url": "", "published_at": None}

        for patcher in (
            mock.patch.object(remote.updates, "newest_release", newest_release),
            mock.patch.object(remote.updates, "release_asset", self.release_asset),
            mock.patch.object(remote, "spawn_autoupdate", lambda: None),
            mock.patch.dict(os.environ), mock.patch.dict(remote._vm_tokens, clear=True), mock.patch.dict(remote._kernels, clear=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("SSH_AUTH_SOCK", None)
        os.environ["OLISAR_PROFILE_ID"] = "sam"
        engine.pin_database(str(self.root / "olisar.db"))
        runtime_config.invalidate()
        await create_schema()
        self.pub = await remote.public_key()

    async def asyncTearDown(self) -> None:
        self.server.close()
        with contextlib.suppress(Exception):
            await self.server.wait_closed()
        for path in list(engine._engines):
            await engine.reset_engine(path)
        engine.pin_database(None)
        runtime_config.invalidate()
        sent = "\n".join(self.commands)
        for secret in (PASSWORD, "t0k3n", "tskey-auth"):
            self.assertNotIn(secret, sent, "a secret is in a command")

    async def on_command(self, process) -> None:
        raise NotImplementedError

    async def release_asset(self, tag: str, name: str) -> dict | None:
        raise NotImplementedError

    async def check(self, password: str = "") -> dict:
        return await remote.check("127.0.0.1", "sam", port=self.port, password=password)

    async def deploy(self, password: str = "", env: str = ENV) -> dict:
        return await remote.deploy("127.0.0.1", "sam", env, port=self.port, password=password)

    def authorize(self) -> None:
        keys = self.home / ".ssh" / "authorized_keys"
        keys.parent.mkdir(exist_ok=True)
        keys.write_text(self.pub + "\n")


@unittest.skipUnless(sys.platform == "darwin", "it runs a Mac's own shell and tools")
class MacTests(_AppTests):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        stubs, self.launchd, self.daemons = self.root / "bin", self.root / "launchd", self.root / "daemons"
        for path in (stubs, self.launchd, self.daemons):
            path.mkdir()
        for name, body in _MAC_STUBS.items():
            (stubs / name).write_text(body)
            (stubs / name).chmod(0o755)
        (self.root / "password").write_text(PASSWORD + "\n")
        self.groups = self.root / "groups"
        self.groups.write_text("staff admin\n")
        self.env = {
            "HOME": str(self.home), "PATH": f"{stubs}:/usr/bin:/bin:/usr/sbin:/sbin", "GROUPS_FILE": str(self.groups),
            "PASSWORD_FILE": str(self.root / "password"), "PS_LOG": str(self.root / "ps.log"), "LAUNCHD": str(self.launchd),
        }
        patcher = mock.patch.object(native._Mac, "DAEMONS", str(self.daemons))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.downloads: list[str] = []
        self.modes: dict[str, str] = {}
        self.bad_hash = False

    async def asyncTearDown(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            os.kill(int((self.launchd / "pid").read_text()), signal.SIGTERM)
        self.assertTrue(await asyncio.to_thread(wait_for, lambda: not any(
            Install(p).running() for p in self.home.glob("olisar*"))))
        self.assertNotIn(PASSWORD, (self.root / "ps.log").read_text() if (self.root / "ps.log").exists() else "")
        await super().asyncTearDown()

    async def on_command(self, process) -> None:
        self.commands.append(process.command or "")
        await shared._run_command(process, home=self.home, env=self.env)

    async def release_asset(self, tag: str, name: str) -> dict | None:
        if tag == "v0.1":
            return None
        self.downloads.append(name)
        build = self.root / f"build-{tag}"
        if not build.exists():
            make_release(build, self.modes.get(tag, "fine"))
        bundle = self.root / f"{tag}.tar.gz"
        with tarfile.open(bundle, "w:gz") as tar:
            for part in build.iterdir():
                tar.add(part, part.name)
        sha = "0" * 64 if self.bad_hash else hashlib.sha256(bundle.read_bytes()).hexdigest()
        return {"url": bundle.as_uri(), "sha256": sha}

    async def test_check_says_what_it_would_add_and_adds_nothing(self) -> None:
        got = await self.check()
        self.assertEqual((got["stage"], got["platform"], got["machine"]), ("auth", "", None))
        self.assertIn("authorized_keys", got["fix"])
        self.authorize()
        got = await self.check()
        self.assertEqual((got["ok"], got["stage"], got["needs_password"]), (False, "access", True), got)
        self.assertEqual(got["machine"], {"platform": "macos", "os": "macOS 15.6.1", "arch": "arm64", "docker": "", "free_gb": 40})
        self.assertEqual((got["platform"], got["will"]), ("macos", ["start_at_boot", "keep_awake"]))
        self.assertIn("didn't accept that password", (await self.check("not it"))["error"])
        got = await self.check(PASSWORD)
        self.assertEqual((got["ok"], got["bots"], len(got["notes"])), (True, 0, 2), got)
        self.groups.write_text("staff\n")
        got = await self.check()
        self.assertEqual((got["stage"], got["needs_password"]), ("access", False), got)
        self.assertIn("isn't an administrator", got["error"])
        self.assertEqual([p.name for p in self.home.iterdir()], [".ssh"])
        self.assertEqual(list(self.daemons.iterdir()), [])

    async def test_the_commands_for_doing_it_by_hand_work(self) -> None:
        self.authorize()
        fix = (await self.check())["fix"]
        self.assertNotIn("\n", fix)
        (self.home / ".olisar-server").mkdir()
        shutil.copy(SUPERVISOR, self.home / ".olisar-server")
        sudo = "#!/bin/sh\nAS_ROOT=1 exec \"$@\"\n"
        (self.root / "bin" / "sudo").write_text(sudo)
        subprocess.run(["/bin/zsh", "-c", fix], env=self.env, check=True)
        plist, = self.daemons.iterdir()
        self.assertEqual(plistlib.loads(plist.read_bytes()), native._plist(native.Facts(user="sam", home=str(self.home))))
        got = await self.check()
        self.assertEqual((got["ok"], got["will"]), (True, []), got)

    async def test_a_bots_whole_life(self) -> None:
        got = await self.deploy(PASSWORD)
        self.assertTrue(got["ok"], got)
        self.assertEqual((got["platform"], got["app_dir"], got["console_error"], len(got["notes"])), ("macos", "olisar", "", 2))
        self.assertEqual(self.downloads, ["olisar-server-macos-arm64.tar.gz"])
        plist = plistlib.loads((self.daemons / "com.olisar.server.sam.plist").read_bytes())
        self.assertEqual((plist["UserName"], plist["ProgramArguments"][1]), ("sam", f"{self.home}/.olisar-server/supervise.sh"))
        bot = self.home / "olisar"
        self.assertEqual([oct(p.stat().st_mode & 0o777) for p in (bot, bot / ".env")], ["0o700", "0o600"])

        self.asks = ""  # from here on the key is all there is
        status = await remote.status()
        self.assertEqual(
            (status["running"], status["health"], status["version"], status["url"], status["bot_running"]),
            (True, "healthy", "v9.9", "https://olisar.tail.ts.net", True), status,
        )
        got = await self.check()
        self.assertEqual((got["ok"], got["will"], got["bots"]), (True, [], 1), got)
        self.assertEqual(await remote.turn_bot_on(), {"ok": True, "running": True})
        self.assertTrue((await remote.logs())["ok"])
        self.assertIn("tskey-auth-x", await remote.read_env(remote.Target("127.0.0.1", "sam", self.port)))
        share = await remote.share_info()
        self.assertEqual((share["ok"], share["platform"]), (True, "macos"))
        other = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()
        self.assertTrue((await remote.authorize_key(other))["ok"])
        self.assertIn(other, (self.home / ".ssh" / "authorized_keys").read_text())

        # The environment is read by a new run, and renaming asks for one.
        run = Install(bot).run_info()
        got = await remote.set_tunnel_node("den")
        self.assertTrue(got["ok"], got)
        self.assertNotEqual(Install(bot).run_info()["pid"], run["pid"])
        self.assertIn("OLISAR_FUNNEL_HOSTNAME=den\n", (bot / ".env").read_text())

        # A newer app brings a newer release, and one that doesn't start is undone.
        cfg = await remote._load()
        self.release = "v10.0"
        with mock.patch.object(remote, "current_version", lambda: "10.0"):
            got = await remote.autoupdate()
        self.assertEqual((got["ok"], got["status"], got["version"]), (True, "updated", "v10.0"), got)
        self.assertEqual((await remote.last_update())["tag"], "v10.0")
        self.assertEqual({p.name for p in (bot / "app").iterdir()}, {"v9.9", "v10.0"})
        self.release, self.bad_hash = "v10.1", True
        with mock.patch.object(remote, "current_version", lambda: "10.1"):
            got = await remote.autoupdate()
        self.assertEqual((got["ok"], got["status"], got["version"]), (False, "pull-failed", "v10.0"), got)
        self.assertIn("damaged", got["error"])
        self.assertFalse((bot / "data" / "updating.json").exists())
        self.assertEqual({p.name for p in (bot / "app").iterdir()}, {"v9.9", "v10.0"})

        # Out and back in, as a move does.
        server = remote.server_of(cfg)
        make_db(bot / "data" / "olisar.db", f"{bot}/data/kb_uploads/a.pdf")
        (bot / "data" / "kb_uploads").mkdir()
        (bot / "data" / "kb_uploads" / "a.pdf").write_text("a")
        out = self.root / "staging"
        await remote.export_data(server, out)
        self.assertFalse((await remote.status())["running"])
        self.assertEqual((out / "kb_uploads" / "a.pdf").read_text(), "a")
        server_tool.finalize_db(str(out / "olisar.db"), remote.VM_KB)
        await remote.import_data(server, out)
        self.assertEqual(docs_of(bot / "data" / "olisar.db"), [f"{bot}/data/kb_uploads/a.pdf"])
        self.assertTrue((await remote.status())["running"])
        await remote.stop_install(server, "olisar")
        await remote.stop_install(server, "olisar-none")  # nothing there
        self.assertFalse((await remote.status())["running"])
        self.assertTrue((await remote.power("up"))["ok"])
        got = await remote.connect("127.0.0.1", "sam", port=self.port)
        self.assertEqual((got["ok"], got["platform"], got["app_dir"]), (True, "macos", "olisar"), got)
        self.assertNotIn("sudo", "\n".join(self.commands[-20:]))

    async def test_an_update_that_was_cut_off_is_finished_at_the_next_launch(self) -> None:
        self.assertTrue((await self.deploy(PASSWORD))["ok"])
        bot = Install(self.home / "olisar")
        make_release(bot.dir / "app" / "v10.0", "broken")
        tool = subprocess.Popen(
            [str(bot.dir / "app" / "v10.0" / "backend" / "olisar-backend"), "--server-tool", "apply", str(bot.dir), "--tag", "v10.0"],
            start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(tool.wait)
        self.assertTrue(await asyncio.to_thread(wait_for, lambda: bot.config()["tag"] == "v10.0"))
        os.killpg(tool.pid, signal.SIGKILL)  # the Mac lost power while the update waited for the bot
        # Once the new release has run, the server says it's on it, and nothing else asks for an update.
        self.assertTrue(await asyncio.to_thread(wait_for, lambda: bot.run_info().get("tag") == "v10.0", 30))
        self.release = "v10.0"
        scripts = mock.patch.object(native.MACOS, "tool_script", wraps=native.MACOS.tool_script)
        with mock.patch.object(remote, "current_version", lambda: "10.0"), scripts as script:
            self.assertEqual((await remote.status())["applying"], "v10.0")
            got = await remote.autoupdate()
            self.assertEqual(
                (got["reason"], got["status"], got["rolled_back"], got["version"], got["health"]),
                ("unfinished", "rolled-back", True, "v9.9", "healthy"), got,
            )
            # By the release before: the new one may not be able to run even this much.
            self.assertIn(mock.call("olisar", "v9.9", ["apply", "--tag", "v10.0"]), script.call_args_list)
            self.assertEqual((await remote.status())["applying"], "")
            self.assertEqual(await remote.autoupdate(), {"skipped": "up-to-date", "version": "v9.9"})

    async def test_a_deploy_that_fails_says_so_in_a_sentence(self) -> None:
        self.authorize()
        self.release = "v0.1"
        got = await self.deploy(PASSWORD)
        self.assertEqual((got["ok"], got["error"]), (False, "Olisar 0.1.0 doesn't have a version for macOS servers yet."), got)
        self.release, self.modes["v9.8"] = "v9.8", "broken"
        got = await self.deploy()
        self.assertEqual((got["ok"], got["platform"]), (False, "macos"), got)
        self.assertEqual(got["error"], "Olisar is installed on the server, but it didn't start. Its log is below.")
        self.assertIn("it broke", got["log"])

    async def test_a_folder_that_isnt_an_install_is_left_alone(self) -> None:
        self.authorize()
        (self.home / "Olisar").mkdir()
        (self.home / "Olisar" / "thesis.txt").write_text("mine")
        got = await self.deploy(PASSWORD)
        self.assertEqual((got["ok"], got["app_dir"]), (True, "olisar-sam"), got)
        self.assertEqual([p.name for p in (self.home / "Olisar").iterdir()], ["thesis.txt"])


# ── deciding ─────────────────────────────────────────────────────────────────────


class AssessTests(unittest.TestCase):
    MAC = native.Facts(version="14.2", os="macOS 14.2", arch="arm64", user="sam", home="/Users/sam", admin="1", root="password", free_kb="40000000")
    PC = native.Facts(version="22631", os="Windows 11 Pro", arch="AMD64", user="John Smith", admin="1", free_kb="40000000")

    def refused(self, system, facts, stage: str, *words: str, **kw) -> dict:
        got = system.assess(facts, **kw)
        self.assertEqual((got["ok"], got["stage"]), (False, stage), got)
        for word in words:
            self.assertIn(word, got["error"])
        return got

    def test_a_mac(self) -> None:
        for facts in (replace(self.MAC, root="ok"), replace(self.MAC, root="root", user="root"), replace(self.MAC, sudo_password="ok")):
            got = native.MACOS.assess(facts)
            self.assertEqual((got["ok"], got["will"], got["notes"]), (True, ["start_at_boot", "keep_awake"], []))
        self.assertEqual(native.MACOS.assess(replace(self.MAC, service="1", admin=""))["will"], [])
        self.refused(native.MACOS, None, "system", "couldn't run commands")
        self.refused(native.MACOS, replace(self.MAC, version="12.7", os="macOS 12.7"), "system", "macOS 13", "12.7")
        self.refused(native.MACOS, replace(self.MAC, free_kb="1500000"), "system", "1.5 GB", "2 GB")
        self.assertTrue(native.MACOS.assess(replace(self.MAC, free_kb="1500000", service="1"), bots=1)["ok"])
        got = self.refused(native.MACOS, self.MAC, "access", "password of sam")
        self.assertEqual((got["needs_password"], "sudo launchctl bootstrap system" in got["fix"]), (True, True))
        self.assertFalse(self.refused(native.MACOS, replace(self.MAC, sudo_password="denied"), "access")["needs_password"])

    def test_a_windows_pc(self) -> None:
        got = native.WINDOWS.assess(replace(self.PC, laptop="1"))
        self.assertEqual((got["ok"], got["will"], len(got["notes"])), (True, ["start_at_boot", "keep_awake"], 1))
        self.assertEqual(got["machine"], {"platform": "windows", "os": "Windows 11 Pro", "arch": "x86-64", "docker": "", "free_gb": 40})
        self.refused(native.WINDOWS, replace(self.PC, admin=""), "access", "John Smith", "administrator account")
        self.assertTrue(native.WINDOWS.assess(replace(self.PC, admin="", service="1"))["ok"])
        self.refused(native.WINDOWS, replace(self.PC, version="17134", os="Windows 10 Pro"), "system", "1809")
        self.refused(native.WINDOWS, replace(self.PC, arch="x86"), "system", "64-bit")
        self.refused(native.WINDOWS, replace(self.PC, arch="ARM64", version="19045"), "system", "Windows 11")
        self.assertEqual(native.WINDOWS.assess(replace(self.PC, arch="ARM64"))["machine"]["arch"], "arm64")

    def test_nothing_ends_a_powershell_string(self) -> None:
        self.assertEqual(native._ps("O'Brien"), "'O''Brien'")
        self.assertEqual(native._ps("O\u2019Brien; $x"), "'O\u2019\u2019Brien; $x'")  # PowerShell reads curly quotes as quotes


# ── the wire to a Windows PC ─────────────────────────────────────────────────────


def decoded(command: str) -> str:
    """The script in a ``powershell … -EncodedCommand`` line."""
    return base64.b64decode(command.rsplit(" ", 1)[1]).decode("utf-16-le")


class WindowsSupervisorTests(unittest.TestCase):
    """Nothing here runs PowerShell, so the script is only read."""

    def test_it_holds_on_to_the_process_it_started(self) -> None:
        """``Start-Process`` with its output sent to files returns a process it has no handle
        to. ``HasExited`` then asks Windows about the process id, and when another process has
        been given that id since, the bot that exited looks alive and is never started again."""
        script = (SUPERVISOR.parent / "supervise.ps1").read_text()
        started = script.split("-PassThru", 1)[1].split("\nwhile ", 1)[0]
        self.assertIn("$process.Handle", started)
        self.assertIn(".process.Dispose()", started)  # or every restart leaves a handle open
        self.assertTrue(script.isascii())


class WindowsTests(_AppTests):
    VERSION = {"server_version": "OpenSSH_for_Windows_9.5"}
    FACTS = "version=22631\nos=Windows 11 Pro\narch=AMD64\nuser=sam\nhome=C:\\Users\\sam\nadmin=1\nlaptop=1\nfree_kb=90000000\n"

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.temp = self.home / "AppData" / "Local" / "Temp"
        self.temp.mkdir(parents=True)
        self.scripts: list[str] = []
        self.service = False
        self.answers: dict[str, dict] = {
            "status": {"ok": True, "state": "running", "health": "healthy", "version": "v9.9", "logs": "Olí ✓", "published": {
                "public_url": "https://olisar.tail.ts.net/", "bot_running": True}},
            "apply": {"ok": True, "status": "updated", "message": "updated", "tag": "v9.9", "updated": True},
            "bot-on": {"ok": True, "running": True}, "logs": {"ok": True, "logs": "a line"}, "power": {"ok": True}, "import": {"ok": True},
            "activity": {"ok": True, "supported": True, "items": [], "members": None, "health": None},
        }

    async def on_command(self, process) -> None:
        command = process.command or ""
        self.commands.append(command)
        # The loader is all a command carries: cmd stops reading at 8191 characters.
        self.assertRegex(command, r"^powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -OutputFormat Text -EncodedCommand [A-Za-z0-9+/=]+$")
        self.assertLess(len(command), 8000)
        name, = re.findall(r"olisar-[0-9a-f]{16}\.ps1", decoded(command))
        script = (self.temp / name).read_text("utf-8")
        (self.temp / name).unlink()
        self.scripts.append(script)
        out, status = self.powershell(script)
        process.stdout.write(out)
        process.exit(status)

    def powershell(self, script: str) -> tuple[str, int]:
        if native.FACTS_MARK in script:
            return f"{native.FACTS_MARK}\n{self.FACTS}{'service=1' if self.service else ''}\n", 0
        if "administrators_authorized_keys" in script:
            keys = self.home / ".ssh" / "authorized_keys"  # where the fake server looks
            keys.parent.mkdir(exist_ok=True)
            keys.write_text(re.search(r"\$k='(.*)'", script).group(1) + "\n")
            return "", 0
        if "Register-ScheduledTask" in script:
            self.service = True
            return "", 0
        if m := re.search(r"--server-tool (\S+)", script):
            if m[1] == "apply":
                (self.home / "olisar" / "server.json").write_text('{"port": 8790, "tag": "v9.9"}')
            elif not (self.home / "olisar" / "server.json").exists():
                return native.NOT_THERE + "\n", 0
            return f"a line of its own\n{server_tool.MARK}{json.dumps(self.answers[m[1]])}\n", 0
        self.assertIn("tar.exe", script)
        return "", 0

    async def release_asset(self, tag: str, name: str) -> dict | None:
        self.assertEqual(name, "olisar-server-windows-x64.tar.gz")
        return {"url": "https://github.com/x.tar.gz", "sha256": "ab" * 32}

    async def test_being_turned_away_comes_with_a_command_for_windows(self) -> None:
        for password, sentence in (("", "didn't accept Olisar's SSH key"), ("1234", "not a PIN")):
            got = await self.check(password)
            self.assertEqual((got["platform"], got["machine"], got["stage"], got["needs_password"]), ("windows", None, "auth", True), got)
            self.assertIn(sentence, got["error"])
            script = decoded(got["fix"])
            self.assertLess(len(got["fix"]), 8000)
            self.assertIn(self.pub, script)
            for part in ("whoami.exe", "S-1-5-32-544", "administrators_authorized_keys", "Run as administrator", "O:BAD:P(A;;FA;;;BA)(A;;FA;;;SY)"):
                self.assertIn(part, script)
            self.assertTrue(script.isascii())
        self.assertEqual(self.scripts, [])

    async def test_a_bots_whole_life(self) -> None:
        got = await self.check(PASSWORD)
        self.assertEqual((got["ok"], got["platform"], got["will"]), (True, "windows", ["start_at_boot", "keep_awake"]), got)
        got = await self.deploy()
        self.assertEqual((got["ok"], got["platform"], len(got["notes"])), (True, "windows", 1), got)
        self.assertIn("DISCORD_TOKEN=t0k3n", (self.home / "olisar" / ".env").read_text())
        self.assertEqual((self.home / ".olisar-server" / "supervise.ps1").read_text(), (SUPERVISOR.parent / "supervise.ps1").read_text())
        task = next(s for s in self.scripts if "Register-ScheduledTask" in s)
        for part in ("-LogonType S4U", "-RunLevel Limited", "-AtStartup", "-AllowStartIfOnBatteries", "[TimeSpan]::Zero", "IgnoreNew"):
            self.assertIn(part, task)

        status = await remote.status()
        self.assertEqual(
            (status["running"], status["url"], status["logs"], status["bot_running"], status["digest"]),
            (True, "https://olisar.tail.ts.net", "Olí ✓", True, ""), status,
        )
        self.assertEqual(await remote.turn_bot_on(), {"ok": True, "running": True})
        self.assertEqual((await remote.logs("funnel", 5))["logs"], "a line")
        self.assertIn("--server-tool logs $dir 'funnel' '5'", self.scripts[-1])
        self.assertEqual((await remote.activity())["supported"], True)
        self.assertTrue((await remote.set_tunnel_key("tskey-auth-new"))["ok"])
        self.assertIn("TAILSCALE_AUTH=tskey-auth-new", (self.home / "olisar" / ".env").read_text())
        self.answers["power"] = {"ok": False, "error": server_tool.SERVICE_DOWN}
        self.assertEqual(await remote.power("up"), {"ok": False, "error": server_tool.SERVICE_DOWN})
        self.answers["power"] = {"ok": True}
        (self.root / "in").mkdir()
        make_db(self.root / "in" / "olisar.db", "a.pdf")
        await remote.import_data(remote.Target("127.0.0.1", "sam", self.port), self.root / "in")
        self.assertTrue((self.home / "olisar" / "import" / "olisar.db").exists())
        self.assertEqual((await remote.connect("127.0.0.1", "sam", port=self.port))["platform"], "windows")
        for script in self.scripts:
            for secret in ("t0k3n", "tskey-auth", PASSWORD):
                self.assertNotIn(secret, script)
        self.assertEqual(list(self.temp.iterdir()), [])

    async def test_an_account_without_powershell(self) -> None:
        self.authorize()
        self.powershell = lambda script: ("", 1)
        got = await self.check()
        self.assertEqual((got["ok"], got["platform"]), (False, "windows"), got)


class ReleaseAssetTests(unittest.IsolatedAsyncioTestCase):
    async def ask(self, release: dict | None, status: int = 200):
        from aiohttp import web

        from olisar import updates

        async def answer(request):
            self.assertEqual(request.path, "/repos/gcrft123/olisar/releases/tags/v2.2.beta-1")
            return web.json_response(release or {}, status=status)

        app = web.Application()
        app.router.add_get("/{tail:.*}", answer)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        real = updates.aiohttp.ClientSession.get
        with mock.patch.object(updates.aiohttp.ClientSession, "get", lambda s, url, **kw: real(
                s, url.replace("https://api.github.com", f"http://127.0.0.1:{port}"), **kw)):
            return await updates.release_asset("v2.2.beta-1", "a.tar.gz")

    async def test_the_file_and_its_hash(self) -> None:
        asset = {"name": "a.tar.gz", "state": "uploaded", "digest": f"sha256:{'ab' * 32}", "browser_download_url": "https://x/a"}
        self.assertEqual(await self.ask({"assets": [{"name": "b"}, asset]}), {"url": "https://x/a", "sha256": "ab" * 32})
        self.assertIsNone(await self.ask({"assets": [{"name": "b"}]}))
        self.assertIsNone(await self.ask(None, 404))
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            await self.ask({"assets": [{**asset, "digest": None}]})
        with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
            await self.ask(None, 403)


if __name__ == "__main__":
    unittest.main()
