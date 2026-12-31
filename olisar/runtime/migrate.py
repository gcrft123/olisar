"""Move a bot between hosts, carrying its data and keeping the old copy as a backup.

Operates on this process's own bot — each bot is its own process, so moving one never touches
another. The matrix, keyed by the bot's current ``hosting_mode``:

  - **local → server**: deploy the target VM (config rebuilt from this profile's DB), then
    upload the local data into it. The local DB is left in place as the backup.
  - **server → local**: download the VM's data, read the VM's ``.env`` back for the Discord
    creds/keys (server-hosted bots keep those on the VM, not locally), run the bot here. The
    old local DB is renamed to ``*.pre-move.bak`` and the VM's volume is left intact — two
    backups.
  - **server → server, same address and port**: no-op.
  - **server → server, a different one**: download the old VM's data + ``.env``, deploy + upload
    to the new VM. The old VM is stopped but kept as a backup.

The bot's Tailscale device moves too (``_stage_node``), so its console keeps its address. A
device that joins on its own can't have the old one's name, which stays taken: Tailscale calls
it ``olisar-1``. Only one copy of a device can be online, so the old host's goes down first, and
the new host's first start, before the data is there, is without Tailscale (``remote.deploy``).

A destination VM that already runs other bots gets this one alongside them (see
``remote.deploy``); the data goes into whichever install directory the deploy chose.

The profile says the bot runs on the destination only once its data is there, just before it
starts on it. A move that's cut short (the app quit, a crash, a power cut) then leaves one copy
with the data that the profile points at: the old one until that save, the new one after.

Integrity: the source writer is always stopped first — a local bot via ``server.stop_bot`` +
``engine.reset_engine`` (which disposes the pool and flushes the WAL into the ``.db``), a VM
via ``docker compose stop`` — so the SQLite file is self-contained before it's copied.
``_finalize_db`` also merges any leftover WAL and re-points uploaded-doc paths at the
destination's ``kb_uploads`` dir (the absolute path differs between a VM at
``/var/lib/olisar`` and the local per-user data dir).

Kept separate from :mod:`olisar.runtime.remote` (SSH plumbing); heavy imports are deferred
into functions.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace

from olisar.runtime.machine import Target
from olisar.runtime.server_tool import NODE_STATE
from olisar.runtime.server_tool import finalize_db as _finalize_db

log = logging.getLogger("olisar.runtime.migrate")

# Guards against a concurrent/double move (operator double-click, two console tabs). A move
# is a rare, heavy operator action, so a flag + error is enough.
_moving = False


def is_moving() -> bool:
    """Whether a move is under way. The bot and its Tailscale device are stopped here for one,
    and until its data has arrived this is still where the profile says it runs: started
    again from the console or the tray, it would run beside the copy on the server."""
    return _moving


MOVING = "This bot is being moved. Try again when the move has finished."


# ── local file / sqlite helpers ─────────────────────────────────────────────────


def _stage_docs(db_path: str, dest_kb: Path) -> None:
    """Copy the docs this bot's database points at into ``dest_kb`` — those, not a directory.
    Before each bot had its own directory they all uploaded into the install's shared
    ``kb_uploads`` (the original bot's), so a directory copy would carry other bots' documents
    along, and one that only looked in this bot's own dir would leave its older ones behind."""
    con = sqlite3.connect(db_path, timeout=60)
    try:
        uris = [u for (u,) in con.execute("SELECT uri FROM kb_source WHERE type = 'doc'")]
    except sqlite3.Error:
        uris = []
    finally:
        con.close()
    for uri in uris:
        src = Path(uri or "")
        # Not through a symlink: one planted by an older download would upload whatever
        # file on this machine it points at.
        if src.is_file() and not src.is_symlink() and not (dest_kb / src.name).exists():
            dest_kb.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest_kb / src.name)


def _copy_db_files(src_db: str, dest_dir: Path) -> None:
    """Copy ``olisar.db`` + any WAL/SHM sidecars into ``dest_dir`` (names preserved)."""
    src = Path(src_db)
    dest_dir.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        f = Path(str(src) + suffix)
        if f.exists():
            shutil.copy2(f, dest_dir / (src.name + suffix))


def _copy_kb(src_kb: str, dest_kb: Path) -> None:
    """Merge uploaded-doc files from one ``kb_uploads`` dir into another (names preserved).
    Plain files only, on both ends: a symlink among the sources would copy in whatever it
    points at, and one already sitting at a destination name (left by a move from before the
    download refused them) would have the copy written through it, over the file it points at."""
    src = Path(src_kb)
    if not src.is_dir() or src.is_symlink():
        return
    dest_kb.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if f.is_file() and not f.is_symlink():
            dest = dest_kb / f.name
            if dest.is_symlink():
                dest.unlink()
            shutil.copy2(f, dest)


def _copy_node(src: Path, dest: Path) -> None:
    """Copy what makes a Tailscale device that device from one state directory into a new one:
    its keys, and its certificates, which Let's Encrypt only issues so many of in a week."""
    state = src / NODE_STATE
    if state.is_symlink() or not state.is_file():
        return
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copy2(state, dest / NODE_STATE)
    _copy_kb(str(src / "certs"), dest / "certs")


def _stage_node(staging: Path) -> bool:
    """Whether ``staging`` holds a Tailscale device that can move. One that can't be read, or
    never finished joining, is dropped, and the bot joins as a new device."""
    node = staging / "tailscale"
    try:
        json.loads((node / NODE_STATE).read_text("utf-8"))["_current-profile"]
    except FileNotFoundError:
        return False
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("the bot's Tailscale device can't be read, so it isn't moving", exc_info=True)
        shutil.rmtree(node, ignore_errors=True)
        return False
    return True


def _backup_and_replace(local_db: str, new_db: Path) -> None:
    """Rename the current profile DB to ``*.pre-move.bak`` (backup) and move the freshly
    downloaded DB into its place, clearing any stale WAL/SHM so the new file opens clean."""
    dst, bak = Path(local_db), Path(f"{local_db}.pre-move.bak")
    bak.unlink(missing_ok=True)
    if dst.exists():
        dst.replace(bak)
    for suffix in ("-wal", "-shm"):
        f = Path(str(dst) + suffix)
        if f.exists():
            f.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(new_db), str(dst))
    except BaseException:
        if bak.exists():
            bak.replace(dst)
        raise


async def _put_back(app, local_db: str) -> None:
    """Undo ``_backup_and_replace`` after a move that failed: the bot goes back to being one that
    runs on its server, which only the old database knows about."""
    from olisar import discord_app, runtime_config, runtime_keys
    from olisar.db import engine
    from olisar.runtime import server

    await server.stop_bot(app)
    await engine.reset_engine(local_db)
    for suffix in ("-wal", "-shm"):
        Path(local_db + suffix).unlink(missing_ok=True)
    Path(f"{local_db}.pre-move.bak").replace(local_db)
    runtime_config.invalidate()
    runtime_keys.invalidate()
    discord_app.invalidate()


# ── config snapshot / rebuild ────────────────────────────────────────────────────


def _g(obj: object, attr: str) -> str:
    return (getattr(obj, attr, "") or "") if obj is not None else ""


async def _snapshot_config() -> dict:
    """This bot's config as stored in its DB. Used to build the VM env for a
    local→server move, and to keep the SSH keypair + session secret across a server→local
    move (a local bot's creds live here; a server bot's live in the VM's .env)."""
    from olisar.db.engine import session_scope
    from olisar.db.models import AppConfig, AppSecret

    async with session_scope() as s:
        c = await s.get(AppConfig, 1)
        k = await s.get(AppSecret, 1)
        return {
            "discord_token": _g(c, "discord_token"),
            "discord_client_id": _g(c, "discord_client_id"),
            "discord_client_secret": _g(c, "discord_client_secret"),
            "target_guild_id": int((c.target_guild_id or 0) if c else 0),
            "session_secret": _g(c, "session_secret"),
            "tunnel_enabled": bool(c.tunnel_enabled) if c else False,
            "tunnel_hostname": _g(c, "tunnel_hostname"),
            "tunnel_node": _g(c, "tunnel_node"),
            "tunnel_token": _g(c, "tunnel_token"),
            "server_host": _g(c, "server_host"),
            "server_app_dir": _g(c, "server_app_dir"),
            "server_app_dir_at": _g(c, "server_app_dir_at"),
            "server_synced_version": _g(c, "server_synced_version"),
            "hosting_mode": _g(c, "hosting_mode") or "local",
            "server_ssh_user": _g(c, "server_ssh_user") or "ubuntu",
            "server_ssh_port": _g(c, "server_ssh_port") or 22,
            "server_ssh_pubkey": _g(c, "server_ssh_pubkey"),
            "server_ssh_privkey": _g(c, "server_ssh_privkey"),
            "server_known_hosts": _g(c, "server_known_hosts"),
            "gemini_api_key": _g(k, "gemini_api_key"),
            "cloudflare_account_id": _g(k, "cloudflare_account_id"),
            "cloudflare_api_token": _g(k, "cloudflare_api_token"),
            "uex_api_key": _g(k, "uex_api_key"),
        }


async def _allowlisted_ids() -> list[int]:
    from sqlalchemy import select

    from olisar.db.engine import session_scope
    from olisar.db.models import AdminUser

    async with session_scope() as s:
        rows = await s.scalars(
            select(AdminUser.discord_user_id).where(AdminUser.is_allowlisted.is_(True))
        )
        return [int(r) for r in rows]


def _build_env(snap: dict, allow: list[int]) -> str:
    """The VM ``.env`` for a local→server move — mirrors the setup wizard's deploy package
    (web/src/setup.tsx envFile), rebuilt from the local profile's stored config."""
    lines = [
        f"DISCORD_TOKEN={snap['discord_token']}",
        f"DISCORD_CLIENT_ID={snap['discord_client_id']}",
        f"DISCORD_CLIENT_SECRET={snap['discord_client_secret']}",
    ]
    if snap.get("target_guild_id"):
        lines.append(f"TARGET_GUILD_ID={snap['target_guild_id']}")
    if allow:
        lines.append("ADMIN_ALLOWLIST=" + ",".join(str(i) for i in allow))
    lines.append(f"GEMINI_API_KEY={snap['gemini_api_key']}")
    if snap.get("tunnel_token"):
        lines.append(f"TAILSCALE_AUTH={snap['tunnel_token']}")
    lines.append(f"OLISAR_FUNNEL_HOSTNAME={snap.get('tunnel_node') or 'olisar'}")
    if snap.get("cloudflare_account_id"):
        lines.append(f"CLOUDFLARE_ACCOUNT_ID={snap['cloudflare_account_id']}")
    if snap.get("cloudflare_api_token"):
        lines.append(f"CLOUDFLARE_API_TOKEN={snap['cloudflare_api_token']}")
    return "\n".join(lines)


async def _restore_config(snap: dict, env: dict[str, str]) -> None:
    """After a server→local move, write config into the freshly downloaded DB and flip it to
    local hosting. The VM's ``.env`` is authoritative for creds/keys (that's where a
    server-hosted bot kept them); the SSH keypair, the servers' host keys
    and the session secret come from the old local DB."""
    from olisar import discord_app, runtime_config, runtime_keys
    from olisar.db.engine import session_scope
    from olisar.db.models import AppSecret

    def pick(env_key: str, snap_key: str) -> str:
        return (env.get(env_key) or "").strip() or (snap.get(snap_key) or "")

    try:
        gid = int((env.get("TARGET_GUILD_ID") or "").strip() or (snap.get("target_guild_id") or 0))
    except ValueError:
        gid = 0

    await runtime_config.save(
        discord_token=pick("DISCORD_TOKEN", "discord_token"),
        discord_client_id=pick("DISCORD_CLIENT_ID", "discord_client_id"),
        discord_client_secret=pick("DISCORD_CLIENT_SECRET", "discord_client_secret"),
        target_guild_id=gid,
        session_secret=snap.get("session_secret") or "",
        tunnel_token=pick("TAILSCALE_AUTH", "tunnel_token"),
        tunnel_node=pick("OLISAR_FUNNEL_HOSTNAME", "tunnel_node"),
        tunnel_hostname="",     # re-resolved if Remote access is enabled locally
        tunnel_enabled=False,   # loopback is enough for the desktop app; re-enable to publish
        public_base_url="",
        server_ssh_user=snap.get("server_ssh_user") or "ubuntu",
        server_ssh_port=snap.get("server_ssh_port") or 22,
        server_ssh_pubkey=snap.get("server_ssh_pubkey") or "",
        server_ssh_privkey=snap.get("server_ssh_privkey") or "",
        server_known_hosts=snap.get("server_known_hosts") or "",
        hosting_mode="local",
        server_host="",
        server_app_dir="",
        server_app_dir_at="",
        configured=True,
    )
    async with session_scope() as s:
        row = await s.get(AppSecret, 1)
        if row is None:
            row = AppSecret(id=1)
            s.add(row)
        row.gemini_api_key = pick("GEMINI_API_KEY", "gemini_api_key")
        row.cloudflare_account_id = pick("CLOUDFLARE_ACCOUNT_ID", "cloudflare_account_id")
        row.cloudflare_api_token = pick("CLOUDFLARE_API_TOKEN", "cloudflare_api_token")
        row.uex_api_key = snap.get("uex_api_key") or ""
    runtime_config.invalidate()
    runtime_keys.invalidate()
    discord_app.invalidate()  # drop any cached OAuth app so the restored client_id is used


# ── orchestration ─────────────────────────────────────────────────────────────────


async def move(app, target: str, host: str, user: str, *, port: object = None, password: str = "") -> dict:
    """Move this bot to ``target`` ('local' or 'server'). ``host``/``user``/``port`` name the
    destination for a server target, and ``password`` is what ``remote.deploy`` takes. Returns
    ``{ok, platform, hosting_mode, host?, note?/log?, error?}``, with ``needs_password`` and
    ``fix`` when the destination turned the app away. ``platform`` is the destination's system,
    "" when that's this computer or isn't known.
    """
    return {"platform": "", **await _move(app, target, host, user, port, password)}


async def _move(app, target: str, host: str, user: str, port: object, password: str) -> dict:
    global _moving
    from olisar import runtime_config
    from olisar.runtime import remote

    target = (target or "").strip()
    if target not in ("local", "server"):
        return {"ok": False, "error": "Target must be 'local' or 'server'."}

    cur_mode = await runtime_config.hosting_mode()
    snap = await _snapshot_config()
    current = remote.server_of(SimpleNamespace(**snap))

    if cur_mode == "local" and target == "local":
        return {"ok": True, "hosting_mode": "local", "note": "This bot already runs on this computer."}
    dest = None
    if target == "server":
        try:
            dest = remote.parse_target(host, user, port)
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "stage": "address"}
        if cur_mode == "server" and dest.key == current.key:
            return {"ok": True, "hosting_mode": "server", "note": "That’s the same server — nothing to move."}
    if cur_mode == "server" and not current.host:
        return {"ok": False, "error": "No current server on record to move from."}

    if _moving:
        return {"ok": False, "error": "A move is already in progress."}
    # An update that found the bot running starts it again once the release is there, whatever
    # stopped it in between: under the copy of its data, or beside the copy the move started.
    # So neither begins while the other runs. The lock is also held for the look at the
    # server every launch starts with, which is over in seconds.
    if remote._gate.locked():
        return {
            "ok": False,
            "error": "Olisar is still checking or updating this bot’s server. Try again in a few minutes.",
        }
    _moving = True
    try:
        async with remote._gate:
            if dest is not None:
                # Before the bot is stopped where it runs now: a server that would turn the
                # deploy away does it here, with the bot still up.
                found = await remote.check(dest.host, dest.user, port=dest.port, password=password)
                if not found["ok"]:
                    return {k: found[k] for k in ("ok", "platform", "error", "needs_password", "fix", "stage")}
            if cur_mode == "local" and target == "server":
                return {**await _local_to_server(app, dest, password, snap), "platform": found["platform"]}
            if cur_mode == "server" and target == "local":
                return await _server_to_local(app, current, snap)
            if cur_mode == "server" and target == "server":
                return {**await _server_to_server(app, current, dest, password, snap), "platform": found["platform"]}
            return {"ok": False, "error": f"Unsupported move: {cur_mode} → {target}."}
    except Exception as exc:  # noqa: BLE001 — surfaced to the operator
        log.exception("bot move %s → %s failed", cur_mode, target)
        return {"ok": False, "error": str(exc)}
    finally:
        _moving = False


# Where a bot runs, and whether this computer publishes its console, among what
# ``_snapshot_config`` reads: what a move to a server changes once the data is there.
_WHERE = (
    "hosting_mode", "server_host", "server_ssh_user", "server_ssh_port", "server_app_dir", "server_app_dir_at",
    "server_synced_version", "tunnel_enabled", "tunnel_hostname",
)


# Seconds before each try at stopping what a failed move started. Losing the connection is a
# likely reason for the move to have failed, and it's often back a moment later.
_STOP_TRIES = (0, 10, 20)


async def _undo(snap: dict, dest: Target, app_dir: str) -> str:
    """Point this bot back at where it ran before a move that failed, and stop what the move
    started. A deploy that got as far as ``app_dir`` can have left the bot running there, on the
    same Discord token and with none of its data. Returns what the operator has to do about it
    when it can't be stopped, else ""."""
    from olisar import runtime_config
    from olisar.runtime import remote

    left = ""
    for wait in _STOP_TRIES if app_dir else ():
        await asyncio.sleep(wait)
        try:
            await remote.stop_install(dest, app_dir)
            left = ""
            break
        except Exception as exc:  # noqa: BLE001 — the bot still has to come back where it was
            log.warning("couldn't stop ~/%s on %s after a failed move: %s", app_dir, dest.host, exc)
            left = f" The bot may also be running on {dest.host}, in ~/{app_dir}. Stop it there."
    await runtime_config.save(**{k: snap[k] for k in _WHERE})
    return left


async def _local_to_server(app, dest: Target, password: str, snap: dict) -> dict:
    from olisar import runtime_config
    from olisar.db import engine
    from olisar.runtime import paths, remote, server

    if not snap.get("discord_token"):
        return {"ok": False, "error": "This bot has no Discord token stored locally to deploy."}

    local_db = engine.current_db_path()
    env = _build_env(snap, await _allowlisted_ids())
    steps: list[str] = []

    # Quiesce the local writer so the WAL is flushed into the .db before copying.
    await server.stop_bot(app)
    await server.stop_tunnel(app)
    await engine.reset_engine(local_db)

    app_dir = ""  # where the deploy put it, once it has
    staging = Path(tempfile.mkdtemp(prefix="olisar-move-"))
    try:
        _copy_db_files(local_db, staging)
        _copy_node(paths.tailscale_state_dir(), staging / "tailscale")
        node = _stage_node(staging)
        await asyncio.to_thread(_stage_docs, str(staging / "olisar.db"), staging / "kb_uploads")
        await asyncio.to_thread(_finalize_db, str(staging / "olisar.db"), remote.VM_KB)

        steps.append(f"Deploying Olisar to {dest.host} (this takes a few minutes)…")
        dep = await remote.deploy(
            dest.host, dest.user, env, port=dest.port, password=password, node_follows=node, switch=False,
        )
        app_dir = dep.get("app_dir") or ""
        if not dep.get("ok"):
            steps.append(dep.get("log", ""))
            raise RuntimeError(dep.get("error") or "Deploy failed.")

        async def switch() -> None:
            # Not before its data is there: a move cut short until then (the app quit, a crash)
            # leaves the bot this computer's, and the next launch runs it here. Its device
            # goes in the same save, or that launch would bring it up here beside the server's.
            await runtime_config.save(**dep["config"], tunnel_enabled=False, tunnel_hostname="")

        steps.append("Uploading your bot’s data to the server…")
        await remote.import_data(
            dest, staging, app_dir, tunnel_key=snap.get("tunnel_token") or "", before_start=switch,
        )
    except Exception as exc:  # noqa: BLE001 — surfaced to the operator
        # The local bot was stopped for the copy: start it again, so a failed move doesn't
        # strand the operator with a dead bot.
        left = await _undo(snap, dest, app_dir)
        with contextlib.suppress(Exception):
            await server.start_bot(app)
        server.start_tunnel(app)
        return {"ok": False, "error": f"{exc}{left}", "log": "\n".join(steps)}
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    # The device is the server's now. A copy left here could be started again, by the tray's
    # switch or by setting the bot up afresh, and take the address from the server.
    if node:
        shutil.rmtree(paths.tailscale_state_dir(), ignore_errors=True)
    steps.append("Done — the bot now runs on your server. The old local copy is kept as a backup.")
    return {"ok": True, "hosting_mode": "server", "host": dest.host, "log": "\n".join(steps)}


async def _server_to_local(app, src: Target, snap: dict) -> dict:
    from olisar.db import engine
    from olisar.runtime import paths, remote, server

    local_db = engine.current_db_path()
    local_kb = str(paths.kb_uploads_dir())
    src_dir = remote.app_dir_of_name(snap.get("server_app_dir"))
    steps = [f"Reading configuration from {src.host}…"]

    env = remote.parse_env(await remote.read_env(src, src_dir))

    steps.append(f"Downloading your bot’s data from {src.host}…")
    replaced = False
    staging = Path(tempfile.mkdtemp(prefix="olisar-move-"))
    try:
        await remote.export_data(src, staging, src_dir)  # stops the bot there
        db_in = staging / "olisar.db"
        if not db_in.exists():
            raise RuntimeError("No database found on the server to download.")
        await asyncio.to_thread(_finalize_db, str(db_in), local_kb)

        node = _stage_node(staging)
        await server.stop_bot(app)
        await server.stop_tunnel(app)
        await engine.reset_engine(local_db)
        _backup_and_replace(local_db, db_in)
        replaced = True
        _copy_kb(str(staging / "kb_uploads"), Path(local_kb))
        # The server may have been on an older release than this app, and then its database is
        # too: nothing here can read it until it's been through what a launch does.
        await server.init_database()
        await _restore_config(snap, env)
        if node:  # for when remote access is turned on here
            shutil.rmtree(paths.tailscale_state_dir(), ignore_errors=True)
            _copy_node(staging / "tailscale", paths.tailscale_state_dir())
        await server.start_bot(app)
    except Exception as exc:  # noqa: BLE001 — surfaced to the operator
        log.exception("moving the bot off %s failed", src.host)
        if replaced:
            await _put_back(app, local_db)
        started = await remote.power("up")
        left = "" if started.get("ok") else " The bot is stopped on its server. Start it from the server panel."
        return {"ok": False, "error": f"{exc}{left}", "log": "\n".join(steps)}
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    steps.append("Done — the bot now runs on this computer. The server is stopped but kept as a backup.")
    return {"ok": True, "hosting_mode": "local", "log": "\n".join(steps)}


async def _server_to_server(app, src: Target, dest: Target, password: str, snap: dict) -> dict:
    from olisar import runtime_config
    from olisar.runtime import remote

    src_dir = remote.app_dir_of_name(snap.get("server_app_dir"))
    steps = [f"Reading configuration from {src.host}…"]
    env = await remote.read_env(src, src_dir)
    if not env.strip():
        return {"ok": False, "error": f"Couldn’t read the current server’s configuration ({src.host})."}

    steps.append(f"Downloading data from {src.host}…")
    app_dir = ""  # where the deploy put it, once it has
    staging = Path(tempfile.mkdtemp(prefix="olisar-move-"))
    try:
        await remote.export_data(src, staging, src_dir)  # stops the old VM container
        if not (staging / "olisar.db").exists():
            raise RuntimeError("No database found on the current server to move.")
        # Both VMs keep docs under /var/lib/olisar, so this re-points nothing — just merges the WAL.
        await asyncio.to_thread(_finalize_db, str(staging / "olisar.db"), remote.VM_KB)
        node = _stage_node(staging)

        steps.append(f"Deploying Olisar to {dest.host}…")
        dep = await remote.deploy(
            dest.host, dest.user, env, port=dest.port, password=password, node_follows=node, switch=False,
        )
        app_dir = dep.get("app_dir") or ""
        if not dep.get("ok"):
            steps.append(dep.get("log", ""))
            raise RuntimeError(dep.get("error") or "Deploy failed.")

        steps.append(f"Uploading data to {dest.host}…")
        await remote.import_data(
            dest, staging, app_dir, tunnel_key=remote.parse_env(env).get("TAILSCALE_AUTH", ""),
            # Until its data is there, this bot's server is still the old one.
            before_start=lambda: runtime_config.save(**dep["config"]),
        )
    except Exception as exc:  # noqa: BLE001 — surfaced to the operator
        left = await _undo(snap, dest, app_dir)
        started = await remote.power("up")
        if not started.get("ok"):
            left = f" The bot is stopped on its old server. Start it from the server panel.{left}"
        return {"ok": False, "error": f"{exc}{left}", "log": "\n".join(s for s in steps if s)}
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    steps.append("Done — the bot now runs on the new server. The old server is stopped but kept as a backup.")
    return {"ok": True, "hosting_mode": "server", "host": dest.host, "log": "\n".join(steps)}
