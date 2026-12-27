"""``sqlite-vec`` vector tables and KNN helpers.

Vectors live in ``vec0`` virtual tables that SQLAlchemy's ORM can't model, so we
manage them with raw SQL here. Each vector table is keyed by ``rowid`` set equal
to the parent relational row's primary key (e.g. ``message.id``), so a vector and
its metadata are joined by id and deleted together.

Each vector is filed under its parent row's ``guild_id`` (0 for DMs, as in the parent
tables), a vec0 partition key, and KNN searches only the guilds it's given. KNN is a
brute-force scan, so one server's reply no longer reads every server's vectors, and the
top k are that server's own rather than whatever of it survived a global top k.

Message vectors, the one table that grows with every message, also have a short code each
(``message_code``). A big server's search scans the codes, a twelfth of the bytes, and then
measures the exact distance to the few hundred closest: see ``_knn_by_code``.
"""

from __future__ import annotations

import heapq
import logging
import math
import re
import sqlite3
import struct
import time
from collections.abc import Iterable, Sequence
from weakref import WeakKeyDictionary, WeakSet

import sqlite_vec
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

log = logging.getLogger("olisar.vectors")

# Vector table name -> the relational table whose rowid it mirrors.
VECTOR_TABLES: dict[str, str] = {
    "message_embedding": "message",
    "channel_summary_embedding": "channel_summary",
    "user_memory_embedding": "user_memory",
    "kb_chunk_embedding": "kb_chunk",
}

# Vectors per vec0 chunk. A chunk's storage is allocated whole, per table and per partition,
# so vec0's default of 1024 (3 MB of 768-d vectors) would cost every server 3 MB a table
# from its first vector. 128 keeps that to 384 KB, doesn't slow KNN, and makes each insert
# and delete (which walk the chunk's blob) several times cheaper.
CHUNK_SIZE = 128

# Parent rows copied per transaction when a vector table is rebuilt partitioned.
_REBUILD_BATCH = 1000

# The short code of every message vector: its first CODE_DIM numbers, one byte each, in a
# vec0 table of its own, beside a byte-per-number copy of the whole vector (``full``, an
# ordinary row, so reading one back doesn't walk a chunk). gemini-embedding-001 is trained
# so that a prefix of the vector is itself a coarser embedding of the text.
CODE_TABLE = "message_code"
CODED_TABLE = "message_embedding"
CODE_DIM = 256
_CODE_CHUNK = 1024
_CODE = f"vec_quantize_int8(vec_normalize(vec_slice({{0}}, 0, {CODE_DIM})), 'unit')"
# Doubled first: a byte covers -1 to 1, a unit vector's 768 numbers are nearly all within
# 0.1 of zero, and the rounding otherwise shuffles close matches. The few past 0.5 clamp.
_FULL = "vec_quantize_int8(vec_add({0}, {0}), 'unit')"

# Chunks of vectors given codes per transaction at startup.
_CODE_BATCH = 16

# Up to this many vectors in a server, an exact scan takes a few milliseconds and codes
# would save nothing.
EXACT_UP_TO = 8_000
# Rows a scan of the codes has to turn up for the true nearest to be among them, how many it
# aims for (too few costs another scan, too many only a longer sort) and the most it may
# return (vec0 allows 4096).
_ENOUGH = 1_000
_AIM = 2_800
_MAX_HITS = 4_000
_MAX_SCANS = 8


def _vec0_ddl(name: str, dim: int) -> str:
    return (
        f"CREATE VIRTUAL TABLE IF NOT EXISTS {name} USING vec0("
        f"guild_id integer partition key, embedding float[{dim}], chunk_size={CHUNK_SIZE})"
    )


async def create_vector_tables(conn: AsyncConnection, dim: int) -> None:
    """Create all vec0 virtual tables (idempotent). Call inside engine.begin()."""
    for name in VECTOR_TABLES:
        await conn.exec_driver_sql(_vec0_ddl(name, dim))
    # The width the vectors have, which for an older table needn't be ``dim``.
    ddl = (
        await conn.exec_driver_sql(
            f"SELECT sql FROM sqlite_master WHERE name = '{CODED_TABLE}'"
        )
    ).scalar_one()
    if _dim_of(ddl) > CODE_DIM:
        await conn.exec_driver_sql(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS {CODE_TABLE} USING vec0("
            f"guild_id integer partition key, code int8[{CODE_DIM}], +full blob, "
            f"chunk_size={_CODE_CHUNK})"
        )


def _dim_of(ddl: str) -> int:
    return int(re.search(r"float\[(\d+)\]", ddl).group(1))


def _connect(path: str) -> sqlite3.Connection:
    """A connection of our own for startup work in explicit transactions, with a larger page
    cache: vec0 reads a vector by walking its chunk's blob, which thrashes the default 2 MB
    cache."""
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.enable_load_extension(True)
        sqlite_vec.load(con)
        con.enable_load_extension(False)
        con.execute("PRAGMA busy_timeout=5000")
        con.execute("PRAGMA journal_size_limit=67108864")
        con.execute("PRAGMA cache_size=-65536")
    except BaseException:
        con.close()
        raise
    return con


def partition_vector_tables(path: str, *, batch: int = _REBUILD_BATCH) -> None:
    """Rebuild any vector table from before guild partitioning, at startup.

    vec0 can't add a partition key to a table or rename one, so each is copied into a new
    partitioned table, ``batch`` parent rows per committed transaction with the guild read
    off the parent row, and then swapped in by one transaction that drops the old table and
    renames the new one (and its shadow tables) into place. Until that swap the old table is
    untouched, so a copy cut short anywhere is picked up where it stopped on the next start,
    and the table is always one or the other. Vectors whose row is gone aren't carried over.

    Runs on its own connection (in a thread, from create_schema)."""
    con = _connect(path)
    try:
        for name, parent in VECTOR_TABLES.items():
            _partition(con, name, parent, batch)
    finally:
        con.close()


def _partition(con: sqlite3.Connection, name: str, parent: str, batch: int) -> None:
    row = con.execute("SELECT sql FROM sqlite_master WHERE name = ?", (name,)).fetchone()
    if row is None or "partition key" in row[0]:
        return
    dim = _dim_of(row[0])
    rebuild = f"{name}_rebuild"
    con.execute(_vec0_ddl(rebuild, dim))
    done = con.execute(f"SELECT max(rowid) FROM {rebuild}").fetchone()[0] or 0
    started = time.monotonic()
    log.info("filing %s under each vector's server (from row %d)", name, done)
    while True:
        ids = [r[0] for r in con.execute(
            f"SELECT id FROM {parent} WHERE id > ? ORDER BY id LIMIT ?", (done, batch)
        )]
        if not ids:
            break
        con.execute("BEGIN IMMEDIATE")
        try:
            # CROSS JOIN keeps the parent's id range as the outer loop, so the old table is
            # read by rowid lookups rather than scanned whole for every batch.
            con.execute(
                f"INSERT INTO {rebuild}(rowid, guild_id, embedding) "
                f"SELECT p.id, p.guild_id, v.embedding FROM {parent} p "
                f"CROSS JOIN {name} v ON v.rowid = p.id WHERE p.id BETWEEN ? AND ?",
                (ids[0], ids[-1]),
            )
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        done = ids[-1]

    before = con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
    con.execute("BEGIN IMMEDIATE")
    try:
        con.execute(f"DROP TABLE {name}")
        con.execute(f"ALTER TABLE {rebuild} RENAME TO {name}")
        prefix = f"{rebuild}_"
        shadows = con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND substr(name, 1, ?) = ?",
            (len(prefix), prefix),
        ).fetchall()
        for (shadow,) in shadows:
            con.execute(f'ALTER TABLE "{shadow}" RENAME TO "{name}_{shadow[len(prefix):]}"')
        after = con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    log.info(
        "%s is filed by server: %d vectors in %.1f s (%d without a row left behind)",
        name, after, time.monotonic() - started, before - after,
    )


def sync_message_codes(path: str) -> int:
    """Give every message vector a code and drop codes whose vector is gone, at startup.
    Returns how many codes were added.

    Codes are written and deleted together with their vectors, so this finds work only in a
    database from before codes existed, or one an older version has run on since. It reads
    vectors a whole chunk at a time from vec0's own storage (a lookup by rowid walks the
    chunk again for each vector, twice as slow overall) and commits every few chunks, so a
    start that's cut short resumes. Runs on its own connection, in a thread."""
    con = _connect(path)
    try:
        row = con.execute("SELECT sql FROM sqlite_master WHERE name = ?", (CODED_TABLE,)).fetchone()
        coded = con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (CODE_TABLE,)).fetchone()
        if row is None or coded is None:
            return 0
        width = _dim_of(row[0]) * 4
        stale = con.execute(
            f"SELECT rowid FROM {CODE_TABLE}_rowids EXCEPT SELECT rowid FROM {CODED_TABLE}_rowids"
        ).fetchall()
        if stale:
            con.execute("BEGIN IMMEDIATE")
            con.executemany(f"DELETE FROM {CODE_TABLE} WHERE rowid = ?", stale)
            con.execute("COMMIT")
        missing = {
            r[0] for r in con.execute(
                f"SELECT rowid FROM {CODED_TABLE}_rowids "
                f"EXCEPT SELECT rowid FROM {CODE_TABLE}_rowids"
            )
        }
        if not missing:
            return 0
        started = time.monotonic()
        log.info("adding search codes for %d message vectors", len(missing))
        chunks = [r[0] for r in con.execute(f"SELECT chunk_id FROM {CODED_TABLE}_chunks")]
        added = 0
        for i in range(0, len(chunks), _CODE_BATCH):
            con.execute("BEGIN IMMEDIATE")
            try:
                for chunk in chunks[i : i + _CODE_BATCH]:
                    codes = _codes_of_chunk(con, chunk, width, missing)
                    con.executemany(
                        f"INSERT INTO {CODE_TABLE}(rowid, guild_id, code, full) "
                        f"VALUES (?1, ?2, {_CODE.format('?3')}, {_FULL.format('?3')})",
                        codes,
                    )
                    added += len(codes)
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
        log.info("added %d search codes in %.1f s", added, time.monotonic() - started)
        return added
    finally:
        con.close()


def _codes_of_chunk(
    con: sqlite3.Connection, chunk: int, width: int, wanted: set[int]
) -> list[tuple[int, int, bytes]]:
    """``(rowid, guild_id, vector)`` for the ``wanted`` vectors in one vec0 chunk: a bitmap
    of the slots in use, the slots' rowids as 64-bit integers, and the vectors end to end."""
    row = con.execute(
        f"SELECT c.partition00, c.size, c.validity, c.rowids, v.vectors "
        f"FROM {CODED_TABLE}_chunks c "
        f"JOIN {CODED_TABLE}_vector_chunks00 v ON v.rowid = c.chunk_id WHERE c.chunk_id = ?",
        (chunk,),
    ).fetchone()
    if row is None:
        return []
    guild_id, size, used, rowids, vectors = row
    ids = struct.unpack(f"<{size}q", rowids)
    return [
        (ids[slot], guild_id, vectors[slot * width : (slot + 1) * width])
        for slot in range(size)
        if used[slot // 8] >> (slot % 8) & 1 and ids[slot] in wanted
    ]


# Full-text keyword index over the server-wide search corpus (search_message).
# External-content FTS5 (stores only the inverted index, not a second copy of the
# text) kept in lockstep with the table by triggers. The AFTER DELETE trigger uses
# FTS5's special 'delete' command with the OLD content image — this is what keeps
# the index consistent when olisar/memory/purge.py deletes a user's rows, so
# /forget-me purges searchable text too. Do NOT write search_message.content via
# raw SQL that bypasses these triggers, or the index will drift.
_FTS_DDL = [
    "CREATE VIRTUAL TABLE IF NOT EXISTS search_message_fts USING fts5("
    "content, content='search_message', content_rowid='id', tokenize='unicode61')",
    "CREATE TRIGGER IF NOT EXISTS search_message_ai AFTER INSERT ON search_message BEGIN "
    "INSERT INTO search_message_fts(rowid, content) VALUES (new.id, new.content); END",
    "CREATE TRIGGER IF NOT EXISTS search_message_ad AFTER DELETE ON search_message BEGIN "
    "INSERT INTO search_message_fts(search_message_fts, rowid, content) "
    "VALUES ('delete', old.id, old.content); END",
    "CREATE TRIGGER IF NOT EXISTS search_message_au AFTER UPDATE ON search_message BEGIN "
    "INSERT INTO search_message_fts(search_message_fts, rowid, content) "
    "VALUES ('delete', old.id, old.content); "
    "INSERT INTO search_message_fts(rowid, content) VALUES (new.id, new.content); END",
]


async def create_fts_tables(conn: AsyncConnection) -> None:
    """Create the search_message FTS5 index + sync triggers, then backfill any
    rows that predate the index (idempotent). Call inside engine.begin(), after
    the search_message table exists."""
    for stmt in _FTS_DDL:
        await conn.exec_driver_sql(stmt)
    # One-time catch-up: index rows inserted before the triggers existed. What's indexed is
    # read from the index's own docsize table: the FTS table keeps no content, so selecting
    # its rowids reads search_message's and every row looks indexed already.
    await conn.exec_driver_sql(
        "INSERT INTO search_message_fts(rowid, content) "
        "SELECT id, content FROM search_message "
        "WHERE id NOT IN (SELECT id FROM search_message_fts_docsize)"
    )


def serialize(vector: Sequence[float]) -> bytes:
    """Pack a float vector into sqlite-vec's compact binary format."""
    return sqlite_vec.serialize_float32(list(vector))


async def upsert_embedding(
    session: AsyncSession, table: str, rowid: int, vector: Sequence[float]
) -> None:
    """``upsert_embeddings`` for one row."""
    await upsert_embeddings(session, table, [(rowid, vector)])


async def upsert_embeddings(
    session: AsyncSession, table: str, rows: Sequence[tuple[int, Sequence[float]]]
) -> None:
    """Insert/replace embeddings given as ``(rowid, vector)``, each keyed to its parent's
    primary key and filed under the parent row's guild, which is read from the row itself (so
    it must be flushed). A rowid whose parent is gone is skipped.

    Delete, then insert: a vec0 table ignores ``OR REPLACE`` and answers a second vector for
    the same rowid with ``UNIQUE constraint failed``. A row whose text changed after it was
    embedded (an edited memory) could then never be embedded again, and the background pass
    paid for the same batch of embeddings every 20 seconds, failing each time."""
    assert table in VECTOR_TABLES, f"unknown vector table {table!r}"
    if not rows:
        return
    await delete_embedding(session, table, *(rowid for rowid, _ in rows))
    params = [{"rowid": int(rowid), "emb": serialize(vector)} for rowid, vector in rows]
    parent = VECTOR_TABLES[table]
    await session.execute(
        text(
            f"INSERT INTO {table}(rowid, guild_id, embedding) "
            f"SELECT id, guild_id, :emb FROM {parent} WHERE id = :rowid"
        ),
        params,
    )
    if table == CODED_TABLE and await _has_codes(session):
        await session.execute(
            text(
                f"INSERT INTO {CODE_TABLE}(rowid, guild_id, code, full) "
                f"SELECT id, guild_id, {_CODE.format(':emb')}, {_FULL.format(':emb')} "
                f"FROM {parent} WHERE id = :rowid"
            ),
            params,
        )


async def store_embeddings(
    session: AsyncSession, table: str, items: Sequence[tuple[int, str, Sequence[float]]]
) -> None:
    """Store a batch of ``(rowid, content, vector)`` and mark each parent row embedded, for a
    parent table with ``content`` and ``embedded`` columns. ``content`` is the text that was
    embedded: a row that has gone since, or whose id now belongs to other text (SQLite hands
    a deleted row's id out again), is skipped and stays marked as it was."""
    assert table in VECTOR_TABLES, f"unknown vector table {table!r}"
    assert table != CODED_TABLE, "this doesn't write message codes; use upsert_embeddings"
    if not items:
        return
    parent = VECTOR_TABLES[table]
    rows = [{"id": rowid, "content": content} for rowid, content, _ in items]
    current = f"FROM {parent} WHERE id = :id AND content = :content"
    await session.execute(
        text(f"DELETE FROM {table} WHERE rowid = (SELECT id {current})"), rows
    )
    await session.execute(
        text(f"INSERT INTO {table}(rowid, guild_id, embedding) SELECT id, guild_id, :emb {current}"),
        [{**row, "emb": serialize(vector)} for row, (_, _, vector) in zip(rows, items)],
    )
    await session.execute(
        text(f"UPDATE {parent} SET embedded = 1 WHERE id = :id AND content = :content"), rows
    )


async def delete_embedding(session: AsyncSession, table: str, *rowids: int) -> None:
    """Delete the embeddings of ``rowids``. vec0 answers ``rowid = ?`` from its rowid
    index but reads ``rowid IN (...)`` as a scan of the whole table (110 ms at 500k
    vectors, however few ids), so a batch goes as one executemany of point deletes."""
    assert table in VECTOR_TABLES, f"unknown vector table {table!r}"
    if not rowids:
        return
    params = [{"rowid": int(r)} for r in rowids]
    await session.execute(text(f"DELETE FROM {table} WHERE rowid = :rowid"), params)
    if table == CODED_TABLE and await _has_codes(session):
        await session.execute(text(f"DELETE FROM {CODE_TABLE} WHERE rowid = :rowid"), params)


# Databases seen to have the code table, by engine. It's made at startup and never dropped.
_coded: WeakSet = WeakSet()


async def _has_codes(session: AsyncSession) -> bool:
    """Whether this database keeps codes: not when its vectors are too short to need them,
    or when no startup of this version has run on it yet."""
    engine = session.get_bind().engine
    if engine in _coded:
        return True
    found = await session.scalar(
        text("SELECT 1 FROM sqlite_master WHERE name = :name"), {"name": CODE_TABLE}
    )
    if found:
        _coded.add(engine)
    return bool(found)


async def knn(
    session: AsyncSession,
    table: str,
    query_vector: Sequence[float],
    k: int = 5,
    *,
    guild_ids: Iterable[int],
) -> list[tuple[int, float]]:
    """Return the ``k`` rows filed under ``guild_ids`` (0 is DMs) nearest the query, as
    ``(rowid, distance)``, closest first. Each guild is searched on its own and the results
    merged: given several partitions at once, vec0 applies ``k`` to each of them.

    Exact, except in a server with more than ``EXACT_UP_TO`` message vectors, where a row
    near the end of the list can be missed (see ``_knn_by_code``). Distances are always
    exact."""
    assert table in VECTOR_TABLES, f"unknown vector table {table!r}"
    q = serialize(query_vector)
    hits: list[tuple[int, float]] = []
    for guild_id in dict.fromkeys(int(g) for g in guild_ids):
        found = None
        if table == CODED_TABLE and k * 4 <= _ENOUGH and await _is_big(session, guild_id):
            found = await _knn_by_code(session, q, k, guild_id)
        if found is None:
            result = await session.execute(
                text(
                    f"SELECT rowid, distance FROM {table} "
                    "WHERE embedding MATCH :q AND guild_id = :g ORDER BY distance LIMIT :k"
                ),
                {"q": q, "g": guild_id, "k": k},
            )
            found = [(int(row[0]), float(row[1])) for row in result.all()]
        hits.extend(found)
    return heapq.nsmallest(k, hits, key=lambda hit: hit[1])


async def _is_big(session: AsyncSession, guild_id: int) -> bool:
    """Whether a guild has more message vectors than an exact scan is quick for, going by
    how many chunks of codes it fills. One that's been searched by code already is."""
    if guild_id in _reach.get(session.get_bind().engine, {}):
        return True
    if not await _has_codes(session):
        return False
    nth = await session.scalar(
        text(f"SELECT 1 FROM {CODE_TABLE}_chunks WHERE partition00 = :g LIMIT 1 OFFSET :full"),
        {"g": guild_id, "full": EXACT_UP_TO // _CODE_CHUNK},
    )
    return nth is not None


# How far from a query the scan of a guild's codes last had to look, by engine and guild.
_reach: WeakKeyDictionary = WeakKeyDictionary()


async def _knn_by_code(
    session: AsyncSession, q: bytes, k: int, guild_id: int
) -> list[tuple[int, float]] | None:
    """The ``k`` nearest message vectors of a big guild: scan the codes, compare the full
    byte copies of the few thousand closest, then measure the best of those exactly. None
    when the scans don't settle, and the caller searches exactly.

    vec0 sorts out the top k in time proportional to k for every row it scans, so asking for
    1,000 of 350,000 takes longer than an exact search. Rows past a distance limit skip that
    sort, which makes the scan 15 ms. The limit that lets through enough rows varies by
    query, so each scan starts from the guild's last one and widens until it has enough."""
    engine = session.get_bind().engine
    reaches = _reach.setdefault(engine, {})
    code, full = (
        await session.execute(
            text(f"SELECT {_CODE.format(':q')}, {_FULL.format(':q')}"), {"q": q}
        )
    ).one()
    reach = reaches.get(guild_id)
    if reach is None:
        first = (
            await session.execute(
                text(
                    f"SELECT distance FROM {CODE_TABLE} WHERE code MATCH vec_int8(:code) "
                    "AND guild_id = :g ORDER BY distance LIMIT 64"
                ),
                {"code": code, "g": guild_id},
            )
        ).all()
        if not first:
            return None
        reach = max(float(first[-1][0]), 1.0) * 1.08
    # CROSS JOIN keeps the short list as the outer loop of both comparisons. The outer join
    # returns the number of hits even when there were too few to compare.
    search = text(
        "WITH hits AS MATERIALIZED ("
        f"SELECT rowid AS id FROM {CODE_TABLE} WHERE code MATCH vec_int8(:code) "
        f"AND guild_id = :g AND k = {_MAX_HITS} AND distance < :reach), "
        # In id order, so the full copies are read front to back (the LIMIT is what keeps
        # SQLite from dropping the sort).
        f"sorted AS MATERIALIZED (SELECT id FROM hits ORDER BY id LIMIT {_MAX_HITS}), "
        "near AS MATERIALIZED ("
        f"SELECT sorted.id FROM sorted CROSS JOIN {CODE_TABLE}_auxiliary f ON f.rowid = sorted.id "
        "WHERE (SELECT count(*) FROM hits) >= :enough "
        "ORDER BY vec_distance_l2(vec_int8(f.value00), vec_int8(:full)) LIMIT :m), "
        "best AS MATERIALIZED ("
        "SELECT v.rowid AS id, vec_distance_l2(v.embedding, :q) AS distance FROM near "
        f"CROSS JOIN {CODED_TABLE} v ON v.rowid = near.id ORDER BY distance LIMIT :k) "
        "SELECT (SELECT count(*) FROM hits), best.id, best.distance "
        "FROM (SELECT 1) LEFT JOIN best ORDER BY best.distance"
    )
    params = {"code": code, "g": guild_id, "full": full, "q": q, "m": k + 25, "k": k}
    for _ in range(_MAX_SCANS):
        rows = (
            await session.execute(search, {**params, "reach": reach, "enough": _ENOUGH})
        ).all()
        found = int(rows[0][0])
        # Hits multiply by about 1.5 for every 1% of reach, so step by the logarithm of how
        # far off the aim this was, and by no more than 12% at once.
        step = 0.017 * math.log2(_AIM / max(1, found))
        reach *= 1.0 + max(-0.04, min(0.12, step))
        if found >= _ENOUGH:
            reaches[guild_id] = reach
            return [(int(r[1]), float(r[2])) for r in rows if r[1] is not None]
    reaches.pop(guild_id, None)
    return None
