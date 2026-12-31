"""Drive a remote Olisar over SSH (the "server shared hosting" mode).

The server is a cloud VM or a machine the operator owns. On Linux the bot runs in a container,
which is what most of this file is about; a Mac or a Windows PC runs the app's own backend
instead (:mod:`olisar.runtime.native`). Everything the app can do to a server goes through the
functions here whichever it is: they get what differs from ``_on(conn)``.

The app generates its own SSH keypair once, and the private key never leaves this machine: the
operator pastes the public key when creating the VM, or gives the account's password once and
the app adds the key itself.
With that we can, with no terminal work from the operator:
  - check that a deploy would work there and say what it would change (`check`)
  - install Docker + write the .env / compose file + start the container (`deploy`)
  - start/stop it later from the in-app control panel (`power`)
  - apply the newest release whenever this client is ahead of the VM (`autoupdate`)
  - read whether it's running, recent logs, and the public URL (`status`)

One VM can run several bots. Each is its own Docker Compose project in its own directory
(``~/olisar`` for the first, ``~/olisar-<profile id>`` for the rest), so each has its own
``.env``, container, data volume and Tailscale node — the same isolation the desktop app gives
bots that run locally. A deploy finds its directory by which Discord application an install
belongs to, so redeploying a bot replaces it and deploying a different one sits alongside.

What a machine has to be like, and how the app talks itself onto one, is in
:mod:`olisar.runtime.machine`.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import secrets
import shlex
import sys
from dataclasses import replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import select

from olisar import runtime_config, updates
from olisar.db.engine import session_scope
from olisar.db.models import AppConfig
from olisar.lazy import lazy
from olisar.runtime import machine, native
from olisar.runtime.machine import DEFAULT_PORT, DEFAULT_USER, ConnectFailed, Target, parse_target
from olisar.runtime.server_tool import NODE_STATE, parse_env
from olisar.runtime.ssh import as_root as _as_root
from olisar.runtime.ssh import bash as _bash
from olisar.runtime.tunnel import tunnel_problem
from olisar.updates import UNKNOWN_VERSION, current_version
from olisar.versioning import display, is_newer, parse, same_version

if TYPE_CHECKING:
    import asyncssh
else:
    asyncssh = lazy("asyncssh")

log = logging.getLogger("olisar.remote")

APP_DIR = "olisar"          # ~/olisar holds the first bot's .env + docker-compose.yml
# Every other bot on the same VM gets ``~/olisar-<suffix>``. The name reaches shell commands,
# so anything that doesn't match this is refused rather than quoted.
_APP_DIR_RE = re.compile(r"^olisar(-[a-z0-9]{1,32})?$")
CONNECT_TIMEOUT = 20        # seconds to establish the SSH connection
CHECK_TIMEOUT = 55          # the whole of `check`, which the console gives 60
KEEPALIVE_INTERVAL = 15     # seconds between SSH keepalives (4 unanswered = dead)
# Seconds to wait for a recreated container to pass its first healthcheck: what the update script
# gives it. A small machine can take over three minutes to start one.
SETTLE_TIMEOUT = 420
_TSNET_RE = re.compile(r"https://[\w.-]+\.ts\.net")

# The container mounts the olisar-data volume here, so the VM's DB + uploads live at these
# paths (used by the cross-host data migration; see olisar.runtime.migrate).
VM_DATA_DIR = "/var/lib/olisar"
VM_DB = f"{VM_DATA_DIR}/olisar.db"
VM_KB = f"{VM_DATA_DIR}/kb_uploads"
_HELPER_IMAGE = "alpine"    # tiny image to read/write the named volume while stopped

# The one file the app owns on the VM. It's (re)installed on every deploy AND every
# connect, so a VM set up by an older client picks up the current script instead of
# silently drifting — it used to be written once at deploy and never again.
# `.env` is deliberately NOT managed: it holds secrets the operator may have edited.
UPDATE_SCRIPT = "olisar-update.sh"

# systemd units an older client installed alongside it, to run that script on a daily
# timer. Updates are the client's job now (see ``autoupdate``), so these are removed
# wherever they're still armed — otherwise a VM keeps a second, invisible updater that
# can move it to a release the operator's app knows nothing about.
_RETIRED_UNITS = ("olisar-update.timer", "olisar-update.service")

# The compose file itself is written by olisar-update.sh, pinned to an immutable digest —
# so "what is deployed" is a fact on disk rather than whatever :latest resolved to.


def _asset(name: str) -> str:
    """Read a ``deploy/`` asset that gets installed onto the VM. Resolves inside a
    PyInstaller bundle (backend.spec ships them under ``deploy/``) and from source."""
    for base in (
        Path(getattr(sys, "_MEIPASS", "")) / "deploy",
        Path(__file__).resolve().parents[2] / "deploy",
    ):
        candidate = base / name
        if candidate.exists():
            return candidate.read_text("utf-8")
    raise RuntimeError(f"missing deploy asset: {name}")


async def _load() -> AppConfig | None:
    async with session_scope() as session:
        return await session.scalar(select(AppConfig).where(AppConfig.id == 1))


def server_of(cfg: AppConfig) -> Target:
    """The server this bot runs on."""
    return Target(
        (cfg.server_host or "").strip(),
        getattr(cfg, "server_ssh_user", "") or DEFAULT_USER,
        getattr(cfg, "server_ssh_port", 0) or DEFAULT_PORT,
    )


def valid_app_dir(name: str) -> bool:
    return bool(_APP_DIR_RE.match(name or ""))


def app_dir_of(cfg: AppConfig | None) -> str:
    """The VM directory this bot's install lives in. Blank — every VM set up before one could
    host several bots — is the original ``~/olisar``."""
    return app_dir_of_name(getattr(cfg, "server_app_dir", "") if cfg is not None else "")


def app_dir_of_name(name: str | None) -> str:
    name = (name or "").strip()
    return name if valid_app_dir(name) else APP_DIR


def _own_app_dir() -> str:
    """The directory a bot claims on a VM whose ``~/olisar`` already belongs to another bot."""
    raw = (os.environ.get("OLISAR_PROFILE_ID") or "").lower()
    suffix = re.sub(r"[^a-z0-9]", "", raw)[:32] or secrets.token_hex(4)
    return f"{APP_DIR}-{suffix}"


# ── which installs a VM already has ──────────────────────────────────────────────

# A name is ours to write in when nothing is there, or when what's there is an install: it has
# our owner mark, or a compose file for our image (every version of the app has written one), or
# it's a deploy that stopped before either, a bot's .env beside nothing the app doesn't put
# there. Anything else called ~/olisar (a clone of the repo, .env and all) is somebody's and only
# counts as taken. So does a compose project of that name run from another directory, such as
# another account's ~/olisar: Compose tells projects apart by name alone, so bringing ours up
# would replace theirs.
_INSTALLS_SCRIPT = r"""set +e
OWN='\.env|\.olisar-owner|olisar-update\.(sh|timer|service)|last-update\.json|versions\.json|export|import'
for d in ~/olisar ~/olisar-*; do
  [ -e "$d" ] || [ -L "$d" ] || continue
  if ! [ -s "$d/.olisar-owner" ] && ! grep -qs 'ghcr.io/gcrft123/olisar' "$d/docker-compose.yml"; then
    if ! [ -d "$d" ] || ! [ -r "$d" ] || [ -n "$(ls -A "$d" | grep -vxE "$OWN")" ]; then
      printf '__OLISAR_TAKEN__|%s\n' "$(basename "$d")"; continue
    fi
    [ -f "$d/.env" ] || continue
  fi
  cid=$(grep -m1 '^DISCORD_CLIENT_ID=' "$d/.env" 2>/dev/null | cut -d= -f2- | tr -d "\r\"' ")
  node=$(grep -m1 '^OLISAR_FUNNEL_HOSTNAME=' "$d/.env" 2>/dev/null | cut -d= -f2- | tr -d "\r\"' ")
  compose=0; [ -f "$d/docker-compose.yml" ] && compose=1
  owner=$(tr -dc 'a-f0-9' < "$d/.olisar-owner" 2>/dev/null | head -c 64)
  printf '__OLISAR_INSTALL__|%s|%s|%s|%s|%s\n' "$(basename "$d")" "$cid" "$node" "$compose" "$owner"
done
dk ps -a --filter label=com.docker.compose.project --format \
  '{{.Label "com.docker.compose.project"}}|{{.Label "com.docker.compose.project.working_dir"}}' 2>/dev/null \
  | while IFS='|' read -r p wd; do
  case "$p" in olisar|olisar-*) ;; *) continue ;; esac
  [ -z "$wd" ] || [ "$wd" = "$HOME/$p" ] || [ "$wd" -ef "$HOME/$p" ] || printf '__OLISAR_TAKEN__|%s\n' "$p"
done
"""


def parse_installs(out: str) -> list[dict]:
    """Turn the installs scan into ``[{dir, client_id, node, compose, owner}]``. Pure, for the
    tests."""
    installs: list[dict] = []
    for line in (out or "").splitlines():
        if not line.startswith("__OLISAR_INSTALL__|"):
            continue
        parts = (line.split("|") + [""] * 5)[1:6]
        name, client_id, node, compose, owner = (p.strip() for p in parts)
        if valid_app_dir(name):
            installs.append({
                "dir": name, "client_id": client_id, "node": node, "compose": compose == "1",
                "owner": owner,
            })
    return installs


def owner_of(cfg: AppConfig | None) -> str:
    """Which bot an install belongs to, as recorded on the VM (``.olisar-owner``): a digest of
    the bot's SSH public key. The key is the one thing about a bot that survives a reset — its
    Discord application may not — and every bot has its own."""
    pub = ((getattr(cfg, "server_ssh_pubkey", "") or "") if cfg is not None else "").strip()
    return hashlib.sha256(pub.encode()).hexdigest()[:32] if pub else ""


async def _mark_owner(conn, app_dir: str, owner: str, *, make: bool = False, if_unmarked: bool = False) -> None:
    """Record ``owner`` as whose ``~/<app_dir>`` is, creating it first with ``make``.
    ``if_unmarked`` leaves an existing mark, and a directory that isn't there, alone."""
    if make:
        await _run(conn, f"mkdir -p ~/{app_dir}", timeout=30)
    if not owner:
        return
    # hex only, so it's safe in the command
    write = f"printf '%s' {owner} > ~/{app_dir}/.olisar-owner"
    if if_unmarked:
        write = f"[ ! -d ~/{app_dir} ] || [ -s ~/{app_dir}/.olisar-owner ] || {write}"
    await _run(conn, write, timeout=30)


async def _scan(conn) -> tuple[list[dict], set[str]]:
    """The installs on the server, and the names a new one can't have because something that
    isn't an install has them."""
    out = (await _bash(conn, _INSTALLS_SCRIPT, timeout=30)).stdout
    taken = {ln.split("|", 1)[1].strip() for ln in out.splitlines() if ln.startswith("__OLISAR_TAKEN__|")}
    return parse_installs(out), taken


async def _list_installs(conn) -> list[dict]:
    return (await _scan(conn))[0]


def remembered_app_dir(cfg: AppConfig | None, server: Target) -> str:
    """The install this bot remembers running as on ``server``, or "".

    ``server_app_dir`` is a directory on the server the bot points at, or, after a reset,
    on the one ``server_app_dir_at`` names. It says nothing about any other server: the first
    bot on every one of them is in ``~/olisar``. Blank is what every bot deployed before one
    VM could run several has, and means ``~/olisar``, but it's also what a bot that never
    deployed has: so it only counts while the bot still points at ``server``."""
    if cfg is None:
        return ""
    name = (getattr(cfg, "server_app_dir", "") or "").strip()
    if (cfg.server_host or "").strip():
        if server_of(cfg).key != server.key:
            return ""
        return name if valid_app_dir(name) else APP_DIR
    was_on = getattr(cfg, "server_app_dir_at", "") or ""
    return name if valid_app_dir(name) and was_on == server.key else ""


def choose_app_dir(
    installs: list[dict], *, client_id: str, own: str, owner: str = "", remembered: str = "",
    taken: set[str] | frozenset[str] = frozenset(),
) -> str:
    """Where a deploy of the Discord application ``client_id`` goes on a VM with ``installs``,
    where ``taken`` names directories that are something else.

    Pure, because it's the whole difference between "redeploy this bot" and "add a bot next
    to that one", and getting it backwards either runs one bot twice or overwrites another's
    configuration:
      1. this bot's own install (its ``owner`` mark) — replace it, even if the bot has been
         reset onto a different Discord application since
      2. the install it ``remembered`` running as (``remembered_app_dir``), unless another
         bot's mark says it's theirs — one from before installs were marked, whose
         application may have changed too
      3. an install of this same application — replace it (a redeploy, or a retry of one
         that failed partway, or one set up before installs were marked)
      4. ``~/olisar`` if nothing is there — a VM with one bot looks exactly as it always has
      5. otherwise this bot's own ``~/olisar-<id>``, with a random suffix if another bot is
         already there: every bot from before one app could run several has the profile id
         "default", on every machine (the one random step, so this is pure apart from it)
    """
    if owner:
        for install in installs:
            if install.get("owner") == owner:
                return install["dir"]
    if remembered:
        for install in installs:
            if install.get("dir") == remembered and install.get("owner", "") in ("", owner):
                return remembered
    if client_id:
        for install in installs:
            if install.get("client_id") == client_id:
                return install["dir"]
    taken = taken | {i.get("dir") for i in installs}
    if APP_DIR not in taken:
        return APP_DIR
    # Whatever is in ``own`` would have matched above if it were this bot's.
    candidate = own
    while candidate in taken:
        candidate = f"{own[:len(APP_DIR) + 1 + 28]}{secrets.token_hex(2)}"
    return candidate


def distinct_node(node: str, taken: set[str], app_dir: str) -> str:
    """A Tailscale device name no other bot on this VM already uses. Two nodes asking for one
    name would both get it, suffixed by Tailscale in whatever order they came up — so the
    address each console ends up at wouldn't be predictable."""
    base = (node or "olisar").strip() or "olisar"
    if base not in taken:
        return base
    suffix = app_dir.split("-", 1)[1] if "-" in app_dir else "2"
    return f"{base}-{suffix}"


def _set_env_line(env_text: str, key: str, value: str) -> str:
    lines = [ln for ln in (env_text or "").splitlines() if not ln.strip().startswith(f"{key}=")]
    lines.append(f"{key}={value}")
    return "\n".join(lines)


async def public_key() -> str:
    """The app's SSH public key, generating + persisting the keypair on first call. This
    is what the operator pastes into their cloud VM's 'SSH keys' box."""
    cfg = await _load()
    if cfg and cfg.server_ssh_pubkey and cfg.server_ssh_privkey:
        return cfg.server_ssh_pubkey
    key = asyncssh.generate_private_key("ssh-ed25519", comment="olisar-app")
    priv = key.export_private_key().decode()
    pub = key.export_public_key().decode().strip()
    await runtime_config.save(server_ssh_privkey=priv, server_ssh_pubkey=pub)
    return pub


def known_hosts(text: str) -> dict[str, str]:
    """``server_known_hosts`` as {host: "keytype base64"}."""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 3:
            out[parts[0].lower()] = f"{parts[1]} {parts[2]}"
    return out


@lru_cache(maxsize=1)
def _sign_in() -> type:
    """The class below, defined on the first connection: its base is asyncssh's, and naming
    that at import would load asyncssh into every bot (see ``olisar.lazy``)."""

    class SignIn(asyncssh.SSHClient):
        """One attempt to sign in. Asked about a host key asyncssh doesn't already trust: accepted
        only when the app has never connected to this server before (trust on first use), and kept
        to be pinned. Asked for a password: given once, however the server asks for it (many only
        offer keyboard-interactive), and the asking itself says the server takes them."""

        def __init__(self, first_use: bool, password: str = "") -> None:
            self.first_use = first_use
            self.new_key: asyncssh.SSHKey | None = None
            self.takes_password = False
            self.gave_password = False
            self._password = password
            self._conn = None

        def connection_made(self, conn) -> None:
            self._conn = conn

        @property
        def windows(self) -> bool:
            """Known before signing in: a server says what it runs when it's first reached."""
            return self._conn is not None and native.is_windows(self._conn)

        def validate_host_public_key(self, host, addr, port, key) -> bool:
            if not self.first_use:
                return False
            self.new_key = key
            return True

        def password_auth_requested(self) -> str | None:
            self.takes_password = True
            if not self._password or self.gave_password:
                return None
            self.gave_password = True
            return self._password

        def kbdint_auth_requested(self) -> str | None:
            self.takes_password = True
            return "" if self._password and not self.gave_password else None

        def kbdint_challenge_received(self, name, instructions, lang, prompts) -> list[str] | None:
            if not prompts:  # just a message
                return []
            if len(prompts) > 1 or prompts[0][1]:  # an echoed answer isn't a password
                return None
            password = self.password_auth_requested()
            return None if password is None else [password]

    return SignIn


async def _pinned_host_keys() -> dict[str, str]:
    cfg = await _load()
    return known_hosts(getattr(cfg, "server_known_hosts", "") if cfg else "")


async def _save_pinned_host_keys(pinned: dict[str, str]) -> None:
    await runtime_config.save(server_known_hosts="".join(f"{h} {k}\n" for h, k in sorted(pinned.items())))


async def _pin_host_key(name: str, key: asyncssh.SSHKey) -> None:
    pinned = await _pinned_host_keys()
    keytype, data = key.export_public_key().decode().split()[:2]
    pinned[name] = f"{keytype} {data}"
    await _save_pinned_host_keys(pinned)


async def _connect(server: Target, *, password: str = "", connect_timeout: float = CONNECT_TIMEOUT):
    """Open an SSH connection with the app's private key. Caller must close it. Raises
    ``ConnectFailed``, whose message is ready to show.

    With a ``password``, a server that refuses the key is signed in to with that instead, once,
    to add the key; the connection returned always uses the key.

    The server's host key is pinned the first time the app connects to it, and every later
    connection has to present the same one. Without that, anyone who can answer on the
    server's address would be sent the bot's .env and database."""
    cfg = await _load()
    priv = cfg.server_ssh_privkey if cfg else ""
    if not priv:
        raise RuntimeError("There's no SSH key yet. Generate one first.")
    pub = cfg.server_ssh_pubkey
    ck = asyncssh.import_private_key(priv)
    pinned = known_hosts(getattr(cfg, "server_known_hosts", "") or "").get(server.key)
    trusted = [asyncssh.import_public_key(pinned)] if pinned else []
    # Named only when it isn't 22, so a Port for this host in ~/.ssh/config still applies.
    port = {} if server.port == DEFAULT_PORT else {"port": server.port}

    async def attempt(password: str = "", **auth):
        """The connection, or None when the server turned this sign-in away."""
        client = _sign_in()(first_use=not trusted, password=password)
        try:
            return client, await asyncssh.connect(
                server.host, username=server.user, known_hosts=(list(trusted), [], []),
                client_factory=lambda: client, connect_timeout=connect_timeout,
                # A silently-dead peer (the VM rebooted, a NAT dropped the flow) would otherwise
                # leave a `conn.run` waiting on the OS TCP timeout — tens of minutes, during which
                # an automatic update holds the panel in "Updating…". Keepalives turn that into a
                # raised ConnectionLost in about a minute.
                keepalive_interval=KEEPALIVE_INTERVAL, keepalive_count_max=4,
                # Windows' SSH server offers keyboard-interactive and hangs up when it's used.
                preferred_auth=("publickey", "password", "keyboard-interactive"), **port, **auth,
            )
        except asyncssh.PermissionDenied:
            return client, None
        except asyncssh.HostKeyNotVerifiable:
            raise machine.host_key_changed(server, bot_on=server_of(cfg).key if cfg.server_host else "") from None
        except Exception as exc:  # noqa: BLE001 — put into words for the operator
            raise machine.connect_error(exc, server, hosted=server_of(cfg).key == server.key) from exc
        finally:
            if client.new_key is not None:  # the next attempt has to reach the same machine
                trusted[:] = [client.new_key]

    def turned_away(message: str, *, needs_password: bool = False) -> ConnectFailed:
        if client.windows:
            return ConnectFailed(
                message, stage="auth", needs_password=needs_password, fix=native.authorize_command(pub), platform="windows",
            )
        return ConnectFailed(
            message, stage="auth", needs_password=needs_password, fix=machine.authorize_command(pub),
        )

    client, conn = await attempt(client_keys=[ck], agent_path=None)
    if conn is None and password:
        client, conn = await attempt(password, client_keys=None)
        if conn is None and not client.gave_password:
            raise turned_away(
                "The server doesn't allow signing in with a password. Add Olisar's SSH key to it with the SSH key option."
            )
        if conn is None:
            root = " Many servers don't let root sign in with one." if server.user == "root" else ""
            if client.windows:
                root = " If you sign in to Windows with a Microsoft account, use that account's password, not a PIN."
            raise turned_away(f"The server didn't accept that password for {server.user}.{root}", needs_password=True)
        try:
            added = await (native.WINDOWS if client.windows else _LINUX).authorize(conn, pub)
        finally:
            conn.close()
        if not added:
            raise ConnectFailed(
                f"The password worked, but Olisar couldn't add its SSH key for {server.user}. "
                "It needs an account with a normal shell and a home folder it can write to.", stage="auth",
                platform="windows" if client.windows else "",
            )
        _, conn = await attempt(client_keys=[ck], agent_path=None)
        if conn is None:
            raise ConnectFailed(
                f"Olisar added its SSH key for {server.user}, but the server still doesn't accept it. The "
                "server's SSH settings may turn keys off, or the account's home folder may be writable by others.",
                stage="auth", platform="windows" if client.windows else "",
            )
    elif conn is None and os.environ.get("SSH_AUTH_SOCK"):
        # A server that never got the app's key but knows one in this computer's SSH agent.
        client, conn = await attempt(client_keys=[ck])
    if conn is None:
        if client.takes_password:
            raise turned_away(
                f"The server didn't accept Olisar's SSH key for {server.user}. Enter that account's password, "
                "or add the key to the server.", needs_password=True,
            )
        raise turned_away(
            f"The server didn't accept Olisar's SSH key for {server.user}, and it doesn't allow signing in with a "
            "password. Add the key to it with the SSH key option."
        )
    if not pinned and trusted:
        await _pin_host_key(server.key, trusted[0])
        _kernels.pop(server.key, None)
        log.info("pinned the SSH host key of %s", server.key)
    await _recognize(conn, server)
    return conn


# What `uname -s` said on each server, by ``Target.key``. A machine that's reinstalled as
# something else has a new host key, and pinning one forgets what was here.
_kernels: dict[str, str] = {}


async def _recognize(conn, server: Target) -> None:
    """Note on the connection which system it's to, for ``_on`` and ``_platform``."""
    if native.is_windows(conn):
        conn.olisar_system, conn.olisar_platform = native.WINDOWS, "windows"
        return
    if server.key not in _kernels:
        try:
            r = await asyncio.wait_for(conn.run("uname -s", stdin=asyncssh.DEVNULL, check=False), timeout=15)
            said = (r.stdout or "").split()
        except Exception:  # noqa: BLE001 — whatever runs next says what's wrong
            said = []
        if said:
            _kernels[server.key] = said[-1]
    kernel = _kernels.get(server.key)
    conn.olisar_system = native.MACOS if kernel == "Darwin" else _LINUX
    conn.olisar_platform = {"Darwin": "macos", "Linux": "linux"}.get(kernel, "")


def _on(conn):
    """How things are done on the system at the other end of ``conn``: ``_Linux``, below, or
    the same methods in :mod:`olisar.runtime.native`."""
    return getattr(conn, "olisar_system", _LINUX)


def _platform(conn) -> str:
    """'linux', 'macos' or 'windows', or "" when the server hasn't said."""
    return getattr(conn, "olisar_platform", "")


async def _run(conn, cmd: str, *, timeout: float = 180.0) -> str:
    """Run one command, returning combined stdout+stderr; raises on non-zero exit."""
    r = await _bash(conn, cmd, timeout=timeout)
    out = r.stdout + r.stderr
    if r.exit_status != 0:
        shown = cmd.splitlines()[0].replace("dk ", "docker ")
        raise RuntimeError(f"`{shown}…` failed ({r.exit_status}):\n{out.strip()[-800:]}")
    return out


async def _read_file(conn, path: str, *, timeout: float = 30.0) -> str:
    """A small text file off the server, "" if it isn't there."""
    return (await _bash(conn, f"cat {path} 2>/dev/null || true", timeout=timeout)).stdout


async def _write_file(conn, path: str, body: str) -> None:
    """Write a file only this account can read. The body goes over stdin, so secrets never
    appear in the server's process list or shell history the way an inline command would."""
    await asyncio.wait_for(
        conn.run(f"bash -c 'umask 077; cat > {path}'", input=body, check=True), timeout=60,
    )


# ── getting a server ready ───────────────────────────────────────────────────────


async def _facts(conn, password: str = "") -> machine.Facts | None:
    """What the server is like, including whether sudo takes ``password`` if it'll be needed."""
    facts = machine.parse_facts((await _bash(conn, machine.FACTS_SCRIPT, timeout=40, shell="sh")).stdout)
    if facts and password and facts.root == "password" and facts.bash and machine.changes(facts):
        r = await _as_root(conn, f"echo {machine.ROOT_MARK}", password=password, timeout=30)
        facts = replace(facts, sudo_password=machine.sudo_verdict(r.stdout, r.stderr))
    return facts


async def _inspect(conn, password: str) -> tuple[machine.Facts | None, dict, list[dict] | None]:
    """The server's facts, whether a deploy would work there (``machine.assess``), and the
    installs it has, or None where there's no way to look. Changes nothing."""
    facts = await _facts(conn, password)
    installs = None
    if facts and facts.kernel == "Linux" and facts.bash:
        installs = [i for i in await _list_installs(conn) if i["compose"]]
    return facts, machine.assess(facts, bots=len(installs or [])), installs


async def _set_up(conn, server: Target, facts: machine.Facts, will: list[str], password: str):
    """Do the root steps in ``will``, and return a new connection in place of ``conn``: an
    account's groups are read when it signs in."""
    try:
        r = await _as_root(
            conn, machine.root_script(will, facts.user), timeout=900,
            password=password if facts.root == "password" else "",
        )
    finally:
        conn.close()
    if r.exit_status != 0:
        raise RuntimeError(f"Couldn't set Docker up on the server:\n{(r.stderr or r.stdout).strip()[-800:]}")
    conn = await _connect(server)
    try:
        facts = await _facts(conn)
        if facts is None or not facts.usable or not facts.compose:
            raise RuntimeError(f"Docker is set up on the server, but {server.user} still can't use it.")
    except BaseException:
        conn.close()
        raise
    return conn


_REFUSAL = ("error", "needs_password", "fix", "stage")


def _refused(exc: BaseException) -> dict:
    """A server that turned the app away, as every route that takes one answers it."""
    return {
        "ok": False, "error": str(exc) or "The server took too long to answer.",
        "needs_password": getattr(exc, "needs_password", False), "fix": getattr(exc, "fix", ""),
        "stage": getattr(exc, "stage", "address"), "platform": getattr(exc, "platform", ""),
    }


async def check(host: str, user: str, *, port: object = None, password: str = "") -> dict:
    """Whether a deploy onto this server would work from here, and what it would change there.
    Nothing on it changes, except that with a ``password`` the app's key is added if it isn't
    there yet."""
    answer = {"platform": "", "machine": None, "will": [], "notes": [], "bots": 0, "host": host, "user": user, "port": port or DEFAULT_PORT}
    try:
        server = parse_target(host, user, port)
    except ValueError as exc:
        return {**answer, **_refused(exc)}
    answer.update(host=server.host, user=server.user, port=server.port)
    conn = None
    try:
        async with asyncio.timeout(CHECK_TIMEOUT):
            await public_key()
            conn = await _connect(server, password=password)
            answer["platform"] = _platform(conn)
            _, found, installs = await _on(conn).inspect(conn, password)
        return {**answer, **found, "bots": len(installs or [])}
    except Exception as exc:  # noqa: BLE001 — surfaced to the operator
        refused = _refused(exc)
        return {**answer, **refused, "platform": refused["platform"] or answer["platform"]}
    finally:
        if conn is not None:
            conn.close()


def _install_script(app_dir: str) -> str:
    """Write the update script into ``~/<app_dir>``, and retire the systemd timer an older client
    installed, all in one command: each one costs a round trip or two to the server.

    The timer part can't fail the install. A host without systemd never had one, and a server
    that keeps it doesn't break, it just updates on a schedule nobody asked for any more. It's
    skipped unless a unit file is there, since `daemon-reload` is slow on a small server."""
    script = f"~/{app_dir}/{UPDATE_SCRIPT}"
    units = [f"/etc/systemd/system/{unit}" for unit in _RETIRED_UNITS]
    present = " || ".join(f"[ -e {unit} ]" for unit in units)
    body = base64.b64encode(_asset(UPDATE_SCRIPT).encode()).decode()
    return (
        f"mkdir -p ~/{app_dir} || exit 1\n"
        f"(umask 077; echo {body} | base64 -d > {script}.new.$$) && chmod +x {script}.new.$$ && "
        f"mv -f {script}.new.$$ {script} || exit 1\n"
        f"if {present}; then\n"
        "  as_root systemctl disable --now olisar-update.timer >/dev/null 2>&1\n"
        f"  as_root rm -f {' '.join(units)}\n"
        "  as_root systemctl daemon-reload\n"
        "fi\n"
        f"rm -f {' '.join(f'~/{app_dir}/{unit}' for unit in _RETIRED_UNITS)}\n"
        "exit 0"
    )


async def _install_managed(conn, app_dir: str) -> None:
    """Install/refresh the update script in ``~/<app_dir>``, and retire the old daily timer.

    Idempotent, and run on connect as well as deploy — this is what brings a VM that an
    older client set up onto the current layout."""
    await _run(conn, _install_script(app_dir), timeout=120)


async def deploy(
    host: str, user: str, env_text: str, *, port: object = None, password: str = "", node_follows: bool = False,
    switch: bool = True,
) -> dict:
    """Get the server ready the way ``check`` said (Docker, on Linux), install the updater,
    write the .env, then let the updater put the newest release on the VM and start it (or
    start the newer one an existing install already runs; see ``hold``). On success, persist
    the connection and switch the app into server-hosting mode. A move passes ``switch=False``
    and gets what would have been saved back as ``config``: the bot it deployed has none of
    its data yet (see ``import_data``).

    The install goes wherever ``choose_app_dir`` says: over this bot's own install if the VM
    has one, else alongside whatever other bots are there. Returns ``app_dir`` so a move can
    load data into the same place. A server that fails the check answers with its ``stage``,
    ``needs_password`` and ``fix`` too, and nothing on it has changed. ``notes`` are ``check``'s.

    ``node_follows`` is for a move that brings the bot's Tailscale device with its data. The
    server starts without a Tailscale key, or it would join as a second device before the
    first one got there; ``import_data`` adds the key."""
    log_lines: list[str] = []
    app_dir = ""
    notes: list[str] = []
    try:
        server = parse_target(host, user, port)
        await public_key()
        conn = await _connect(server, password=password)
    except Exception as exc:  # noqa: BLE001 — surfaced to the operator
        return _refused(exc)
    platform = _platform(conn)
    try:
        facts, found, _ = await _on(conn).inspect(conn, password)
        if not found["ok"]:
            conn.close()
            return {"ok": False, "platform": platform, **{k: found[k] for k in _REFUSAL}}
        notes = found["notes"]
        if found["will"]:
            log_lines.append(_on(conn).SETTING_UP)
            conn = await _on(conn).set_up(conn, server, facts, found["will"], password)
        system = _on(conn)
        installs, not_ours = await system.scan(conn)
        env = parse_env(env_text)
        cfg = await _load()
        owner = owner_of(cfg)
        app_dir = choose_app_dir(
            installs, client_id=env.get("DISCORD_CLIENT_ID", ""), own=_own_app_dir(), owner=owner,
            remembered=remembered_app_dir(cfg, server), taken=not_ours,
        )
        taken = {i["node"] for i in installs if i["dir"] != app_dir and i.get("node")}
        if node_follows:  # it already has a name no other device has
            env_text = _set_env_line(env_text, "TAILSCALE_AUTH", "")
        else:
            node = distinct_node(env.get("OLISAR_FUNNEL_HOSTNAME", ""), taken, app_dir)
            if node != env.get("OLISAR_FUNNEL_HOSTNAME"):
                env_text = _set_env_line(env_text, "OLISAR_FUNNEL_HOSTNAME", node)
        others = [i["dir"] for i in installs if i["dir"] != app_dir]
        if others:
            log_lines.append(f"This server already runs {len(others)} other bot(s) — adding this one in ~/{app_dir}.")
        # Which release to pin, settled before anything is written. The same rule as an
        # update (``hold``): an install already on a newer release than this app's channel
        # offers keeps it, and so does one when GitHub can't be asked. A new .env still
        # reaches it. With no release to pin at all, the script would take GitHub's latest,
        # which may be off the app's channel, so the deploy stops here.
        target = await _target()
        running = ""
        if any(i["dir"] == app_dir and i["compose"] for i in installs):
            try:
                running = (await system.probe(conn, app_dir))["version"]
            except Exception as exc:  # noqa: BLE001 — the script also refuses to go back
                log.warning("couldn't read the release ~/%s runs: %s", app_dir, exc)
        held = hold(target=target, server=running, channel=updates.channel())
        tag = target
        if held is not None:
            if not parse(running):
                raise RuntimeError(
                    "Couldn't find the newest Olisar release on GitHub. Check this computer's "
                    "internet connection and try again."
                )
            tag = running
            log_lines.append(
                f"This server runs {display(running)}, which is newer than {display(target)}. Keeping it."
                if target else f"Couldn't find the newest release on GitHub. Keeping this server on {display(running)}."
            )
        log_lines.append("Writing configuration…")
        # The mark goes first: a deploy that stops here still left a directory known to be ours.
        await system.mark_owner(conn, app_dir, owner, make=True)
        await system.write_env(conn, app_dir, env_text)
        _forget_vm_token(server, app_dir)
        await system.install_managed(conn, app_dir)
        # A first deploy and an update are the same code path — the script pins the release's
        # digest into the compose file, starts it, and rolls back if it doesn't pass its
        # healthcheck. Nothing here duplicates that logic.
        log_lines.append(
            "Pulling the latest Olisar release and starting it…" if tag == target
            else "Starting it with the new configuration…"
        )
        log_lines.append((await system.start_release(conn, app_dir, tag)).strip()[-2000:])
        # The script only returns once the container is healthy, and the backend publishes
        # whether its funnel came up before it answers that check. A refused Tailscale key
        # leaves the bot running with no console address, which used to read as a success.
        console_error = ""
        try:
            console_error = (await system.probe(conn, app_dir))["console_error"]
        except Exception as exc:  # noqa: BLE001 — the control panel reads it again
            log.warning("couldn't read the new install's state: %s", exc)
    except Exception as exc:  # noqa: BLE001
        conn.close()
        if isinstance(exc, native.NotStarted) and exc.log:
            log_lines.append(exc.log[-4000:])
        return {
            "ok": False, "error": str(exc) or "The server took too long to answer.", "platform": platform,
            "app_dir": app_dir, "log": "\n".join(log_lines),
        }
    conn.close()
    config = dict(
        server_host=server.host, server_ssh_user=server.user, server_ssh_port=server.port, server_app_dir=app_dir,
        server_app_dir_at="", hosting_mode="server", configured=True,
        # The VM is on the newest release as of this build, so the launch after this one
        # has nothing to reconcile (see ``autoupdate``). One that kept its own release
        # wasn't brought level with anything, so the next launch looks again.
        server_synced_version=current_version() if tag == target else "",
    )
    if switch:
        await runtime_config.save(**config)
    await runtime_config.session_secret()
    # Still ``ok``: the bot is installed and running, and saved as this app's server, so the
    # control panel can replace the key. The wizard shows ``console_error`` instead of moving on.
    return {
        "ok": True, "platform": platform, "app_dir": app_dir, "console_error": console_error, "notes": notes,
        "log": "\n".join(log_lines), **({} if switch else {"config": config}),
    }


async def connect(host: str, user: str, app_dir: str = "", *, port: object = None, password: str = "") -> dict:
    """Adopt a VM that's ALREADY running Olisar (deployed elsewhere, set up by hand, or
    before a reinstall of this app): find the install over SSH, then persist the connection
    and switch to server-hosting mode — no install, no config overwrite. The app's public key
    must already be in the VM's authorized_keys, or ``password`` given to put it there. That
    also lets the account use Docker, if it can't: the panel signs in without the password.

    A VM running several bots needs to be told which one this is: pass ``app_dir``, or get
    back ``choose`` — the installs, named — for the operator to pick from."""
    app_dir = (app_dir or "").strip()
    if app_dir and not valid_app_dir(app_dir):
        return {"ok": False, "platform": "", "error": "That isn't an Olisar install directory."}
    try:
        server = parse_target(host, user, port)
        await public_key()
        conn = await _connect(server, password=password)
    except Exception as exc:  # noqa: BLE001
        return _refused(exc)
    platform = _platform(conn)
    try:
        facts, found, installs = await _on(conn).inspect(conn, password)
        if installs and _on(conn).cant_be_driven(facts):
            if not found["ok"]:
                conn.close()
                return {"ok": False, "platform": platform, **{k: found[k] for k in _REFUSAL}}
            conn = await _on(conn).set_up(conn, server, facts, found["will"], password)
    except Exception as exc:  # noqa: BLE001
        conn.close()
        return {**_refused(exc), "platform": platform}
    if not installs:
        conn.close()
        if installs is None:
            return {"ok": False, "platform": platform, **{k: found[k] for k in _REFUSAL}}
        return {
            "ok": False, "platform": platform,
            "error": f"There's no Olisar install on this server for {server.user}. Deploy one first, or check the address and user.",
        }
    cfg = await _load()
    owner = owner_of(cfg)
    if not app_dir:
        remembered = remembered_app_dir(cfg, server)
        mine = [i["dir"] for i in installs if owner and i.get("owner") == owner]
        if len(mine) == 1:
            app_dir = mine[0]  # the one this bot deployed
        elif any(i["dir"] == remembered and i.get("owner", "") in ("", owner) for i in installs):
            app_dir = remembered  # the one this bot ran as here, unless another bot's mark is on it
        elif len(installs) == 1:
            app_dir = installs[0]["dir"]
        else:
            conn.close()
            return {
                "ok": False, "platform": platform,
                "error": "This server runs more than one bot. Pick which one this is.",
                "choose": await _name_installs(installs),
            }
    elif not any(i["dir"] == app_dir for i in installs):
        conn.close()
        return {"ok": False, "platform": platform, "error": f"There's no Olisar install in ~/{app_dir} on this server."}
    # Reconcile the files we own so a VM deployed by an older client picks up the current
    # update script, and the install is marked as this bot's. `.env` is never touched — the
    # operator's secrets live there.
    try:
        await _on(conn).mark_owner(conn, app_dir, owner)
        await _on(conn).install_managed(conn, app_dir)
    except Exception as exc:  # noqa: BLE001 — adoption must still succeed
        log.warning("could not reconcile managed files on %s: %s", server.host, exc)
    conn.close()
    _forget_vm_token(server, app_dir)
    await runtime_config.save(
        server_host=server.host, server_ssh_user=server.user, server_ssh_port=server.port, server_app_dir=app_dir,
        server_app_dir_at="", hosting_mode="server", configured=True,
        # The stamp describes a *particular* VM (``_apply_update`` only writes it while the
        # app is still pointed at the one it updated), and this is a different one — or the
        # same one reset behind our back, which is what Reconnect is for. Either way what we
        # last reconciled says nothing about what's here now, so clear it rather than let
        # ``decide`` read it as "this build has already had its go at this server".
        server_synced_version="",
    )
    await runtime_config.session_secret()
    # A VM we've just adopted may be behind this build — bring it up without making the
    # operator go looking for a button. In the background: adoption shouldn't wait on an
    # image pull, and the panel reports the update through ``auto_updating``.
    spawn_autoupdate()
    return {"ok": True, "platform": platform, "app_dir": app_dir}


async def _name_installs(installs: list[dict]) -> list[dict]:
    """Label each install with its Discord application's name, for the operator to pick
    from. The public RPC endpoint needs no token; a failed lookup falls back to the device
    name and directory, which the operator also chose."""
    import aiohttp

    async def one(session, install: dict) -> dict:
        name = ""
        cid = install.get("client_id") or ""
        if cid.isdigit():
            try:
                url = f"https://discord.com/api/v10/applications/{cid}/rpc"
                async with session.get(url) as resp:
                    if resp.status == 200:
                        name = str((await resp.json()).get("name") or "")
            except Exception:  # noqa: BLE001 — a label, not a requirement
                name = ""
        return {"dir": install["dir"], "name": name or install.get("node") or install["dir"]}

    timeout = aiohttp.ClientTimeout(total=8)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        return list(await asyncio.gather(*(one(session, i) for i in installs)))


# ── sharing this bot's VM with another bot ──────────────────────────────────────
# A second bot on the same VM needs nothing new from the operator: the app authorizes the
# new bot's own SSH key with this bot's connection, and hands over what the new install
# should reuse (the host, the Tailscale key, who may sign in).

_PUBKEY_RE = re.compile(r"^ssh-(ed25519|rsa) [A-Za-z0-9+/=]{16,}( [A-Za-z0-9@._-]{0,64})?$")


# The VM's bot token, read once from its .env and kept for this process: the app hands the
# token to the VM when it deploys and keeps no copy, and checking the VM's sign-in address
# against the Discord app needs it. Keyed by host and install, so a reconnect elsewhere
# reads again. A deploy or an adoption of that install forgets it (the .env may name another
# Discord application now), and so does Discord refusing it (rotated by hand on the VM).
_vm_tokens: dict[str, str] = {}


def _forget_vm_token(server: Target, app_dir: str) -> None:
    _vm_tokens.pop(f"{server.key}/{app_dir}", None)


async def _vm_token(cfg: AppConfig) -> str:
    key = f"{server_of(cfg).key}/{app_dir_of(cfg)}"
    if key not in _vm_tokens:
        conn = await _connect(server_of(cfg))
        try:
            env = parse_env(await _on(conn).read_file(conn, f"{app_dir_of(cfg)}/.env"))
        finally:
            conn.close()
        if env.get("DISCORD_TOKEN"):
            _vm_tokens[key] = env["DISCORD_TOKEN"]
    return _vm_tokens.get(key, "")


async def _vm_app(cfg: AppConfig, read) -> dict:
    """``read`` (``discord_app.inspect`` or ``prepare``) with the VM's bot token. A token
    Discord refuses may only be the copy kept here, so that one is read from the VM again,
    once, before the refusal stands."""
    from olisar import discord_app

    token = await _vm_token(cfg)
    try:
        return await read(token)
    except discord_app.BadToken:
        _forget_vm_token(server_of(cfg), app_dir_of(cfg))
        fresh = await _vm_token(cfg)
        if not fresh or fresh == token:
            raise
        return await read(fresh)


async def discord_check(public_url: str = "") -> dict:
    """What Discord says about the server's bot, which nothing on the VM reports: its name
    and avatar, whether its console's sign-in address is registered, and whether its
    intents are on.

    Discord login there redirects to ``<public_url>/auth/callback`` and is refused unless the
    app lists it; nothing registers it for the operator (the API ignores ``redirect_uris``).
    A bot whose intents are off is refused by Discord outright, while the container still
    reads as running and healthy."""
    from olisar import discord_app

    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"ok": False, "error": "This bot isn't running on a server."}
    url = (public_url or "").rstrip("/")
    redirect = f"{url}/auth/callback" if url.startswith("https://") else ""
    try:
        if not await _vm_token(cfg):
            return {"ok": False, "error": "Couldn't read the bot token on the server."}
        app = await _vm_app(cfg, discord_app.inspect)
    except Exception as exc:  # noqa: BLE001 (SSH or Discord; either way the panel just can't tell)
        return {"ok": False, "error": str(exc) or type(exc).__name__}
    return {
        "ok": True,
        "app_id": app["id"],
        # The bot's name as Discord shows it, and its avatar: a CDN URL, the application's
        # icon when the bot has none, or "" when there's neither (as the setup wizard shows).
        "bot_name": app["name"],
        "bot_avatar": app["avatar"],
        "redirect": redirect,
        "added": bool(redirect) and redirect in app["redirect_uris"],
        "intents_missing": app["intents_missing"],
    }


async def reconnect() -> dict:
    """Turn the server bot's missing intents on, where Discord lets the app do that itself,
    and restart its container so the bot connects with them. Any intents left over come
    back in ``intents_missing``, for the operator to switch on in the Developer Portal."""
    from olisar import discord_app

    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"ok": False, "error": "No server configured yet."}
    try:
        app = await _vm_app(cfg, discord_app.prepare)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc) or type(exc).__name__}
    if app["intents_missing"]:
        return {"ok": False, "intents_missing": app["intents_missing"], "app_id": app["id"]}
    return {**(await power("restart")), "intents_missing": []}


async def share_info() -> dict:
    """What another bot needs to deploy onto this bot's VM."""
    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"ok": False, "platform": "", "error": "This bot isn't running on a server."}
    server = server_of(cfg)
    try:
        conn = await _connect(server)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "platform": getattr(exc, "platform", ""), "error": str(exc)}
    try:
        env = parse_env(await _on(conn).read_file(conn, f"{app_dir_of(cfg)}/.env"))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "platform": _platform(conn), "error": str(exc)}
    finally:
        conn.close()
    # Not its Tailscale key: that one has already joined the VM's first node, and a key that
    # was single-use or has since expired can't join another. Each bot brings its own.
    return {
        "ok": True,
        "platform": _platform(conn),
        "host": server.host,
        "user": server.user,
        "port": server.port,
        "admin_allowlist": env.get("ADMIN_ALLOWLIST", ""),
    }


_TSKEY_RE = re.compile(r"^tskey-[A-Za-z0-9_-]+$")


async def set_tunnel_key(key: str) -> dict:
    """Put a new Tailscale auth key in this bot's ``.env`` on the VM and recreate its
    container on it, then report whether the console came up: ``{ok, url}`` or
    ``{ok: False, error}``.

    A node that joined before keeps its identity in the data volume and never reads the key
    again, so this only changes anything for one that hasn't."""
    key = (key or "").strip()
    if not _TSKEY_RE.match(key):
        return {"ok": False, "error": "That isn't a Tailscale auth key. They start with tskey-."}
    return await _apply_env("TAILSCALE_AUTH", key)


async def set_tunnel_node(node: str) -> dict:
    """Rename this bot's Tailscale device, which is the first part of its console's address:
    put the name in its ``.env`` on the VM and recreate its container on it. ``{ok, url,
    note}``, where ``note`` says why the address doesn't start with the new name when it
    doesn't, or ``{ok: False, error}``."""
    from olisar.runtime.tunnel import DEVICE_NAME_RULES, device_name, rename_note

    name = device_name(node)
    if not name:
        return {"ok": False, "error": DEVICE_NAME_RULES}

    async def not_taken(conn, app_dir: str) -> str:
        # The same rule deploy follows (see distinct_node): two bots here asking for one
        # name would both get it, suffixed in whatever order they come up.
        installs, _ = await _on(conn).scan(conn)
        others = {i["node"] for i in installs if i["dir"] != app_dir}
        return "Another bot on this server uses that name." if name in others else ""

    result = await _apply_env("OLISAR_FUNNEL_HOSTNAME", name, check=not_taken)
    if result.get("ok"):
        result["note"] = rename_note(name, result["url"])
    return result


async def _apply_env(key: str, value: str, *, check=None) -> dict:
    """Set one line of this bot's ``.env`` on the VM and recreate its container on it, then
    report whether the console came up: ``{ok, url}`` or ``{ok: False, error}``. ``check``,
    given the connection and the install's directory, can refuse the value first by
    returning why.

    Recreated, not restarted: a restarted container keeps the environment it was created
    with, the old value included."""
    async with _gate:  # not while an update is recreating the same container
        cfg = await _load()
        if not (cfg and cfg.server_host):
            return {"ok": False, "error": "No server configured yet."}
        try:
            conn = await _connect(server_of(cfg))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        app_dir = app_dir_of(cfg)
        try:
            refused = await check(conn, app_dir) if check else ""
            if refused:
                return {"ok": False, "error": refused}
            env_text = await _on(conn).read_file(conn, f"{app_dir}/.env")
            if not env_text.strip():
                return {"ok": False, "error": "Couldn't read this bot's configuration on the server."}
            await _on(conn).write_env(conn, app_dir, _set_env_line(env_text, key, value) + "\n")
            await _on(conn).recreate(conn, app_dir)
            probe = await _settled_probe(conn, app_dir)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        finally:
            conn.close()
    if probe["url"]:
        return {"ok": True, "url": probe["url"]}
    if probe["health"] == "starting":
        return {"ok": False, "error": "The server is still starting. Check back in a minute."}
    return {"ok": False, "error": probe["console_error"] or "The server didn't come back up."}


async def authorize_key(pubkey: str) -> dict:
    """Add another bot's SSH public key to this bot's VM, so that bot can deploy there and
    drive its own install without the operator touching the VM."""
    key = " ".join((pubkey or "").split())
    if not _PUBKEY_RE.match(key):
        return {"ok": False, "error": "That isn't an SSH public key."}
    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"ok": False, "error": "This bot isn't running on a server."}
    try:
        conn = await _connect(server_of(cfg))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    try:
        if not await _on(conn).authorize(conn, key):
            return {"ok": False, "error": "Couldn't add this bot's key to that server."}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()
    return {"ok": True}


# ── state probe ─────────────────────────────────────────────────────────────────
# One SSH round trip that collects everything the control panel needs. The signals come
# from Docker itself and from the backend's own state.json — not from parsing log text:
#   * run state + health  — `docker inspect` on the container (the image has defined a
#     HEALTHCHECK all along; the old `ps`-regex threw that verdict away, so a crashlooping
#     container under `restart: unless-stopped` reported "Running"), plus when it started
#     and when its last healthcheck finished
#   * version + revision + digest — the OCI labels CI already stamps on the image, which
#     resolve even while the container is stopped
#   * public URL — state.json, written by the backend into the data volume
# The log-grep URL fallback survives for containers built before state.json existed, and
# is skipped entirely when state.json answered — it was the expensive part.

_PROBE_SECTIONS = ("CONTAINER", "IMAGE", "STATE", "PS", "LOGS", "URL")

# status|health|started|every healthcheck's end time. Docker keeps the last few checks and a
# template can't index the last one, so they all come back and the parser takes the last.
# Each is JSON-quoted, because a Go time printed bare has spaces in it. Fields are only ever
# added at the end: ``parse_probe`` still reads the older two-field line.
_FMT_CONTAINER = (
    "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|"
    "{{.State.StartedAt}}|"
    "{{if .State.Health}}{{range .State.Health.Log}}{{json .End}}{{end}}{{end}}"
)
_FMT_IMAGE = (
    '{{index .Config.Labels "org.opencontainers.image.version"}}|'
    '{{index .Config.Labels "org.opencontainers.image.revision"}}|'
    "{{if .RepoDigests}}{{index .RepoDigests 0}}{{end}}"
)

# Placeholders rather than an f-string: the Go templates above are all braces.
_PROBE_TEMPLATE = """set +e
cd ~/@APP_DIR@ || exit 0
CID=$(dk compose ps -q 2>/dev/null | head -1)
if [ -n "$CID" ]; then IMG=$(dk inspect --format '{{.Image}}' "$CID" 2>/dev/null)
else IMG=$(dk compose images -q 2>/dev/null | head -1); fi
STATE=""
[ -n "$CID" ] && STATE=$(dk exec "$CID" cat @DATA@/state.json 2>/dev/null)
echo '__OLISAR_CONTAINER__'
[ -n "$CID" ] && dk inspect --format '@FMT_CONTAINER@' "$CID" 2>/dev/null
echo '__OLISAR_IMAGE__'
[ -n "$IMG" ] && dk image inspect --format '@FMT_IMAGE@' "$IMG" 2>/dev/null
echo '__OLISAR_STATE__'
printf '%s\\n' "$STATE"
echo '__OLISAR_PS__'
[ -n "$CID" ] || dk compose ps 2>/dev/null
echo '__OLISAR_LOGS__'
dk compose logs --tail 40 --no-color 2>/dev/null
echo '__OLISAR_URL__'
case "$STATE" in
  *ts.net*|*tunnel_error*) : ;;
  *)
    url=$(dk compose logs --tail 5000 --no-color 2>/dev/null \\
      | grep -oiE 'https://[A-Za-z0-9._-]+\\.ts\\.net' | tail -1)
    if [ -z "$url" ]; then
      url=$(dk compose logs --no-color 2>/dev/null \\
        | grep -m1 -oiE 'https://[A-Za-z0-9._-]+\\.ts\\.net')
    fi
    printf '%s\\n' "$url"
    ;;
esac
"""


def _probe_script(app_dir: str = APP_DIR) -> str:
    return (
        _PROBE_TEMPLATE.replace("@APP_DIR@", app_dir)
        .replace("@DATA@", VM_DATA_DIR)
        .replace("@FMT_CONTAINER@", _FMT_CONTAINER)
        .replace("@FMT_IMAGE@", _FMT_IMAGE)
    )


def _clean(value: str) -> str:
    """A Go template renders a missing map key as ``<no value>`` — treat that as absent
    so an image without OCI labels reports "" rather than that literal in the UI."""
    v = (value or "").strip()
    return "" if v in ("<no value>", "<nil>") else v


def _sections(out: str) -> dict[str, str]:
    """Split probe output on its markers. Sections are ordered, so each one ends where the
    next begins — that keeps stray docker stderr inside the section that produced it."""
    found: dict[str, str] = {}
    for i, name in enumerate(_PROBE_SECTIONS):
        marker = f"__OLISAR_{name}__"
        if marker not in out:
            continue
        rest = out.split(marker, 1)[1]
        if i + 1 < len(_PROBE_SECTIONS):
            rest = rest.split(f"__OLISAR_{_PROBE_SECTIONS[i + 1]}__", 1)[0]
        found[name] = rest.strip()
    return found


_DOCKER_TIME_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d+))?\s*(Z|[+-]\d{2}:?\d{2})?"
)


def docker_time(value: str) -> str:
    """A time Docker printed (RFC 3339 to the nanosecond, in whatever zone the daemon keeps)
    as ISO 8601 UTC to the millisecond, ``2026-09-26T08:15:02.123Z``. "" for nothing, for
    anything unreadable, and for Go's zero time (``0001-01-01T00:00:00Z``), which is how
    Docker says "never"."""
    m = _DOCKER_TIME_RE.match(_clean(value).strip('"'))
    if not m:
        return ""
    day, clock, fraction, zone = m.groups()
    if day.startswith("0001-"):
        return ""
    if zone in (None, "Z"):
        zone = "+00:00"
    elif ":" not in zone:
        zone = f"{zone[:3]}:{zone[3:]}"
    try:
        stamp = datetime.fromisoformat(f"{day}T{clock}.{(fraction or '').ljust(6, '0')[:6]}{zone}")
    except ValueError:
        return ""
    stamp = stamp.astimezone(timezone.utc)
    return stamp.strftime("%Y-%m-%dT%H:%M:%S.") + f"{stamp.microsecond // 1000:03d}Z"


def parse_probe(out: str) -> dict:
    """Turn raw probe output into the status fields. Pure — the unit tests drive it with
    captured ``docker`` output for the running / stopped / starting / unhealthy shapes."""
    sec = _sections(out)

    container_state = health = started = checked = ""
    lines = sec.get("CONTAINER", "").splitlines()
    if lines:
        parts = lines[0].split("|", 3)
        container_state = _clean(parts[0])
        health = _clean(parts[1]) if len(parts) > 1 else ""
        started = parts[2] if len(parts) > 2 else ""
        ends = re.findall(r'"([^"]*)"', parts[3]) if len(parts) > 3 else []
        checked = ends[-1] if ends else ""

    version = revision = digest = ""
    lines = sec.get("IMAGE", "").splitlines()
    if lines:
        parts = lines[0].split("|", 2)
        version = _clean(parts[0])
        revision = _clean(parts[1]) if len(parts) > 1 else ""
        repo_digest = _clean(parts[2]) if len(parts) > 2 else ""
        digest = repo_digest.split("@", 1)[1] if "@" in repo_digest else ""

    published: dict = {}
    raw_state = sec.get("STATE", "")
    if raw_state:
        try:
            parsed = json.loads(raw_state)
            published = parsed if isinstance(parsed, dict) else {}
        except ValueError:
            published = {}  # a truncated/garbled read is just an absent state file

    logs = sec.get("LOGS", "")
    tunnel_error = str(published.get("tunnel_error") or "")
    url = str(published.get("public_url") or "").rstrip("/")
    if not url and not tunnel_error:  # pre-state.json container — the old log-scrape path
        url_lines = sec.get("URL", "").splitlines()
        url = url_lines[0].strip() if url_lines else ""
    if not url and not tunnel_error:
        m = _TSNET_RE.search(logs)
        url = m.group(0) if m else ""
    # Only a funnel address reaches the console. With the funnel down the backend publishes
    # its own loopback origin, which "Open console" used to open on this machine instead.
    if tunnel_error or not url.startswith("https://"):
        url = ""

    # `docker inspect` is authoritative; the ps regex only covers a host whose compose
    # couldn't give us a container id (Compose v1), where "Stopped" would be a lie.
    running = container_state == "running"
    if not container_state:
        running = bool(re.search(r"\brunning\b|\bUp\b", sec.get("PS", "")))

    return {
        "running": running,
        "state": container_state,
        "health": health,  # healthy | unhealthy | starting | "" (no healthcheck)
        # When the container started (ISO 8601 UTC), "" unless it's running now.
        "started_at": docker_time(started) if container_state == "running" else "",
        # When its latest healthcheck finished, "" without a healthcheck.
        "health_at": docker_time(checked),
        "version": version or str(published.get("version") or ""),
        "revision": revision,
        "digest": digest,
        "url": url,
        # Why a running server's console has no address. Also set for an image from before
        # the backend published a reason, which only left its loopback origin behind.
        "console_error": tunnel_problem(tunnel_error) if running and not url else "",
        "logs": logs.strip()[-4000:],
        # Whether the Discord bot inside the container is up. None when the file doesn't say
        # (an image from before the console's power button was reported): the panel treats
        # that as up, so an older server isn't shown as powered down.
        "bot_running": published.get("bot_running") if isinstance(published.get("bot_running"), bool) else None,
    }


async def _probe(conn, app_dir: str) -> dict:
    """Run the probe over an open connection and parse it. Raises on a failed probe."""
    r = await _bash(conn, _probe_script(app_dir), timeout=45)
    out = r.stdout + r.stderr
    if r.exit_status not in (0, None):
        raise RuntimeError(f"status probe failed ({r.exit_status}):\n{out.strip()[-800:]}")
    return parse_probe(out)


async def _settled_probe(conn, app_dir: str) -> dict:
    """Probe once the container has finished starting. The data volume keeps the previous
    boot's state.json until the new backend replaces it, just before it starts answering
    its healthcheck, so a probe taken while the health is still "starting" reads the old
    boot's funnel outcome."""
    deadline = asyncio.get_running_loop().time() + SETTLE_TIMEOUT
    while True:
        probe = await _on(conn).probe(conn, app_dir)
        if probe["health"] != "starting" or asyncio.get_running_loop().time() >= deadline:
            return probe
        await asyncio.sleep(3)


async def last_update() -> dict:
    """What the VM's last update attempt did — including one this app started at launch and
    the operator never watched, which is the only way they'd learn how it went."""
    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {}
    try:
        conn = await _connect(server_of(cfg))
    except Exception:  # noqa: BLE001 — informational only
        return {}
    try:
        return await _on(conn).read_json(conn, f"{app_dir_of(cfg)}/last-update.json")
    finally:
        conn.close()


async def _target() -> str | None:
    """The release the VM should run: the newest on this app's update channel, so a beta
    tester's server gets the betas too. The VM's script can find a release by itself, but
    only GitHub's latest, which is always stable. ``None`` when GitHub couldn't be asked or
    has nothing on the channel, and then the script isn't run at all (see ``hold``)."""
    try:
        rel = await updates.newest_release()
    except Exception as exc:  # noqa: BLE001 — the caller decides what "unknown" means
        log.warning("couldn't find the newest %s release: %s", updates.channel(), exc)
        return None
    return rel["tag"] if rel else None


def hold(*, target: str | None, server: str, channel: str) -> dict | None:
    """Why the VM's update script must not run, as the result it would have reported, or
    ``None`` to run it with ``--tag target``. Both of these would move a server backwards or
    off the app's channel:

    - no target (GitHub couldn't be asked, or has nothing on the channel): with no ``--tag``
      the script falls back to GitHub's latest release, which is stable and may be older
      than the server. ``no-release`` is undecided (see ``decided``), so the next launch
      tries again.
    - a server already past the target, which is where switching from beta to stable
      leaves it until the next stable release overtakes the beta it's on. Only a server
      version that reads as a release counts: an odd image label mustn't pin a VM forever.
    """
    if not target:
        name = "beta" if channel == "beta" else "release"
        return {"ok": False, "status": "no-release", "message": f"couldn't find the newest {name} on GitHub"}
    if server and parse(server) and is_newer(server, target):
        return {
            "ok": True,
            "status": "server-ahead",
            "message": f"the server is on {display(server)}, which is newer than {display(target)}",
            "tag": target,
        }
    return None


async def _apply_update(conn, server: Target, app_dir: str, server_version: str) -> dict:
    """Run the VM's update script over an open connection and report what it did.

    ``server`` and ``app_dir`` are the install this connection belongs to, so the outcome is
    recorded against the right bot. ``server_version`` is what the VM reports running.
    """
    tag = await _target()
    result = hold(target=tag, server=server_version, channel=updates.channel())
    out = ""
    script_ok = False
    if result is None:
        # Always this build's script: one an older client left behind may predate the lock
        # that keeps two bots on the same VM from updating at once.
        await _on(conn).install_managed(conn, app_dir)
        result, out, script_ok = await _on(conn).update(conn, app_dir, tag)
    state = await _on(conn).probe(conn, app_dir)

    # Stamp the build that reconciled this VM, so ``decide`` doesn't keep repeating a run
    # that already said its piece — a retry belongs to a *newer* client build, not to every
    # launch of this one. Skipped when the run decided nothing (see ``decided``), because
    # then the next launch genuinely should try again. Only if the app is still pointed at
    # this VM — the operator may have switched bots while we ran, and the config we'd be
    # writing then belongs to someone else's server.
    if decided(result):
        try:
            current = await _load()
            if current and server_of(current).key == server.key and app_dir_of(current) == app_dir:
                await runtime_config.save(server_synced_version=current_version())
        except Exception as exc:  # noqa: BLE001 — the update itself already happened
            log.warning("could not record the synced version: %s", exc)

    ok = bool(result.get("ok")) if result else script_ok
    applied = {
        "ok": ok,
        "updated": bool(result.get("updated")),
        "rolled_back": bool(result.get("rolled_back")),
        "status": result.get("status") or "",
        "message": result.get("message") or "",
        "tag": result.get("tag") or "",
        "running": state.get("running"),
        "health": state.get("health"),
        "version": state.get("version"),
        "log": out[-2000:],
    }
    if not ok:
        applied["error"] = result.get("message") or "The update did not complete."
    return applied


# ── automatic updates ───────────────────────────────────────────────────────────
# The VM used to update itself on a daily systemd timer, because the app was the only
# trigger and an operator who rarely opened it left their server months behind. That traded
# one drift for another: the timer moved a server onto a release nobody had asked for, up to
# a day after the fact, and the app could sit at a different version the whole time.
#
# So the client drives it. It is the side that knows a release exists — it just installed
# one on itself — and the moment it comes up ahead of the VM is exactly the moment the two
# should be brought back together.

_auto: dict = {"running": False, "reason": ""}
_tasks: set[asyncio.Task] = set()
# One reconcile at a time — a boot and an adopt can land together. A move holds it too
# (``migrate._move``): it stops the container an update would start again.
_gate = asyncio.Lock()


# Statuses ``olisar-update.sh`` emits when it never reached a release at all: GitHub or
# GHCR was unreachable, so nothing about this VM was settled and the next launch should try
# again. Every other status is an answer — applied, already current, staged onto a stopped
# server, rolled back — and running the script again from the same build only repeats it.
_UNDECIDED_STATUSES = frozenset({"no-release", "pull-failed", "no-digest"})


def decided(result: dict) -> bool:
    """Whether an update run actually settled what this VM is on.

    The test for stamping ``server_synced_version``, which is in turn what stops ``decide``
    repeating a run — so the distinction it draws is "did we learn anything", not "did it
    succeed". A rollback is a firm answer; a VM we couldn't fetch a release for is not.
    """
    status = str(result.get("status") or "")
    return bool(status) and status not in _UNDECIDED_STATUSES


def decide(*, client: str, server: str, synced: str, unfinished: bool = False) -> str:
    """Why the VM should be updated right now, or ``""`` to leave it alone.

    ``client``  the version of this build        ``server``  the version the VM is running
    ``synced``  the build that last reconciled this VM ("" = never)

    Pure, because the triggers are the whole feature: an app that quietly reinstalls a
    release on someone's server needs its reasons to be readable and tested.
    """
    if not client or same_version(client, UNKNOWN_VERSION):
        return ""  # a build that can't tell what it is has no business moving a server
    # This build already had its go at this VM, and the script it runs is deterministic —
    # so whatever that run settled on (applied, already current, staged onto a stopped
    # server, rolled back), running it again now would settle on the same thing. Wait until
    # the app itself moves forward. Without this the reasons below never converge whenever
    # the script can't raise the version the VM *reports*: a stopped server is repinned but
    # deliberately left down, so it keeps reporting the image it last ran, and every launch
    # would re-run the script, re-lock the panel, and re-pull.
    if synced and not is_newer(client, synced):
        return ""
    if server:
        # The VM's version is readable, so it answers the question on its own. ``unfinished``:
        # it's on this build's release, by an update that was cut off before the bot came up.
        if is_newer(client, server):
            return "client-ahead"
        return "unfinished" if unfinished and not is_newer(server, client) else ""
    # No readable version (a container that has never started, or an image from before the
    # OCI labels). Fall back to the app's own history: this build is newer than the one that
    # last reconciled the VM, which is what a relaunch after a self-update looks like.
    return "relaunched" if synced else ""


def spawn_autoupdate() -> None:
    """Kick off ``autoupdate`` in the background. Fire-and-forget by design: it is an SSH
    round trip and possibly a multi-minute image pull, and nothing local waits on it. The
    task is held in a module-level set so it can't be garbage-collected mid-flight."""
    task = asyncio.create_task(autoupdate(), name="olisar-server-autoupdate")
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def autoupdate() -> dict:
    """Bring the VM onto the newest release when this client has moved ahead of it.

    Runs at backend startup and after adopting a VM — so the app relaunching onto a newer
    build (which is what every self-update ends in) carries the server along with it, and a
    server found behind is caught the next time the app opens. Never raises: a VM we
    couldn't reach, or couldn't fetch a release for, is simply retried on the next launch
    (neither leaves a ``server_synced_version`` stamp — see ``decided``).
    """
    async with _gate:
        return await _reconcile()


async def _reconcile() -> dict:
    """One pass: read what the VM is running, decide, and apply the release if there's a
    reason to. Serialised by ``_gate`` so two triggers can't pull into the same VM at once."""
    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"skipped": "no-server"}
    client = current_version()
    try:
        conn = await _connect(server_of(cfg))
    except Exception as exc:  # noqa: BLE001
        log.info("auto-update: %s unreachable (%s) — retrying on the next launch", cfg.server_host, exc)
        return {"skipped": "unreachable"}
    app_dir = app_dir_of(cfg)
    # An install deployed before installs were marked has no mark, and nothing but a deploy
    # or an adoption used to write one; without it, a reset and a setup onto a new Discord
    # application can't tell the install is this bot's. This bot runs from it, so claim it,
    # on every launch until that's done, never over another bot's mark. Side by side with the
    # probe, over the one connection.
    async def claim() -> None:
        try:
            await _on(conn).mark_owner(conn, app_dir, owner_of(cfg), if_unmarked=True)
        except Exception as exc:  # noqa: BLE001 — the update doesn't depend on it
            log.warning("couldn't mark ~/%s as this bot's: %s", app_dir, exc)

    try:
        _, state = await asyncio.gather(claim(), _on(conn).probe(conn, app_dir))
        reason = decide(
            client=client,
            server=state.get("version") or "",
            synced=cfg.server_synced_version or "",
            unfinished=bool(state.get("applying")),
        )
        if not reason:
            return {"skipped": "up-to-date", "version": state.get("version") or ""}
        log.info(
            "auto-update (%s): this app is v%s, the server is v%s — applying the newest release",
            reason, display(client), display(state.get("version")) or "unknown",
        )
        _auto.update(running=True, reason=reason)
        try:
            applied = await _apply_update(conn, server_of(cfg), app_dir, state.get("version") or "")
        finally:
            _auto.update(running=False, reason="")
    except Exception as exc:  # noqa: BLE001 — a failed update must not take the app down
        log.warning("auto-update failed: %s", exc)
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()
    log.info("auto-update: %s", applied.get("message") or applied.get("status") or "done")
    return {**applied, "reason": reason}


async def power(action: str) -> dict:
    """Start (`up`), stop (`stop`) or `restart` the bot's container (or process) on the stored VM.

    ``up`` boots whatever digest the compose file is pinned to — it deliberately does NOT
    pull. Start used to pull first, which meant an operator who stopped their bot for a
    week silently came back on a different version. Only ``autoupdate`` moves the release.
    """
    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"ok": False, "error": "No server configured yet."}
    try:
        conn = await _connect(server_of(cfg))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    try:
        await _on(conn).power(conn, app_dir_of(cfg), action)
    except Exception as exc:  # noqa: BLE001
        conn.close()
        return {"ok": False, "error": str(exc)}
    conn.close()
    return {"ok": True, "running": action != "stop"}


async def stop_install(server: Target, app_dir: str) -> None:
    """Stop the bot in ``~/<app_dir>`` on ``server``, whichever one this app points at."""
    conn = await _connect(server)
    try:
        await _on(conn).stop_if_there(conn, app_dir)
    finally:
        conn.close()


# Ask the running container to start its Discord bot. The console's power button does this
# in-process; from the desktop the only way in is loopback, which ``docker exec`` can reach
# and the funnel cannot, with the local token the container wrote to its data directory. The program is base64'd so it can ride on the same stdin as the
# shell script that launches it (``bash -s``), and python is in the image.
_BOT_ON_PY = """
import json, os, urllib.error, urllib.request
try:
    with open(os.path.join(os.environ.get("OLISAR_DATA_DIR", ""), "local-token")) as f:
        token = f.read().strip()
except OSError:
    token = ""
req = urllib.request.Request(
    "http://127.0.0.1:8000/api/bot/local",
    data=b'{"on": true}',
    headers={"Content-Type": "application/json", "X-Olisar-Local": token},
    method="POST",
)
try:
    with urllib.request.urlopen(req, timeout=25) as resp:
        body = json.loads(resp.read().decode() or "{}")
except urllib.error.HTTPError as exc:
    print(json.dumps({"ok": False, "status": exc.code}))
except Exception as exc:
    starting = isinstance(getattr(exc, "reason", exc), ConnectionError)
    print(json.dumps({"ok": False, "error": "The server is still starting. Try again in a minute." if starting else str(exc)}))
else:
    print(json.dumps({"ok": True, "running": bool(body.get("running"))}))
"""


def _bot_on_script(app_dir: str = APP_DIR) -> str:
    payload = base64.b64encode(_BOT_ON_PY.encode()).decode()
    return (
        "set +e\n"
        f"cd ~/{app_dir} 2>/dev/null || {{ echo '{{\"ok\":false,\"error\":\"No Olisar install on the server.\"}}'; exit 0; }}\n"
        "CID=$(dk compose ps -q 2>/dev/null | head -1)\n"
        "[ -n \"$CID\" ] || { echo '{\"ok\":false,\"error\":\"The server is not running.\"}'; exit 0; }\n"
        f"printf '%s' '{payload}' | base64 -d | dk exec -i \"$CID\" python -\n"
    )


def parse_bot_on(stdout: str, stderr: str = "") -> dict:
    """What the container answered when asked to turn the bot on. Pure, for the tests.

    A 404 is an image from before this route existed. The panel says so and points at the
    console, which can still turn the bot on.
    """
    for line in reversed((stdout or "").strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            answer = json.loads(line)
        except ValueError:
            break
        if not isinstance(answer, dict):
            break
        if answer.get("status") == 404:
            return {
                "ok": False,
                "error": "This server needs an update before the bot can be turned on from here. Open the console to turn it on.",
            }
        if answer.get("ok") is False:
            detail = str(answer.get("error") or "").strip()
            return {"ok": False, "error": detail or "Couldn't turn the bot on."}
        return {"ok": True, "running": bool(answer.get("running", True))}
    detail = " ".join((stderr or stdout or "").split())[-300:]
    return {"ok": False, "error": detail or "Couldn't turn the bot on."}


async def turn_bot_on() -> dict:
    """Start the Discord bot inside the running container. The container stays up.

    This is the console's power-on, reached over SSH. It does not ``docker compose up``:
    that boots a stopped server, which is ``power('up')``.
    """
    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"ok": False, "error": "No server configured yet."}
    try:
        conn = await _connect(server_of(cfg))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    try:
        stdout, stderr = await _on(conn).bot_on(conn, app_dir_of(cfg))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc) or "The server took too long to answer."}
    finally:
        conn.close()
    return parse_bot_on(stdout, stderr)


async def logs(which: str = "bot", tail: int = 200) -> dict:
    """Recent VM logs over SSH for the control panel's Logs view. ``which='bot'`` returns the
    container logs; ``which='funnel'`` filters them to the Tailscale Funnel lines (the funnel
    runs in-process inside the same container, so its output is interleaved in the same logs)."""
    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"ok": False, "error": "No server configured yet."}
    n = max(1, min(int(tail or 200), 2000))
    try:
        conn = await _connect(server_of(cfg))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    try:
        out = await _on(conn).logs(conn, app_dir_of(cfg), which, n)
    except Exception as exc:  # noqa: BLE001
        conn.close()
        return {"ok": False, "error": str(exc)}
    conn.close()
    return {"ok": True, "logs": out.strip()[-8000:]}


async def status() -> dict:
    """What's running on the VM: run state, health, version, digest, public URL, logs.

    One SSH round-trip (connect + a single remote script — see ``_probe``). An earlier
    implementation ran three sequential ``docker compose`` commands and grepped the
    *entire* container log history for the funnel URL; on a long-running VM that routinely
    exceeded the control panel's 40s fetch budget, which the UI then painted as
    "Unreachable" even though SSH (and the Logs view) still worked.
    """
    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"configured": False}
    # ``auto_updating`` rides along on every answer, including the failures: while an
    # automatic update recreates the container, the probe legitimately reads as stopped or
    # unreachable, and the panel would otherwise report that as a server that fell over.
    server = server_of(cfg)
    base = {
        "configured": True, "host": server.host, "port": server.port, "user": server.user,
        "private": server.private, "auto_updating": _auto["running"],
    }
    try:
        conn = await _connect(server)
    except Exception as exc:  # noqa: BLE001
        return {**base, "reachable": False, "error": str(exc), "stage": getattr(exc, "stage", "")}
    try:
        probe = await _on(conn).probe(conn, app_dir_of(cfg))
    except Exception as exc:  # noqa: BLE001
        conn.close()
        return {**base, "reachable": True, "error": str(exc)}
    conn.close()
    return {**base, "reachable": True, **probe}


# ── activity feed ───────────────────────────────────────────────────────────────
# What the bot has been doing, for the server app's final screen. The feed is built inside
# the container, next to the database the bot uses (olisar/activity.py), and read back over
# the same kind of SSH round trip as the status probe. Polled every ~20s while that screen
# is open, so the whole call is held well under the console's 30s fetch budget.

ACTIVITY_CONNECT_TIMEOUT = 10  # seconds to open the SSH connection
ACTIVITY_RUN_TIMEOUT = 12      # seconds for the feed to come back once connected
ACTIVITY_TIMEOUT = 24          # the whole call, whatever it's stuck on

_ACTIVITY_TEMPLATE = """set +e
cd ~/@APP_DIR@ 2>/dev/null || { echo '__OLISAR_NO_INSTALL__'; exit 0; }
CID=$(dk compose ps -q 2>/dev/null | head -1)
[ -n "$CID" ] || { echo '__OLISAR_NOT_RUNNING__'; exit 0; }
dk exec "$CID" timeout @RUN@ python -m olisar.activity
"""


def _activity_script(app_dir: str = APP_DIR) -> str:
    # The in-container limit sits under ours, so a stuck read is killed where it runs
    # rather than left behind when the connection drops.
    return _ACTIVITY_TEMPLATE.replace("@APP_DIR@", app_dir).replace(
        "@RUN@", str(ACTIVITY_RUN_TIMEOUT - 2)
    )


def parse_activity(stdout: str, stderr: str = "") -> dict:
    """Turn what the container printed into the feed, or why there isn't one. Pure, for the
    tests.

    An image from before the feed existed has no ``olisar.activity``: that's
    ``{ok: True, supported: False, items: []}``, not an error, so the screen just shows no
    memories until the server updates."""
    stdout, stderr = stdout or "", stderr or ""
    if "__OLISAR_NO_INSTALL__" in stdout:
        return {"ok": False, "error": "There's no Olisar install on the server."}
    if "__OLISAR_NOT_RUNNING__" in stdout:
        return {"ok": False, "error": "The server isn't running."}
    if "No module named olisar.activity" in stdout + stderr:
        return {"ok": True, "supported": False, "items": []}
    for line in reversed(stdout.strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            answer = json.loads(line)
        except ValueError:
            break
        if not isinstance(answer, dict):
            break
        if not answer.get("ok"):
            return {"ok": False, "error": str(answer.get("error") or "The server couldn't read its activity.")}
        items = answer.get("items")
        return {
            "ok": True,
            "supported": True,
            "items": items if isinstance(items, list) else [],
            "members": answer.get("members") if isinstance(answer.get("members"), dict) else None,
            "health": answer.get("health") if isinstance(answer.get("health"), dict) else None,
        }
    detail = " ".join((stderr or stdout).split())[-300:]
    return {"ok": False, "error": detail or "The server's activity couldn't be read."}


async def activity() -> dict:
    """The server bot's activity feed (see ``olisar.activity.feed`` for its items), or
    ``{ok: False, error}`` when the VM can't be reached or the bot isn't running."""
    cfg = await _load()
    if not (cfg and cfg.server_host):
        return {"ok": False, "error": "This bot isn't running on a server."}
    try:
        return await asyncio.wait_for(_activity(cfg), timeout=ACTIVITY_TIMEOUT)
    except asyncio.TimeoutError:
        return {"ok": False, "error": "The server took too long to answer."}


async def _activity(cfg: AppConfig) -> dict:
    try:
        conn = await _connect(server_of(cfg), connect_timeout=ACTIVITY_CONNECT_TIMEOUT)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    try:
        stdout, stderr = await _on(conn).activity(conn, app_dir_of(cfg), ACTIVITY_RUN_TIMEOUT)
    except asyncio.TimeoutError:
        return {"ok": False, "error": "The server took too long to answer."}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc) or type(exc).__name__}
    finally:
        conn.close()
    return parse_activity(stdout, stderr)


# ── cross-host data transfer (used by olisar.runtime.migrate) ───────────────────
# The bot's data is the self-contained SQLite DB (vectors + FTS live inside it) plus the
# kb_uploads/ dir of uploaded documents. On the VM these sit in the `olisar-data` named
# volume, which isn't on the host filesystem — so we stage it through a throwaway helper
# container that mounts the volume, then SFTP the staged files. The caller stops the source
# first (so the WAL is flushed) and keeps the old copy as a backup.


def pick_volume(names: list[str], app_dir: str) -> str:
    """The data volume of the compose project in ``~/<app_dir>`` among a VM's volumes.
    Compose names a project after its directory, so that project's volume is
    ``<app_dir>_olisar-data``. Pure, for the tests."""
    names = [n.strip() for n in names if n.strip()]
    exact = f"{app_dir}_olisar-data"
    if exact in names:
        return exact
    # A VM with only ever one install, whose volume predates this naming (a hand-edited
    # compose file): the old substring match, but only when it can't be someone else's.
    candidates = [n for n in names if n.endswith("olisar-data")]
    if app_dir == APP_DIR and len(candidates) == 1:
        return candidates[0]
    return ""


async def _volume_name(conn, app_dir: str) -> str:
    """The actual Docker volume backing ``~/<app_dir>``'s `olisar-data` (Compose prefixes
    it with the project name, e.g. `olisar_olisar-data`)."""
    out = await _run(conn, "dk volume ls -q 2>/dev/null || true", timeout=30)
    name = pick_volume(out.splitlines(), app_dir)
    if not name:
        raise RuntimeError(f"couldn't find the data volume for ~/{app_dir} on the server")
    return name


async def _empty_staging(conn, app_dir: str, name: str) -> None:
    """An empty ``~/<app_dir>/<name>``, only open to this account: it's about to hold the bot's
    whole database. The helper container writes there as root, and what it leaves behind when
    it's stopped partway is only root's to delete, so then a container deletes it."""
    path = f"~/{app_dir}/{name}"
    await _run(
        conn,
        f"mkdir -p {path} && chmod 700 {path} && {{ rm -rf {path}/* 2>/dev/null; "
        f"[ -z \"$(ls -A {path})\" ] || dk run --rm -v {path}:/s:z {_HELPER_IMAGE} sh -c 'rm -rf /s/*'; }}",
        timeout=120,
    )


async def _sftp_exists(sftp, path: str) -> bool:
    try:
        await sftp.stat(path)
        return True
    except Exception:  # noqa: BLE001 — any stat failure means "treat as absent"
        return False


async def read_env(server: Target, app_dir: str = APP_DIR) -> str:
    """The VM's `.env` text. For server-hosted bots the Discord creds + API keys live here
    (not in the local DB), so a move to local / another server reads them from here."""
    conn = await _connect(server)
    try:
        return await _on(conn).read_file(conn, f"{app_dir}/.env")
    finally:
        conn.close()


async def export_data(server: Target, dest_dir: Path, app_dir: str = APP_DIR) -> None:
    """Stop the bot on the VM and copy its data — `olisar.db` (+ any WAL/SHM sidecars),
    `kb_uploads/` and its Tailscale device in `tailscale/` — into the local `dest_dir` over SFTP. Leaves the bot stopped and its data
    there, so the VM remains a full backup."""
    conn = await _connect(server)
    try:
        folder = await _on(conn).stop_for_export(conn, app_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        async with conn.start_sftp_client() as sftp:
            base = f"{await sftp.realpath('.')}/{app_dir}/{folder}"
            for name in ("olisar.db", "olisar.db-wal", "olisar.db-shm"):
                if await _sftp_exists(sftp, f"{base}/{name}"):
                    # follow_symlinks: a link on the VM is fetched as the file it points at,
                    # so what lands here is a plain file (see _download_docs).
                    await sftp.get(f"{base}/{name}", str(dest_dir / name), follow_symlinks=True)
            if await _sftp_exists(sftp, f"{base}/kb_uploads"):
                await _download_docs(sftp, f"{base}/kb_uploads", dest_dir / "kb_uploads")
            node = f"{base}/tailscale"
            if await _sftp_exists(sftp, f"{node}/{NODE_STATE}"):
                (dest_dir / "tailscale").mkdir(mode=0o700, exist_ok=True)
                await sftp.get(f"{node}/{NODE_STATE}", str(dest_dir / "tailscale" / NODE_STATE), follow_symlinks=True)
                if await _sftp_exists(sftp, f"{node}/certs"):
                    await _download_docs(sftp, f"{node}/certs", dest_dir / "tailscale" / "certs")
    finally:
        conn.close()


def _plain_name(name: str) -> bool:
    """A bare file name: no directory part, and not one that climbs out of its directory."""
    return bool(name) and name not in (".", "..") and not any(c in name for c in "/\\\0")


async def _download_docs(sftp, remote_dir: str, local_dir: Path) -> None:
    """Copy the VM's uploaded documents (a flat directory of files) into ``local_dir``, one
    plain file at a time.

    What comes back from a VM is only as trustworthy as the VM. A recursive SFTP get writes
    each entry under whatever name the server lists (asyncssh joins it on as given, so "../x"
    or an absolute name lands outside the destination), and copies a symlink as a symlink,
    pointing wherever the server says. The move then re-points the database's documents at
    these files and uploads them to the next VM, so a planted link would have this machine
    read, index or overwrite a file of the attacker's choosing. So each entry is checked with
    lstat, and only plain files under plain names are fetched. ``follow_symlinks`` covers a
    file swapped for a link after that check: its bytes then come from wherever the link points
    on the VM, but what lands here is still a plain file."""
    top = await sftp.lstat(remote_dir)
    if top.type != asyncssh.FILEXFER_TYPE_DIRECTORY:
        log.warning("not downloading %s from the server: it isn't a directory", remote_dir)
        return
    local_dir.mkdir(parents=True, exist_ok=True)
    for entry in await sftp.readdir(remote_dir):
        name = entry.filename
        if name in (".", ".."):
            continue
        if not _plain_name(name):
            log.warning("not downloading %r from the server's kb_uploads: not a plain file name", name)
            continue
        remote = f"{remote_dir}/{name}"
        if (await sftp.lstat(remote)).type != asyncssh.FILEXFER_TYPE_REGULAR:
            log.warning("not downloading %s from the server: not a plain file", remote)
            continue
        await sftp.get(remote, str(local_dir / name), follow_symlinks=True)


async def import_data(
    server: Target, src_dir: Path, app_dir: str = APP_DIR, *, tunnel_key: str = "", before_start=None,
) -> None:
    """Load a staged `olisar.db` (+ `kb_uploads/` and `tailscale/`) from `src_dir` into ``~/<app_dir>``'s data
    and (re)start the bot. It must already be deployed there. Removes any stale WAL/SHM so the
    replaced DB opens clean. ``tunnel_key`` is the Tailscale key a deploy with ``node_follows``
    left out. ``before_start`` is awaited once the data is in place: until then the copy it
    came from is the bot's, and from then on this one is, started yet or not."""
    conn = await _connect(server)
    try:
        await _on(conn).stop_for_import(conn, app_dir)
        async with conn.start_sftp_client() as sftp:
            base = f"{await sftp.realpath('.')}/{app_dir}/import"
            await sftp.put(str(src_dir / "olisar.db"), f"{base}/olisar.db")
            kb = src_dir / "kb_uploads"
            if kb.is_dir():
                await sftp.put(str(kb), f"{base}/kb_uploads", recurse=True)
            node = src_dir / "tailscale"
            if node.is_dir():
                await sftp.put(str(node), f"{base}/tailscale", recurse=True)
        if node.is_dir() and tunnel_key:
            env_text = await _on(conn).read_file(conn, f"{app_dir}/.env")
            if not env_text.strip():
                raise RuntimeError("Couldn't read this bot's configuration on the server.")
            await _on(conn).write_env(conn, app_dir, _set_env_line(env_text, "TAILSCALE_AUTH", tunnel_key) + "\n")
        await _on(conn).load_import(conn, app_dir)
        if before_start is not None:
            await before_start()
        await _on(conn).power(conn, app_dir, "up")
    finally:
        conn.close()


# ── Linux ─────────────────────────────────────────────────────────────────────────


class _Linux:
    """What the functions above do their own way on Linux, where a bot is a compose project.
    ``olisar.runtime.native`` has the same methods for the other systems."""

    SETTING_UP = "Setting up Docker…"

    inspect = staticmethod(_inspect)
    set_up = staticmethod(_set_up)
    scan = staticmethod(_scan)
    mark_owner = staticmethod(_mark_owner)
    install_managed = staticmethod(_install_managed)
    probe = staticmethod(_probe)

    @staticmethod
    def cant_be_driven(facts: machine.Facts) -> bool:
        """Whether an install found there can't be used until the server is set up."""
        return "docker_group" in machine.changes(facts)

    @staticmethod
    async def authorize(conn, pubkey: str) -> bool:
        r = await _bash(conn, machine.authorize_script(pubkey), timeout=30, shell="sh")
        return r.exit_status == 0

    @staticmethod
    async def read_file(conn, path: str) -> str:
        """A small text file in the account's home folder, "" if it isn't there."""
        return await _read_file(conn, f"~/{path}")

    @staticmethod
    async def read_json(conn, path: str) -> dict:
        return native.parse_json(await _read_file(conn, f"~/{path}"))

    @staticmethod
    async def write_env(conn, app_dir: str, text: str) -> None:
        await _write_file(conn, f"~/{app_dir}/.env", text)
        await _run(conn, f"chmod 600 ~/{app_dir}/.env", timeout=30)

    @staticmethod
    async def start_release(conn, app_dir: str, tag: str) -> str:
        """Put ``tag`` on the server and start it, and return what was printed doing so. Raises
        ``native.NotStarted`` when it doesn't end up running."""
        # Long enough to wait out another bot's update on the same VM (the script serialises
        # them) and then run this one.
        r = await _bash(
            conn, f"rm -f ~/{app_dir}/last-update.json; bash ~/{app_dir}/{UPDATE_SCRIPT} --start --tag {shlex.quote(tag)}",
            timeout=1500,
        )
        out = (r.stdout + r.stderr).strip()
        if r.exit_status != 0:
            raise native.NotStarted(await _Linux.read_json(conn, f"{app_dir}/last-update.json"), out)
        return out

    @staticmethod
    async def update(conn, app_dir: str, tag: str) -> tuple[dict, str, bool]:
        """Put ``tag`` on the server: how that went (``last-update.json``), what was printed,
        and whether it exited cleanly."""
        r = await _bash(conn, f"bash ~/{app_dir}/{UPDATE_SCRIPT} --tag {shlex.quote(tag)}", timeout=2400)
        result = await _Linux.read_json(conn, f"{app_dir}/last-update.json")
        return result, (r.stdout + r.stderr).strip(), r.exit_status == 0

    @staticmethod
    async def power(conn, app_dir: str, action: str) -> None:
        do, timeout = {"up": ("up -d", 180), "restart": ("restart", 180)}.get(action, ("stop", 120))
        await _run(conn, f"cd ~/{app_dir} && dk compose {do}", timeout=timeout)

    @staticmethod
    async def stop_if_there(conn, app_dir: str) -> None:
        # A connection lost partway leaves the script running, about to start the bot. It's told
        # to end, and its lock is free once whatever it had Docker doing is over too.
        await _run(
            conn,
            f'pkill -u "$(id -u)" -f "$HOME/{app_dir}/olisar-update[.]sh" 2>/dev/null || true; '
            '! command -v flock >/dev/null 2>&1 || flock -w 90 "${TMPDIR:-/tmp}/olisar-update.lock" true || true; '
            f"[ ! -f ~/{app_dir}/docker-compose.yml ] || {{ cd ~/{app_dir} && dk compose stop; }}",
            timeout=210,
        )

    @staticmethod
    async def recreate(conn, app_dir: str) -> None:
        """Start the bot again on the ``.env`` as it is now."""
        await _run(conn, f"cd ~/{app_dir} && dk compose up -d --force-recreate", timeout=180)

    @staticmethod
    async def bot_on(conn, app_dir: str) -> tuple[str, str]:
        r = await _bash(conn, _bot_on_script(app_dir), timeout=40)
        return r.stdout, r.stderr

    @staticmethod
    async def logs(conn, app_dir: str, which: str, lines: int) -> str:
        cmd = f"cd ~/{app_dir} && dk compose logs --tail {lines} --no-color 2>/dev/null"
        if which == "funnel":
            # Match the local funnel-log filter: tunnel loggers + the sidecar URL/error markers.
            cmd += " | grep -Ei 'olisar\\.tunnel|olisar\\.api\\.tunnel|tailscale|funnel|ts\\.net|OLISAR_FUNNEL_(URL|ERROR)'"
        # Last: ahead of the grep, ``true`` was all the grep was given to filter. Here it also
        # covers a tail with no funnel lines in it, which grep alone reports as a failure.
        return await _run(conn, f"{cmd} || true", timeout=40)

    @staticmethod
    async def activity(conn, app_dir: str, timeout: float) -> tuple[str, str]:
        r = await _bash(conn, _activity_script(app_dir), timeout=timeout)
        return r.stdout, r.stderr

    @staticmethod
    async def stop_for_export(conn, app_dir: str) -> str:
        """Stop the bot and return the folder in ``~/<app_dir>`` its data can be copied from."""
        # An update this app isn't waiting on any more (it was closed during one, or cut off
        # from it) is still running here, and would start the bot again under the copy.
        await _Linux.stop_if_there(conn, app_dir)
        vol = await _volume_name(conn, app_dir)
        await _empty_staging(conn, app_dir, "export")
        await _run(
            conn,
            f"dk run --rm -v {vol}:/v -v ~/{app_dir}/export:/out:z {_HELPER_IMAGE} sh -c "
            "'set -e; for f in olisar.db olisar.db-wal olisar.db-shm; do "
            "if [ -f /v/$f ]; then cp /v/$f /out/$f; fi; done; "
            "if [ -d /v/kb_uploads ]; then cp -a /v/kb_uploads /out/kb_uploads; fi; "
            f"if [ -f /v/tailscale/{NODE_STATE} ]; then mkdir /out/tailscale; "
            f"for f in {NODE_STATE} certs; do [ ! -e /v/tailscale/$f ] || cp -a /v/tailscale/$f /out/tailscale/; done; fi; "
            "chmod -R a+rwX /out; chmod 700 /out'",
            timeout=600,
        )
        return "export"

    @staticmethod
    async def stop_for_import(conn, app_dir: str) -> None:
        """Stop the bot and leave an empty ``~/<app_dir>/import`` for its new data."""
        await _run(conn, f"cd ~/{app_dir} && dk compose stop", timeout=120)
        await _empty_staging(conn, app_dir, "import")

    @staticmethod
    async def load_import(conn, app_dir: str) -> None:
        """Replace the bot's data with what's in ``~/<app_dir>/import``."""
        vol = await _volume_name(conn, app_dir)
        await _run(
            conn,
            f"dk run --rm -v {vol}:/v -v ~/{app_dir}/import:/in:z {_HELPER_IMAGE} sh -c "
            "'set -e; rm -f /v/olisar.db /v/olisar.db-wal /v/olisar.db-shm; "
            "cp /in/olisar.db /v/olisar.db; rm -rf /v/kb_uploads; "
            "if [ -d /in/kb_uploads ]; then cp -a /in/kb_uploads /v/kb_uploads; fi; "
            f"if [ -f /in/tailscale/{NODE_STATE} ]; then rm -rf /v/tailscale; mv /in/tailscale /v/tailscale; fi; "
            "chmod -R a+rwX /v; "
            # Tailscale only starts on a folder that's its own user's and nobody else's, and
            # the volume belongs to that user. What was uploaded belongs to this SSH account.
            "if [ -d /v/tailscale ]; then chown -R $(stat -c %u:%g /v) /v/tailscale; chmod -R u+rwX,go= /v/tailscale; fi'",
            timeout=600,
        )


_LINUX = _Linux()
