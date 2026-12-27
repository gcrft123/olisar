"""What a launch waits for, and what it doesn't.

Run:  uv run python -m unittest tests.test_startup -v

Each of these once stood between the operator and their console: libraries only the bot needs,
self-checks nothing reads, a poll that hadn't come round yet.
"""

from __future__ import annotations

import asyncio
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import uvicorn

REPO = Path(__file__).resolve().parent.parent


def _loaded_by(statement: str) -> set[str]:
    out = subprocess.run(
        [sys.executable, "-c", f"import sys; {statement}; print(*sys.modules)"],
        capture_output=True, text=True, cwd=REPO, timeout=60, check=True,
        env={**os.environ, "OLISAR_NO_DOTENV": "1"},
    )
    return set(out.stdout.split())


class ImportTests(unittest.TestCase):
    def test_the_console_doesnt_load_what_only_the_bot_needs(self) -> None:
        loaded = _loaded_by("import api.main")
        for name in ("google.genai", "discord", "asyncssh", "aiohttp", "PIL", "trafilatura"):
            self.assertNotIn(name, loaded)

    def test_the_first_bot_is_started_before_a_web_framework_loads(self) -> None:
        loaded = _loaded_by("import olisar.runtime.bot_process")
        for name in ("fastapi", "starlette", "uvicorn", "httpx", "pydantic"):
            self.assertNotIn(name, loaded)

    def test_a_lazy_module_is_the_module(self) -> None:
        from olisar.lazy import lazy

        colorsys = lazy("colorsys")
        self.assertEqual(colorsys.rgb_to_hsv(0, 0, 0), (0.0, 0.0, 0))
        with mock.patch.object(colorsys, "rgb_to_hsv", lambda *_: "patched"):
            self.assertEqual(colorsys.rgb_to_hsv(0, 0, 0), "patched")
        self.assertEqual(colorsys.rgb_to_hsv(0, 0, 0), (0.0, 0.0, 0))
        with self.assertRaises(ModuleNotFoundError):
            lazy("no_such_module_here").anything


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from olisar.db import engine

        self.engine = engine
        self.db = str(Path(self._tmp.name) / "olisar.db")
        engine.pin_database(self.db)

    async def asyncTearDown(self) -> None:
        await self.engine.get_engine().dispose()

    async def test_a_missing_column_and_index_come_back(self) -> None:
        from scripts import init_db

        await init_db.create_schema()
        with sqlite3.connect(self.db) as con:
            before = {r[1] for r in con.execute("PRAGMA table_info(guild_config)")}
            index = con.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='message' AND sql IS NOT NULL"
            ).fetchone()[0]
            con.execute("ALTER TABLE guild_config DROP COLUMN default_model")
            con.execute(f'DROP INDEX "{index}"')
        await init_db.create_schema()
        with sqlite3.connect(self.db) as con:
            self.assertEqual({r[1] for r in con.execute("PRAGMA table_info(guild_config)")}, before)
            self.assertTrue(con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (index,)).fetchone())

    async def test_columns_are_read_as_sqlalchemy_reads_them(self) -> None:
        from sqlalchemy import inspect

        from scripts import init_db

        await init_db.create_schema()

        def both(conn):
            inspector = inspect(conn)
            names = [t.name for t in init_db.Base.metadata.sorted_tables]
            mine = init_db._existing_columns(conn)
            return {n: mine[n] for n in names}, {n: {c["name"] for c in inspector.get_columns(n)} for n in names}

        async with self.engine.get_engine().begin() as conn:
            mine, theirs = await conn.run_sync(both)
        self.assertEqual(mine, theirs)

    async def test_an_unchanged_built_in_isnt_run_again(self) -> None:
        from olisar import sandbox
        from olisar.db.models import ExtensionPackage
        from olisar.extensions import sdk_builtins
        from scripts import init_db

        await init_db.create_schema()
        await init_db.seed_builtins()
        with mock.patch.object(sandbox, "extract_manifest", side_effect=AssertionError("ran one")):
            await init_db.seed_builtins()
        # One whose source moved on is read again, and the row follows it.
        async with self.engine.session_scope() as session:
            row = await session.get(ExtensionPackage, "welcome")
            shipped, row.compiled_js = row.compiled_js, "// an older build's"
        real = sandbox.extract_manifest
        with mock.patch.object(sandbox, "extract_manifest", side_effect=real) as read:
            await init_db.seed_builtins()
        self.assertEqual(read.call_count, 1)
        async with self.engine.session_scope() as session:
            self.assertEqual((await session.get(ExtensionPackage, "welcome")).compiled_js, shipped)
        self.assertEqual(len(sdk_builtins._FILES), 2)


# A bot's process as the gateway sees one: the port line, then health once it's up.
_BOT = """
import http.server, os, socket, sys, threading, time
s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(8)
print(f"OLISAR_WORKER_PORT={s.getsockname()[1]}", flush=True)
time.sleep(%(boot)s)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("content-length", "2"); self.end_headers()
        self.wfile.write(b"{}")
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H, bind_and_activate=False)
srv.socket.close(); srv.socket = s
threading.Thread(target=srv.serve_forever, daemon=True).start()
sys.stdin.read()
"""


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        os.environ["OLISAR_DATA_DIR"] = self._tmp.name
        self.addCleanup(os.environ.pop, "OLISAR_DATA_DIR", None)

    def worker(self, script: str, **kw):
        from olisar.runtime import gateway

        w = gateway.Worker("default", console_url="http://127.0.0.1:1", token="t", **kw)
        w._command = lambda: [sys.executable, "-c", script]
        self.addAsyncCleanup(w.stop)
        return w

    async def until(self, check, timeout: float = 20.0) -> None:
        async with asyncio.timeout(timeout):
            while not check():
                await asyncio.sleep(0.01)

    async def test_the_health_check_is_answered_the_moment_the_bot_can(self) -> None:
        """Sent while the bot is still booting, it waits in the bot's queue: one request, where
        polling would have sent several and noticed late."""
        from olisar.runtime import gateway

        w = self.worker(_BOT % {"boot": 1.0})
        checks = 0
        real = gateway.Worker._healthy

        async def counted(client) -> bool:
            nonlocal checks
            checks += 1
            return await real(client)

        w._healthy = counted
        w.start()
        self.assertTrue(await w.wait_ready(20))
        self.assertEqual(checks, 1)

    async def test_a_bot_that_had_been_working_restarts_at_once(self) -> None:
        from olisar.runtime import gateway

        with mock.patch.object(gateway, "STABLE_AFTER", 0.0):
            w = self.worker(_BOT % {"boot": 0})
            w.start()
            self.assertTrue(await w.wait_ready(20))
            first = w._proc
            waits = []
            real = asyncio.wait_for

            async def spy(aw, timeout):
                waits.append(timeout)
                return await real(aw, timeout)

            with mock.patch.object(gateway.asyncio, "wait_for", spy):
                first.kill()
                await self.until(lambda: w._proc is not first)
            self.assertEqual(waits, [])  # no backoff was sat out
            self.assertTrue(await w.wait_ready(20))

    async def test_a_bot_that_keeps_crashing_still_backs_off(self) -> None:
        """Every restart logs in to Discord again, out of a daily allowance."""
        w = self.worker("import sys; sys.exit(1)")
        w.start()
        await self.until(lambda: w.state == "restarting")
        first = w._proc
        await asyncio.sleep(1.0)
        self.assertIs(w._proc, first)
        self.assertEqual(w.state, "restarting")

    async def test_requests_held_for_a_bot_are_let_go_once_it_has_failed(self) -> None:
        from olisar.runtime import gateway

        with mock.patch.object(gateway, "FAILED_AFTER", 1):
            w = self.worker("import sys; sys.exit(1)")
            w.start()
            began = time.monotonic()
            self.assertFalse(await w.wait_ready(30))
        self.assertEqual(w.state, "failed")
        self.assertLess(time.monotonic() - began, 15)

    async def test_requests_held_for_a_bot_are_let_go_when_it_is_stopped(self) -> None:
        """The window loads while its bot is starting. Quitting then has to answer what the
        page asked for, or the gateway waits on those connections and the app waits on it."""
        w = self.worker(_BOT % {"boot": 30})
        w.start()
        held = asyncio.create_task(w.wait_ready(30))
        await self.until(lambda: w.port)
        w._terminate = lambda: w._proc.kill()
        await w.stop()
        self.assertFalse(await asyncio.wait_for(held, 1))

    async def test_takes_over_a_bot_already_started(self) -> None:
        from olisar.runtime import bot_process

        begun = bot_process.spawn([sys.executable, "-c", _BOT % {"boot": 0}], dict(os.environ))
        w = self.worker("raise SystemExit('a second one was started')", begun=begun)
        w.start()
        self.assertTrue(await w.wait_ready(20))
        self.assertIs(w._proc, begun)
        await w.stop()
        self.assertIsNotNone(begun.poll())

    async def test_one_never_taken_over_is_stopped_with_the_rest(self) -> None:
        from olisar.runtime import bot_process

        begun = bot_process.spawn([sys.executable, "-c", _BOT % {"boot": 0}], dict(os.environ))
        await self.worker("", begun=begun).stop()
        self.assertIsNotNone(begun.poll())


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_stops_when_told_rather_than_at_the_next_tick(self) -> None:
        from olisar.runtime import http_server

        async def app(scope, receive, send):
            if scope["type"] == "lifespan":
                while (await receive())["type"] != "lifespan.shutdown":
                    await send({"type": "lifespan.startup.complete"})
                await send({"type": "lifespan.shutdown.complete"})

        with mock.patch.object(http_server, "_TICK", 60.0):
            for stop in (lambda s: s.stop(), lambda s: s.handle_exit(signal.SIGTERM, None)):
                server = http_server.Server(uvicorn.Config(app, port=0, log_config=None, log_level="critical"))
                server.capture_signals = mock.MagicMock()
                task = asyncio.create_task(server.serve())
                while not server.started:
                    await asyncio.sleep(0.01)
                stop(server)
                await asyncio.wait_for(task, 10)
                self.assertTrue(server.stopping.is_set())

    async def test_a_bot_still_starting_when_told_to_stop_is_signed_out(self) -> None:
        from olisar import runtime_config
        from olisar.runtime import server, state, tunnel

        stop = asyncio.Event()

        class SlowBot:
            running = False

            def __init__(self, _profile: str) -> None:
                bots.append(self)

            async def start(self) -> None:
                stop.set()
                await asyncio.sleep(0.05)  # the sign-out has been and gone by now
                self.running = True

            async def stop(self) -> None:
                self.running = False

        bots: list[SlowBot] = []
        quiet = mock.AsyncMock(return_value="")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.multiple(
            server, BotSupervisor=SlowBot, _init_database=quiet, _apply_runtime_config=quiet,
            _self_check=quiet, _auto_start_tunnel=quiet,
        ), mock.patch.multiple(
            runtime_config, hosting_mode=quiet, public_base_url=quiet,
        ), mock.patch.object(state, "write"), mock.patch.object(tunnel, "reap_stale_helper"):
            db = os.path.join(tmp, "olisar.db")
            await asyncio.wait_for(server.serve_instance(profile_id="x", db_path=db, stop=stop), 20)
        self.assertFalse(bots[0].running)


if __name__ == "__main__":
    unittest.main()
