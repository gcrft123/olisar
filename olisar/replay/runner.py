"""Advancing a replay run, step by step.

The bot calls ``advance`` for a run that's queued, running, or paused past its time. Each
step reads what it needs, writes its part of the report into the run's state, and the run
moves on; a run picked up again starts at the step it was on, and the model answers it
already had are kept (llm.py), so nothing read is lost.

How a run stops partway:

* The day's Gemini allowance runs out (``RateLimitExceeded``): paused until midnight
  Pacific, then it carries on by itself.
* A billed key reaches the month's budget with "stop" chosen (``BudgetSpent``): paused
  until the first of the month, Pacific.
* Anything else: failed, with the reason. Try again in the console queues it again.
* The bot shuts down: the run stays "running" and is picked up when the bot is back.
* The server's memory is cleared (``store.RunGone``): the run was deleted, and nothing it
  read is written back.
* A member is forgotten (``store.RunGone`` again, from ``store.scrub_user``): nothing read
  before that is written back, and the bot starts the step again without them.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select

from olisar.db.engine import session_scope
from olisar.db.models import Guild, GuildConfig, Message, ReplayRun, utcnow
from olisar.gemini.quota import PACIFIC, next_reset
from olisar.gemini.rate_limiter import BudgetSpent, RateLimitExceeded
from olisar.replay import stats, store
from olisar.replay.llm import Asker, Spend
from olisar.replay.scope import Roster, Scope, aware, build_scope, hidden_users

log = logging.getLogger("olisar.replay")

STEPS = ("gather", "count", "moments", "pick", "write", "check", "media")
# The four the remembering screen names: Gathering, Counting, Reading, Writing.
PHASE = {"gather": 0, "count": 1, "moments": 2, "pick": 2, "write": 3, "check": 3, "media": 3}
PROGRESS_EVERY = 0.75   # seconds between progress writes


class NothingToReplay(Exception):
    pass


@dataclass
class Context:
    run_id: int
    started_at: datetime   # with run_id, which run this is (store.save)
    step: str
    guild_id: int
    roster: Roster
    now: datetime
    state: dict
    progress: dict
    scope: Scope
    people: stats.People
    guild_model: str | None
    asker: Asker | None = None
    tally: stats.Tally | None = None
    _wrote: float = 0.0
    extra: dict = field(default_factory=dict)

    @property
    def report(self) -> dict:
        return self.state.setdefault("report", {})

    async def save(self, **fields) -> None:
        await store.save(self.run_id, self.started_at, **fields)

    async def tell(self, force: bool = False, **fields) -> None:
        """Update what the remembering screen shows; written at most every PROGRESS_EVERY."""
        self.progress.update(fields)
        if force or time.monotonic() - self._wrote >= PROGRESS_EVERY:
            self._wrote = time.monotonic()
            await self.save(progress=dict(self.progress))

    async def keep(self) -> None:
        """Persist the state: everything found so far survives a stop from here on."""
        self.report["people"] = self.people.seen
        await self.save(state=self.state, progress=dict(self.progress))

    async def tallied(self) -> stats.Tally:
        if self.tally is None:
            self.tally = await stats.gather(self.scope)
        return self.tally


# ── The steps ──

async def step_gather(ctx: Context) -> None:
    async def told(p: dict) -> None:
        await ctx.tell(**p)

    ctx.tally = await stats.gather(ctx.scope, told)
    if ctx.tally.messages == 0:
        raise NothingToReplay("There's nothing in the search index to replay yet.")
    await ctx.tell(force=True, read=ctx.tally.messages, total=ctx.tally.messages, where=None)


async def step_count(ctx: Context) -> None:
    tally = await ctx.tallied()
    roster, people, scope = ctx.roster, ctx.people, ctx.scope
    tz = stats.infer_offset(tally.hours)
    created = stats.created_at(ctx.guild_id)
    async with session_scope() as session:
        guild_row = await session.get(Guild, ctx.guild_id)
    bot_name = await stats.persona_name(ctx.guild_id, "Olisar")
    years = stats.years_between(created, ctx.now)
    await ctx.tell(force=True, people=roster.humans(), channels=len(tally.channels), years=years)

    arrive = await stats.arrival(scope, people, roster, guild_row.created_at if guild_row else None)
    r = ctx.report
    r.update({
        "v": 1,
        "guild": {"id": str(ctx.guild_id), "name": roster.guild_name or (guild_row.name if guild_row else ""), "icon": roster.guild_icon or (guild_row.icon if guild_row else "")},
        "bot": {"name": bot_name, "avatar": getattr(roster, "me_avatar", None)},
        "tz": tz,
        "created": stats.iso(created),
        "range": {"from": stats.iso(created), "to": stats.iso(ctx.now)},
        "totals": {"messages": tally.messages, "channels": len(tally.channels), "people": roster.humans(), "authors": len(tally.authors), "years": years},
        "first": await stats.first_messages(scope, people),
        "founders": await stats.founders(scope, tally, people),
        "arrivals": stats.arrivals(roster, people, start=created, now=ctx.now, bot_joined=aware(roster.me_joined_at), tz=tz or 0),
        "night": await stats.busiest_day(scope, tally, people, tz or 0),
        "arrive": arrive,
        "names": await stats.renames(ctx.guild_id, people),
        "pick": None,
        "moments": {"found": 0},
        "last_answer": await _last_answer(ctx.guild_id, ctx.run_id),
    })
    await ctx.keep()


async def step_moments(ctx: Context) -> None:
    from olisar.replay import moments
    await moments.run(ctx)


async def step_pick(ctx: Context) -> None:
    from olisar.replay import pick
    await pick.run(ctx)


async def step_write(ctx: Context) -> None:
    from olisar.replay import writing
    await writing.run(ctx)


async def step_check(ctx: Context) -> None:
    from olisar.replay import check
    await check.run(ctx)


async def step_media(ctx: Context) -> None:
    from olisar.replay import media
    await media.attach(ctx.report, ctx.roster)


STEP_FN = {
    "gather": step_gather, "count": step_count, "moments": step_moments,
    "pick": step_pick, "write": step_write, "check": step_check, "media": step_media,
}


async def _last_answer(guild_id: int, run_id: int) -> str | None:
    async with session_scope() as session:
        answer = await session.scalar(
            select(ReplayRun.answer).where(
                ReplayRun.guild_id == guild_id, ReplayRun.id != run_id, ReplayRun.answer != "",
            ).order_by(ReplayRun.id.desc()).limit(1)
        )
    return answer or None


def chapters(report: dict) -> int:
    """How many chapters the console will play (see web/src/replay/beats.ts)."""
    n = 2   # the opening and "now" are always there
    n += bool(report.get("arrivals", {}).get("now"))
    n += bool(report.get("night"))
    n += bool(report.get("pick"))
    n += bool(report.get("arrive"))
    return n


def _name_tokens(report: dict) -> None:
    """Names in the lines models wrote become <name:id> tokens, so they follow their owners
    out of the report (store.redact)."""
    people = report.get("people") or {}
    night = report.get("night") or {}
    for key in ("line", "sphere"):
        if night.get(key):
            night[key] = store.name_tokens(night[key], people)
    pick = report.get("pick") or {}
    for key in ("intro", "spread", "why"):
        if pick.get(key):
            pick[key] = store.name_tokens(pick[key], people)
    for mile in (report.get("arrivals") or {}).get("milestones", []):
        if mile.get("line"):
            mile["line"] = store.name_tokens(mile["line"], people)


def first_of_next_month(now: datetime) -> datetime:
    local = now.astimezone(PACIFIC)
    year, month = (local.year + 1, 1) if local.month == 12 else (local.year, local.month + 1)
    return datetime(year, month, 1, tzinfo=PACIFIC).astimezone(timezone.utc)


async def _load(run_id: int, roster: Roster, client, now: datetime, guild_id: int | None) -> Context | None:
    async with session_scope() as session:
        run = await session.get(ReplayRun, run_id)
        if run is None or run.status not in ("queued", "running", "paused"):
            return None
        if guild_id is not None and run.guild_id != guild_id:
            return None   # deleted since it was found due, and its id is another server's run now
        guild_model = await session.scalar(select(GuildConfig.default_model).where(GuildConfig.guild_id == run.guild_id))
        # Bots that have since left aren't in the roster; the message table remembers them.
        gone_bots = set((await session.scalars(
            select(Message.author_id).where(Message.guild_id == run.guild_id, Message.author_is_bot.is_(True)).distinct()
        )).all())
        scope = await build_scope(session, run.guild_id, now=now, bots=roster.bot_ids() | {int(b) for b in gone_bots})
        state, progress, guild_id = dict(run.state or {}), dict(run.progress or {}), run.guild_id
        started_at, step = run.started_at, run.step if run.step in STEPS else STEPS[0]
    names = await stats.profile_names(guild_id, sorted(scope_authors_hint(state)))
    people = stats.People(roster, scope.hidden, fallback=names, seen=dict((state.get("report") or {}).get("people") or {}))
    ctx = Context(run_id=run_id, started_at=started_at, step=step, guild_id=guild_id, roster=roster, now=now, state=state, progress=progress,
                  scope=scope, people=people, guild_model=guild_model)

    async def spent(s: Spend) -> None:
        await store.add_spend(run_id, started_at, requests=s.requests, input_tokens=s.input_tokens, output_tokens=s.output_tokens, cost_usd=s.cost_usd)
        await ctx.save(state=ctx.state)

    ctx.asker = Asker(state, guild_model=guild_model, save=spent, client=client)
    return ctx


def scope_authors_hint(state: dict) -> set[int]:
    """Ids the report already names, so their fallback names load with the run."""
    return {int(k) for k in ((state.get("report") or {}).get("people") or {}) if str(k).isdigit()}


async def advance(run_id: int, roster: Roster, *, client=None, guild_id: int | None = None) -> str:
    """Carry a run on from the step it's at. Returns the status it ends in, or "gone" if
    there's no such run (of ``guild_id``, when given), or if while this ran it was deleted
    or a member was forgotten, which leaves it to be carried on by the next call."""
    ctx = await _load(run_id, roster, client, utcnow(), guild_id)
    if ctx is None:
        return "gone"
    try:
        return await _advance(ctx)
    except store.RunGone:
        log.info("replay %s: deleted, or a member forgotten, while it was being made", run_id)
        return "gone"


async def _advance(ctx: Context) -> str:
    run_id = ctx.run_id
    await ctx.save(status="running", error="", paused_until=None, pause_reason="")
    log.info("replay %s: guild %s from %s", run_id, ctx.guild_id, ctx.step)
    try:
        for step in STEPS[STEPS.index(ctx.step):]:
            await ctx.save(step=step)
            await ctx.tell(force=True, phase=PHASE[step], **({"chapters": chapters(ctx.report)} if PHASE[step] == 3 else {}))
            await STEP_FN[step](ctx)
            await ctx.keep()
    except store.RunGone:
        raise
    except BudgetSpent:
        until = first_of_next_month(utcnow())
        await ctx.save(status="paused", paused_until=until, pause_reason="budget", state=ctx.state)
        log.info("replay %s: paused on the monthly budget until %s", run_id, until)
        return "paused"
    except RateLimitExceeded:
        until = next_reset()
        await ctx.save(status="paused", paused_until=until, pause_reason="quota", state=ctx.state)
        log.info("replay %s: paused on today's allowance until %s", run_id, until)
        return "paused"
    except asyncio.CancelledError:
        with contextlib.suppress(store.RunGone):
            await ctx.save(state=ctx.state)
        raise
    except NothingToReplay as exc:
        await ctx.save(status="failed", error=str(exc), state=ctx.state)
        return "failed"
    except Exception as exc:  # noqa: BLE001 — any failure leaves the run for Try again
        log.exception("replay %s failed at %s", run_id, ctx.progress.get("phase"))
        await ctx.save(status="failed", error=f"{type(exc).__name__}: {exc}"[:500], state=ctx.state)
        return "failed"
    report = ctx.report
    report["people"] = ctx.people.seen
    _name_tokens(report)
    # Anyone who opted out while this ran goes from what it kept. (A forget stopped it
    # before here: store.scrub_user.)
    async with session_scope() as session:
        hidden = await hidden_users(session, ctx.guild_id, utcnow())
    report = store.redact(report, {str(u) for u in hidden}, resolve=False)
    await ctx.tell(force=True, phase=4, chapters=chapters(report))
    await ctx.save(status="done", finished_at=utcnow(), report=report, state={"calls": {}}, step="done")
    log.info("replay %s: done", run_id)
    return "done"


def eta_seconds(run: ReplayRun, now: datetime) -> int | None:
    """A rough time left, from the share of steps done and how long they've taken."""
    if run.status != "running" or run.step not in STEPS:
        return None
    done = STEPS.index(run.step)
    took = (now - (aware(run.started_at) or now)).total_seconds()
    if done == 0 or took <= 0:
        return None
    return int(took / done * (len(STEPS) - done))

