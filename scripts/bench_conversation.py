"""Time a reply from the message arriving to the last part of it being sent.

Drives the real ``Conversation`` cog against a synthetic server in a throwaway database.
Discord and Google's SDK client are the only fakes, each answering after a set delay, so
what's timed is Olisar's own code and database plus the waits it puts around those calls.
Nothing goes out to the network, and no existing database is opened.

    uv run python scripts/bench_conversation.py                  # every scenario
    uv run python scripts/bench_conversation.py --only overhead  # one of them
    uv run python scripts/bench_conversation.py --messages 100000 --json out.json

``overhead`` answers instantly everywhere, leaving only Olisar's own work. The rest use the
delays below. Human pacing (the typing time in bot/replies.py) is left out unless a scenario
says it's in, and is reported on its own line. To compare two versions, run this file from
each checkout with the same ``--db-dir``: the database is built once and copied per run.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import math
import os
import random
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("GEMINI_API_KEY", "bench-key")
_TMP = tempfile.mkdtemp(prefix="olisar-bench-")
os.environ["OLISAR_DATA_DIR"] = _TMP
os.environ["DATABASE_PATH"] = str(Path(_TMP) / "olisar.db")

import sqlite_vec  # noqa: E402
from google.genai import types  # noqa: E402
from sqlalchemy import event  # noqa: E402

from bot import replies  # noqa: E402
from bot.cogs import conversation as cog  # noqa: E402
from olisar import budgets, runtime_config, runtime_keys  # noqa: E402
from olisar.db import engine as db  # noqa: E402
from olisar.db import models as M  # noqa: E402
from olisar.gemini import client as gclient  # noqa: E402
from olisar.gemini import embeddings, rate_limiter  # noqa: E402

GUILD, CHANNEL, BOT, MEMBER = 1001, 2001, 9_000_001, 5_000_001
DIM = 768
EMBED_S, MODEL_S, SEARCH_S, DISCORD_S, IMAGE_S = 0.25, 2.5, 5.0, 0.08, 0.3
WORDS = (
    "raid tonight guide setup server link post event schedule ship org fleet mining trade "
    "price build patch bug fix update role mod admin voice chat anyone know when where how"
).split()


# ─── The synthetic server ─────────────────────────────────────────────────────


def _vec(rng: random.Random) -> list[float]:
    v = [rng.gauss(0, 1) for _ in range(DIM)]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def _dt(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


async def build(path: Path, messages: int) -> None:
    from olisar.extensions import sdk_builtins
    from olisar.guild_setup import ensure_guild_defaults
    from scripts.init_db import create_schema

    db.pin_database(str(path))
    await create_schema()
    async with db.session_scope() as s:
        await ensure_guild_defaults(s, GUILD, name="Bench")
        await sdk_builtins.seed(s)
    await db.reset_engine(str(path))

    rng = random.Random(7)
    pool = [sqlite_vec.serialize_float32(_vec(rng)) for _ in range(256)]
    now = datetime.now(timezone.utc)

    def say(n: int) -> str:
        return " ".join(rng.choices(WORDS, k=n))

    con = sqlite3.connect(path)
    con.enable_load_extension(True)
    sqlite_vec.load(con)
    con.execute("PRAGMA synchronous=OFF")
    channels = [CHANNEL + i for i in range(40)]
    members = [MEMBER + i for i in range(500)]
    con.executemany(
        "INSERT INTO guild_channel_info (channel_id, guild_id, name, category, topic, index_enabled,"
        " position, kind, backfill_done, updated_at) VALUES (?,?,?,'','a topic',1,?,'text',1,?)",
        [(c, GUILD, f"chan-{i}", i, _dt(now)) for i, c in enumerate(channels)])
    modes = {channels[-1]: "resource", channels[-2]: "resource", channels[-3]: "feed"}
    con.execute("DELETE FROM channel_allowlist")
    con.executemany(
        "INSERT INTO channel_allowlist (guild_id, channel_id, mode, unsummarized_tokens, added_at)"
        " VALUES (?,?,?,0,?)", [(GUILD, c, modes.get(c, "both"), _dt(now)) for c in channels])
    con.executemany(
        "INSERT INTO channel_context_item (guild_id, channel_id, channel_name, author_name, content,"
        " message_id, created_at) VALUES (?,?,'info','mod',?,?,?)",
        [(GUILD, c, say(30), 10_000 + i * 100 + k, _dt(now)) for i, c in enumerate(modes) for k in range(30)])
    con.executemany(
        "INSERT INTO user_profile (user_id, guild_id, display_name, avatar, roles, memory_opt_out,"
        " dm_opt_out, search_opt_out, notes, persona_summary, messages_since_persona, first_seen,"
        " last_seen) VALUES (?,?,?,'',?,0,0,0,'{}',?,0,?,?)",
        [(m, GUILD, f"user{i}", json.dumps([{"id": "1", "name": "Pilot"}]), say(40), _dt(now), _dt(now))
         for i, m in enumerate(members)])
    rows, search, vecs = [], [], []
    for i in range(messages):
        at = now - timedelta(minutes=(messages - i) * 5)
        # A third of everything lands in the channel being asked in.
        ch = CHANNEL if rng.random() < 0.33 else rng.choice(channels[:-3])
        who = members[min(int(rng.expovariate(1 / 40)), 499)]
        body = say(rng.randint(3, 25))
        rows.append((i + 1, GUILD, ch, 100_000 + i, who, f"u{who}", body,
                     100_000 + i - 3 if rng.random() < 0.2 and i > 3 else None, _dt(at)))
        search.append((i + 1, GUILD, ch, f"chan-{ch}", 100_000 + i, who, f"u{who}", body, _dt(at)))
        vecs.append((i + 1, GUILD, pool[i % 256]))
    con.executemany(
        "INSERT INTO message (id, guild_id, channel_id, message_id, author_id, author_is_bot,"
        " author_name, content, reply_to_message_id, created_at, embedded, summarized, fact_mined)"
        " VALUES (?,?,?,?,?,0,?,?,?,?,1,1,1)", rows)
    con.executemany(
        "INSERT INTO search_message (id, guild_id, channel_id, channel_name, message_id, author_id,"
        " author_name, content, created_at) VALUES (?,?,?,?,?,?,?,?,?)", search)
    con.executemany("INSERT INTO message_embedding(rowid, guild_id, embedding) VALUES (?,?,?)", vecs)
    small = max(20, messages // 100)
    con.executemany(
        "INSERT INTO channel_summary (id, guild_id, channel_id, summary, token_count, embedded,"
        " created_at) VALUES (?,?,?,?,60,1,?)",
        [(i + 1, GUILD, rng.choice(channels[:-3]), say(60), _dt(now)) for i in range(small)])
    con.executemany(
        "INSERT INTO user_memory (id, user_id, guild_id, kind, content, salience, embedded, created_at)"
        " VALUES (?,?,?,'fact',?,0.5,1,?)",
        [(i + 1, rng.choice(members[:40]), GUILD, say(10), _dt(now)) for i in range(small)])
    con.execute(
        "INSERT INTO kb_source (id, guild_id, type, uri, title, status, crawl_depth, max_pages,"
        " public_only, refresh_interval_hours, created_at)"
        " VALUES (1,?,'website','https://x.example','Docs','ready',1,1,0,0,?)", (GUILD, _dt(now)))
    con.executemany(
        "INSERT INTO kb_chunk (id, source_id, guild_id, ordinal, content, token_count, page_url,"
        " heading_path, embedded) VALUES (?,1,?,?,?,200,'https://x.example','Docs',1)",
        [(i + 1, GUILD, i, say(150)) for i in range(small)])
    for table in ("channel_summary_embedding", "user_memory_embedding", "kb_chunk_embedding"):
        con.executemany(f"INSERT INTO {table}(rowid, guild_id, embedding) VALUES (?,?,?)",
                        [(i + 1, GUILD, pool[(i * 7) % 256]) for i in range(small)])
    con.executemany(
        "INSERT INTO guild_fact (guild_id, subject, fact, source_channel_id, mentions, created_at,"
        " updated_at) VALUES (?,?,?,?,?,?,?)",
        [(GUILD, f"t{i}", say(10), rng.choice(channels[:-3]), i % 9, _dt(now), _dt(now)) for i in range(200)])
    con.commit()
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()


# ─── Discord and Google ───────────────────────────────────────────────────────


class Perms:
    view_channel = read_message_history = manage_guild = manage_threads = True


class Channel:
    def __init__(self, cid: int, guild) -> None:
        self.id, self.guild, self.name, self.topic = cid, guild, f"chan-{cid - CHANNEL}", "a topic"
        self.sent: list[float] = []

    def permissions_for(self, _who):
        return Perms

    @contextlib.asynccontextmanager
    async def typing(self):
        yield

    async def send(self, content: str, **_kw):
        await asyncio.sleep(STATE.discord)
        self.sent.append(time.perf_counter())
        STATE.next_id += 1
        return SimpleNamespace(id=STATE.next_id, content=content)

    async def fetch_message(self, mid: int):
        await asyncio.sleep(STATE.discord)
        return message(self, "the message being replied to", mid=mid)


class Guild:
    def __init__(self) -> None:
        self.id, self.name = GUILD, "Bench"
        self.default_role = SimpleNamespace(id=GUILD)
        self.me = SimpleNamespace(id=BOT)
        self.text_channels = [Channel(CHANNEL + i, self) for i in range(40)]
        self._by_id = {c.id: c for c in self.text_channels}

    def get_channel_or_thread(self, cid):
        return self._by_id.get(cid)

    def get_member(self, uid):
        return SimpleNamespace(id=uid, guild_permissions=Perms, roles=[])


class Attachment:
    def __init__(self, i: int) -> None:
        self.filename, self.content_type, self.size = f"{i}.png", "image/png", 1000

    async def read(self) -> bytes:
        await asyncio.sleep(IMAGE_S)
        return b"\x89PNG\r\n\x1a\n" + b"0" * 1000


def message(channel, text: str, *, mid: int, images: int = 0, reply_to: int | None = None):
    return SimpleNamespace(
        id=mid, guild=channel.guild, channel=channel, content=text, embeds=[], stickers=[],
        attachments=[Attachment(i) for i in range(images)],
        mentions=[STATE.bot.user], created_at=datetime.now(timezone.utc),
        author=SimpleNamespace(id=STATE.next_member(), bot=False, display_name="user1", roles=[],
                               guild_permissions=Perms),
        reference=SimpleNamespace(message_id=reply_to, resolved=None) if reply_to else None,
        reply=channel.send,
    )


class State:
    def __init__(self) -> None:
        self.guild = Guild()
        self.bot = SimpleNamespace(
            user=SimpleNamespace(id=BOT), guilds=[self.guild], cached_messages=[],
            get_guild=lambda gid: self.guild if gid == GUILD else None)
        self.next_id = 50_000_000
        self.embed = self.model = self.search = self.discord = 0.0
        self.script: list[types.FunctionCall] = []  # what each reply's first turn asks for
        self.text = "yeah the raid's at nine, bring a medic"
        self.embeds = self.generates = 0
        self._member = 0

    def next_member(self) -> int:
        """A different member each time, so nobody runs out of replies (olisar.budgets)."""
        self._member = (self._member + 1) % 400
        return MEMBER + self._member


STATE: State


class Models:
    async def embed_content(self, *, model, contents, config):
        STATE.embeds += 1
        await asyncio.sleep(STATE.embed)
        rng = random.Random(str(contents[0]))
        return SimpleNamespace(embeddings=[SimpleNamespace(values=_vec(rng)) for _ in contents])

    async def generate_content(self, *, model, contents, config):
        STATE.generates += 1
        grounded = bool(config.tools and config.tools[0].google_search)
        await asyncio.sleep(STATE.search if grounded else STATE.model)
        answered = not grounded and any(p.function_response for c in contents for p in c.parts)
        calls = [] if grounded or answered else STATE.script
        parts = [types.Part(function_call=c) for c in calls] or [types.Part(text=STATE.text)]
        return types.GenerateContentResponse(
            candidates=[types.Candidate(content=types.Content(role="model", parts=parts))],
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=4000, candidates_token_count=20, total_token_count=4020))


def fake_genai(**_kw):
    return SimpleNamespace(aio=SimpleNamespace(models=Models()))


# ─── Scenarios ────────────────────────────────────────────────────────────────



def call(name: str, **args) -> types.FunctionCall:
    return types.FunctionCall(name=name, args=args)


SCENARIOS: dict[str, dict] = {
    "overhead": dict(note="every outside call instant: Olisar's own time", n=40),
    "plain": dict(note="an ordinary question", real=True, n=6),
    "images": dict(note="three images and a reply to an uncached message", real=True, images=3, reply=True, n=4),
    "three_searches": dict(note="the model asks for three web searches in one turn", real=True, n=2,
                           script=[call("web_search", query=f"q{i}") for i in range(3)]),
    "mixed_lookups": dict(note="history search, memory and knowledge base in one turn", real=True, n=4,
                          script=[call("search_messages", query="raid schedule"),
                                  call("recall_memory", query="raid plans"),
                                  call("query_knowledge", query="raid guide")]),
    "burst": dict(note="eight members at once, each reply searching history and memory", real=True, n=2,
                  burst=8, script=[call("search_messages", query="raid schedule"),
                                   call("recall_memory", query="raid plans")]),
    "embed_parked": dict(note="the embedding model resting after a 429, 20 s left (120 s in production)",
                         real=True, n=1, park=20.0),
    "embed_window_full": dict(note="indexing just used the minute's embedding requests, 20 s until room",
                              real=True, n=1, full=20.0),
    "paced": dict(note="an ordinary question, human typing time included", real=True, pace=True, n=3),
    "paced_slow": dict(note="the same with a 12 s model", real=True, pace=True, model=12.0, n=1),
}


async def run_one(conv, spec: dict, i: int) -> dict:
    limiter = rate_limiter.get_rate_limiter()
    limiter._calls.clear()
    limiter._cooldown_until.clear()
    budgets._servers._state.clear()
    embed_model = "gemini-embedding-001"
    if spec.get("park"):
        limiter.penalize(embed_model, seconds=spec["park"])
    if spec.get("full"):
        limiter._calls[embed_model].extend([time.monotonic() - 60 + spec["full"]] * 100)
    real = spec.get("real")
    STATE.embed = EMBED_S if real else 0.0
    STATE.model = spec.get("model", MODEL_S) if real else 0.0
    STATE.search = SEARCH_S
    STATE.discord = DISCORD_S if real else 0.0
    STATE.script = spec.get("script", [])
    embeddings._QUERY_CACHE.clear()  # the lookups' queries repeat between runs, not in a server
    STATE.embeds = STATE.generates = 0
    channels = STATE.guild.text_channels[: spec.get("burst", 1)]
    msgs = []
    for channel in channels:
        channel.sent = []
        STATE.next_id += 10
        msgs.append(message(
            channel, f"olisar what's the plan for raid number {i} in {channel.name}?",
            mid=STATE.next_id, images=spec.get("images", 0),
            reply_to=77 if spec.get("reply") else None))

    stmts = 0

    def count(*_a):
        nonlocal stmts
        stmts += 1

    engine = db.get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count)
    pacing = contextlib.nullcontext()
    if not spec.get("pace"):
        async def no_pace(_channel, *_a, **_k):
            return None
        pacing = mock.patch.object(replies, "_pace", no_pace)
    random.seed(i)
    cpu = time.process_time()
    start = time.perf_counter()
    try:
        with pacing:
            await asyncio.gather(*(conv.on_message(m) for m in msgs))
    finally:
        event.remove(engine, "before_cursor_execute", count)
    cpu = time.process_time() - cpu
    if not all(c.sent for c in channels):
        raise SystemExit("a reply was never sent")
    return {"first": [c.sent[0] - start for c in channels], "cpu": cpu, "sql": stmts,
            "embeds": STATE.embeds, "generates": STATE.generates}


async def main(args) -> None:
    global STATE
    STATE = State()
    db_dir = Path(args.db_dir)
    db_dir.mkdir(parents=True, exist_ok=True)
    built = db_dir / f"bench-{args.messages}.db"
    if not built.exists():
        print(f"building {args.messages} messages...", file=sys.stderr)
        part = built.with_suffix(".part")
        part.unlink(missing_ok=True)
        await build(part, args.messages)
        part.rename(built)
    work = Path(_TMP) / "olisar.db"
    shutil.copy(built, work)
    db.pin_database(str(work))
    runtime_config.invalidate()
    runtime_keys.invalidate()

    out = {}
    with mock.patch.object(gclient.genai, "Client", fake_genai), \
            mock.patch.object(gclient.tier, "refresh_soon", lambda: None):
        conv = cog.Conversation(STATE.bot)
        await run_one(conv, {"n": 1}, 10_000)  # imports, caches, connections
        for name, spec in SCENARIOS.items():
            if args.only and name not in args.only:
                continue
            runs = [await run_one(conv, spec, i + len(out) * 100) for i in range(spec["n"])]
            first = sorted(t for r in runs for t in r["first"])
            out[name] = {
                "first_message_ms": round(statistics.median(first) * 1000, 1),
                "worst_ms": round(first[-1] * 1000, 1),
                "cpu_ms": round(statistics.median(r["cpu"] for r in runs) * 1000, 1),
                "sql": runs[-1]["sql"], "embeds": runs[-1]["embeds"], "generates": runs[-1]["generates"],
            }
            print(f"{name:18} {out[name]['first_message_ms']:>9.1f} ms  worst {out[name]['worst_ms']:>9.1f}"
                  f"  cpu {out[name]['cpu_ms']:>6.1f}  sql {out[name]['sql']:>3}"
                  f"  embeds {out[name]['embeds']}  model {out[name]['generates']}   {spec['note']}", flush=True)
        if args.profile:
            import cProfile
            import pstats
            pr = cProfile.Profile()
            pr.enable()
            for i in range(20):
                await run_one(conv, {"n": 1}, 20_000 + i)
            pr.disable()
            pstats.Stats(pr).sort_stats("cumulative").print_stats(70)
    await db.reset_engine(str(work))
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--messages", type=int, default=20_000)
    p.add_argument("--only", nargs="*", choices=list(SCENARIOS))
    p.add_argument("--db-dir", default=str(Path(tempfile.gettempdir()) / "olisar-bench-db"))
    p.add_argument("--json")
    p.add_argument("--profile", action="store_true")
    logging.disable(logging.INFO)
    try:
        asyncio.run(main(p.parse_args()))
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
