"""Message vectors have short codes, so searching a big server's memory stays quick.

Run:  uv run python -m unittest tests.test_message_codes -v

An exact search reads every vector of the server: 250 ms at 350,000 messages, for every
reply. A code is a twelfth of the size. A search of a big server scans those, compares full
byte copies of the few thousand closest, and measures the best of them exactly.

Checked here: the results match an exact search, a server only ever gets its own rows, a
code goes wherever its vector goes (written, replaced, deleted, purged), and a database that
has none (upgraded, or used by an older version since) gets them at startup.
"""

from __future__ import annotations

import functools
import random
import sqlite3
import unittest
from unittest.mock import patch

from sqlalchemy import text

from olisar.db.engine import session_scope
from olisar.memory import vectors
from olisar.memory.purge import forget_user
from olisar.memory.revisions import apply_delete
from olisar.memory.vectors import (
    CODE_TABLE,
    knn,
    serialize,
    sync_message_codes,
    upsert_embeddings,
)
from tests.test_vector_partitions import DIM, HOME, OTHER, _Db, _near, _unit

TOPICS = [_unit(9000 + i) for i in range(12)]


@functools.cache
def _vector(seed: int) -> tuple[float, ...]:
    """Somewhere near one of a dozen topics, the way messages cluster."""
    noise = 0.03 + 0.03 * random.Random(seed).random()
    return tuple(_near(TOPICS[seed % len(TOPICS)], seed, noise))


class _Codes(_Db):
    async def _fill(self, guild_id: int, n: int, start: int, author: int = 7) -> list[int]:
        async with session_scope() as s:
            await s.execute(
                text(
                    "INSERT INTO message(guild_id, channel_id, message_id, author_id, "
                    "author_is_bot, author_name, content, created_at, embedded, summarized, "
                    "fact_mined) VALUES (:g, :g + 1, :m, :a, 0, '', 'x', "
                    "'2026-01-01 00:00:00', 1, 0, 0)"
                ),
                [{"g": guild_id, "m": start + i, "a": author} for i in range(n)],
            )
            ids = list(
                await s.scalars(
                    text("SELECT id FROM message WHERE message_id BETWEEN :a AND :b ORDER BY id"),
                    {"a": start, "b": start + n - 1},
                )
            )
            await upsert_embeddings(
                s, "message_embedding", [(i, _vector(start + n_)) for n_, i in enumerate(ids)]
            )
        return ids

    def _coded(self) -> dict[int, int]:
        con = self._raw()
        try:
            return dict(con.execute(f"SELECT rowid, guild_id FROM {CODE_TABLE}").fetchall())
        finally:
            con.close()

    def _vectors(self) -> dict[int, int]:
        con = self._raw()
        try:
            return dict(con.execute("SELECT rowid, guild_id FROM message_embedding").fetchall())
        finally:
            con.close()

    async def _both(self, query, k, guild_ids):
        """The same search by code and exactly."""
        with patch.object(vectors, "EXACT_UP_TO", 0), patch.object(vectors, "_ENOUGH", 200):
            coded = await self._knn("message_embedding", query, k, guild_ids)
        with patch.object(vectors, "EXACT_UP_TO", 10**9):
            exact = await self._knn("message_embedding", query, k, guild_ids)
        return coded, exact


class SearchTests(_Codes):
    async def test_a_coded_search_returns_what_an_exact_one_does(self):
        await self._fill(HOME, 900, 1_000)
        await self._fill(OTHER, 200, 50_000)
        found = wanted = 0
        for seed in range(12):
            query = _near(TOPICS[seed], 777 + seed, 0.02)
            coded, exact = await self._both(query, 25, [HOME])
            self.assertEqual(len(coded), 25)
            self.assertEqual([d for _, d in coded], sorted(d for _, d in coded))
            distances = dict(exact)
            for rowid, distance in coded:
                if rowid in distances:
                    self.assertAlmostEqual(distance, distances[rowid], places=5)
            self.assertEqual([r for r, _ in coded[:5]], [r for r, _ in exact[:5]])
            found += len({r for r, _ in coded} & set(distances))
            wanted += len(exact)
        self.assertGreaterEqual(found / wanted, 0.98)

    async def test_a_server_never_gets_another_servers_rows(self):
        home = set(await self._fill(HOME, 400, 1_000))
        other = set(await self._fill(OTHER, 400, 50_000))
        query = _vector(50_003)  # exactly one of the other server's messages
        coded, _ = await self._both(query, 25, [HOME])
        self.assertTrue(coded)
        self.assertLessEqual({r for r, _ in coded}, home)
        both, exact = await self._both(query, 25, [HOME, OTHER])
        self.assertEqual(both[0][0], exact[0][0])
        self.assertLessEqual({r for r, _ in both}, home | other)

    async def test_the_scan_widens_until_it_has_enough_and_remembers_how_far(self):
        await self._fill(HOME, 900, 1_000)
        async with session_scope() as s:
            bind = s.get_bind().engine
            scans = []
            real = s.execute

            async def counted(statement, *args, **kwargs):
                if "distance < :reach" in str(statement):
                    scans.append(args[0]["reach"])
                return await real(statement, *args, **kwargs)

            with patch.object(vectors, "EXACT_UP_TO", 0), patch.object(vectors, "_ENOUGH", 200), \
                    patch.object(s, "execute", counted):
                await knn(s, "message_embedding", _vector(1_005), k=10, guild_ids=[HOME])
                vectors._reach[bind][HOME] /= 1.3  # well short
                scans.clear()
                first = await knn(s, "message_embedding", _vector(1_005), k=10, guild_ids=[HOME])
                tries, scans[:] = len(scans), []
                again = await knn(s, "message_embedding", _vector(1_005), k=10, guild_ids=[HOME])
        self.assertGreater(tries, 1)
        self.assertEqual(len(scans), 1)
        self.assertEqual(first, again)

    async def test_a_search_whose_scans_never_settle_is_done_exactly(self):
        await self._fill(HOME, 150, 1_000)  # fewer than _ENOUGH, so no reach is wide enough
        with patch.object(vectors, "EXACT_UP_TO", 0):
            coded = await self._knn("message_embedding", _vector(1_005), 10, [HOME])
        with patch.object(vectors, "EXACT_UP_TO", 10**9):
            exact = await self._knn("message_embedding", _vector(1_005), 10, [HOME])
        self.assertEqual(coded, exact)

    async def test_small_servers_long_lists_and_other_tables_are_searched_exactly(self):
        await self._fill(HOME, 50, 1_000)
        with patch.object(vectors, "_knn_by_code", side_effect=AssertionError("used codes")):
            self.assertEqual(
                len(await self._knn("message_embedding", _vector(1), 5, [HOME])), 5
            )
            with patch.object(vectors, "EXACT_UP_TO", 0):
                self.assertEqual(
                    len(await self._knn("message_embedding", _vector(1), 300, [HOME])), 50
                )
                self.assertEqual(await self._knn("kb_chunk_embedding", _vector(1), 5, [HOME]), [])
                self.assertEqual(await self._knn("message_embedding", _vector(1), 5, [OTHER]), [])


class LockstepTests(_Codes):
    async def test_a_code_is_written_replaced_and_deleted_with_its_vector(self):
        ids = await self._fill(HOME, 6, 1_000)
        self.assertEqual(self._coded(), dict.fromkeys(ids, HOME))
        async with session_scope() as s:
            await upsert_embeddings(s, "message_embedding", [(ids[0], _unit(5))])
        con = self._raw()
        try:
            stored, fresh = con.execute(
                f"SELECT full, {vectors._FULL.format('?1')} FROM {CODE_TABLE} WHERE rowid = ?2",
                (serialize(_unit(5)), ids[0]),
            ).fetchone()
        finally:
            con.close()
        self.assertEqual(stored, fresh)
        async with session_scope() as s:
            await apply_delete(s, message_ids=[1_001, 1_002])
        self.assertEqual(self._coded(), self._vectors())
        self.assertEqual(len(self._coded()), 4)

    async def test_forgetting_a_member_drops_their_codes(self):
        await self._fill(HOME, 5, 1_000, author=7)
        kept = await self._fill(HOME, 5, 2_000, author=8)
        async with session_scope() as s:
            await forget_user(s, guild_ids=[HOME, 0], user_id=7)
        self.assertEqual(self._coded(), dict.fromkeys(kept, HOME))
        self.assertEqual(self._vectors(), dict.fromkeys(kept, HOME))

    async def test_a_vector_for_a_row_thats_gone_is_skipped(self):
        async with session_scope() as s:
            await upsert_embeddings(s, "message_embedding", [(12345, _unit(1))])
        self.assertEqual((self._coded(), self._vectors()), ({}, {}))


class StartupTests(_Codes):
    async def _start(self) -> None:
        from scripts.init_db import create_schema

        await create_schema()

    async def test_a_database_without_codes_gets_them_at_startup(self):
        await self._fill(HOME, 300, 1_000)
        await self._fill(0, 40, 50_000)
        con = self._raw()
        before = con.execute(f"SELECT rowid, code, full FROM {CODE_TABLE} ORDER BY rowid").fetchall()
        con.execute(f"DROP TABLE {CODE_TABLE}")
        con.close()
        await self._start()
        con = self._raw()
        after = con.execute(f"SELECT rowid, code, full FROM {CODE_TABLE} ORDER BY rowid").fetchall()
        con.close()
        self.assertEqual(len(after), 340)
        self.assertEqual(after, before)
        self.assertEqual(self._coded(), self._vectors())

    async def test_what_an_older_version_added_and_removed_is_caught_up(self):
        ids = await self._fill(HOME, 200, 1_000)
        con = self._raw()
        con.executemany("DELETE FROM message_embedding WHERE rowid = ?", [(i,) for i in ids[:3]])
        con.executemany(f"DELETE FROM {CODE_TABLE} WHERE rowid = ?", [(i,) for i in ids[50:60]])
        con.close()
        self.assertEqual(sync_message_codes(self.path), 10)
        self.assertEqual(self._coded(), self._vectors())
        self.assertEqual(sync_message_codes(self.path), 0)

    async def test_a_start_cut_short_resumes(self):
        await self._fill(HOME, 128 * 5, 1_000)
        con = self._raw()
        con.execute(f"DELETE FROM {CODE_TABLE}")
        con.close()
        real, seen = vectors._codes_of_chunk, []

        def cut(*args):
            seen.append(args[1])
            if len(seen) == 4:
                raise sqlite3.OperationalError("disk I/O error")
            return real(*args)

        with patch.object(vectors, "_CODE_BATCH", 2), \
                patch.object(vectors, "_codes_of_chunk", cut), self.assertRaises(sqlite3.Error):
            sync_message_codes(self.path)
        self.assertEqual(len(self._coded()), 128 * 2)  # the batch that committed
        self.assertEqual(sync_message_codes(self.path), 128 * 3)
        self.assertEqual(self._coded(), self._vectors())

    async def test_writes_and_searches_work_before_the_code_table_exists(self):
        con = self._raw()
        con.execute(f"DROP TABLE {CODE_TABLE}")
        con.close()
        ids = await self._fill(HOME, 5, 1_000)
        with patch.object(vectors, "EXACT_UP_TO", 0):
            hits = await self._knn("message_embedding", _vector(1_002), 1, [HOME])
        self.assertEqual(hits[0][0], ids[2])
        async with session_scope() as s:
            await apply_delete(s, message_ids=[1_002])
        self.assertEqual(len(self._vectors()), 4)

    async def test_vectors_too_short_to_need_codes_get_none(self):
        self.assertGreater(DIM, vectors.CODE_DIM)
        import tempfile
        from pathlib import Path

        from olisar.config import settings
        from olisar.db import engine

        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "short.db")
            engine.pin_database(path)
            with patch.object(settings, "embed_dim", 128):
                await self._start()
            con = sqlite3.connect(path)
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master")}
            con.close()
            await engine.reset_engine(path)
            engine.pin_database(self.path)
        self.assertIn("message_embedding", tables)
        self.assertNotIn(CODE_TABLE, tables)


if __name__ == "__main__":
    unittest.main()
