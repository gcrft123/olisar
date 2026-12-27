"""The replay's code-only chapters: everything that's a count, a date or a first.

Nothing here calls a model. It reads the search index (within ``Scope``), the live roster,
Olisar's own messages and the audit log, and writes the report sections the console plays:

* ``created``: when the server started, from the snowflake in its id.
* ``first``: its first three messages that can be shown.
* ``founders``: the first five people to post, with their first words and how much they've
  said since. Anyone who has left is "Someone", with no words.
* ``arrivals``: everyone still here by the day they joined, the 100th or 1,000th of them,
  and the day the most people arrived at once.
* ``night``: the busiest day, which ``moments`` reads to say what it was about.
* ``arrive``: when Olisar joined and its first reply.
* ``names``: what the persona was renamed to, and back, from the audit log.

Times are stored in UTC. ``tz`` is the server's own hour offset, guessed from its quietest
six hours (taken as 2 to 8 a.m.), so "the busiest day" runs from 6 a.m. to 6 a.m. there
and the console can say "a Sunday night" in the server's time rather than the viewer's.
"""

from __future__ import annotations

import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Awaitable, Callable

from sqlalchemy import func, select

from olisar.db.engine import session_scope
from olisar.db.models import AuditLog, GuildConfig, Message, Persona, SearchMessage, UserProfile, snowflake_time
from olisar.replay.reading import reading, when
from olisar.replay.scope import Roster, Scope, aware, clean_text

Progress = Callable[[dict], Awaitable[None]]

# A replay needs this much history to be worth playing (the start sheet's "too little").
MIN_MESSAGES = 500
MIN_DAYS = 30
DAY_STARTS = 6        # a "day" runs 6 a.m. to 6 a.m. local, so a long night stays one day
NIGHT = (20, 6)       # local hours that make the busiest day "the longest night"


def iso(value: datetime | None) -> str | None:
    value = aware(value)
    return value.isoformat().replace("+00:00", "Z") if value else None


def parse(value: str) -> datetime:
    """An ISO time the report wrote (stats.iso) back into a datetime."""
    return aware(datetime.fromisoformat(value.replace("Z", "+00:00")))


def infer_offset(hours: list[int]) -> int | None:
    """The server's UTC offset in whole hours, from when it's quietest: the six quietest
    hours in a row are taken as 2 to 8 a.m. None with too little to go on."""
    if sum(hours) < 300:
        return None
    start = min(range(24), key=lambda h: sum(hours[(h + k) % 24] for k in range(6)))
    off = (5 - (start + 3)) % 24
    return off - 24 if off > 14 else off


def local_day(at: datetime, tz: int) -> date:
    return (aware(at) + timedelta(hours=tz - DAY_STARTS)).date()


def day_bounds(day: date, tz: int) -> tuple[datetime, datetime]:
    """The UTC span of a local day (6 a.m. to 6 a.m.)."""
    start = datetime(day.year, day.month, day.day, DAY_STARTS, tzinfo=timezone.utc) - timedelta(hours=tz)
    return start, start + timedelta(days=1)


def _naive(at: datetime) -> datetime:
    """SQLite compares the stored text, which has no zone, so binds go in the same way."""
    return aware(at).astimezone(timezone.utc).replace(tzinfo=None)


@dataclass
class People:
    """Everyone the report names, by id, and the one rule for who can be named: present in
    the server and not hidden. Anyone else is ``None`` in the report ("Someone")."""

    roster: Roster
    hidden: set[int]
    fallback: dict[int, str] = field(default_factory=dict)
    seen: dict[str, dict] = field(default_factory=dict)

    def nameable(self, uid: int | None) -> bool:
        return bool(uid) and int(uid) not in self.hidden and self.roster.present(int(uid))

    def ref(self, uid: int | None) -> str | None:
        if not self.nameable(uid):
            return None
        key = str(int(uid))
        if key not in self.seen:
            p = self.roster.person(int(uid))
            name = (p.name if p else "") or self.fallback.get(int(uid)) or "Someone"
            self.seen[key] = {"name": name, "avatar": p.avatar if p else None}
        return key



def message(row, scope: Scope, people: People, *, who: str | None = None) -> dict:
    """A message as the report keeps it."""
    author = who if who is not None else people.ref(row.author_id)
    return {
        "id": str(row.message_id),
        "ch": str(row.channel_id),
        "chn": scope.name(row.channel_id),
        "at": iso(row.created_at),
        "who": author,
        "text": clean_text(row.content, nameable=people.ref, channel_of=scope.channels.get),
    }


# Rows of the index read at a time.
PAGE = 20_000


@dataclass
class Tally:
    """What the gather pass counts, channel by channel."""

    messages: int = 0
    channels: dict[int, int] = field(default_factory=dict)
    first_at: datetime | None = None
    last_at: datetime | None = None
    hours: list[int] = field(default_factory=lambda: [0] * 24)
    hourly: Counter = field(default_factory=Counter)        # "YYYY-MM-DD HH" (UTC) → messages
    authors: dict[int, list] = field(default_factory=dict)  # id → [messages, first at]
    by_channel: dict[int, Counter] = field(default_factory=dict)  # ``hourly``, per channel
    posters: dict[int, int] = field(default_factory=dict)   # channel → how many people


def _sizes(con, scope: Scope) -> list[tuple[int, int]]:
    where, values = scope.raw()
    return con.execute(
        f"SELECT channel_id, count(*) FROM search_message WHERE {where} GROUP BY channel_id", values
    ).fetchall()


def _channel(con, scope: Scope, channel_id: int) -> tuple[str, str, Counter, list[tuple[int, int, str]]]:
    """One channel: its first and last times, messages by hour, and each person's count and
    first time. Read in order straight off the (guild, channel, time, author) index, so the
    messages themselves are never opened and nothing is sorted, and a page at a time, so a
    channel with millions of them doesn't fill the memory."""
    where, values = scope.raw(channel_id)
    cursor = con.execute(
        f"SELECT created_at, author_id FROM search_message WHERE {where} ORDER BY created_at", values
    )
    lo = hi = ""
    counts, hours = Counter(), Counter()
    first: dict[int, str] = {}
    while rows := cursor.fetchmany(PAGE):
        lo, hi = lo or rows[0][0], rows[-1][0]
        counts.update(author for _, author in rows)
        # An hour is the first 13 characters of a stored time: "2026-06-01 21".
        hours.update(at[:13] for at, _ in rows)
        first = {author: at for at, author in reversed(rows)} | first
    return lo, hi, hours, [(uid, counts[uid], first[uid]) for uid in sorted(counts)]


async def gather(scope: Scope, on_progress: Progress | None = None) -> Tally:
    """Read the index channel by channel: counts, when, and who. Reports how far it's got
    after each channel, which is what the remembering screen's count climbs with."""
    tally = Tally()
    async with reading() as read:
        sizes = await read(_sizes, scope)
        total = sum(n for _, n in sizes)
        for channel_id, n in sorted(sizes, key=lambda r: -r[1]):
            lo, hi, buckets, authors = await read(_channel, scope, channel_id)
            tally.messages += n
            tally.channels[int(channel_id)] = n
            tally.by_channel[int(channel_id)] = buckets
            tally.posters[int(channel_id)] = len(authors)
            if lo:
                tally.first_at = min(filter(None, [tally.first_at, when(lo)]))
                tally.last_at = max(filter(None, [tally.last_at, when(hi)]))
            for bucket, count in buckets.items():
                tally.hourly[bucket] += count
                tally.hours[int(bucket[-2:])] += count
            for uid, count, at in authors:
                first = when(at)
                entry = tally.authors.setdefault(int(uid), [0, first])
                entry[0] += count
                if first < entry[1]:
                    entry[1] = first
            if on_progress:
                years: Counter = Counter()
                for bucket, count in buckets.items():
                    years[bucket[:4]] += count
                busiest_year = years.most_common(1)
                where = f"#{scope.name(channel_id)}" + (f" · {busiest_year[0][0]}" if busiest_year else "")
                await on_progress({"read": tally.messages, "total": total, "where": where})
    return tally


def daily(tally: Tally, tz: int) -> Counter:
    """Messages per local day (6 a.m. to 6 a.m.)."""
    days: Counter = Counter()
    ordinals: dict[str, int] = {}
    for bucket, count in tally.hourly.items():
        utc_day = bucket[:10]
        ordinal = ordinals.get(utc_day)
        if ordinal is None:
            ordinal = ordinals[utc_day] = date.fromisoformat(utc_day).toordinal()
        days[ordinal + (int(bucket[11:13]) + tz - DAY_STARTS) // 24] += count
    return Counter({date.fromordinal(o): n for o, n in days.items()})


# ── The sections ──

async def first_messages(scope: Scope, people: People) -> dict | None:
    """The first three messages that can be shown, from the channel the first was in."""
    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(SearchMessage).where(*scope.where()).order_by(SearchMessage.created_at).limit(60)
            )
        ).all()
    rows = [r for r in rows if people.nameable(r.author_id) and (r.content or "").strip()]
    if not rows:
        return None
    channel = rows[0].channel_id
    picked = [r for r in rows if r.channel_id == channel][:3]
    return {"channel": scope.name(channel), "messages": [message(r, scope, people) for r in picked]}


async def founders(scope: Scope, tally: Tally, people: People) -> list[dict]:
    """The first five people to post."""
    first = sorted(((at, uid) for uid, (_, at) in tally.authors.items() if at), key=lambda x: x[0])[:5]
    out = []
    for at, uid in first:
        who = people.ref(uid)
        # Someone who has left keeps their place as Someone; "gone" lets the replay say how
        # many of the first five are still here, since a later opt-out also reads Someone.
        entry = {"who": who, "at": iso(at), "count": tally.authors[uid][0] if who else None, "msg": None,
                 "gone": not people.roster.present(uid)}
        if who:
            async with session_scope() as session:
                row = (
                    await session.scalars(
                        select(SearchMessage).where(*scope.where(), SearchMessage.author_id == uid)
                        .order_by(SearchMessage.created_at).limit(1)
                    )
                ).first()
            if row is not None:
                entry["msg"] = message(row, scope, people)
        out.append(entry)
    return out


MILESTONES = (10, 100, 1000, 10000, 100000)


def arrivals(roster: Roster, people: People, *, start: datetime, now: datetime, bot_joined: datetime | None, tz: int = 0) -> dict:
    """Everyone still here by the day they joined, as a running count the console plays,
    with up to two round-number arrivals and the day the most people came at once."""
    joins = sorted(((aware(at), uid) for uid, at in roster.join_dates() if at), key=lambda x: x[0])
    start = min([start] + [at for at, _ in joins[:1]])
    per_day: Counter = Counter(at.date() for at, _ in joins)
    points: list[list[int]] = []
    count = 0
    for day in sorted(per_day):
        count += per_day[day]
        points.append([(day - start.date()).days, count])
    if len(points) > 360:   # keep the shape, not every day
        step = len(points) / 360
        points = [points[int(i * step)] for i in range(360)] + [points[-1]]
    total = len(joins)
    marks = [n for n in MILESTONES if n <= total][-2:]
    milestones = []
    for n in marks:
        at, uid = joins[n - 1]
        mile = {"kind": "nth", "n": n, "at": iso(at), "who": people.ref(uid)}
        if bot_joined and timedelta(0) <= aware(bot_joined) - at <= timedelta(days=60):
            mile["weeks_before"] = max(1, round((aware(bot_joined) - at).days / 7))
        milestones.append(mile)
    # The day the most people arrived, if it stands out: a link posted somewhere, most
    # likely, which the moments step reads the day around to find.
    local = Counter((at + timedelta(hours=tz)).date() for at, _ in joins)
    if local:
        day, n = local.most_common(1)[0]
        if n >= max(12, 6 * statistics.median(local.values()), 0.02 * total):
            start_utc = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) - timedelta(hours=tz)
            milestones.append({"kind": "burst", "day": day.isoformat(), "at": iso(start_utc), "count": n, "line": None})
    milestones.sort(key=lambda m: m["at"])
    return {"start": iso(start), "end": iso(now), "points": points, "now": total, "milestones": milestones}


async def busiest_day(scope: Scope, tally: Tally, people: People, tz: int, *, rank: int = 0) -> dict | None:
    """The day the server said the most, the channel most of it was in, and who was there.
    ``moments`` reads it to say what it was about."""
    ranked = daily(tally, tz).most_common(rank + 1)
    if len(ranked) <= rank:
        return None
    day, count = ranked[rank]
    lo, hi = day_bounds(day, tz)
    during = (SearchMessage.created_at >= _naive(lo), SearchMessage.created_at < _naive(hi))
    window = (*scope.where(), *during)
    async with session_scope() as session:
        by_channel = (
            await session.execute(
                select(SearchMessage.channel_id, func.count()).where(*window)
                .group_by(SearchMessage.channel_id).order_by(func.count().desc()).limit(1)
            )
        ).first()
        if by_channel is None:
            return None
        channel = by_channel[0]
        in_channel = (*scope.where(channel), *during)
        authors = (
            await session.execute(
                select(SearchMessage.author_id, func.count()).where(*in_channel)
                .group_by(SearchMessage.author_id).order_by(func.count().desc()).limit(20)
            )
        ).all()
        span = (await session.execute(select(func.min(SearchMessage.created_at), func.max(SearchMessage.created_at)).where(*in_channel))).one()
        hours = (
            await session.execute(
                select(func.strftime("%H", SearchMessage.created_at), func.count()).where(*window)
                .group_by(func.strftime("%H", SearchMessage.created_at))
            )
        ).all()
    at_night = sum(c for h, c in hours if ((int(h) + tz) % 24 >= NIGHT[0] or (int(h) + tz) % 24 < NIGHT[1]))
    faces = [people.ref(uid) for uid, _ in authors if people.nameable(uid)][:5]
    return {
        "day": day.isoformat(),
        "channel": scope.name(channel),
        "channel_id": str(channel),
        "count": count,
        "in_channel": by_channel[1],
        "night": at_night >= count / 2,
        "from": iso(span[0]),
        "to": iso(span[1]),
        "faces": faces,
        # Filled in by the moments and writing steps.
        "line": None,
        "sphere": None,
        "excerpt": [],
    }


async def arrival(scope: Scope, people: People, roster: Roster, guild_row_created: datetime | None) -> dict | None:
    """When Olisar joined, and its first reply that can be shown (with what it answered)."""
    joined = aware(roster.me_joined_at) or aware(guild_row_created)
    if joined is None:
        return None
    out = {"at": iso(joined), "reply": []}
    async with session_scope() as session:
        mine = (
            await session.scalars(
                select(Message).where(
                    Message.guild_id == scope.guild_id,
                    Message.author_id == roster.me_id,
                    Message.channel_id.in_(list(scope.channels)),
                ).order_by(Message.created_at).limit(25)
            )
        ).all()
        for reply in mine:
            if not (reply.content or "").strip():
                continue
            ask = None
            if not reply.reply_to_message_id:
                ask = await _asked(session, scope, people, roster, reply)
            else:
                ask = (await session.scalars(select(Message).where(Message.message_id == reply.reply_to_message_id))).first()
                if ask is None:
                    ask = (await session.scalars(select(SearchMessage).where(SearchMessage.message_id == reply.reply_to_message_id))).first()
                # The question was forgotten, never kept (its author opted out), or asked by
                # someone who can't be shown: the answer isn't shown without it.
                if ask is None or not people.nameable(ask.author_id) or ask.author_id in scope.skip:
                    continue
            rows = []
            if ask is not None:
                rows.append(message(ask, scope, people))
            bot = message(reply, scope, people, who="bot")
            bot["trigger"] = reply.trigger or ""
            rows.append(bot)
            out["reply"] = rows
            break
    return out


ASKED_WITHIN = timedelta(minutes=10)


async def _asked(session, scope: Scope, people: People, roster: Roster, reply):
    """What a reply that wasn't sent as a Discord reply was answering: the last message in
    its channel in the minutes before it, from someone the replay can name, preferring one
    that mentions Olisar. None for a reply to a slash command, which has no message."""
    lo = _naive(aware(reply.created_at) - ASKED_WITHIN)
    hi = _naive(aware(reply.created_at))
    found = []
    for table in (Message, SearchMessage):
        rows = (await session.scalars(
            select(table).where(
                table.guild_id == scope.guild_id, table.channel_id == reply.channel_id,
                table.created_at >= lo, table.created_at < hi, table.author_id != roster.me_id,
            ).order_by(table.created_at.desc()).limit(8)
        )).all()
        found += [r for r in rows if people.nameable(r.author_id) and r.author_id not in scope.skip and (r.content or "").strip()]
        if found:
            break
    if not found:
        return None
    triggers = await session.scalar(select(GuildConfig.name_triggers).where(GuildConfig.guild_id == scope.guild_id))
    calls = [f"<@{roster.me_id}>", f"<@!{roster.me_id}>", *[t.lower() for t in (triggers or []) if t]]
    named = [r for r in found if any(c in (r.content or "").lower() for c in calls)]
    return (named or found)[0]


async def renames(guild_id: int, people: People) -> list[dict]:
    """Every time the persona's name changed, oldest first. Only the audit log keeps these,
    for changes made in the console or by asking in chat."""
    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(AuditLog).where(
                    AuditLog.action == "update_persona", AuditLog.target_id == str(guild_id),
                ).order_by(AuditLog.ts)
            )
        ).all()
    out = []
    for row in rows:
        before, after = row.before or {}, row.after or {}
        old, new = (before.get("name") or "").strip(), (after.get("name") or "").strip()
        if not old or not new or old == new:
            continue
        actor = int(row.actor) if (row.actor or "").isdigit() else None
        out.append({
            "at": iso(row.ts), "from": old, "to": new,
            "by": people.ref(actor) if actor else None,
            "via": "chat" if after.get("via") == "chat" else "console",
        })
    return out[-10:]


async def persona_name(guild_id: int, fallback: str) -> str:
    async with session_scope() as session:
        name = await session.scalar(select(Persona.name).where(Persona.guild_id == guild_id))
    return (name or "").strip() or fallback


async def profile_names(guild_id: int, ids: list[int]) -> dict[int, str]:
    """Names from the roster sync, for anyone the live roster can't name (not cached)."""
    if not ids:
        return {}
    async with session_scope() as session:
        rows = (
            await session.execute(
                select(UserProfile.user_id, UserProfile.display_name)
                .where(UserProfile.guild_id == guild_id, UserProfile.user_id.in_(ids[:2000]))
            )
        ).all()
    return {int(u): n for u, n in rows if n}


def enough(tally: Tally) -> bool:
    if tally.messages < MIN_MESSAGES or not tally.first_at or not tally.last_at:
        return False
    return (tally.last_at - tally.first_at) >= timedelta(days=MIN_DAYS)


def years_between(start: datetime, end: datetime) -> int:
    return max(1, int((aware(end) - aware(start)).days // 365.25))


def created_at(guild_id: int) -> datetime:
    return snowflake_time(int(guild_id))
