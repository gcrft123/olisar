"""A replay reads the whole index without holding up the bot, and finds what it always did.

Run:  uv run python -m unittest tests.test_replay_reading -v

On a 400,000-message server a replay spent 22 seconds of processor time on the bot's event
loop, stopping it for up to 2.5 seconds at a stretch. The heavy reads now run in a thread, each
channel is read once off an index, and the word checks have quick paths.

Checked here: the quick paths agree with the plain definitions they replaced (kept below), a
channel's tally matches SQL's own grouping, every read stays inside the scope, and the reading
connection can't write and outlives a cancelled run's thread.
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import re
import sqlite3
import threading
import time
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import text

from olisar.db.engine import get_engine, session_scope
from olisar.db.models import GuildChannelInfo, Message, SearchMessage
from olisar.replay import moments, pick, preflight, stats, words
from olisar.replay.reading import reading
from olisar.replay.scope import Scope
from tests.test_vector_partitions import HOME, OTHER, _Db

PIECES = [
    "raid", "Raid", "RAID", "raid's", "raids", "5raid", "x5raid", "_raid", "raid_", "raid5", "'raid'", "’raid", "raid’s",
    "night", "raid night", "raid  night", "raid-night", "raid 5 night", "raid\nnight", "nightraid", "the Lighthouse", "THE goose",
    "[image: raid night.png]", "[sticker: raid]", "[raid]", "https://raid.example/night", "HTTPS://RAID", "http raid", "://",
    "<@123>", "<:raid:123456>", "<a:night:99>", "<t:123:R>", "< raid", "<#5>", "é", "İstanbul", "ſ", "raidé", "éraid", "ß", "日本",
    ".", ",", "!", "?", "'", "’", "_", "5", "42", "", " ", "\t", "don't", "don’t", "co-op",
]
_WORD = re.compile(r"[^\W\d_][\w'’]*", re.UNICODE)


def _plain_tokens(value: str) -> list[str]:
    return [w.lower().replace("’", "'") for w in _WORD.findall(value or "")]


def _plain_says(value: str, wanted: list[str]) -> bool:
    found, n = _plain_tokens(words._MARKUP.sub(" ", value or "")), len(wanted)
    return n > 0 and any(found[i:i + n] == wanted for i in range(len(found) - n + 1))


class WordTests(unittest.TestCase):
    def test_the_quick_paths_agree_with_the_plain_definitions(self) -> None:
        rng = random.Random(4)
        phrases = ["raid", "night", "raid night", "raid's", "don't", "the lighthouse", "ſ", "s", "istanbul", "éraid", "5", ""]
        checks = [(p, _plain_tokens(p), words.saying(p)) for p in phrases]
        said = 0
        for _ in range(5_000):
            value = rng.choice(["", " "]).join(rng.choice(PIECES) for _ in range(rng.randint(0, 7)))
            self.assertEqual(words.strip_markup(value), words._MARKUP.sub(" ", value), value)
            self.assertEqual(words.tokens(value), _plain_tokens(value), value)
            for phrase, wanted, check in checks:
                truth = _plain_says(value, wanted)
                said += truth
                self.assertEqual(words.says(value, wanted), truth, (value, phrase))
                self.assertEqual(check(value), truth, (value, phrase))
        self.assertGreater(said, 1_000)
        self.assertFalse(words.saying("raid")(None))

    def test_a_day_is_counted_the_way_a_calendar_would(self) -> None:
        rng = random.Random(1)
        tally = stats.Tally()
        for _ in range(3000):
            at = datetime(2023, 1, 1, tzinfo=timezone.utc) + timedelta(hours=rng.randrange(26_000))
            tally.hourly[at.strftime("%Y-%m-%d %H")] += rng.randrange(1, 9)
        for tz in (-11, -5, 0, 5, 14):
            slow: Counter = Counter()
            for bucket, n in tally.hourly.items():
                slow[stats.local_day(datetime.strptime(bucket, "%Y-%m-%d %H").replace(tzinfo=timezone.utc), tz)] += n
            self.assertEqual(list(stats.daily(tally, tz).items()), list(slow.items()))


class _Indexed(_Db):
    CHANNELS = {10: "general", 11: "games", 12: "quiet"}

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        rng = random.Random(8)
        start = datetime(2025, 1, 1)
        rows = []
        for i in range(1200):
            guild, channel = rng.choice([(HOME, 10), (HOME, 10), (HOME, 11), (HOME, 12), (HOME, 99), (OTHER, 10)])
            rows.append(SearchMessage(
                guild_id=guild, channel_id=channel, channel_name="c", message_id=1000 + i, author_id=rng.randrange(1, 30),
                author_name="u", content=rng.choice(["raid night", "the raid", "[image: raid.png]", "hello " * 6]),
                created_at=start + timedelta(minutes=rng.randrange(600_000), microseconds=rng.randrange(10**6)),
            ))
        async with session_scope() as s:
            s.add_all(rows)
        self.scope = Scope(guild_id=HOME, channels=dict(self.CHANNELS), skip={3, 4}, hidden={3})
        self.mine = sorted(
            (r for r in rows if r.guild_id == HOME and r.channel_id in self.CHANNELS and r.author_id not in (3, 4)),
            key=lambda r: r.created_at,
        )


class ReadingTests(_Indexed):
    async def test_the_tally_matches_the_messages(self) -> None:
        told = []

        async def tell(p: dict) -> None:
            told.append(p)

        # Pages far smaller than a channel, so what's counted has to carry across them.
        with patch.object(stats, "PAGE", 7):
            tally = await stats.gather(self.scope, tell)
        self.assertEqual(vars(tally), vars(await stats.gather(self.scope)))
        self.assertEqual(tally.messages, len(self.mine))
        self.assertEqual(tally.channels, Counter(r.channel_id for r in self.mine))
        self.assertEqual(tally.hourly, Counter(r.created_at.strftime("%Y-%m-%d %H") for r in self.mine))
        self.assertEqual(sum(tally.hours), len(self.mine))
        self.assertEqual((tally.first_at, tally.last_at), tuple(
            r.created_at.replace(tzinfo=timezone.utc) for r in (self.mine[0], self.mine[-1])))
        counts, first = Counter(r.author_id for r in self.mine), {}
        for r in self.mine:
            first.setdefault(r.author_id, r.created_at.replace(tzinfo=timezone.utc))
        self.assertEqual(tally.authors, {uid: [n, first[uid]] for uid, n in counts.items()})
        for ch in self.CHANNELS:
            self.assertEqual(tally.posters[ch], len({r.author_id for r in self.mine if r.channel_id == ch}))
            self.assertEqual(sum(tally.by_channel[ch].values()), tally.channels[ch])
        self.assertEqual([t["read"] for t in told][-1], len(self.mine))
        self.assertEqual(len(told), 3)

    async def test_the_sample_is_the_same_read_either_way(self) -> None:
        """Front to back where the server is most of the database, through its index where
        other servers are: the same messages, in the order they were stored."""
        total = len(self.mine)
        for size in (10_000, 100, 30):
            step = max(1, total // size)
            stored = sorted((r for r in self.mine if r.id % step == 0), key=lambda r: r.id)[:size]
            wanted = [(r.author_id, r.channel_id, r.content) for r in stored]
            for others, plan in ((20, "SCAN"), (0, "SEARCH")):
                with (
                    patch.object(pick, "SAMPLE", size), patch.object(pick, "OTHERS", others),
                    contextlib.closing(sqlite3.connect(self.path)) as con,
                ):
                    seen: list[str] = []
                    con.set_trace_callback(seen.append)
                    got = pick._sample(con, self.scope, total)
                    con.set_trace_callback(None)
                    how = con.execute("EXPLAIN QUERY PLAN " + seen[-1]).fetchall()
                self.assertIn(plan, how[0][3])
                self.assertEqual([tuple(r[:3]) for r in got], wanted, (size, plan))

    async def test_an_empty_scope_reads_nothing(self) -> None:
        for scope in (Scope(guild_id=HOME, channels={}), Scope(guild_id=5, channels={10: "x"})):
            tally = await stats.gather(scope)
            self.assertEqual((tally.messages, tally.first_at), (0, None))

    async def test_one_channel_is_only_read_when_its_in_scope(self) -> None:
        async with session_scope() as s:
            from sqlalchemy import func, select

            async def n(channel):
                orm = await s.scalar(select(func.count()).select_from(SearchMessage).where(*self.scope.where(channel)))
                where, values = self.scope.raw(channel)
                conn = await s.connection()
                raw = (await conn.exec_driver_sql(f"SELECT count(*) FROM search_message WHERE {where}", tuple(values))).scalar()
                self.assertEqual(orm, raw)
                return raw
            self.assertEqual(await n(None), len(self.mine))
            self.assertEqual(await n(11), sum(r.channel_id == 11 for r in self.mine))
            self.assertEqual(await n(99), 0)   # indexed, but not in the replay's scope

    async def test_uses_are_the_messages_that_say_it(self) -> None:
        said = [r for r in self.mine if r.content in ("raid night", "the raid")]
        async with reading() as read:
            rows = await read(pick._found, self.scope, {"phrase": "raid", "detector": "words"}, None)
            self.assertEqual([r[1] for r in rows], [r.message_id for r in said])
            lo, hi = (t.replace(tzinfo=timezone.utc) for t in (said[10].created_at, said[20].created_at))
            rows = await read(pick._found, self.scope, {"phrase": "raid", "detector": "words"}, (lo, hi))
            self.assertEqual([r[1] for r in rows], [r.message_id for r in said[:10] + said[20:]])
            # An emoji's id only ever is markup, so for one of those a filename counts.
            rows = await read(pick._found, self.scope, {"phrase": "raid", "detector": "emoji"}, None)
            self.assertGreater(len(rows), len(said))
            thread = await read(pick._found, self.scope, {"phrase": "raid", "detector": "threads", "threads": [12, 99]}, None)
            want = {r.message_id for r in said} | {r.message_id for r in self.mine if r.channel_id == 12}
            self.assertEqual({r[1] for r in thread}, want)
            self.assertEqual([r[4] for r in thread], sorted(r[4] for r in thread))
            self.assertEqual(await read(pick._found, self.scope, {"phrase": "", "detector": "words"}, None), [])

    async def test_a_messages_typical_length_ignores_everyone_out_of_scope(self) -> None:
        from unittest.mock import patch

        truth = sum(len(r.content) for r in self.mine) / len(self.mine)
        async with session_scope() as s:
            self.assertAlmostEqual(await preflight._typical_length(s, self.scope, len(self.mine)), truth)
            with patch.object(preflight, "LENGTH_LOOKUPS", 900):
                self.assertAlmostEqual(await preflight._typical_length(s, self.scope, len(self.mine)), truth, delta=2)


class PlanTests(_Indexed):
    """The planner has no statistics here, and picked an index that read the whole server
    once per channel when a query named both the list of channels and the one it wanted."""

    async def test_every_heavy_read_uses_the_index_made_for_it(self) -> None:
        from sqlalchemy import event

        seen: list = []
        event.listen(get_engine().sync_engine, "before_cursor_execute", lambda c, cu, sql, p, *a: seen.append((sql, p)))
        where, values = self.scope.raw(10)
        seen.append((f"SELECT created_at, author_id FROM search_message WHERE {where} ORDER BY created_at", tuple(values)))
        people = stats.People(_Everyone(), set())
        ctx = _Ctx(self.scope, people)
        tally = await stats.gather(self.scope)
        await stats.first_messages(self.scope, people)
        await stats.founders(self.scope, tally, people)
        night = await stats.busiest_day(self.scope, tally, people, 0)
        await moments._window(ctx, {"kind": "busy", "day": night["day"], "key": "x"})
        async with session_scope() as s:
            row = await s.get(SearchMessage, 600)
        await pick.around(ctx, row, 2, 2)
        con = self._raw()
        # Whichever index was made last wins a tie, so try them in the other order too.
        remade = [r[0] for r in con.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'search_message' AND sql IS NOT NULL ORDER BY rowid DESC")]
        plans = []
        for sql, params in seen * 2:
            if len(plans) == sum("FROM search_message" in q for q, _ in seen) and remade:
                for ddl in remade:
                    con.execute("DROP INDEX " + re.search(r"INDEX (\w+)", ddl).group(1))
                    con.execute(ddl)
                remade = []
            if "FROM search_message" in sql:
                plan = [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, tuple(
                    p.isoformat(" ") if isinstance(p, datetime) else p for p in params))]
                plans.append(plan)
                self.assertFalse([p for p in plan if p.startswith("SCAN")], (sql, plan))
                self.assertFalse([p for p in plan if "(guild_id=?)" in p and "ORDER BY" not in sql], (sql, plan))
                if "channel_id = ?" in sql:
                    self.assertRegex(" ".join(plan), "ix_search_message_channel_(history|time)", sql)
                if "ORDER BY search_message.created_at" in sql or "ORDER BY created_at" in sql:
                    self.assertNotIn("TEMP B-TREE", " ".join(plan), sql)
        con.close()
        self.assertGreater(len(plans), 12)

    async def test_the_background_passes_and_a_members_history_have_theirs(self) -> None:
        con = self._raw()
        for index, sql in {
            "ix_message_unembedded": "SELECT * FROM message WHERE embedded = 0 LIMIT 50",
            "ix_message_unsummarized": "SELECT * FROM message WHERE channel_id = 1 AND summarized = 0 ORDER BY created_at",
            "ix_message_unmined": "SELECT * FROM message WHERE channel_id = 1 AND fact_mined = 0 AND author_is_bot = 0 ORDER BY created_at",
            "ix_message_to_mine": "UPDATE message SET fact_mined = 1 WHERE fact_mined = 0 AND author_is_bot = 1",
            "ix_message_author_guild_created": "SELECT * FROM message WHERE author_id = 1 AND guild_id IN (1, 2) AND author_is_bot = 0",
            "ix_search_message_author_time": "SELECT * FROM search_message WHERE guild_id = 1 AND author_id = 1 ORDER BY created_at DESC LIMIT 60",
            "ix_search_message_time": "SELECT * FROM search_message WHERE guild_id = 1 ORDER BY created_at DESC LIMIT 600",
            "ix_search_message_channel_history": "SELECT count(*) FROM search_message WHERE channel_id = 1",
            "ix_user_profile_impression_due": "SELECT user_id FROM user_profile WHERE guild_id = 1 AND messages_since_persona >= 15",
        }.items():
            plan = " ".join(r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql))
            self.assertIn(index, plan)
            self.assertNotIn("TEMP B-TREE", plan, sql)
        con.close()

    async def test_an_older_database_trades_its_old_indexes_for_these(self) -> None:
        from scripts.init_db import _SUPERSEDED_INDEXES, create_schema

        def names() -> set[str]:
            con = self._raw()
            try:
                return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
            finally:
                con.close()

        fresh = names()
        async with session_scope() as s:
            for name in ("ix_message_unembedded", "ix_message_author_guild_created", "ix_search_message_time"):
                await s.execute(text(f"DROP INDEX {name}"))
            await s.execute(text("CREATE INDEX ix_message_embedded ON message (embedded)"))
            await s.execute(text("CREATE INDEX ix_search_message_guild_id ON search_message (guild_id)"))
            s.add(Message(guild_id=HOME, channel_id=1, message_id=5, author_id=1, content="kept"))
        await create_schema()
        self.assertEqual(names(), fresh)
        self.assertFalse(fresh & set(_SUPERSEDED_INDEXES))


class ConnectionTests(_Indexed):
    async def test_it_cant_write(self) -> None:
        async with reading() as read:
            with self.assertRaises(sqlite3.OperationalError):
                await read(lambda con: con.execute("DELETE FROM search_message"))

    async def test_the_loop_keeps_running_and_a_cancelled_run_leaves_its_thread_a_connection(self) -> None:
        started, release, outcome = threading.Event(), threading.Event(), []

        def slow(con) -> None:
            started.set()
            release.wait(5)
            outcome.append(con.execute("SELECT count(*) FROM search_message").fetchone()[0])

        async def run() -> None:
            async with reading() as read:
                await read(slow)

        task = asyncio.create_task(run())
        while not started.is_set():
            await asyncio.sleep(0.001)
        before = time.perf_counter()
        await asyncio.sleep(0.01)
        self.assertLess(time.perf_counter() - before, 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        release.set()
        for _ in range(500):
            if outcome:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(outcome, [1200])


class _Everyone:
    def present(self, uid: int) -> bool:
        return True

    def person(self, uid: int):
        return None


class _Ctx:
    def __init__(self, scope: Scope, people: stats.People) -> None:
        self.scope, self.people, self.report = scope, people, {"tz": 0}


class ChannelInfoTests(_Indexed):
    async def test_threads_count_the_people_who_posted_in_them(self) -> None:
        async with session_scope() as s:
            s.add(GuildChannelInfo(channel_id=12, guild_id=HOME, name="Friday Night Salvage", kind="thread", parent_id=10))
        ctx = _Ctx(self.scope, None)
        ctx.guild_id = HOME
        groups = await pick._threads(ctx, await stats.gather(self.scope), set())
        self.assertEqual(groups["friday night salvage"]["posters"], len({r.author_id for r in self.mine if r.channel_id == 12}))


if __name__ == "__main__":
    unittest.main()
