"""Snapshot the database before a new build migrates it.

Schema evolution is forward-only: every boot runs ``create_all`` plus an ``ADD COLUMN``
sweep, and one case genuinely destroys data — ``_drop_repk_tables`` drops a table whose
primary key changed (``extension_state`` did exactly that), silently resetting which
extensions are enabled. There is no down-migration and no schema version stamp, so an
operator who updates into a bad release has nothing to go back to.

So: when the running build's version differs from the one that last migrated this
database, copy it first. The marker lives beside the DB file, which makes it per-profile
for free. Uses SQLite's own backup API rather than a file copy — that's what makes the
snapshot consistent when WAL mode has uncommitted pages in the -wal sidecar. On a Mac the
file is cloned instead, which APFS does without copying anything, once the -wal is empty and
while writers are held off.

A boot that dies partway through the migration is started again on a half-migrated
database, so the copy it took is kept, not replaced, until a boot gets through.

Best-effort throughout: a failed backup logs and lets the boot continue. Refusing to start
because we couldn't take a precaution would be worse than the risk it guards against.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import logging
import os
import re
import sqlite3
import sys
from pathlib import Path

log = logging.getLogger("olisar.dbbackup")

KEEP = 2  # how many pre-upgrade snapshots to retain per profile
_PREFIX = ".pre-"
# What follows the prefix in a snapshot's name: the version it was taken from ("unknown"
# when none was recorded). Other files share the prefix and aren't ours to prune: a move
# between hosts keeps the database it replaced as ``olisar.db.pre-move.bak``.
_SNAPSHOT_OF = re.compile(r"(unknown|\d[A-Za-z0-9._-]*)(?<!-journal)(?<!-wal)(?<!-shm)")


def _marker(db_path: Path) -> Path:
    return db_path.with_name(db_path.name + ".version")


def _pending(db_path: Path) -> Path:
    """Names the snapshot of an upgrade that no boot has finished yet."""
    return db_path.with_name(db_path.name + ".upgrading")


def _marker_written(db_path: Path) -> int | None:
    try:
        return _marker(db_path).stat().st_mtime_ns
    except OSError:
        return None


def _safe(version: str) -> str:
    """Version strings reach filenames — keep them to something a path can hold."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", version or "unknown") or "unknown"


def _clonefile(src: Path, dst: Path) -> bool:
    """Clone a file on APFS: instant, and it takes no space until one of the two changes."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        return libc.clonefile(os.fsencode(src), os.fsencode(dst), 0) == 0
    except (OSError, AttributeError):
        return False


def _clone_snapshot(src: Path, dst: Path) -> bool:
    """Snapshot by cloning the database file. False when that can't be done safely, or at all,
    and then nothing is left behind and ``dst`` is as it was.

    The file alone is the whole database only when the -wal is empty, so it's checkpointed
    first, and a write lock keeps it that way until the clone is made."""
    if sys.platform != "darwin":
        return False
    wal = src.with_name(src.name + "-wal")
    tmp = src.with_name(src.name + ".snapshot-tmp")
    conn = sqlite3.connect(str(src), isolation_level=None)
    try:
        if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            return False  # something else is using it
        conn.execute("BEGIN IMMEDIATE")
        if wal.exists() and wal.stat().st_size:
            return False
        tmp.unlink(missing_ok=True)
        if not _clonefile(src, tmp):
            return False
        os.utime(tmp)  # a clone keeps the database's time; _prune goes by when each was taken
        for suffix in ("-wal", "-shm", "-journal"):  # an older snapshot's, if it was ever opened
            dst.with_name(dst.name + suffix).unlink(missing_ok=True)
        os.replace(tmp, dst)
        return True
    except (OSError, sqlite3.Error) as exc:
        log.debug("couldn't clone the database: %s", exc)
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        return False
    finally:
        conn.close()


def _snapshot(src: Path, dst: Path) -> None:
    """Leave a whole copy at ``dst`` or nothing: it's made beside it and moved into place, so
    a boot that dies partway leaves no half copy under a snapshot's name."""
    if _clone_snapshot(src, dst):
        return
    tmp = src.with_name(src.name + ".snapshot-tmp")
    leftovers = (tmp, tmp.with_name(tmp.name + "-journal"))
    for path in leftovers:
        path.unlink(missing_ok=True)
    try:
        src_conn = sqlite3.connect(str(src))
        try:
            dst_conn = sqlite3.connect(str(tmp))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        finally:
            src_conn.close()
        for suffix in ("-wal", "-shm", "-journal"):  # an older snapshot's, if it was ever opened
            dst.with_name(dst.name + suffix).unlink(missing_ok=True)
        os.replace(tmp, dst)
    finally:
        with contextlib.suppress(OSError):
            for path in leftovers:
                path.unlink(missing_ok=True)


def _prune(db_path: Path) -> None:
    """Keep only the KEEP newest snapshots so a long-lived install doesn't accumulate a
    copy of the database per release."""
    prefix = f"{db_path.name}{_PREFIX}"
    snaps = sorted(
        (
            p for p in db_path.parent.glob(f"{prefix}*")
            if _SNAPSHOT_OF.fullmatch(p.name[len(prefix):])
        ),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for stale in snaps[KEEP:]:
        try:
            stale.unlink()
        except OSError as exc:
            log.warning("couldn't remove old snapshot %s: %s", stale, exc)


def _unfinished(db_path: Path, dst: Path) -> bool:
    """Whether ``dst`` was taken by an earlier boot of an upgrade that none has finished.

    ``record_version`` ends an upgrade by removing the note. A build from before the note
    existed only rewrites the marker, so the marker must also be as it was."""
    try:
        note = json.loads(_pending(db_path).read_text("utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(note, dict)
        and note.get("snapshot") == dst.name
        and note.get("marker") == _marker_written(db_path)
        and dst.is_file()
    )


def before_migration(db_path: str | Path, version: str) -> Path | None:
    """Snapshot ``db_path`` if ``version`` differs from the build that last migrated it.

    Returns the snapshot path, or None when there is none (fresh install, unchanged
    version, or failure). Does not update the marker — call ``record_version`` only after
    the migration actually succeeds, so a crash mid-upgrade still has a backup next time:
    the one taken before that boot, which a later boot keeps instead of replacing it with
    a copy of what the crash left."""
    db_path = Path(db_path)
    if not db_path.exists():
        return None  # fresh install: nothing to lose yet
    marker = _marker(db_path)
    try:
        previous = marker.read_text("utf-8").strip()
    except OSError:
        # No marker but a database exists — the first boot after this guard shipped, which
        # is exactly when an unknown-age schema is most worth keeping a copy of.
        previous = ""
    if previous == version:
        return None
    dst = db_path.with_name(f"{db_path.name}{_PREFIX}{_safe(previous or 'unknown')}")
    if _unfinished(db_path, dst):
        log.info("kept the pre-upgrade snapshot of the database at %s", dst)
        return dst
    try:
        _snapshot(db_path, dst)
    except Exception as exc:  # noqa: BLE001 — never block a boot over a precaution
        log.warning("pre-upgrade database snapshot failed: %s", exc)
        return None
    log.info("saved a pre-upgrade snapshot of the database at %s", dst)
    try:
        note = {"snapshot": dst.name, "marker": _marker_written(db_path)}
        _pending(db_path).write_text(json.dumps(note), encoding="utf-8")
    except OSError as exc:
        log.warning("couldn't note the snapshot, so a boot after a crash would replace it: %s", exc)
    _prune(db_path)
    return dst


def record_version(db_path: str | Path, version: str) -> None:
    """Stamp the build that migrated this database. Call after the migration succeeded."""
    db_path = Path(db_path)
    try:
        _marker(db_path).write_text(version, encoding="utf-8")
        _pending(db_path).unlink(missing_ok=True)
    except OSError as exc:
        log.warning("couldn't record the schema's app version: %s", exc)
