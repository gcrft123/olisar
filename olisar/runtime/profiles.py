"""Bot-profile registry: the list of independent bots this install runs, and which one the
console is showing.

A **profile** is one bot — its own Discord token, config, secrets, SQLite database, uploads and
Tailscale node. In the desktop app every profile runs at once, each in its own process (see
:mod:`olisar.runtime.gateway`); ``active`` is only which one the console window is looking at,
and switching it never stops a bot. Server-hosted profiles run on the operator's VM, and their
local process is just the control panel.

This module is the tiny store that tracks the set of profiles, kept *outside* every
per-profile directory so it is readable before any engine exists. Only the gateway writes it;
bot workers read it (for their own name) and never modify it.

Deliberately stdlib-only (no ``olisar.config`` import, like :mod:`olisar.runtime.paths`) so
it is safe to call at any point in the boot sequence.

Storage: a JSON file at ``home_dir()/profiles.json``, with a copy beside it
(``profiles.json.bak``) that's read when the file itself can't be::

    { "active": "default", "profiles": [ {id, name, created_at, created, legacy}, ... ] }

- ``default`` is bound to the legacy data dir itself (``home_dir()/olisar.db``,
  ``legacy: true``) so existing installs upgrade with **zero file movement** — the file (and
  its live WAL/SHM sidecars) is never touched, and stored ``kb_uploads`` paths stay valid.
  Additional profiles live at ``home_dir()/profiles/<id>/``.
- ``created`` marks whether a profile's DB has had its schema built + been seeded. Every boot
  builds the schema anyway (idempotently), so this is informational.
"""

from __future__ import annotations

import builtins
import contextlib
import json
import logging
import os
import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path

from olisar.runtime.paths import home_dir

log = logging.getLogger("olisar.profiles")

DEFAULT_ID = "default"


def _registry_path() -> Path:
    return home_dir() / "profiles.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _synthesize_default() -> dict:
    """The registry for a first boot / upgrade: a single ``default`` profile bound to the
    legacy ``home_dir()/olisar.db`` path. Marked ``created`` (boot builds/seeds its schema
    unconditionally)."""
    return {
        "active": DEFAULT_ID,
        "default": DEFAULT_ID,
        "profiles": [
            {
                "id": DEFAULT_ID,
                "name": "Default",
                "created_at": _now_iso(),
                "created": True,
                "legacy": True,
            }
        ],
    }


def _normalise(reg: dict) -> dict:
    """Fill in any missing keys so older/hand-edited registries stay valid."""
    profiles = reg.get("profiles") or []
    for p in profiles:
        p.setdefault("name", p.get("id", "Bot"))
        p.setdefault("created_at", _now_iso())
        p.setdefault("created", True)
        p.setdefault("legacy", p.get("id") == DEFAULT_ID)
    ids = {p["id"] for p in profiles}
    if not profiles or reg.get("active") not in ids:
        reg["active"] = profiles[0]["id"] if profiles else DEFAULT_ID
    # `default` = the bot the app opens on launch. Fall back to the active profile if unset
    # or pointing at a since-deleted bot.
    if reg.get("default") not in ids:
        reg["default"] = reg["active"]
    reg["profiles"] = profiles
    return reg


def _backup_path() -> Path:
    path = _registry_path()
    return path.with_name(path.name + ".bak")


def _load(path: Path) -> dict | None:
    """The registry in ``path``, or None if it's missing or isn't one."""
    try:
        reg = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    profiles = reg.get("profiles") if isinstance(reg, dict) else None
    if not profiles or not isinstance(profiles, builtins.list):
        return None
    if not all(isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"] for p in profiles):
        return None
    return reg


def _rebuild() -> dict:
    """A registry from what's on disk, for when there's none to read: the original bot if its
    database is there, and every bot directory. Names aren't kept anywhere else, so a rebuilt
    bot goes by its id. With nothing on disk, this is a first boot: the one original bot,
    bound to where its data will be (see ``_synthesize_default``)."""
    reg = _synthesize_default()
    home = home_dir()
    found = []
    with contextlib.suppress(OSError):
        found = [
            {"id": d.name, "name": d.name, "created_at": _now_iso(), "created": True, "legacy": False}
            for d in sorted((home / "profiles").iterdir())
            if d.is_dir() and not d.name.startswith(".")
        ]
    if found:
        legacy = reg["profiles"] if (home / "olisar.db").exists() else []
        reg["profiles"] = legacy + found
        reg["active"] = reg["default"] = reg["profiles"][0]["id"]
    return reg


def _read() -> dict:
    """The registry. A copy of it is kept beside it (``profiles.json.bak``), and one that
    can't be read is never replaced on the strength of that: dropping every bot but the first
    from the list is how a truncated file used to cost an operator their bots."""
    path = _registry_path()
    reg = _load(path) or _load(_backup_path())
    if reg is not None:
        return _normalise(reg)
    if not path.exists() and not _backup_path().exists():
        reg = _rebuild()  # a first boot (or an upgrade from one bot): nothing to lose
        _write(reg)
        return reg
    # Unreadable, and so is the copy. Work from what's on disk without writing it back; the
    # next change writes the registry again, so keep what was there for someone to look at.
    unreadable = path.with_name(path.name + ".unreadable")
    if path.exists() and not unreadable.exists():
        with contextlib.suppress(OSError):
            shutil.copy2(path, unreadable)
    log.error("the bot registry (%s) can't be read; working from the bots found on disk", path)
    return _normalise(_rebuild())


def _replace(path: Path, text: str) -> None:
    """Write ``path`` in one step: a tmp file, flushed to disk before ``os.replace`` (atomic on
    POSIX and Windows) puts it in place, so a crash leaves the old file or the new one, never
    an empty or half-written one. The tmp name carries the pid, so a worker that writes the
    file at the same moment the gateway does can't interleave into one tmp file."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    if os.name != "nt":  # and the rename itself, which lives in the directory
        with contextlib.suppress(OSError):
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


def _write(reg: dict) -> None:
    """Save the registry, then refresh its copy (read if the registry itself can't be)."""
    text = json.dumps(reg, indent=2)
    _replace(_registry_path(), text)
    try:
        _replace(_backup_path(), text)
    except OSError as exc:
        log.warning("couldn't refresh the bot registry's backup copy: %s", exc)


# ── public API ────────────────────────────────────────────────────────────────


def list() -> list[dict]:  # noqa: A001 - deliberate registry verb, matches call sites
    return _read()["profiles"]


def get(profile_id: str) -> dict | None:
    return next((p for p in _read()["profiles"] if p["id"] == profile_id), None)


def active_id() -> str:
    return _read()["active"]


def active() -> dict:
    reg = _read()
    aid = reg["active"]
    return next(p for p in reg["profiles"] if p["id"] == aid)


def default_id() -> str:
    """The profile the app opens on launch."""
    return _read()["default"]


def set_default(profile_id: str) -> None:
    """Pin which bot the app opens on launch. Independent of the currently-active bot —
    you can run another bot this session without changing the launch default."""
    reg = _read()
    if not any(p["id"] == profile_id for p in reg["profiles"]):
        raise ValueError(f"unknown profile: {profile_id}")
    reg["default"] = profile_id
    _write(reg)


def is_legacy(profile_id: str) -> bool:
    p = get(profile_id)
    return bool(p and p.get("legacy"))


def data_dir_for(profile_id: str) -> Path:
    """A profile's own directory: its DB, uploads, Tailscale node and ``state.json``. The
    legacy ``default`` is the install dir itself (where those have always lived); every other
    profile gets ``home_dir()/profiles/<id>/`` (created on demand). Raises for an unknown id —
    handing a deleted bot somebody else's directory is the one mistake this must not make."""
    p = get(profile_id)
    if p is None:
        raise KeyError(f"unknown profile: {profile_id}")
    if p.get("legacy"):
        return home_dir()
    d = home_dir() / "profiles" / profile_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path_for(profile_id: str) -> Path:
    """The SQLite path for a profile (``data_dir_for(id)/olisar.db``). Unknown ids fall back
    to the legacy path so the engine of a single-bot run never blows up."""
    try:
        return data_dir_for(profile_id) / "olisar.db"
    except KeyError:
        return home_dir() / "olisar.db"


def create(name: str) -> dict:
    """Register a new (unconfigured, uncreated) profile. Does NOT build its DB or select it —
    its process builds the schema when it first boots."""
    reg = _read()
    pid = secrets.token_hex(4)
    while any(p["id"] == pid for p in reg["profiles"]):
        pid = secrets.token_hex(4)
    profile = {
        "id": pid,
        "name": (name or "New bot").strip()[:60] or "New bot",
        "created_at": _now_iso(),
        "created": False,
        "legacy": False,
    }
    reg["profiles"].append(profile)
    _write(reg)
    return profile


def mark_created(profile_id: str) -> None:
    reg = _read()
    for p in reg["profiles"]:
        if p["id"] == profile_id:
            p["created"] = True
    _write(reg)


def set_active(profile_id: str) -> None:
    """Point the console at ``profile_id``. Only changes what the console shows."""
    reg = _read()
    if not any(p["id"] == profile_id for p in reg["profiles"]):
        raise ValueError(f"unknown profile: {profile_id}")
    reg["active"] = profile_id
    _write(reg)


def rename(profile_id: str, name: str) -> None:
    reg = _read()
    for p in reg["profiles"]:
        if p["id"] == profile_id:
            p["name"] = (name or p["name"]).strip()[:60] or p["name"]
    _write(reg)


def delete(profile_id: str) -> None:
    """Remove a profile and its data. Refuses to delete the active profile or the last
    remaining one. Its process must already be stopped."""
    reg = _read()
    if profile_id == reg["active"]:
        raise ValueError("switch to another bot before deleting this one")
    if len(reg["profiles"]) <= 1:
        raise ValueError("cannot delete the only bot")
    target = next((p for p in reg["profiles"] if p["id"] == profile_id), None)
    if target is None:
        raise ValueError(f"unknown profile: {profile_id}")
    reg["profiles"] = [p for p in reg["profiles"] if p["id"] != profile_id]
    # If the launch default was this bot, fall back to the active one (always valid — you
    # can't delete the active bot).
    if reg.get("default") == profile_id:
        reg["default"] = reg["active"]
    # Recorded in the same write that takes it off the list, so a bot is either still listed
    # or on its way off the disk: stopped partway, the gateway's next start finishes the job.
    reg.setdefault("deleting", []).append({"id": profile_id, "legacy": bool(target.get("legacy"))})
    _write(reg)
    finish_deletions()


# The original bot's files. Its directory is the install's, which also holds the registry, the
# other bots (``profiles/``) and, in the desktop app, the app's own files, so only these go
# with it. The database first: it's what makes the bot that bot (its token, keys, memory), and
# a registry rebuilt from disk (see ``_rebuild``) brings the original bot back if it's there.
_LEGACY_DATABASE = ("olisar.db", "olisar.db-wal", "olisar.db-shm", "olisar.db-journal")
_LEGACY_REST = (
    "olisar.db.version", "olisar.db.upgrading", "olisar.db.snapshot-tmp",
    "olisar.db.snapshot-tmp-journal", "kb_uploads", "tailscale", "state.json", "updating.json",
)


def _leftovers(entry: dict) -> builtins.list[Path]:
    home = home_dir()
    if not entry.get("legacy"):
        return [home / "profiles" / entry["id"]]
    snapshots = sorted(home.glob("olisar.db.pre-*"))  # before-upgrade copies, a move's backup
    return [home / n for n in _LEGACY_DATABASE] + snapshots + [home / n for n in _LEGACY_REST]


def _purge(entry: dict) -> bool:
    """Delete what's left on disk of a deleted bot. True once nothing is."""
    from olisar.runtime.tunnel import reap_stale_helper

    home = home_dir()
    bot_dir = home if entry.get("legacy") else home / "profiles" / entry["id"]
    with contextlib.suppress(Exception):  # a helper still on its node would keep it
        reap_stale_helper(str(bot_dir / "tailscale"))
    done = True
    for path in _leftovers(entry):
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif path.exists() or path.is_symlink():
                path.unlink()
        except OSError as exc:
            log.warning("couldn't remove %s of deleted bot %s yet: %s", path, entry.get("id"), exc)
            done = False
    return done


def finish_deletions() -> None:
    """Remove the data of bots deleted from the registry that's still on disk: a deletion
    that stopped partway (a crash, a file another program held open). Called by the gateway
    at every start, before any bot does."""
    reg = _read()
    pending = reg.get("deleting") or []
    left = [entry for entry in pending if isinstance(entry, dict) and not _purge(entry)]
    if left == pending:
        return
    if left:
        reg["deleting"] = left
    else:
        reg.pop("deleting", None)
    _write(reg)
