"""Discord-side reply helpers: chunk long text, send it, and record it to memory.

Also owns the *cadence* of a reply — how many messages it arrives as, how long the
typing indicator runs, and whether it carries Discord's reply reference. Those are the
difference between a member talking and a service responding, and none of them are
decisions the model can make for itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar

import discord

from olisar.db.engine import session_scope
from olisar.db.models import MASS_MENTIONS, GuildConfig
from olisar.memory.writer import record_message
from olisar.persona import split_messages

log = logging.getLogger("olisar.replies")

DISCORD_LIMIT = 2000
_ZWSP = "​"

# Human pacing. A reply that shows "typing…" for six seconds and then says "yeah" reads
# as a machine: the indicator was tracking how slow the model was, not how much got
# written. So we think in silence, then type for as long as the finished text would
# plausibly take — which means writing it first and typing afterwards.
TYPING_CPS = 18.0             # characters per second — a quick, practised chat typist
TYPING_MIN, TYPING_MAX = 0.6, 6.0
TYPING_JITTER = (0.85, 1.2)   # so the cadence isn't identical every single time
BREAK_PAUSE = (0.4, 1.1)      # between two messages of the same turn
QUIET_THINKING = 4.0          # generate this long in silence before showing "typing…"
# A message older than this has had time to scroll, so a reply to it needs anchoring.
STALE_ANCHOR = 45.0


def sanitize_mentions(text: str, blocked) -> str:
    """Neutralise @everyone/@here in reply text when they're blocked — a zero-width space
    after the @ stops Discord parsing the ping while staying visually identical. Discord's
    allowed_mentions can't separate @everyone from @here (one "everyone" flag covers both),
    so we break the literal text to honour each independently."""
    b = set(blocked or [])
    if "everyone" in b:
        text = text.replace("@everyone", "@" + _ZWSP + "everyone")
    if "here" in b:
        text = text.replace("@here", "@" + _ZWSP + "here")
    return text


# What anything the bot sends may ping unless it says otherwise: the people named in it, and
# nobody en masse. Set on the client, so a send that passes no policy of its own (a reminder,
# an image, an extension's post) can't ping @everyone, @here or a role.
SAFE_MENTIONS = discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False)


def mention_policy(blocked) -> discord.AllowedMentions:
    """AllowedMentions for an Olisar reply: roles unless blocked; @everyone/@here only when
    the server allows at least one of them, and then sanitize_mentions breaks the text of
    whichever is still blocked. The replied-to author is never pinged."""
    b = set(blocked or [])
    return discord.AllowedMentions(
        everyone=not {"everyone", "here"} <= b, users=True, roles="roles" not in b,
        replied_user=False,
    )


async def send_with_policy(channel, text: str, **kwargs) -> discord.Message:
    """Send ``text`` to ``channel`` under its server's mention policy."""
    blocked = await blocked_mentions_for(channel)
    return await channel.send(
        sanitize_mentions(text, blocked), allowed_mentions=mention_policy(blocked), **kwargs
    )


def blocked_mentions_of(cfg: GuildConfig | None) -> list:
    """A server's blocked mention types. A server with no settings yet blocks all three."""
    return list(cfg.blocked_mentions or []) if cfg is not None else list(MASS_MENTIONS)


async def blocked_mentions_for(channel) -> list:
    """The guild's blocked-mention policy for a channel (empty in DMs — you can't
    @everyone/@here/role there anyway)."""
    guild = getattr(channel, "guild", None)
    if guild is None:
        return []
    async with session_scope() as session:
        return blocked_mentions_of(await session.get(GuildConfig, guild.id))


def _open_fence(line: str, fence: str) -> str:
    """The line that would reopen the code block still open after ``line``, or "" when none
    is. ``fence`` is the same for before it."""
    if line.count("```") % 2 == 0:
        return fence
    if fence:
        return ""
    language = re.search(r"```[\w+#.-]{1,20}$", line)
    return language[0] if language else "```"


def chunk_text(text: str, limit: int = DISCORD_LIMIT) -> list[str]:
    """Split text into <=limit pieces, preferring to break on newlines. A code block that a
    break lands in is closed before it and reopened after it."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    closing = "\n```"
    chunks: list[str] = []
    current = fence = ""

    def flush() -> None:
        nonlocal current
        # A block that has only just opened moves to the next chunk whole.
        chunk = current.removesuffix(fence)
        if fence and chunk == current:
            chunk += closing
        if chunk.strip():
            chunks.append(chunk.rstrip())
        current = fence

    for line in text.split("\n"):
        while True:
            after = _open_fence(line, fence)
            joined = f"{current}\n{line}" if current else line
            if len(joined) + (len(closing) if after else 0) <= limit:
                current, fence = joined, after
                break
            if current != fence:
                flush()
                continue
            # A single very long line, alone in its chunk and still too long.
            cut = limit - len(closing) - (len(joined) - len(line))
            current, fence = joined[: limit - len(closing)], _open_fence(line[:cut], fence)
            line = line[cut:]
            flush()
    if current != fence:  # nothing follows, so a block that opens on the last line stays here
        chunks.append((current + (closing if fence else "")).rstrip())
    return chunks


def report_view(url: str) -> discord.ui.View | None:
    """A single **Report this** link-button, or None for an empty URL.

    A link button carries no ``custom_id`` and fires no interaction, so this view needs no
    timeout, no handler, and no registration with ``bot.add_view`` — it keeps working
    across restarts because Discord resolves it entirely client-side. The URL is the
    console's, and what it opens there is decided by who signs in (see olisar/failures.py).
    """
    if not url:
        return None
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="Report this", url=url, style=discord.ButtonStyle.link))
    return view


async def send_reply(
    channel: discord.abc.Messageable,
    text: str,
    *,
    reply_to: discord.Message | None = None,
    view: discord.ui.View | None = None,
    on_sent: Callable[[discord.Message], Awaitable[None]] | None = None,
) -> list[discord.Message]:
    """Send text (chunked). The first chunk replies to `reply_to` if given. Honours the
    guild's blocked-mention policy so the bot can't @everyone/@here/role when disallowed.

    ``view`` rides on the **last** chunk: a view belongs to one message, and a button that
    acts on the whole reply belongs under the end of it, not buried above two more chunks.

    ``on_sent`` gets each message as soon as it's in the channel. Storing them there rather
    than from the returned list keeps the ones that went out when a later one fails, and
    keeps them in order with what others post in between.
    """
    blocked = await blocked_mentions_for(channel)
    am = mention_policy(blocked)
    text = sanitize_mentions(text, blocked)
    chunks = chunk_text(text)
    sent: list[discord.Message] = []
    for i, chunk in enumerate(chunks):
        extra = {"view": view} if (view is not None and i == len(chunks) - 1) else {}
        if i == 0 and reply_to is not None:
            sent.append(await reply_to.reply(chunk, allowed_mentions=am, **extra))
        else:
            sent.append(await channel.send(chunk, allowed_mentions=am, **extra))
        if on_sent is not None:
            try:
                await on_sent(sent[-1])
            except Exception:  # noqa: BLE001 — a failed write must not cost the rest of the reply
                log.exception("couldn't store message %s", sent[-1].id)
    return sent


def anchor_for(bot, message: discord.Message | None) -> discord.Message | None:
    """Discord's reply reference for a response to ``message`` — or ``None`` to just talk.

    The reply affordance exists to disambiguate: in a busy channel it points at which of
    several running strands you mean. Hanging it off *every* answer — including both sides
    of a quiet DM, where there is only one strand — is the machinery showing through. So we
    use it when the room has moved on since the message was posted, or when the message has
    sat long enough to have scrolled away, and otherwise just speak into the channel the way
    someone mid-conversation does.
    """
    if message is None or message.guild is None:  # a DM has nothing to disambiguate
        return None
    me = getattr(bot.user, "id", 0)
    try:
        # discord.py's own message cache — already in memory, so this costs no API call.
        for cached in getattr(bot, "cached_messages", ()):
            if (
                cached.id > message.id
                and cached.channel.id == message.channel.id
                and cached.author.id != me
            ):
                return message
        age = (discord.utils.utcnow() - message.created_at).total_seconds()
    except Exception:  # noqa: BLE001 — an odd cache entry must not cost us the reply
        return message
    return message if age > STALE_ANCHOR else None


def typing_seconds(text: str) -> float:
    """Roughly how long ``text`` would take a person to type, jittered and clamped."""
    secs = len(text or "") / TYPING_CPS
    return min(TYPING_MAX, max(TYPING_MIN, secs)) * random.uniform(*TYPING_JITTER)


async def _pace(channel: discord.abc.Messageable, seconds: float) -> None:
    """Hold the typing indicator for ``seconds`` before the message goes out.

    The wait is the point and the indicator is the garnish, so a channel where we can't
    show typing still gets the pause rather than an instant burst of messages."""
    try:
        async with channel.typing():
            await asyncio.sleep(seconds)
    except Exception:  # noqa: BLE001 — can't raise the indicator here; still don't rush
        await asyncio.sleep(seconds)


class _Composing:
    """The typing indicator for one reply in progress, and the handle that pauses it.

    Pausing exists for the tool PIN (bot/toolpin.py): while a prompt is sitting in the
    channel waiting for someone to type four digits, Olisar is not writing anything, and
    showing "typing…" for two minutes says otherwise. Discord has no "stop typing" call —
    the indicator is a ping that expires on its own — so pausing means leaving the
    ``channel.typing()`` context and letting it lapse, and resuming means re-entering it.
    """

    def __init__(self, channel: discord.abc.Messageable) -> None:
        self.channel = channel
        # How long the indicator had been up without a break when it was last taken down.
        self.typed = 0.0
        self._paused = False
        self._changed = asyncio.Event()

    def pause(self) -> None:
        self._paused = True
        self._changed.set()

    def resume(self) -> None:
        self._paused = False
        self._changed.set()

    async def _await_change(self) -> None:
        await self._changed.wait()
        self._changed.clear()

    async def run(self, delay: float) -> None:
        """Wait out the quiet window, then hold the indicator until cancelled — dropping
        it whenever the reply is paused, and picking it back up when it resumes."""
        await asyncio.sleep(delay)
        while True:
            while self._paused:
                await self._await_change()
            with contextlib.suppress(Exception):  # an indicator is never worth an exception
                async with self.channel.typing():
                    up_since = time.monotonic()
                    try:
                        while not self._paused:
                            await self._await_change()
                    finally:
                        self.typed = time.monotonic() - up_since


# The reply currently being composed in this task, so a nested tool call can quiet the
# indicator without the pipeline having to carry a Discord object down to it.
_composing: ContextVar[_Composing | None] = ContextVar("olisar_composing", default=None)


@contextmanager
def typing_paused() -> Iterator[None]:
    """Drop the typing indicator for the duration of the block, if one is up."""
    state = _composing.get()
    if state is None:
        yield
        return
    state.pause()
    try:
        yield
    finally:
        state.resume()


@asynccontextmanager
async def composing(channel: discord.abc.Messageable) -> AsyncIterator[_Composing]:
    """Think in silence, and only raise the typing indicator if it's taking a while.

    Wrapping the whole generation in ``channel.typing()`` tied the indicator to model
    latency, so a four-word answer landed after six seconds of typing. Staying quiet first
    is both truer to how someone reads before they answer and leaves the actual typing time
    to :func:`send_paced` — while a slow answer still brings the indicator up, so the
    channel doesn't look dead. Hand that one's ``typed`` to :func:`send_paced`, which would
    otherwise type the whole reply again after it.
    """
    state = _Composing(channel)
    token = _composing.set(state)
    task = asyncio.create_task(state.run(QUIET_THINKING))
    try:
        yield state
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
        _composing.reset(token)


# Messages the conversation handler hasn't finished with. The proactive scans judge a
# message unanswered until Olisar's reply to it is stored, which only happens once the first
# part of that reply is sent — for a slow answer, well past the age at which they'd pick
# the message up and answer it a second time.
_pending: set[int] = set()


@contextmanager
def reply_pending(message_id: int) -> Iterator[None]:
    """Mark ``message_id`` as possibly about to be answered for the duration of the block."""
    _pending.add(message_id)
    try:
        yield
    finally:
        _pending.discard(message_id)


def is_reply_pending(message_id: int) -> bool:
    return message_id in _pending


async def send_paced(
    channel: discord.abc.Messageable,
    text: str,
    *,
    reply_to: discord.Message | None = None,
    view: discord.ui.View | None = None,
    split: bool = True,
    typed: float = 0.0,
    on_sent: Callable[[discord.Message], Awaitable[None]] | None = None,
) -> list[discord.Message]:
    """Send a reply the way a person sends one: as the one to three messages the model
    asked for with ``SPLIT_MARKER`` or a line break, each preceded by a typing indicator
    held for about as long as that message would take to type. ``split=False`` sends it as
    one message, for text the operator wrote (``Reply.canned``). ``typed`` is how many
    seconds the indicator was already up while the reply was being written; they come off
    the first message's.

    Only the first message carries the reply reference and only the last carries the view,
    matching :func:`send_reply` — a turn is one utterance however many bubbles it arrives in.
    ``on_sent`` is passed on to it too.
    """
    sent: list[discord.Message] = []
    pieces = split_messages(text) if split else [text]
    for i, piece in enumerate(pieces):
        if i:
            await asyncio.sleep(random.uniform(*BREAK_PAUSE))
        seconds = typing_seconds(piece) - (typed if i == 0 else 0.0)
        if seconds > 0:
            await _pace(channel, seconds)
        sent += await send_reply(
            channel,
            piece,
            reply_to=reply_to if i == 0 else None,
            view=view if i == len(pieces) - 1 else None,
            on_sent=on_sent,
        )
    return sent


async def record_bot_messages(
    messages: list[discord.Message],
    *,
    guild_id: int,
    channel_id: int,
    bot_user_id: int,
    trigger: str | None = None,
    answering: int | None = None,
) -> None:
    """Store Olisar's own replies so they appear in future context windows.

    ``trigger`` is how Olisar was reached and ``answering`` the id of the message it
    answered; both go on every message of the reply (``Message.trigger``)."""
    if not messages:
        return
    async with session_scope() as session:
        for m in messages:
            await record_message(
                session,
                guild_id=guild_id,
                channel_id=channel_id,
                message_id=m.id,
                author_id=bot_user_id,
                author_is_bot=True,
                content=m.content or "",
                reply_to=answering,
                # Deliberately nameless: a stored bot message with no author_name is
                # Olisar's own, which is what lets a transcript render it as "me" rather
                # than as one more bot in the channel (olisar/db/models.py, Message).
                display_name="",
                trigger=trigger,
            )
