"""A machine someone owns: signing in with a password once, setting Docker up through sudo, and
leaving alone what's already there.

Run:  uv run python -m unittest tests.test_owned_server -v

The machine is a real SSH server in-process (asyncssh) over a throwaway home directory, on a
port of its own, with ``docker``, ``sudo`` and the rest faked on PATH as in test_shared_server.
Its sudo asks for the account's password, its docker only answers root and the docker group,
and an account's groups are read when it signs in, as on a real one.

The password is the thing to be careful with. Every test here ends by looking for it in the
logs, the answers, the commands the machine was given, and the process list as the fake sudo
and docker saw it.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import asyncssh
import httpx
from fastapi import FastAPI

from olisar import runtime_config, runtime_keys
from olisar.db import engine
from olisar.runtime import gateway, machine, migrate, remote
from tests import test_shared_server as shared

PASSWORD = "pa$$ \"w'ord\\ `id`"  # nothing on the way may read it as shell

SUDO_STUB = r"""#!/bin/bash
ps -ww -o command= -p $PPID,$$ >> "$PS_LOG"
stdin=
while :; do case "$1" in -n) ;; -k) ;; -S) stdin=1 ;; *) break ;; esac; shift; done
[ -n "$stdin" ] || { echo "sudo: a password is required" >&2; exit 1; }
printf '[sudo] password for sam: ' >&2
IFS= read -r given
[ "$given" = "$(cat "$PASSWORD_FILE")" ] || { echo "Sorry, try again." >&2; exit 1; }
AS_ROOT=1 exec "$@"
"""

# In front of the shared stub: refuses an account that isn't in the group, as of its sign-in.
DOCKER_GATE = r"""#!/bin/bash
ps -ww -o command= -p $PPID,$$ >> "$PS_LOG"
case "$1" in --version|compose) [ "$2" = version ] || [ "$1" = --version ] && exec shared-docker "$@" ;; esac
if [ -z "$AS_ROOT" ] && [ -z "$IN_GROUP" ]; then
  echo "permission denied while trying to connect to the Docker daemon socket" >&2; exit 1
fi
if [ "$1 $2" = "ps -a" ] && [ -f "$PROJECTS" ]; then cat "$PROJECTS"; exit 0; fi
exec shared-docker "$@"
"""

USERMOD_STUB = r"""#!/bin/bash
[ -n "$AS_ROOT" ] || exit 1
echo "$*" >> "$GROUP_FILE"
"""

# An update partway through its pull: it holds the lock that makes updates take turns, and ends
# when it's told to. In place of olisar-update.sh.
UPDATE_IN_ITS_PULL = r"""#!/bin/bash
! command -v flock >/dev/null 2>&1 || { exec 9>"${TMPDIR:-/tmp}/olisar-update.lock" && flock 9; }
sleep 30 9>&- >/dev/null 2>&1 &
trap 'kill $!; echo "update ended" >> "$STUB_LOG"; exit 143' TERM
: > "$HOME/pulling"
wait
"""

# The fake machine has a docker group, and its Docker socket is the group's. Whoever runs the
# tests may have neither, and the step that asks must not go on to change this computer.
GETENT_STUB = r"""#!/bin/bash
[ "$*" = "group docker" ] || exec /usr/bin/getent "$@"
"""

STAT_STUB = r"""#!/bin/bash
[ "${!#}" = /var/run/docker.sock ] || exec /usr/bin/stat "$@"
echo "socket 996"
"""

# The groups are the fake account's. Whoever runs the tests may be in the docker group.
ID_STUB = r"""#!/bin/bash
[ "$*" = -nG ] || exec /usr/bin/id "$@"
echo "sam${IN_GROUP:+ docker}"
"""


class _Machine(asyncssh.SSHServer):
    def __init__(self, test: "OwnedServerTests") -> None:
        self.test = test

    def connection_made(self, conn) -> None:
        self.conn = conn
        conn.set_extra_info(in_group=self.test.group.exists())
        self.test.connections += 1

    def begin_auth(self, username: str) -> bool:
        keys = self.test.home / ".ssh" / "authorized_keys"
        if self.test.takes_keys and keys.exists() and keys.read_text().strip():
            self.conn.set_authorized_keys(str(keys))
        return True

    def public_key_auth_supported(self) -> bool:
        return True

    def password_auth_supported(self) -> bool:
        return self.test.asks in ("password", "windows")

    def validate_password(self, username: str, password: str) -> bool:
        self.test.passwords.append(password)
        return password == PASSWORD

    def kbdint_auth_supported(self) -> bool:
        return self.test.asks in ("kbdint", "windows")

    def get_kbdint_challenge(self, username, lang, submethods):
        if self.test.asks == "windows":  # its sshd hangs up on anyone who picks this one
            self.conn.abort()
        return "", "", "en-US", [("Password: ", False)]

    def validate_kbdint_response(self, username, responses) -> bool:
        self.test.passwords.append(responses[0])
        return responses[0] == PASSWORD


class _Files(asyncssh.SFTPServer):
    """SFTP that starts in the fake home, as sshd's does."""

    def __init__(self, chan, home: Path) -> None:
        super().__init__(chan)
        self.home = str(home)

    def map_path(self, path: bytes) -> bytes:
        return os.path.join(self.home.encode(), path)

    def realpath(self, path: bytes) -> bytes:
        return os.path.realpath(self.map_path(path))


async def _run(process, *, test: "OwnedServerTests") -> None:
    test.commands.append(process.command or "")
    env = dict(test.env)
    if process.get_extra_info("in_group"):
        env["IN_GROUP"] = "1"
    await shared._run_command(process, home=test.home, env=env)


class OwnedServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        from tests.schema import create_schema

        # A lock that something waited for belongs to that test's event loop.
        gate = mock.patch.object(remote, "_gate", asyncio.Lock())
        gate.start()
        self.addCleanup(gate.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = root / "home"
        self.home.mkdir()
        self.group = root / "group"
        self.projects = root / "projects"
        self.ps = root / "ps.log"
        (root / "password").write_text(PASSWORD + "\n")
        stubs = root / "bin"
        stubs.mkdir()
        for name, body in (
            ("docker", DOCKER_GATE), ("shared-docker", shared.DOCKER_STUB), ("curl", shared.CURL_STUB), ("sudo", SUDO_STUB),
            ("uname", shared.UNAME_STUB), ("df", shared.DF_STUB), ("usermod", USERMOD_STUB),
            ("id", ID_STUB), ("getent", GETENT_STUB), ("stat", STAT_STUB),
            ("pgrep", "#!/bin/sh\n"),  # dockerd is running
        ):
            (stubs / name).write_text(body)
            (stubs / name).chmod(0o755)
        self.env = {
            "HOME": str(self.home), "PATH": f"{stubs}:/usr/bin:/bin:/usr/sbin:/sbin",
            "STUB_LOG": str(root / "calls.log"), "OLISAR_HEALTH_TIMEOUT": "10", "PASSWORD_FILE": str(root / "password"),
            "GROUP_FILE": str(self.group), "PROJECTS": str(self.projects), "PS_LOG": str(self.ps),
        }
        self.asks = "password"  # how it takes a password: password | kbdint | windows | "" (it doesn't)
        self.takes_keys = True
        self.connections = 0
        self.commands: list[str] = []
        self.passwords: list[str] = []
        self.answers: list = []
        self.server = await asyncssh.create_server(
            lambda: _Machine(self), "127.0.0.1", 0, server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")],
            process_factory=functools.partial(_run, test=self),
            sftp_factory=functools.partial(_Files, home=self.home),
        )
        self.port = self.server.sockets[0].getsockname()[1]

        async def newest_release(chan=None):
            return {"tag": "v9.9.9", "url": "", "published_at": None}

        for patcher in (
            mock.patch.object(remote.updates, "newest_release", newest_release),
            mock.patch.object(remote, "spawn_autoupdate", lambda: None),
            mock.patch.dict(os.environ),
            mock.patch.dict(remote._vm_tokens, clear=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("SSH_AUTH_SOCK", None)
        os.environ["OLISAR_PROFILE_ID"] = "sam"
        engine.pin_database(str(root / "olisar.db"))
        runtime_config.invalidate()
        await create_schema()
        self.pub = await remote.public_key()

        self.logged = io.StringIO()
        handler = logging.StreamHandler(self.logged)
        levels = {name: logging.getLogger(name).level for name in ("", "asyncssh", "olisar")}
        logging.getLogger().addHandler(handler)
        for name in levels:
            logging.getLogger(name).setLevel(logging.DEBUG)
        asyncssh.set_debug_level(2)

        def restore() -> None:
            asyncssh.set_debug_level(1)
            logging.getLogger().removeHandler(handler)
            for name, level in levels.items():
                logging.getLogger(name).setLevel(level)

        self.addCleanup(restore)

    async def asyncTearDown(self) -> None:
        self.server.close()
        with contextlib.suppress(Exception):
            await self.server.wait_closed()
        for path in list(engine._engines):
            await engine.reset_engine(path)
        engine.pin_database(None)
        runtime_config.invalidate()
        runtime_keys.invalidate()
        seen = {
            "logs": self.logged.getvalue(), "answers": json.dumps(self.answers) + repr(self.answers),
            "commands": "\n".join(self.commands), "processes": self.ps.read_text() if self.ps.exists() else "",
        }
        for where, text in seen.items():
            for form in (PASSWORD, json.dumps(PASSWORD)[1:-1], repr(PASSWORD)[1:-1], "w'ord"):
                self.assertNotIn(form, text, f"the password is in the {where}")

    # ── helpers ──────────────────────────────────────────────────────────────

    async def check(self, password: str = "", **kw) -> dict:
        got = await remote.check("127.0.0.1", "sam", port=self.port, password=password, **kw)
        self.answers.append(got)
        return got

    async def deploy(self, password: str = "") -> dict:
        got = await remote.deploy("127.0.0.1", "sam", self.ENV, port=self.port, password=password)
        self.answers.append(got)
        return got

    ENV = "DISCORD_TOKEN=t\nDISCORD_CLIENT_ID=111\nTAILSCALE_AUTH=tskey-auth-x\nOLISAR_FUNNEL_HOSTNAME=olisar\n"

    def docker_calls(self) -> list[str]:
        return Path(self.env["STUB_LOG"]).read_text().splitlines()

    @property
    def keys(self) -> Path:
        return self.home / ".ssh" / "authorized_keys"

    def authorize(self) -> None:
        self.keys.parent.mkdir(exist_ok=True)
        self.keys.write_text(self.pub + "\n")

    # ── signing in ───────────────────────────────────────────────────────────

    async def test_a_password_adds_the_key_once(self) -> None:
        theirs = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()
        for self.asks in ("password", "kbdint", "windows"):
            with self.subTest(self.asks):
                self.keys.unlink(missing_ok=True)
                self.keys.parent.mkdir(exist_ok=True)
                self.keys.write_text(theirs)  # no final newline
                self.passwords.clear()
                for _ in range(2):
                    got = await self.check(PASSWORD)
                    self.assertTrue(got["ok"], got)
                self.assertEqual(self.keys.read_text().splitlines(), [theirs, self.pub])
                self.assertEqual(self.passwords, [PASSWORD])  # the second time, the key was enough
        cfg = await remote._load()
        self.assertEqual(list(remote.known_hosts(cfg.server_known_hosts)), [f"[127.0.0.1]:{self.port}"])

    async def test_each_way_of_being_turned_away_says_which(self) -> None:
        got = await self.check()
        self.assertEqual((got["ok"], got["stage"], got["needs_password"]), (False, "auth", True))
        self.assertIn("didn't accept Olisar's SSH key for sam", got["error"])
        self.assertIn(self.pub, got["fix"])

        got = await self.check("not it")
        self.assertEqual((got["stage"], got["needs_password"]), ("auth", True))
        self.assertIn("didn't accept that password", got["error"])
        self.assertEqual(self.passwords, ["not it"])  # tried once: some machines lock an account

        self.asks = ""
        for password in ("", PASSWORD):
            got = await self.check(password)
            self.assertEqual((got["stage"], got["needs_password"]), ("auth", False))
            self.assertIn("doesn't allow", got["error"])
        self.assertFalse(self.keys.exists())

        self.asks, self.takes_keys = "password", False
        got = await self.check(PASSWORD)
        self.assertEqual((got["stage"], got["needs_password"]), ("auth", False))
        self.assertIn("added its SSH key for sam, but", got["error"])

    async def test_nothing_is_sent_to_a_machine_with_another_host_key(self) -> None:
        other = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().split()
        await runtime_config.save(server_known_hosts=f"[127.0.0.1]:{self.port} {other[0]} {other[1]}\n")
        got = await self.check(PASSWORD)
        self.assertIn("different SSH host key", got["error"])
        self.assertEqual((self.passwords, self.commands), ([], []))

    # ── the check, and what a deploy does about it ───────────────────────────

    async def test_check_says_what_would_change_and_changes_nothing(self) -> None:
        self.authorize()
        got = await self.check()
        self.assertEqual((got["ok"], got["stage"], got["needs_password"]), (False, "access", True), got)
        self.assertEqual(got["will"], ["docker_group"])
        self.assertTrue(got["fix"].startswith("sudo groupadd -f docker && sudo usermod -aG docker "), got["fix"])
        self.assertEqual((got["host"], got["user"], got["port"], got["bots"]), ("127.0.0.1", "sam", self.port, 0))
        self.assertEqual((got["machine"]["arch"], got["machine"]["docker"]), ("arm64", "28.1.1"))

        got = await self.check("not it")
        self.assertIn("didn't accept that password", got["error"])
        got = await self.check(PASSWORD)
        self.assertEqual((got["ok"], got["will"]), (True, ["docker_group"]), got)
        self.assertFalse(self.group.exists())
        self.assertEqual([p.name for p in self.home.iterdir()], [".ssh"])

    async def test_a_refused_deploy_leaves_no_trace(self) -> None:
        self.authorize()
        got = await self.deploy()
        self.assertEqual((got["ok"], got["stage"], got["needs_password"]), (False, "access", True), got)
        self.assertTrue(got["fix"])
        self.assertEqual([p.name for p in self.home.iterdir()], [".ssh"])
        self.assertEqual((await remote._load()).server_host, "")

    async def test_a_deploy_with_the_password_needs_it_only_once(self) -> None:
        got = await self.deploy(PASSWORD)
        self.assertTrue(got["ok"], got)
        self.assertTrue(self.group.read_text().startswith("-aG docker "))
        cfg = await remote._load()
        self.assertEqual((cfg.server_host, cfg.server_ssh_user, cfg.server_ssh_port), ("127.0.0.1", "sam", self.port))
        self.assertNotIn(PASSWORD, " ".join(str(v) for v in vars(cfg).values()))
        self.assertEqual((self.home / "olisar" / ".env").stat().st_mode & 0o777, 0o600)

        # From here on the key is all there is.
        self.asks = ""
        status = await remote.status()
        self.assertEqual((status["port"], status["user"], status["private"]), (self.port, "sam", True), status)
        self.assertTrue((await remote.power("restart"))["ok"])
        self.assertEqual((await remote.share_info())["port"], self.port)
        got = await self.check()
        self.assertEqual((got["ok"], got["will"], got["bots"]), (True, [], 1), got)

    async def test_adopting_an_install_lets_the_account_use_docker(self) -> None:
        self.assertTrue((await self.deploy(PASSWORD))["ok"])
        self.group.unlink()
        got = await remote.connect("127.0.0.1", "sam", port=self.port)
        self.answers.append(got)
        self.assertEqual((got["ok"], got["needs_password"]), (False, True), got)
        got = await remote.connect(f"sam@127.0.0.1:{self.port}", "", password=PASSWORD)
        self.answers.append(got)
        self.assertTrue(got["ok"], got)
        self.assertTrue(self.group.exists())

    async def test_moving_to_where_it_already_runs_does_nothing(self) -> None:
        """The same address on another port may be another machine, so that isn't the same."""
        self.authorize()
        self.group.touch()
        self.assertTrue((await self.deploy())["ok"])
        before = self.connections
        same = await migrate.move(None, "server", f"127.0.0.1:{self.port}", "sam")
        self.assertTrue(same["ok"], same)
        self.assertEqual(self.connections, before)
        with mock.patch.object(remote, "check", mock.AsyncMock(return_value={**remote._refused(ValueError("no")), "ok": False})) as check:
            other = await migrate.move(None, "server", "127.0.0.1", "sam", password=PASSWORD)
        self.answers.append(other)
        self.assertEqual((other["ok"], other["error"], other["needs_password"]), (False, "no", False))
        check.assert_awaited_once()
        self.assertEqual(self.connections, before, "the bot was touched before the new server was known to work")

    async def test_a_move_that_fails_partway_puts_the_bot_back(self) -> None:
        """The deploy went through and the data didn't: the bot on the new server is empty and
        on the same Discord token, so it's stopped and the one it came from runs again."""
        self.authorize()
        self.group.touch()
        await runtime_config.save(discord_token="t", discord_client_id="111", hosting_mode="local", configured=True)
        started = mock.AsyncMock()
        with (
            mock.patch.object(remote, "import_data", mock.AsyncMock(side_effect=RuntimeError("disk full"))),
            mock.patch("olisar.runtime.server.stop_bot", mock.AsyncMock()),
            mock.patch("olisar.runtime.server.start_bot", started),
        ):
            got = await migrate.move(None, "server", "127.0.0.1", "sam", port=self.port)
        self.assertEqual((got["ok"], got["error"]), (False, "disk full"), got)
        started.assert_awaited_once()
        cfg = await remote._load()
        self.assertEqual((cfg.hosting_mode, cfg.server_host), ("local", ""))
        self.assertIn("compose stop", self.docker_calls()[-1])

        with (
            mock.patch.object(remote, "import_data", mock.AsyncMock(side_effect=RuntimeError("Lost the connection."))),
            mock.patch.object(remote, "stop_install", mock.AsyncMock(side_effect=OSError("unreachable"))) as stop,
            mock.patch.object(migrate, "_STOP_TRIES", (0, 0)),
            mock.patch("olisar.runtime.server.stop_bot", mock.AsyncMock()),
            mock.patch("olisar.runtime.server.start_bot", started),
        ):
            got = await migrate.move(None, "server", "127.0.0.1", "sam", port=self.port)
        self.assertEqual(got["error"], "Lost the connection. The bot may also be running on 127.0.0.1, in ~/olisar. Stop it there.")
        self.assertEqual((stop.await_count, started.await_count), (2, 2), "the bot has to come back with its data")
        self.assertEqual((await remote._load()).hosting_mode, "local")

    async def test_a_failed_move_between_servers_starts_the_old_one_again(self) -> None:
        self.authorize()
        self.group.touch()
        self.assertTrue((await self.deploy())["ok"])
        before = await remote._load()

        async def export(src, staging, app_dir) -> None:
            import sqlite3

            db = sqlite3.connect(staging / "olisar.db")
            db.execute("CREATE TABLE kb_source (id INTEGER, uri TEXT, type TEXT)")
            db.close()

        ready = {**remote._refused(ValueError("")), "ok": True}
        with (
            mock.patch.object(remote, "check", mock.AsyncMock(return_value=ready)),
            mock.patch.object(remote, "export_data", export),
            mock.patch.object(remote, "deploy", mock.AsyncMock(return_value={"ok": False, "error": "no", "log": ""})),
        ):
            got = await migrate.move(None, "server", "192.0.2.1", "sam")
        self.assertEqual((got["ok"], got["error"]), (False, "no"), got)
        self.assertIn("compose up -d", self.docker_calls()[-1])
        after = await remote._load()
        self.assertEqual(
            (after.server_host, after.server_ssh_port, after.server_synced_version),
            (before.server_host, before.server_ssh_port, before.server_synced_version),
        )

    @contextlib.asynccontextmanager
    async def coming_home(self):
        """A bot on this server, and what's needed to move it to this computer. The server's
        database is from a release before servers had a port."""
        import sqlite3

        from olisar.config import settings
        from olisar.db.models import KBSource
        from tests.schema import create_schema

        self.authorize()
        self.group.touch()
        self.assertTrue((await self.deploy())["ok"])
        here, theirs = engine.current_db_path(), self.home.parent / "theirs.db"
        engine.pin_database(str(theirs))
        await create_schema()
        async with engine.get_sessionmaker()() as session:
            session.add(KBSource(guild_id=5, type="doc", uri="/var/lib/olisar/kb_uploads/a.pdf", title="a"))
            await session.commit()
        await engine.reset_engine(str(theirs))
        engine.pin_database(here)
        db = sqlite3.connect(theirs)
        db.execute("ALTER TABLE app_config DROP COLUMN server_ssh_port")
        db.commit()
        db.close()

        async def export(src, staging, app_dir) -> None:
            Path(staging / "olisar.db").write_bytes(theirs.read_bytes())
            (staging / "kb_uploads").mkdir()
            (staging / "kb_uploads" / "a.pdf").write_text("a")

        started = mock.AsyncMock()
        with (
            mock.patch.dict(os.environ, OLISAR_DATA_DIR=str(self.home.parent / "data")),
            mock.patch.object(settings, "database_path", here),
            mock.patch.object(remote, "export_data", export),
            mock.patch("olisar.runtime.server.stop_bot", mock.AsyncMock()),
            mock.patch("olisar.runtime.server.start_bot", started),
        ):
            yield started

    async def test_moving_here_upgrades_an_older_servers_database(self) -> None:
        async with self.coming_home() as started:
            got = await migrate.move(None, "local", "", "")
            self.assertEqual((got["ok"], got["platform"]), (True, ""), got)
            started.assert_awaited_once()
            cfg = await remote._load()
            self.assertEqual((cfg.hosting_mode, cfg.server_host, cfg.server_ssh_port), ("local", "", self.port))
            self.assertEqual((cfg.discord_token, cfg.server_ssh_pubkey), ("t", self.pub))
            self.assertIn(f":{self.port}", cfg.server_known_hosts, "the server's host key was forgotten")
            self.assertEqual((self.home.parent / "data" / "kb_uploads" / "a.pdf").read_text(), "a")

    async def test_a_move_here_that_fails_leaves_the_bot_on_its_server(self) -> None:
        for broken in ("olisar.runtime.server.init_database", "olisar.runtime.migrate._restore_config", "olisar.runtime.migrate._finalize_db"):
            with self.subTest(broken):
                async with self.coming_home() as started:
                    before = await remote._load()
                    with mock.patch(broken, side_effect=RuntimeError("disk full")):
                        got = await migrate.move(None, "local", "", "")
                    self.assertEqual((got["ok"], got["error"]), (False, "disk full"), got)
                    started.assert_not_awaited()
                    self.assertIn("compose up -d", self.docker_calls()[-1])
                    after = await remote._load()
                    self.assertEqual(
                        (after.hosting_mode, after.server_host, after.server_ssh_port, after.server_ssh_privkey),
                        ("server", before.server_host, self.port, before.server_ssh_privkey),
                    )

    async def test_a_bot_isnt_moved_while_its_server_is_being_updated(self) -> None:
        """An update that found the bot running starts it again once the release is there, so
        a bot stopped for a move partway through one comes back up: under the copy of its
        database, or as a second bot on the same token once the move has started it here."""
        async with self.coming_home() as started:
            async with remote._gate:  # what an automatic update holds while the server's script runs
                got = await asyncio.wait_for(migrate.move(None, "local", "", ""), 30)
            self.assertEqual(got["ok"], False, got)
            self.assertIn("updating", got["error"])
            started.assert_not_awaited()
            self.assertEqual((await remote._load()).hosting_mode, "server")
            self.assertFalse([c for c in self.docker_calls() if "compose stop" in c], "it was stopped under the update")

    async def test_an_update_waits_for_a_move_to_finish(self) -> None:
        async with self.coming_home():
            export, during = remote.export_data, []
            reconcile = mock.AsyncMock(return_value={})

            async def with_an_update(src, staging, app_dir) -> None:
                update = asyncio.create_task(remote.autoupdate())  # a launch, or a reconnect in another window
                await asyncio.sleep(0.05)
                during.append((reconcile.await_count, update))
                await export(src, staging, app_dir)

            with mock.patch.object(remote, "export_data", with_an_update), mock.patch.object(remote, "_reconcile", reconcile):
                got = await migrate.move(None, "local", "", "")
                self.assertTrue(got["ok"], got)
                ((ran, update),) = during
                self.assertEqual(ran, 0, "an update started on a server whose bot was being moved")
                await update
            reconcile.assert_awaited_once()

    async def test_a_setting_saved_during_a_move_goes_to_where_the_bot_is_now(self) -> None:
        """It waits its turn, and by then the bot can be on another server."""
        config = SimpleNamespace(server_host="old.example")
        connect = mock.AsyncMock(side_effect=OSError("that's enough"))
        with mock.patch.object(remote, "_load", mock.AsyncMock(return_value=config)), \
                mock.patch.object(remote, "_connect", connect):
            async with remote._gate:
                saving = asyncio.create_task(remote.set_tunnel_key("tskey-new"))
                await asyncio.sleep(0.05)
                config.server_host = "new.example"
            await saving
        self.assertEqual([call.args[0].host for call in connect.await_args_list], ["new.example"])

    async def test_an_update_the_app_lost_track_of_is_ended_before_the_data_is_copied(self) -> None:
        """Closed during an update, or cut off from the server, the app leaves the script
        running there, about to start the bot again: under the copy, if a move stopped it."""
        self.authorize()
        self.group.touch()
        self.assertTrue((await self.deploy())["ok"])
        script = self.home / "olisar" / "olisar-update.sh"
        script.write_text(UPDATE_IN_ITS_PULL)
        self.addCleanup(subprocess.run, ["pkill", "-f", str(script).replace(".sh", "[.]sh")])
        server = remote.server_of(await remote._load())
        conn = await remote._connect(server)
        try:
            update = await conn.create_process("bash ~/olisar/olisar-update.sh")
            update.stdin.write_eof()
            async with asyncio.timeout(20):
                while not (self.home / "pulling").exists():
                    await asyncio.sleep(0.05)
            with mock.patch.object(remote, "_volume_name", mock.AsyncMock(return_value="olisar_olisar-data")):
                await remote.export_data(server, self.home.parent / "staging")
            calls = self.docker_calls()
            self.assertIn("update ended", calls, "the update was left running")
            self.assertEqual((await asyncio.wait_for(update.wait(), 20)).exit_status, 143)
        finally:
            conn.close()
        if shutil.which("flock"):  # without it there's nothing to wait on, as for the script itself
            ended = calls.index("update ended")
            self.assertEqual([c for c in calls[:ended] if "compose stop" in c], [], "the bot was stopped under the update")
            self.assertIn("compose stop", calls[ended + 1])

    async def test_a_deploy_that_fails_is_told_in_a_sentence(self) -> None:
        self.authorize()
        self.group.touch()
        real = remote._asset

        def script(name: str) -> str:
            """The update script, on a server where the new container never gets healthy."""
            report = '{"ok": false, "status": "unhealthy", "message": "v9.9.9 failed", "tag": "v9.9.9"}'
            return f"cd ~/olisar; echo '{report}' > last-update.json; echo 'Traceback: no'; exit 1\n" if name.endswith(".sh") else real(name)

        with mock.patch.object(remote, "_asset", script):
            got = await self.deploy()
        self.assertEqual((got["ok"], got["platform"]), (False, got["platform"]))
        self.assertEqual(got["error"], "Olisar is installed on the server, but it didn't start. Its log is below.")
        self.assertIn("Traceback: no", got["log"])

    # ── what's already there ─────────────────────────────────────────────────

    async def test_a_directory_that_isnt_ours_is_never_written_to(self) -> None:
        self.authorize()
        self.group.touch()
        clone = self.home / "olisar"
        (clone / ".git").mkdir(parents=True)
        (clone / ".env").write_text("DISCORD_CLIENT_ID=111\n")  # this very bot's, being developed
        (clone / "docker-compose.yml").write_text("services: {bot: {build: .}}\n")
        before = {p: p.stat().st_mtime_ns for p in [clone, *clone.rglob("*")]}
        self.assertEqual((await self.check())["bots"], 0)
        got = await self.deploy()
        self.assertEqual((got["ok"], got["app_dir"]), (True, "olisar-sam"), got)
        self.assertEqual({p: p.stat().st_mtime_ns for p in [clone, *clone.rglob("*")]}, before)

    async def test_what_counts_as_ours(self) -> None:
        self.authorize()
        self.group.touch()
        for name, files in {
            "olisar": {".env": "DISCORD_CLIENT_ID=1", "docker-compose.yml": "image: ghcr.io/gcrft123/olisar@sha256:a"},
            "olisar-a": {".env": "DISCORD_CLIENT_ID=2", "olisar-update.sh": ""},  # a deploy that stopped partway
            "olisar-b": {".olisar-owner": "abc123", "notes.txt": ""},
            "olisar-c": {".env": "X=1", "main.py": ""},
            "olisar-d": {},  # empty: nothing of anyone's
        }.items():
            (self.home / name).mkdir()
            for file, text in files.items():
                (self.home / name / file).write_text(text + "\n")
        (self.home / "olisar-e").write_text("a file")
        # Another account's install, under a name Compose would mix up with ours.
        self.projects.write_text(f"olisar-f|/home/kim/olisar-f\nolisar|{self.home}/olisar\nblog|/srv/blog\n")
        conn = await remote._connect(machine.Target("127.0.0.1", "sam", self.port))
        try:
            installs, taken = await remote._scan(conn)
        finally:
            conn.close()
        self.assertEqual([i["dir"] for i in installs], ["olisar", "olisar-a", "olisar-b"])
        self.assertEqual(taken, {"olisar-c", "olisar-e", "olisar-f"})
        chosen = remote.choose_app_dir(installs, client_id="9", own="olisar-f", taken=taken)
        self.assertNotIn(chosen, {i["dir"] for i in installs} | taken)

    async def test_a_server_from_before_ports_is_on_22(self) -> None:
        """The column is added to a database that never had it, by the migration at startup."""
        from sqlalchemy import text

        from olisar.db.engine import session_scope
        from tests.schema import create_schema

        await runtime_config.save(server_host="box", server_ssh_user="sam")
        async with session_scope() as session:
            await session.execute(text("ALTER TABLE app_config DROP COLUMN server_ssh_port"))
        await create_schema()
        runtime_config.invalidate()
        self.assertEqual(remote.server_of(await remote._load()), machine.Target("box", "sam", 22))

    # ── over HTTP ────────────────────────────────────────────────────────────

    async def test_the_password_doesnt_come_back_from_the_api(self) -> None:
        from api.routers import instance, server
        from api.trust import require_local_request

        app = FastAPI()
        app.include_router(server.router)
        app.include_router(instance.router)
        app.dependency_overrides[require_local_request] = lambda: None
        app.dependency_overrides[instance.require_gateway] = lambda: None
        where = {"host": "127.0.0.1", "user": "sam", "port": self.port, "password": PASSWORD}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bot") as c:
            async def post(path: str, body, status: int = 200) -> dict:
                r = await c.post(path, json=body)
                self.answers.append(r.text)
                self.assertEqual(r.status_code, status, r.text)
                return r.json()

            self.assertTrue((await post("/api/server/check", where))["ok"])
            for path in ("/api/server/check", "/api/server/deploy", "/api/server/connect", "/api/instance/move"):
                for bad in (
                    {**where, "port": [1]}, {**where, "host": {"a": PASSWORD}}, {**where, "password": [PASSWORD]},
                    {**where, "host": f"sam:{PASSWORD}@box", "env": "", "target": "server"}, [where], PASSWORD,
                ):
                    got = await post(path, bad)
                    self.assertFalse(got["ok"], (path, got))
                    self.assertTrue(got["error"])
            bad_port = await post("/api/server/check", {**where, "port": "ssh"})
            self.assertIn("port has to be a number", bad_port["error"])
            r = await c.post("/api/server/deploy", content=b'{"password": "' + PASSWORD.encode())
            self.answers.append(r.text)
            self.assertFalse(r.json()["ok"])
            self.assertEqual((await c.get("/api/instance")).json()["server_port"], 22)
            # Bodies without a server in them still get FastAPI's own answer.
            await post("/api/server/power", {}, status=422)
        self.answers.append(repr(server.DeployIn(**where, env="x")))
        self.answers.append(str(server.DeployIn(**where, env="x").model_dump()))

    async def test_the_gateway_passes_the_password_on_and_nowhere_else(self) -> None:
        from api.trust import require_local_request

        sent = []

        async def internal(worker, method, path, *, json=None, timeout=10.0):
            sent.append((worker, method, path, json))
            return {"ok": True}

        pool = mock.Mock()
        pool.get = lambda pid: pid
        app = FastAPI()
        app.include_router(gateway._bots_router(pool))
        app.dependency_overrides[require_local_request] = lambda: None
        where = {"host": "box", "user": "sam", "port": 2222, "password": PASSWORD}
        with mock.patch.object(gateway, "internal", internal), \
                mock.patch.object(gateway.profiles, "get", lambda pid: {"id": pid}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as c:
                self.assertTrue((await c.post("/api/bots/b1/check-server", json=where)).json()["ok"])
                self.assertTrue((await c.post("/api/bots/b1/move", json={**where, "target": "server"})).json()["ok"])
                for path in ("check-server", "move"):
                    r = await c.post(f"/api/bots/b1/{path}", json={**where, "password": {"p": PASSWORD}})
                    self.answers.append(r.text)
                    self.assertFalse(r.json()["ok"])
        self.assertEqual(sent, [
            ("b1", "POST", "/api/server/check", where),
            ("b1", "POST", "/api/instance/move", {**where, "target": "server"}),
        ])


if __name__ == "__main__":
    unittest.main()
