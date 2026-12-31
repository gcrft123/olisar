"""Coverage for the pre-upgrade database snapshot.

Run:  uv run python -m unittest tests.test_db_backup -v

Schema evolution is forward-only, and one step genuinely destroys data: create_schema drops
a table whose primary key changed (extension_state did), silently resetting which
extensions are enabled. There was no snapshot and no schema version stamp, so an operator
who updated into a bad release had nothing to go back to.

The marker is written only *after* the migration succeeds — otherwise a crash mid-upgrade
would record the new version and skip the backup on the retry, which is exactly the run
that needs it most.
"""

from __future__ import annotations

import functools
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from olisar.runtime import dbbackup


def make_db(path: Path, rows: int = 1) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY)")
        conn.executemany("INSERT INTO t (id) VALUES (?)", [(i,) for i in range(rows)])
        conn.commit()
    finally:
        conn.close()


def row_count(path: Path) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return int(conn.execute("SELECT count(*) FROM t").fetchone()[0])
    finally:
        conn.close()


# A boot whose process ends halfway through copying the database, as a power cut would end it.
DIES_MID_COPY = """
import os, sqlite3, sys
from olisar.runtime import dbbackup

class Dying(sqlite3.Connection):
    def backup(self, target):
        def progress(status, remaining, total):
            if remaining * 2 < total:
                os._exit(9)
        super().backup(target, pages=1, progress=progress)

connect = sqlite3.connect
sqlite3.connect = lambda *args, **kwargs: connect(*args, factory=Dying, **kwargs)
dbbackup._clone_snapshot = lambda src, dst: False
dbbackup.before_migration(sys.argv[1], "1.3.1")
"""


class DbBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.db = self.dir / "olisar.db"

    def snapshots(self) -> list[Path]:
        return sorted(self.dir.glob("olisar.db.pre-*"))

    def test_fresh_install_takes_no_snapshot(self) -> None:
        self.assertIsNone(dbbackup.before_migration(self.db, "1.3.1"))
        self.assertEqual(self.snapshots(), [])

    def test_first_run_with_an_existing_db_snapshots_as_unknown(self) -> None:
        """No marker but a database present — the first boot after this guard shipped, and
        the case where the schema's age is least known."""
        make_db(self.db, rows=3)
        out = dbbackup.before_migration(self.db, "1.3.1")
        self.assertIsNotNone(out)
        self.assertTrue(str(out).endswith(".pre-unknown"))
        self.assertEqual(row_count(Path(str(out))), 3)

    def test_snapshot_on_version_change(self) -> None:
        make_db(self.db, rows=2)
        dbbackup.record_version(self.db, "1.3.0")
        out = dbbackup.before_migration(self.db, "1.3.1")
        self.assertIsNotNone(out)
        self.assertTrue(str(out).endswith(".pre-1.3.0"))
        self.assertEqual(row_count(Path(str(out))), 2)

    def test_unchanged_version_is_a_no_op(self) -> None:
        make_db(self.db)
        dbbackup.record_version(self.db, "1.3.1")
        self.assertIsNone(dbbackup.before_migration(self.db, "1.3.1"))
        self.assertEqual(self.snapshots(), [])

    def test_retains_only_the_two_newest(self) -> None:
        make_db(self.db)
        for i, version in enumerate(["1.0.0", "1.1.0", "1.2.0", "1.3.0"]):
            dbbackup.record_version(self.db, version)
            snap = dbbackup.before_migration(self.db, f"1.{i + 1}.9")
            self.assertIsNotNone(snap)
            # Keep mtimes strictly ordered so the newest-first prune is deterministic.
            import os

            os.utime(str(snap), (1_700_000_000 + i, 1_700_000_000 + i))
        self.assertEqual(len(self.snapshots()), dbbackup.KEEP)

    def test_a_moves_backup_is_never_pruned(self) -> None:
        """Moving a bot between hosts keeps the database it replaced beside the new one, under
        the same prefix. It's the only copy of that database, and older than any snapshot."""
        import os

        make_db(self.db)
        move_backup = self.dir / "olisar.db.pre-move.bak"
        make_db(move_backup, rows=5)
        os.utime(str(move_backup), (1_600_000_000, 1_600_000_000))
        for i, version in enumerate(["1.0.0", "1.1.0", "2.0.0-beta.1"]):
            dbbackup.record_version(self.db, version)
            snap = dbbackup.before_migration(self.db, f"9.{i}")
            os.utime(str(snap), (1_700_000_000 + i, 1_700_000_000 + i))
        self.assertTrue(move_backup.exists())
        self.assertEqual(row_count(move_backup), 5)
        self.assertEqual(
            [p.name for p in self.snapshots() if p != move_backup],
            ["olisar.db.pre-1.1.0", "olisar.db.pre-2.0.0-beta.1"],
        )

    def test_marker_is_only_written_when_asked(self) -> None:
        """before_migration must not stamp the version itself — a crash between it and
        create_schema would otherwise skip the backup on the next attempt."""
        make_db(self.db)
        dbbackup.before_migration(self.db, "1.3.1")
        self.assertFalse((self.dir / "olisar.db.version").exists())
        dbbackup.record_version(self.db, "1.3.1")
        self.assertEqual((self.dir / "olisar.db.version").read_text("utf-8"), "1.3.1")

    def test_a_second_boot_keeps_the_copy_from_before_the_upgrade(self) -> None:
        """A boot that dies partway through the migration is started again within seconds, and
        by then the database is half migrated. The copy from before must not be replaced by it."""
        make_db(self.db, rows=3)
        dbbackup.record_version(self.db, "1.3.0")
        out = dbbackup.before_migration(self.db, "1.3.1")
        with sqlite3.connect(self.db) as con:
            con.execute("DROP TABLE t")
        self.assertEqual(dbbackup.before_migration(self.db, "1.3.1"), out)
        self.assertEqual(row_count(Path(str(out))), 3)

    def test_a_second_boot_keeps_the_copy_of_a_database_with_no_marker(self) -> None:
        make_db(self.db, rows=3)
        out = dbbackup.before_migration(self.db, "1.3.1")
        with sqlite3.connect(self.db) as con:
            con.execute("DROP TABLE t")
        dbbackup.before_migration(self.db, "1.3.1")
        self.assertEqual(row_count(Path(str(out))), 3)

    def test_an_old_copy_is_replaced_once_the_upgrade_finished(self) -> None:
        """Going back to the old version and upgrading again is a new upgrade, and what was
        written in between is only in a new copy."""
        make_db(self.db, rows=2)
        dbbackup.record_version(self.db, "1.3.0")
        dbbackup.before_migration(self.db, "1.3.1")
        dbbackup.record_version(self.db, "1.3.1")
        dbbackup.record_version(self.db, "1.3.0")
        with sqlite3.connect(self.db) as con:
            con.execute("INSERT INTO t (id) VALUES (100)")
        out = dbbackup.before_migration(self.db, "1.3.1")
        self.assertEqual(row_count(Path(str(out))), 3)

    def test_an_old_copy_is_replaced_after_a_build_without_this_guard_ran(self) -> None:
        """A failed update goes back to the release before it. A release from before this was
        fixed only writes the marker again when it has started."""
        make_db(self.db, rows=2)
        marker = self.dir / "olisar.db.version"
        dbbackup.record_version(self.db, "1.3.0")
        os.utime(marker, (1_700_000_000, 1_700_000_000))
        dbbackup.before_migration(self.db, "1.3.1")
        marker.write_text("1.3.0", encoding="utf-8")
        os.utime(marker, (1_700_000_500, 1_700_000_500))
        with sqlite3.connect(self.db) as con:
            con.execute("INSERT INTO t (id) VALUES (100)")
        out = dbbackup.before_migration(self.db, "1.3.1")
        self.assertEqual(row_count(Path(str(out))), 3)

    def test_an_old_unknown_copy_is_replaced(self) -> None:
        make_db(self.db, rows=3)
        make_db(self.dir / "olisar.db.pre-unknown", rows=1)
        out = dbbackup.before_migration(self.db, "1.3.1")
        self.assertEqual(row_count(Path(str(out))), 3)

    def test_a_copy_that_dies_partway_is_not_left_as_the_snapshot(self) -> None:
        make_db(self.db, rows=5000)
        dbbackup.record_version(self.db, "1.3.0")
        died = subprocess.run(
            [sys.executable, "-c", DIES_MID_COPY, str(self.db)],
            cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True,
        )
        self.assertEqual(died.returncode, 9, died.stderr)
        self.assertFalse((self.dir / "olisar.db.pre-1.3.0").exists())
        out = dbbackup.before_migration(self.db, "1.3.1")
        self.assertEqual(row_count(Path(str(out))), 5000)
        self.assertEqual([p.name for p in self.dir.glob("*snapshot-tmp*")], [])

    def test_version_with_path_characters_cannot_escape_the_directory(self) -> None:
        make_db(self.db)
        dbbackup.record_version(self.db, "../../etc/evil")
        out = dbbackup.before_migration(self.db, "1.3.1")
        self.assertIsNotNone(out)
        self.assertEqual(Path(str(out)).parent, self.dir)

    def test_a_snapshot_has_what_was_only_in_the_wal(self) -> None:
        """The app keeps its database in WAL mode, and a crash leaves commits in the -wal."""
        live = sqlite3.connect(self.db)
        self.addCleanup(live.close)
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("PRAGMA wal_autocheckpoint=0")
        live.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        live.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(500)])
        live.commit()
        self.assertGreater((self.dir / "olisar.db-wal").stat().st_size, 0)
        out = dbbackup.before_migration(self.db, "1.3.1")
        snap = sqlite3.connect(out)
        self.addCleanup(snap.close)
        self.assertEqual(snap.execute("SELECT count(*) FROM t").fetchone()[0], 500)
        self.assertEqual(snap.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_a_database_in_use_is_still_snapshotted(self) -> None:
        """A reader holding an old view stops the -wal from being emptied, so the file alone
        isn't the whole database and it's copied through SQLite instead."""
        writer = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(writer.close)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        reader = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(reader.close)
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM t").fetchone()
        writer.execute("INSERT INTO t VALUES (1), (2)")
        with mock.patch.object(dbbackup.sqlite3, "connect", functools.partial(sqlite3.connect, timeout=0.1)):
            self.assertFalse(dbbackup._clone_snapshot(self.db, self.dir / "x"))
            out = dbbackup.before_migration(self.db, "1.3.1")
        snap = sqlite3.connect(out)
        self.addCleanup(snap.close)
        self.assertEqual(snap.execute("SELECT count(*) FROM t").fetchone()[0], 2)

    def test_a_snapshot_does_not_change_with_the_database(self) -> None:
        make_db(self.db, rows=2)
        out = dbbackup.before_migration(self.db, "1.3.1")
        with sqlite3.connect(self.db) as con:
            con.execute("DROP TABLE t")
        self.assertEqual(row_count(Path(str(out))), 2)
        self.assertEqual([p.name for p in self.dir.glob("*snapshot-tmp*")], [])

    @unittest.skipUnless(sys.platform == "darwin", "APFS clones")
    def test_the_file_is_cloned_on_a_mac(self) -> None:
        make_db(self.db, rows=2)
        self.assertTrue(dbbackup._clone_snapshot(self.db, self.dir / "clone.db"))
        self.assertEqual(row_count(self.dir / "clone.db"), 2)

    def test_failure_to_snapshot_does_not_raise(self) -> None:
        """A precaution that can fail a boot is worse than the risk it guards against."""
        self.db.write_text("not a database", encoding="utf-8")
        dbbackup.record_version(self.db, "1.3.0")
        self.assertIsNone(dbbackup.before_migration(self.db, "1.3.1"))


if __name__ == "__main__":
    unittest.main()
