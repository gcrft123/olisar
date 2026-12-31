"""A bot on a Mac or a Windows PC that's its server: the part the app does over SSH.

There the bot is the desktop app's own backend, running as an ordinary process. A small
supervisor script per account (``supervise.sh``, ``supervise.ps1``) keeps every bot in the home
folder running, and the system starts that at startup with nobody signed in: launchd on a Mac, a
scheduled task on Windows. Adding it is the only step that needs an administrator, once per
account. Everything about a bot itself is done by :mod:`olisar.runtime.server_tool`, which is in
the release the bot runs; this module puts releases there and asks it.

``MACOS`` and ``WINDOWS`` have the methods of ``remote._Linux``, so :mod:`olisar.runtime.remote`
uses all three alike. Files are read and written over SFTP, which works the same on both, and
nothing secret is ever in a command or a script.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import plistlib
import re
import secrets
import shlex
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from olisar import updates
from olisar.lazy import lazy
from olisar.runtime import machine, ssh
from olisar.runtime.server_tool import MARK, parse_env
from olisar.runtime.tunnel import tunnel_problem
from olisar.versioning import display, is_newer

if TYPE_CHECKING:
    import asyncssh
else:
    asyncssh = lazy("asyncssh")

log = logging.getLogger("olisar.remote")

FACTS_MARK = "__OLISAR_FACTS__"
NOT_THERE = "__OLISAR_NO_INSTALL__"
SUPERVISOR_DIR = ".olisar-server"
_NAME_RE = re.compile(r"^olisar(-[a-z0-9]{1,32})?$")  # remote.valid_app_dir's rule
_JUNK = {".DS_Store", "desktop.ini", ".", ".."}


def is_windows(conn) -> bool:
    """Whether an SSH server introduced itself as the one Windows comes with."""
    read = getattr(conn, "get_extra_info", None)
    return "OpenSSH_for_Windows" in str(read("server_version") if read else "")


def parse_json(text: str) -> dict:
    """A small JSON file's object, or ``{}`` if it's missing or malformed."""
    try:
        parsed = json.loads(text.strip() or "{}")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


@dataclass(frozen=True)
class Facts:
    """What the facts scripts print, as they print it: "1" for a yes, "" for a no."""

    version: str = ""        # macOS's, or Windows' build number
    os: str = ""             # Windows' name for itself
    arch: str = ""
    user: str = ""
    home: str = ""
    admin: str = ""
    root: str = ""           # Mac: root | ok (sudo asks for nothing) | password
    service: str = ""        # the supervisor starts with the system already
    filevault: str = ""
    laptop: str = ""
    free_kb: str = ""
    sudo_password: str = ""  # as machine.Facts has it


class _Native:
    """What the two systems have in common."""

    PLATFORM = ""
    SYSTEM = ""
    SUPERVISOR = ""
    SETTING_UP = "Setting the server up to start Olisar by itself…"
    # So nobody else with an account there can read a bot's token. Windows keeps a home folder
    # to its owner, and has no such modes.
    FOLDER: int | None = None
    PRIVATE: int | None = None

    # ── what each system does its own way ────────────────────────────────────────

    async def run(self, conn, script: str, *, timeout: float) -> str:
        """Run ``script`` and return what it printed. Raises with what it complained about."""
        raise NotImplementedError

    async def facts(self, conn, password: str) -> Facts | None:
        raise NotImplementedError

    def assess(self, facts: Facts | None, *, bots: int = 0) -> dict:
        """``machine.assess`` for this system, in the same shape."""
        raise NotImplementedError

    async def add_service(self, conn, facts: Facts, password: str) -> None:
        raise NotImplementedError

    def tool_script(self, app_dir: str, release: str, args: list[str]) -> str:
        """Run ``olisar-backend --server-tool`` on ``~/<app_dir>`` from ``release``, or from the
        one it's on, or print ``NOT_THERE``."""
        raise NotImplementedError

    async def bundle_name(self, conn) -> str:
        raise NotImplementedError

    def fetch_script(self, app_dir: str, tag: str, url: str, sha256: str) -> str:
        """Download the release at ``url`` and unpack it to ``app/<tag>``, all or nothing."""
        raise NotImplementedError

    # ── files ────────────────────────────────────────────────────────────────────
    # A relative path is one in the account's home folder.

    async def _get(self, sftp, path: str) -> str:
        try:
            async with sftp.open(path, "rb") as f:
                return (await f.read()).decode("utf-8", "replace")
        except asyncssh.SFTPError:
            return ""

    async def _put(self, sftp, path: str, text: str) -> None:
        """Replace a file in one step, readable by this account only."""
        tmp = f"{path}.{secrets.token_hex(4)}.tmp"
        async with sftp.open(tmp, "wb", asyncssh.SFTPAttrs(permissions=self.PRIVATE)) as f:
            await f.write(text.encode())
        try:
            await sftp.posix_rename(tmp, path)
        except asyncssh.SFTPError:
            if await sftp.exists(path):
                await sftp.remove(path)
            await sftp.rename(tmp, path)

    async def read_file(self, conn, path: str) -> str:
        async with conn.start_sftp_client() as sftp:
            return await asyncio.wait_for(self._get(sftp, path), timeout=30)

    async def read_json(self, conn, path: str) -> dict:
        return parse_json(await self.read_file(conn, path))

    async def write_env(self, conn, app_dir: str, text: str) -> None:
        async with conn.start_sftp_client() as sftp:
            await self._put(sftp, f"{app_dir}/.env", text)

    async def mark_owner(self, conn, app_dir: str, owner: str, *, make: bool = False, if_unmarked: bool = False) -> None:
        async with conn.start_sftp_client() as sftp:
            if make and not await sftp.isdir(app_dir):
                await sftp.mkdir(app_dir, asyncssh.SFTPAttrs(permissions=self.FOLDER))
            mark = f"{app_dir}/.olisar-owner"
            if not owner or (if_unmarked and (not await sftp.isdir(app_dir) or await self._get(sftp, mark))):
                return
            await self._put(sftp, mark, owner)

    async def scan(self, conn) -> tuple[list[dict], set[str]]:
        """As ``remote._scan``. A folder is an install when it has our owner mark, which a
        deploy writes first, or a ``server.json``; an empty one is free, and anything else is
        somebody's. ``compose`` is whether something has been deployed in it."""
        installs, taken = [], set()
        async with conn.start_sftp_client() as sftp:
            for entry in await sftp.readdir("."):
                name = str(entry.filename)
                # These file systems ignore case: a folder called Olisar is ~/olisar.
                if not _NAME_RE.match(name.lower()):
                    continue
                try:
                    inside = set(await sftp.listdir(name)) - _JUNK
                except asyncssh.SFTPError:  # a file, or not readable
                    taken.add(name.lower())
                    continue
                owner = re.sub(r"[^a-f0-9]", "", await self._get(sftp, f"{name}/.olisar-owner"))[:64]
                deployed = "server.json" in inside
                if name != name.lower() or not (owner or deployed):
                    if inside:
                        taken.add(name.lower())
                    continue
                env = parse_env(await self._get(sftp, f"{name}/.env"))
                installs.append({
                    "dir": name, "client_id": env.get("DISCORD_CLIENT_ID", ""),
                    "node": env.get("OLISAR_FUNNEL_HOSTNAME", ""), "compose": deployed, "owner": owner,
                })
        return installs, taken

    # ── getting the server ready ─────────────────────────────────────────────────

    async def inspect(self, conn, password: str) -> tuple[Facts | None, dict, list[dict] | None]:
        facts = await self.facts(conn, password)
        installs = [i for i in (await self.scan(conn))[0] if i["compose"]] if facts else None
        return facts, self.assess(facts, bots=len(installs or [])), installs

    @staticmethod
    def cant_be_driven(facts: Facts) -> bool:
        return not facts.service

    async def set_up(self, conn, server, facts: Facts, will: list[str], password: str):
        """Have the system start the supervisor, now and at startup."""
        await self._install_supervisor(conn)
        await self.add_service(conn, facts, password)
        return conn

    async def install_managed(self, conn, app_dir: str) -> None:
        await self._install_supervisor(conn)

    async def _install_supervisor(self, conn) -> None:
        """This build's supervisor script. One that's running carries on as it was until the
        server restarts, so a new one has to be able to follow an old one."""
        body = (Path(__file__).parent / self.SUPERVISOR).read_text("utf-8")
        path = f"{SUPERVISOR_DIR}/{self.SUPERVISOR}"
        async with conn.start_sftp_client() as sftp:
            if await self._get(sftp, path) == body:
                return
            if not await sftp.isdir(SUPERVISOR_DIR):
                await sftp.mkdir(SUPERVISOR_DIR, asyncssh.SFTPAttrs(permissions=self.FOLDER))
            await self._put(sftp, path, body)

    def _refuse(self, facts: Facts | None, stage: str, error: str, **more) -> dict:
        return {
            "ok": False, "stage": stage, "error": error, "needs_password": False, "fix": "", "will": [], "notes": [],
            "machine": self.machine_of(facts) if facts else None, **more,
        }

    def _ready(self, facts: Facts) -> dict:
        return {
            "ok": True, "stage": "ready", "error": "", "needs_password": False, "fix": "",
            "machine": self.machine_of(facts), "will": self.will(facts), "notes": self.notes(facts),
        }

    def machine_of(self, facts: Facts) -> dict:
        return {
            "platform": self.PLATFORM, "os": facts.os,
            "arch": {"x86_64": "x86-64", "AMD64": "x86-64", "ARM64": "arm64"}.get(facts.arch, facts.arch),
            "docker": "", "free_gb": int(self._free_gb(facts) or 0),
        }

    @staticmethod
    def will(facts: Facts) -> list[str]:
        return [] if facts.service else ["start_at_boot", "keep_awake"]

    def notes(self, facts: Facts) -> list[str]:
        notes = []
        if facts.filevault:
            notes.append("FileVault is on, so after a restart the bot starts once someone unlocks this Mac.")
        if facts.laptop:
            notes.append("Closing the lid puts it to sleep, and the bot stops until it's opened.")
        return notes

    @staticmethod
    def _free_gb(facts: Facts) -> float | None:
        return int(facts.free_kb) * 1024 / 1e9 if facts.free_kb.isdigit() else None

    def _short_of_space(self, facts: Facts, bots: int) -> str:
        free, least = self._free_gb(facts), machine.MIN_FREE_GB_INSTALLED if bots else machine.MIN_FREE_GB
        if free is None or free >= least:
            return ""
        return f"There's {free:.1f} GB free on this server, and Olisar needs {least} GB. Free up some space, then check again."

    # ── asking the bot's server tool ─────────────────────────────────────────────

    async def _tool(self, conn, app_dir: str, *args: str, timeout: float, release: str = "") -> dict | None:
        """What the server tool answered, or None when no bot is deployed in ``~/<app_dir>``."""
        out = await self.run(conn, self.tool_script(app_dir, release, list(args)), timeout=timeout)
        for line in reversed(out.splitlines()):
            if line.startswith(MARK):
                return parse_json(line[len(MARK):])
        if NOT_THERE in out:
            return None
        raise RuntimeError(f"Olisar on the server didn't answer:\n{out.strip()[-800:]}")

    async def _done(self, conn, app_dir: str, *args: str, timeout: float) -> None:
        answer = await self._tool(conn, app_dir, *args, timeout=timeout)
        if answer is None:
            raise RuntimeError("There's no Olisar install on the server.")
        if not answer.get("ok"):
            raise RuntimeError(answer.get("error") or "Olisar on the server couldn't do that.")

    async def probe(self, conn, app_dir: str) -> dict:
        """As ``remote.parse_probe``. A release here is known by its tag alone."""
        found = await self._tool(conn, app_dir, "status", timeout=45) or {}
        running = found.get("state") == "running"
        published = found.get("published") or {}
        error, url = str(published.get("tunnel_error") or ""), str(published.get("public_url") or "").rstrip("/")
        if error or not url.startswith("https://"):
            url = ""
        on = published.get("bot_running")
        return {
            "running": running, "state": found.get("state", ""), "health": found.get("health", ""),
            "started_at": found.get("started_at", ""), "health_at": found.get("health_at", ""),
            "version": found.get("version", ""), "revision": "", "digest": "", "url": url,
            "console_error": tunnel_problem(error) if running and not url else "",
            "logs": str(found.get("logs") or "").strip()[-4000:],
            "bot_running": on if running and isinstance(on, bool) else None,
            "applying": str(found.get("applying") or ""),
        }

    async def power(self, conn, app_dir: str, action: str) -> None:
        await self._done(conn, app_dir, "power", action, timeout=120)

    async def stop_if_there(self, conn, app_dir: str) -> None:
        answer = await self._tool(conn, app_dir, "power", "stop", timeout=120)
        if answer and not answer.get("ok"):
            raise RuntimeError(answer.get("error") or "Olisar on the server couldn't do that.")

    async def recreate(self, conn, app_dir: str) -> None:
        await self._done(conn, app_dir, "power", "restart", timeout=120)

    async def bot_on(self, conn, app_dir: str) -> tuple[str, str]:
        answer = await self._tool(conn, app_dir, "bot-on", timeout=40)
        return json.dumps(answer or {"ok": False, "error": "No Olisar install on the server."}), ""

    async def activity(self, conn, app_dir: str, timeout: float) -> tuple[str, str]:
        answer = await self._tool(conn, app_dir, "activity", timeout=timeout)
        return NOT_THERE if answer is None else json.dumps(answer), ""

    async def logs(self, conn, app_dir: str, which: str, lines: int) -> str:
        answer = await self._tool(conn, app_dir, "logs", which, str(lines), timeout=40) or {}
        return str(answer.get("logs") or "")

    async def stop_for_export(self, conn, app_dir: str) -> str:
        await self._done(conn, app_dir, "power", "stop", timeout=120)
        return "data"

    async def stop_for_import(self, conn, app_dir: str) -> None:
        await self._done(conn, app_dir, "power", "stop", timeout=120)
        async with conn.start_sftp_client() as sftp:
            if await sftp.exists(f"{app_dir}/import"):
                await sftp.rmtree(f"{app_dir}/import")
            await sftp.mkdir(f"{app_dir}/import", asyncssh.SFTPAttrs(permissions=self.FOLDER))

    async def load_import(self, conn, app_dir: str) -> None:
        await self._done(conn, app_dir, "import", timeout=600)

    # ── releases ─────────────────────────────────────────────────────────────────

    async def start_release(self, conn, app_dir: str, tag: str) -> str:
        result = await self._apply(conn, app_dir, tag, start=True, timeout=1500)
        if not result.get("ok"):
            raise NotStarted(result, str(result.get("log") or ""))
        return str(result.get("message") or "")

    async def update(self, conn, app_dir: str, tag: str) -> tuple[dict, str, bool]:
        result = await self._apply(conn, app_dir, tag, start=False, timeout=2400)
        return result, "\n".join(filter(None, (result.get("message"), result.get("log")))), bool(result.get("ok"))

    async def _apply(self, conn, app_dir: str, tag: str, *, start: bool, timeout: float) -> dict:
        """Put ``tag`` on the server: download it if the bot isn't on it or past it, and have it
        switch the bot over. Returns ``last-update.json``'s fields, with olisar-update.sh's
        statuses for a release that couldn't be had."""
        async with conn.start_sftp_client() as sftp:
            current = str(parse_json(await self._get(sftp, f"{app_dir}/server.json")).get("tag") or "")
            on = bool(current) and not await sftp.exists(f"{app_dir}/off")
            release = "" if current and not is_newer(tag, current) else tag
            cut_off = {} if release else parse_json(await self._get(sftp, f"{app_dir}/applying.json"))
            if release:
                try:
                    if on:  # the console it's still serving says "Updating…"
                        await self._put(sftp, f"{app_dir}/data/updating.json", json.dumps({"tag": tag, "at": _now()}))
                    name = await self.bundle_name(conn)
                    asset = await updates.release_asset(tag, name)
                    if asset is None:
                        raise _NoRelease(f"Olisar {display(tag)} doesn't have a version for {self.SYSTEM} servers yet.")
                    await self.run(conn, self.fetch_script(app_dir, tag, asset["url"], asset["sha256"]), timeout=timeout)
                except Exception as exc:  # noqa: BLE001 — an answer, like the script's
                    with contextlib.suppress(asyncssh.SFTPError):
                        await sftp.remove(f"{app_dir}/data/updating.json")
                    return {
                        "ok": False, "status": "no-release" if isinstance(exc, _NoRelease) else "pull-failed",
                        "message": (why := str(exc) or "The server took too long to download Olisar."), "tag": tag,
                        "reason": why,
                    }
        # An update to the release it's on that was cut off is finished by the release before
        # it when that one knows how, since the new one may be too broken to run even its tool.
        before = cut_off.get("before") if cut_off.get("tag") == current else None
        if isinstance(before, dict) and before.get("tag"):
            with contextlib.suppress(Exception):
                if ((await self._tool(conn, app_dir, "status", timeout=45, release=str(before["tag"]))) or {}).get("applying"):
                    release = str(before["tag"])
        args = ["apply", "--tag", tag, *(["--start"] if start else [])]
        result = await self._tool(conn, app_dir, *args, timeout=timeout, release=release)
        if result is None:
            raise RuntimeError(f"Olisar's files are missing from ~/{app_dir} on the server.")
        if "status" not in result:  # it raised
            raise RuntimeError(result.get("error") or "The update did not complete.")
        return result


class _NoRelease(RuntimeError):
    pass


class NotStarted(RuntimeError):
    """A deploy that reached the server and didn't end with the bot running. The message is ready
    to show; ``log`` is what the server printed."""

    def __init__(self, result: dict, log: str) -> None:
        self.log = log.strip()
        status, message = result.get("status"), str(result.get("message") or "")
        release = f"Olisar {display(result.get('tag'))}".strip()
        below = " Its log is below." if self.log else ""
        super().__init__(result.get("reason") or {
            "unhealthy": f"Olisar is installed on the server, but it didn't start.{below}",
            "rolled-back": f"{release} didn't start on the server, so the server went back to the release it had.{below}",
            "rollback-unhealthy": f"{release} didn't start on the server, and neither did the release it had before.{below}",
            "up-failed": "Docker couldn't start Olisar on the server. What it said is below.",
            "pull-failed": f"The server couldn't download {release}. Check its internet connection and try again.",
            "no-digest": f"The server couldn't download {release}. Check its internet connection and try again.",
        }.get(status) or message or f"Olisar didn't start on the server.{below}")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_facts(out: str) -> Facts | None:
    if FACTS_MARK not in out:
        return None
    found = dict(line.split("=", 1) for line in out.split(FACTS_MARK, 1)[1].splitlines() if "=" in line)
    return Facts(**{k: v.strip() for k, v in found.items() if k in Facts.__dataclass_fields__})


# ── macOS ────────────────────────────────────────────────────────────────────────

MACOS_NEEDS = 13  # what the bundle's Python runs on

# An account's long name can be anything; this uses its short one, as launchd's UserName does.
_MAC_FACTS = f"""say() {{ printf '%s=%s\\n' "$1" "$(printf '%s' "$2" | tr '\\r\\n' '  ')"; }}
echo {FACTS_MARK}
say version "$(sw_vers -productVersion)"
say arch "$(uname -m)"
user="$(id -un)"
say user "$user"
say home "$HOME"
case " $(id -Gn) " in *" admin "*) say admin 1 ;; esac
if [ "$(id -u)" -eq 0 ]; then say root root
elif sudo -n true >/dev/null 2>&1; then say root ok
else say root password; fi
label="com.olisar.server.$user"
if [ -f "@DAEMONS@/$label.plist" ] && launchctl print "system/$label" >/dev/null 2>&1; then say service 1; fi
case "$(fdesetup status 2>/dev/null)" in *"FileVault is On"*) say filevault 1 ;; esac
case "$(pmset -g batt 2>/dev/null)" in *InternalBattery*) say laptop 1 ;; esac
say free_kb "$(df -Pk "$HOME" | awk 'NR==2 {{ for (i = 2; i <= NF; i++) if ($i ~ /^[0-9]+%$/) {{ print $(i-1); exit }} }}')"
"""


def _label(facts: Facts) -> str:
    return f"com.olisar.server.{facts.user}"


def _plist(facts: Facts) -> dict:
    script = f"{facts.home}/{SUPERVISOR_DIR}/supervise.sh"
    return {
        "Label": _label(facts), "UserName": facts.user, "ProgramArguments": ["/bin/bash", script],
        "EnvironmentVariables": {"HOME": facts.home}, "RunAtLoad": True, "KeepAlive": True,
        # Not Background, which has macOS slow the bot down.
        "ProcessType": "Interactive",
        # A bot gets 20 seconds to sign out of Discord and stop Tailscale.
        "ExitTimeOut": 30,
    }


def _one_line_plist(facts: Facts) -> str:
    """The same plist without a line break, for a command to paste."""
    def value(v) -> str:
        if v is True:
            return "<true/>"
        if isinstance(v, int):
            return f"<integer>{v}</integer>"
        if isinstance(v, list):
            return f"<array>{''.join(map(value, v))}</array>"
        if isinstance(v, dict):
            return f"<dict>{''.join(f'<key>{escape(k)}</key>{value(x)}' for k, x in v.items())}</dict>"
        return f"<string>{escape(v)}</string>"

    return f'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0">{value(_plist(facts))}</plist>'


class _Mac(_Native):
    PLATFORM = "macos"
    SYSTEM = "macOS"
    SUPERVISOR = "supervise.sh"
    DAEMONS = "/Library/LaunchDaemons"
    FOLDER = 0o700
    PRIVATE = 0o600

    async def run(self, conn, script: str, *, timeout: float) -> str:
        r = await ssh.bash(conn, script, timeout=timeout)
        if r.exit_status != 0:
            raise RuntimeError((r.stderr or r.stdout).strip()[-800:] or f"A command failed on the server ({r.exit_status}).")
        return r.stdout

    async def authorize(self, conn, pubkey: str) -> bool:
        r = await ssh.bash(conn, machine.authorize_script(pubkey), timeout=30, shell="sh")
        return r.exit_status == 0

    async def facts(self, conn, password: str) -> Facts | None:
        facts = _parse_facts((await ssh.bash(conn, _MAC_FACTS.replace("@DAEMONS@", self.DAEMONS), timeout=40)).stdout)
        if facts is None:
            return None
        facts = replace(facts, os=f"macOS {facts.version}")
        if password and facts.root == "password" and not facts.service:
            r = await ssh.as_root(conn, f"echo {machine.ROOT_MARK}", password=password, timeout=30)
            facts = replace(facts, sudo_password=machine.sudo_verdict(r.stdout, r.stderr))
        return facts

    def assess(self, facts: Facts | None, *, bots: int = 0) -> dict:
        if facts is None:
            return self._refuse(None, "system", "Olisar signed in, but couldn't run commands there. It needs an account with a normal shell.")
        major = facts.version.split(".")[0]
        if major.isdigit() and int(major) < MACOS_NEEDS:
            return self._refuse(facts, "system", f"Olisar needs macOS {MACOS_NEEDS} or later, and this Mac runs {facts.os}.")
        if error := self._short_of_space(facts, bots):
            return self._refuse(facts, "system", error)
        if facts.service or facts.root != "password" or facts.sudo_password == "ok":
            return self._ready(facts)
        task = "Olisar has to add a service that starts it when the Mac starts up"
        more = {"fix": self.fix_command(facts), "will": self.will(facts), "notes": self.notes(facts)}
        if not facts.admin or facts.sudo_password == "denied":
            return self._refuse(
                facts, "access", f"{task}, and {facts.user} isn't an administrator on it. Run this from an administrator's account, then check again.",
                **more,
            )
        if facts.sudo_password == "wrong":
            return self._refuse(facts, "access", f"{task}, and the Mac didn't accept that password.", **{**more, "needs_password": True})
        if facts.sudo_password:
            return self._refuse(facts, "access", f"{task}, but sudo didn't work on it. Run this on the Mac, then check again.", **more)
        return self._refuse(facts, "access", f"{task}, and that takes the password of {facts.user}.", **{**more, "needs_password": True})

    def fix_command(self, facts: Facts) -> str:
        path = shlex.quote(f"{self.DAEMONS}/{_label(facts)}.plist")
        return (
            f"printf %s {shlex.quote(_one_line_plist(facts))} | sudo tee {path} >/dev/null && "
            f"sudo chmod 644 {path} && sudo launchctl bootstrap system {path}"
        )

    async def add_service(self, conn, facts: Facts, password: str) -> None:
        label, path = shlex.quote(f"system/{_label(facts)}"), shlex.quote(f"{self.DAEMONS}/{_label(facts)}.plist")
        blob = base64.b64encode(plistlib.dumps(_plist(facts))).decode()
        r = await ssh.as_root(
            conn,
            f"exec </dev/null; set -e; umask 022; p={path}; echo {blob} | base64 -d > \"$p.new\"; "
            'chown root:wheel "$p.new"; chmod 644 "$p.new"; mv "$p.new" "$p"\n'
            f"launchctl bootout {label} >/dev/null 2>&1 || true\n"
            f"launchctl enable {label}\n"
            # Right after a bootout, launchd refuses the same label for a moment.
            'n=0; until launchctl bootstrap system "$p" 2>/dev/null; do n=$((n + 1)); '
            '[ $n -lt 40 ] || { launchctl bootstrap system "$p"; exit 1; }; sleep 1; done\n'
            f"launchctl print {label} >/dev/null",
            password=password if facts.root == "password" else "", timeout=90,
        )
        if r.exit_status != 0:
            raise RuntimeError(f"Couldn't add Olisar's service to the Mac:\n{(r.stderr or r.stdout).strip()[-800:]}")

    def tool_script(self, app_dir: str, release: str, args: list[str]) -> str:
        tag = shlex.quote(release) if release else '"$(sed -n \'s/.*"tag": *"\\([^"]*\\)".*/\\1/p\' server.json 2>/dev/null)"'
        return (
            f"cd ~/{app_dir} 2>/dev/null || {{ echo {NOT_THERE}; exit 0; }}\n"
            f'tag={tag}; exe="$PWD/app/$tag/backend/olisar-backend"\n'
            f'if [ -z "$tag" ] || [ ! -x "$exe" ]; then echo {NOT_THERE}; exit 0; fi\n'
            f'exec "$exe" --server-tool {args[0]} "$PWD" {" ".join(map(shlex.quote, args[1:]))}'
        )

    async def bundle_name(self, conn) -> str:
        # Not ``uname -m``, which says x86_64 to a shell running under Rosetta.
        out = await self.run(conn, "sysctl -n hw.optional.arm64 2>/dev/null || true", timeout=30)
        return f"olisar-server-macos-{'arm64' if out.strip() == '1' else 'x64'}.tar.gz"

    def fetch_script(self, app_dir: str, tag: str, url: str, sha256: str) -> str:
        return f"""set -e; umask 077
cd ~/{app_dir}
to=app/{shlex.quote(tag)}
[ ! -d "$to" ] || exit 0
mkdir -p app data
T="$(mktemp -d app/.unpack.XXXXXX)"; trap 'rm -rf "$T"' EXIT
curl -fsSL --retry 2 --connect-timeout 20 --max-time 1200 -o "$T/olisar.tar.gz" {shlex.quote(url)}
[ "$(shasum -a 256 "$T/olisar.tar.gz" | cut -d' ' -f1)" = {sha256} ] || {{ echo "The download of Olisar was damaged. Try again." >&2; exit 1; }}
mkdir "$T/new"
tar -xzf "$T/olisar.tar.gz" -C "$T/new"
[ -x "$T/new/backend/olisar-backend" ] || {{ echo "The download of Olisar isn't one this Mac can run." >&2; exit 1; }}
mv "$T/new" "$to"
"""


# ── Windows ──────────────────────────────────────────────────────────────────────

WINDOWS_NEEDS = 17763       # Windows 10 1809 and Server 2019, the first with tar and curl
WINDOWS_ARM_NEEDS = 22000   # Windows 11, the first to run x64 programs on ARM
_ADMINISTRATORS = "S-1-5-32-544"  # the group's name is translated, its SID isn't


def _ps(text: str) -> str:
    """``text`` as a PowerShell string that nothing in it can end."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


def _encoded(script: str) -> str:
    """A command line that runs ``script``, a short ASCII one, from cmd and PowerShell alike."""
    return (
        "powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -OutputFormat Text -EncodedCommand "
        + base64.b64encode(script.encode("utf-16-le")).decode()
    )


def _authorize_windows(pubkey: str) -> str:
    """Add ``pubkey`` for this account, once. Windows' sshd reads the keys of every
    administrator from one file for the computer, and ignores it if anyone else can open it.
    Being one is asked of ``whoami``: a token that isn't elevated leaves the group out, and the
    key would go in a file sshd never reads."""
    return "\n".join((
        "$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'",
        f"$k={_ps(pubkey)}",
        f"$admin=(& \"$env:SystemRoot\\System32\\whoami.exe\" /groups) -match '{_ADMINISTRATORS}'",
        f"if($admin -and [Security.Principal.WindowsIdentity]::GetCurrent().Groups.Value -notcontains '{_ADMINISTRATORS}')"
        "{[Console]::Error.WriteLine('Run this in a window opened with Run as administrator.');exit 1}",
        "$d=if($admin){\"$env:ProgramData\\ssh\"}else{\"$env:USERPROFILE\\.ssh\"}",
        "$f=if($admin){\"$d\\administrators_authorized_keys\"}else{\"$d\\authorized_keys\"}",
        "$null=[IO.Directory]::CreateDirectory($d)",
        "$t=if([IO.File]::Exists($f)){[IO.File]::ReadAllText($f)}else{''}",
        "$nl=[string][char]10",
        "if(($t.Split([char]10)|%{$_.Trim()}) -notcontains $k)"
        "{if($t -and !$t.EndsWith($nl)){$k=$nl+$k};[IO.File]::AppendAllText($f,$k+$nl)}",
        "if($admin){$a=New-Object Security.AccessControl.FileSecurity;"
        "$a.SetSecurityDescriptorSddlForm('O:BAD:P(A;;FA;;;BA)(A;;FA;;;SY)');[IO.File]::SetAccessControl($f,$a)}",
    ))


def authorize_command(pubkey: str) -> str:
    """One line that adds the key, for someone at the computer to run in cmd or PowerShell."""
    return _encoded(_authorize_windows(pubkey))


_WINDOWS_FACTS = f"""$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$cv = Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion'
$os = $cv.ProductName
try {{ $os = (Get-CimInstance Win32_OperatingSystem).Caption -replace '^Microsoft ', '' }} catch {{ }}
$type = 0
try {{ $type = (Get-CimInstance Win32_ComputerSystem).PCSystemType }} catch {{ }}
$arch = if ($env:PROCESSOR_ARCHITEW6432) {{ $env:PROCESSOR_ARCHITEW6432 }} else {{ $env:PROCESSOR_ARCHITECTURE }}
$task = $null  # someone who isn't an administrator isn't let near the list
try {{ $task = Get-ScheduledTask -TaskName "Olisar server ($env:USERNAME)" -ErrorAction SilentlyContinue }} catch {{ }}
$free = (New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($env:USERPROFILE))).AvailableFreeSpace
say '{FACTS_MARK}'
say "version=$($cv.CurrentBuildNumber)"
say "os=$os"
say "arch=$arch"
say "user=$env:USERNAME"
say "home=$env:USERPROFILE"
if ($id.Groups.Value -contains '{_ADMINISTRATORS}') {{ say 'admin=1' }}
if ($task -and "$($task.State)" -eq 'Running') {{ say 'service=1' }}
if ($type -eq 2) {{ say 'laptop=1' }}
say "free_kb=$([math]::Floor($free / 1024))"
"""

# S4U: it runs with nobody signed in, and Windows doesn't keep the account's password for it.
_WINDOWS_SERVICE = r"""$name = "Olisar server ($env:USERNAME)"
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$script = Join-Path $env:USERPROFILE '@DIR@\supervise.ps1'
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
  -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$script`""
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Hidden -Priority 5 `
  -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -RestartCount 255 -RestartInterval (New-TimeSpan -Minutes 1)
$null = Register-ScheduledTask -Force -TaskName $name -Action $action -Settings $settings `
  -Trigger (New-ScheduledTaskTrigger -AtStartup) `
  -Principal (New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited)
Start-ScheduledTask -TaskName $name
foreach ($n in 1..20) {
  Start-Sleep -Milliseconds 500
  if ("$((Get-ScheduledTask -TaskName $name).State)" -eq 'Running') { return }
}
$result = (Get-ScheduledTaskInfo -TaskName $name).LastTaskResult
throw "Windows didn't start Olisar's scheduled task (result $result)."
""".replace("@DIR@", SUPERVISOR_DIR)


class _Windows(_Native):
    PLATFORM = "windows"
    SYSTEM = "Windows"
    SUPERVISOR = "supervise.ps1"

    async def run(self, conn, script: str, *, timeout: float) -> str:
        """The account's shell may be cmd, PowerShell or something else, and each reads quotes
        and stdin its own way. So the script goes over as a file, and the command is only a
        loader that reads it, deletes it and runs it."""
        name = f"olisar-{secrets.token_hex(8)}.ps1"
        body = (
            "$ErrorActionPreference = 'Stop'\n"
            "function send($to, $text) { $b = [Text.Encoding]::UTF8.GetBytes(\"$text`n\"); $to.Write($b, 0, $b.Length); $to.Flush() }\n"
            "function say($text) { send ([Console]::OpenStandardOutput()) $text }\n"
            f"try {{\n{script}\n}} catch {{\n"
            # Some messages end with where in the script it happened.
            "send ([Console]::OpenStandardError()) ($_.Exception.Message -replace '(?s)\\s*At line:\\d+ char:\\d+.*', ''); exit 1 }\n"
        )
        loader = (
            f"$ProgressPreference='SilentlyContinue';$f=\"$env:USERPROFILE\\AppData\\Local\\Temp\\{name}\";"
            "$s=[IO.File]::ReadAllText($f);[IO.File]::Delete($f);& ([ScriptBlock]::Create($s))"
        )

        async def go():
            async with conn.start_sftp_client() as sftp, sftp.open(f"AppData/Local/Temp/{name}", "wb") as f:
                await f.write(body.encode())
            return await conn.run(_encoded(loader), stdin=asyncssh.DEVNULL, check=False, errors="replace")

        r = await asyncio.wait_for(go(), timeout=timeout)
        if r.exit_status != 0:
            raise RuntimeError((r.stderr or r.stdout or "").strip()[-800:] or f"A command failed on the server ({r.exit_status}).")
        return r.stdout or ""

    async def authorize(self, conn, pubkey: str) -> bool:
        try:
            await self.run(conn, _authorize_windows(pubkey), timeout=30)
        except RuntimeError as exc:
            log.warning("couldn't add a key on the server: %s", exc)
            return False
        return True

    async def facts(self, conn, password: str) -> Facts | None:
        return _parse_facts(await self.run(conn, _WINDOWS_FACTS, timeout=40))

    def assess(self, facts: Facts | None, *, bots: int = 0) -> dict:
        if facts is None:
            return self._refuse(None, "system", "Olisar signed in, but couldn't run commands there. It needs an account that can use PowerShell.")
        build = int(facts.version) if facts.version.isdigit() else 0
        if build and build < WINDOWS_NEEDS:
            return self._refuse(
                facts, "system",
                f"Olisar needs Windows 10 version 1809, Windows Server 2019, or later. This server runs {facts.os} (build {build}).",
            )
        if facts.arch not in ("AMD64", "ARM64"):
            return self._refuse(facts, "system", f"Olisar needs a 64-bit system, and this server runs {facts.arch or 'something else'}.")
        if facts.arch == "ARM64" and build < WINDOWS_ARM_NEEDS:
            return self._refuse(facts, "system", f"On an ARM processor, Olisar needs Windows 11 or later. This server runs {facts.os}.")
        if error := self._short_of_space(facts, bots):
            return self._refuse(facts, "system", error)
        if not facts.service and not facts.admin:
            return self._refuse(
                facts, "access",
                f"Olisar has to add a service that starts it when the server starts up, and {facts.user} isn't an administrator "
                "there. Sign in with an administrator account.", will=self.will(facts), notes=self.notes(facts),
            )
        return self._ready(facts)

    async def add_service(self, conn, facts: Facts, password: str) -> None:
        try:
            await self.run(conn, _WINDOWS_SERVICE, timeout=90)
        except RuntimeError as exc:
            raise RuntimeError(f"Couldn't add Olisar's service to the server:\n{exc}") from exc

    def tool_script(self, app_dir: str, release: str, args: list[str]) -> str:
        tag = _ps(release) if release else "(Get-Content -Raw -LiteralPath \"$dir\\server.json\" | ConvertFrom-Json).tag"
        return (
            f"$dir = Join-Path $env:USERPROFILE {_ps(app_dir)}\n"
            f"if (-not [IO.File]::Exists(\"$dir\\server.json\") -and {'$false' if release else '$true'}) {{ say '{NOT_THERE}'; exit 0 }}\n"
            f"$exe = \"$dir\\app\\$({tag})\\backend\\olisar-backend.exe\"\n"
            f"if (-not [IO.File]::Exists($exe)) {{ say '{NOT_THERE}'; exit 0 }}\n"
            f"$out = & $exe --server-tool {args[0]} $dir {' '.join(map(_ps, args[1:]))}\n"
            "say ($out -join \"`n\")"
        )

    async def bundle_name(self, conn) -> str:
        return "olisar-server-windows-x64.tar.gz"  # Windows 11 on ARM runs it too

    def fetch_script(self, app_dir: str, tag: str, url: str, sha256: str) -> str:
        return f"""Set-Location -LiteralPath (Join-Path $env:USERPROFILE {_ps(app_dir)})
$to = 'app\\' + {_ps(tag)}
if (Test-Path -LiteralPath $to) {{ exit 0 }}
$tmp = "app\\.unpack-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
foreach ($d in 'app', 'data', $tmp, "$tmp\\new") {{ $null = New-Item -ItemType Directory -Force -Path $d }}
try {{
  & "$env:SystemRoot\\System32\\curl.exe" -fsSL --retry 2 --connect-timeout 20 --max-time 1200 -o "$tmp\\olisar.tar.gz" {_ps(url)}
  if ($LASTEXITCODE -ne 0) {{ throw "The server couldn't download Olisar from GitHub (curl error $LASTEXITCODE)." }}
  if ((Get-FileHash -Algorithm SHA256 -LiteralPath "$tmp\\olisar.tar.gz").Hash -ne '{sha256}') {{ throw 'The download of Olisar was damaged. Try again.' }}
  & "$env:SystemRoot\\System32\\tar.exe" -xzf "$tmp\\olisar.tar.gz" -C "$tmp\\new"
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath "$tmp\\new\\backend\\olisar-backend.exe")) {{ throw "The server couldn't unpack Olisar." }}
  # Antivirus keeps new files open while it reads them, and Windows won't move them until then.
  foreach ($n in 1..30) {{
    try {{ Move-Item -LiteralPath "$tmp\\new" -Destination $to; break }} catch {{ if ($n -eq 30) {{ throw }}; Start-Sleep -Seconds 1 }}
  }}
}} finally {{ Remove-Item -Recurse -Force -LiteralPath $tmp -ErrorAction SilentlyContinue }}
"""


MACOS = _Mac()
WINDOWS = _Windows()
