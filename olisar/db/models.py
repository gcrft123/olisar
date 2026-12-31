"""SQLAlchemy ORM models — the single source of truth for Olisar's schema.

Read this alongside the plan's "Data model" section. A few conventions:

* Discord IDs (snowflakes) are 64-bit, so they're stored as ``BigInteger``.
* Vector data is NOT defined here. ``sqlite-vec`` exposes vectors through
  ``vec0`` *virtual* tables, which don't fit SQLAlchemy's ORM. They are created
  in ``olisar/memory/vectors.py`` and keyed by the ``rowid`` of the parent row
  below (e.g. ``message_embedding.rowid == message.id``). Deleting a parent row
  and pruning its vector row happen together in the same transaction.
* Admin-editable behaviour lives in ``guild_config`` / ``persona`` /
  ``proactivity_config`` so the dashboard can change it live (see plan §8).
"""

from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from olisar.gemini.models import AUTO
from olisar.persona import DEFAULT_SLANG_DENSITY


def utcnow() -> datetime:
    """Timezone-aware UTC now (``datetime.utcnow`` is deprecated in 3.12+)."""
    return datetime.now(timezone.utc)


# Discord epoch (2015-01-01) in ms — snowflake ids encode the creation time.
DISCORD_EPOCH_MS = 1420070400000


def snowflake_time(message_id: int) -> datetime:
    """The real UTC creation time encoded in a Discord snowflake id. Lets us date
    a message by its id alone — accurate even for history backfilled long after
    the message was posted (when wall-clock 'now' would be wrong)."""
    return datetime.fromtimestamp(
        ((message_id >> 22) + DISCORD_EPOCH_MS) / 1000, tz=timezone.utc
    )


class Base(DeclarativeBase):
    pass


# ─── Enums ──────────────────────────────────────────────────────────────────


class ChannelMode(str, enum.Enum):
    off = "off"          # Olisar ignores this channel entirely
    memory = "memory"    # read & remember, but never speak here
    respond = "respond"  # may speak here, but don't store history
    both = "both"        # read, remember, and may speak
    # Context-only channels (fed in as background, never conversational):
    resource = "resource"  # durable reference (e.g. #rules, #roles-list) — always in context
    feed = "feed"          # ambient stream (e.g. #announcements) — last few msgs, no summary


# Modes whose content Olisar pulls in as background context rather than chatting.
CONTEXT_MODES = (ChannelMode.resource, ChannelMode.feed)


class KBSourceType(str, enum.Enum):
    doc = "doc"
    url = "url"          # a single page
    website = "website"  # crawl multiple pages from one origin


class KBStatus(str, enum.Enum):
    pending = "pending"
    crawling = "crawling"
    chunking = "chunking"
    ready = "ready"
    error = "error"


class UserMemoryKind(str, enum.Enum):
    fact = "fact"
    preference = "preference"
    event = "event"


class ProactivityLevel(str, enum.Enum):
    off = "off"
    low = "low"
    med = "med"
    high = "high"


class AdminGrant(str, enum.Enum):
    allowlist = "allowlist"
    manage_guild = "manage_guild"


# ─── Guild + configuration ───────────────────────────────────────────────────


class Guild(Base):
    __tablename__ = "guild"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # Discord guild id
    name: Mapped[str] = mapped_column(String(128), default="")
    icon: Mapped[str] = mapped_column(String(256), default="")  # icon URL, for the dashboard switcher
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # False once the bot is removed
    # Whether the operator has let the bot work here (olisar/guild_approval.py). A server
    # someone else added waits until they do. Servers from before this existed stay approved.
    approved: Mapped[bool] = mapped_column(Boolean, default=True)
    privacy_notice_ack: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # The last roster sync (bot/cogs/members.py): when it finished and how many members it
    # found. NULL until the first sync after this column existed.
    roster_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    roster_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Digests of the slash commands last put up here (bot/command_sync.py). NULL until then.
    commands_synced: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    config: Mapped["GuildConfig"] = relationship(back_populates="guild", uselist=False)
    persona: Mapped["Persona"] = relationship(back_populates="guild", uselist=False)
    proactivity: Mapped["ProactivityConfig"] = relationship(
        back_populates="guild", uselist=False
    )


# The mention types a server can let Olisar ping, and which it blocks until it does.
MASS_MENTIONS = ("everyone", "here", "roles")


class GuildConfig(Base):
    __tablename__ = "guild_config"

    guild_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("guild.id", ondelete="CASCADE"), primary_key=True
    )
    # Words that, at the start of a message, count as addressing Olisar directly.
    name_triggers: Mapped[list] = mapped_column(JSON, default=lambda: ["olisar"])
    reply_in_dms: Mapped[bool] = mapped_column(Boolean, default=True)
    # Whether Olisar may respond to messages that aren't an explicit trigger
    # (the looser "join the conversation" behaviour, separate from proactivity).
    loose_msg_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Role-based access control (ids stored as strings for JSON snowflake safety).
    # Empty/NULL on both = open to everyone. If allowed_role_ids is non-empty, only
    # members with one of those roles may use Olisar (chat + slash); blocked_role_ids
    # always denies. Server admins (Manage Server) bypass both. See olisar/access.py.
    allowed_role_ids: Mapped[list] = mapped_column(JSON, default=list)
    blocked_role_ids: Mapped[list] = mapped_column(JSON, default=list)
    # A model to pin every reply to, or AUTO ("auto") to let model routing pick per message
    # when the install has routing on (olisar/routing), and reply as GEMINI_CHAT_MODEL when
    # it doesn't.
    default_model: Mapped[str] = mapped_column(String(64), default=AUTO)
    grounding_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # The most web searches this server may run: a day's worth on a free key, whose search
    # allowance is daily, and a month's on a billed one, whose free searches are monthly.
    grounding_daily_cap: Mapped[int] = mapped_column(Integer, default=100)
    grounding_monthly_cap: Mapped[int] = mapped_column(Integer, default=3000)
    # When a channel accumulates this many unsummarized tokens, roll a summary.
    summary_token_threshold: Mapped[int] = mapped_column(Integer, default=4000)
    # Mine the guild glossary once a channel has this many un-mined tokens — runs
    # independently of (and far more often than) summarization, so lore accrues fast.
    glossary_mine_token_threshold: Mapped[int] = mapped_column(Integer, default=1500)
    # Regenerate a user's persona after this many new messages from them.
    user_persona_msg_threshold: Mapped[int] = mapped_column(Integer, default=15)
    # How many recent channel messages Olisar pulls into each reply's working context
    # (the short-term recall window). Higher = more immediate context but more tokens
    # per reply. Defaults to 12, the pipeline's historical hard-coded window.
    context_message_limit: Mapped[int] = mapped_column(Integer, default=12)
    # Situational-awareness tools (get_user_status / who_is_in_voice) read members'
    # live Discord presence — privileged + sensitive, so opt-in per server and
    # disclosed in /privacy. Off by default.
    presence_tools_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Whether Olisar may finish a turn with a reaction and no message — after doing what
    # was asked, or when a message only needs acknowledging. On by default: the alternative
    # is a bot that answers "done" to everything. Off, the acknowledge tool is neither
    # declared nor described, so every turn ends in words. See olisar/tools.py.
    silent_acks_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Whether a name trigger has to actually address Olisar. On, "olisar was down again"
    # is overheard rather than answered; off, any message containing the name gets a
    # reply (the original behaviour). See olisar/addressing.py.
    name_requires_address: Mapped[bool] = mapped_column(Boolean, default=True)
    # Whether other bots' messages join Olisar's conversational context. Off by default:
    # a music bot's now-playing spam or a gacha bot's spawns can crowd a 12-message
    # window out of existence. On, Olisar can see and refer to what they post.
    see_other_bots: Mapped[bool] = mapped_column(Boolean, default=False)
    # Mention types Olisar may NOT ping in its replies — any of "everyone", "here",
    # "roles". @everyone/@here are neutralised in the reply text (Discord can't separate
    # the two via allowed_mentions); roles via allowed_mentions. Enforced in bot/replies.py.
    # All three are blocked until a server's admin allows them: any member can get a reply
    # to say "@everyone". The column was ``blocked_mentions`` while an empty list (no
    # restriction) was the default; the new one is added with all three blocked, which is
    # how every server, old ones included, now starts.
    blocked_mentions: Mapped[list] = mapped_column(
        "mentions_blocked", JSON, default=lambda: list(MASS_MENTIONS)
    )
    # Deprecated: the rate-limit reply now lives in command_messages["rate_limit"]
    # (editable under Command replies). Column kept to avoid a destructive migration.
    rate_limit_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Admin overrides for slash-command reply text (key -> template string).
    # Empty/NULL falls back to the defaults in olisar/messages.py.
    command_messages: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    # Member portal: lets ordinary members — no Manage Server anywhere — sign in and see,
    # correct, export and delete what Olisar has stored about them. Off by default: it's
    # only reachable once remote access is configured (the console is loopback otherwise),
    # and opening a surface to every member of the server is the operator's call to make.
    member_portal_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Whether the portal shows a member the persona_summary Olisar wrote about them. A
    # second, deliberate opt-in rather than part of the first: that text is model-written
    # and can be unflattering or simply wrong, so enabling the portal must never expose it
    # by accident.
    member_portal_show_persona: Mapped[bool] = mapped_column(Boolean, default=False)
    # Actions Olisar has to have confirmed with the tool PIN before it takes them on this
    # server — keys of olisar.toolpin.ACTIONS, chosen on the console's Access page. Self-edit
    # is on from the start (toolpin.DEFAULT_ACTIONS), including for rows that predate this.
    pin_actions: Mapped[list] = mapped_column(JSON, default=lambda: ["self_edit"])
    # Bumped on every config save (reserved for future cache invalidation).
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    guild: Mapped[Guild] = relationship(back_populates="config")


class Persona(Base):
    __tablename__ = "persona"

    guild_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("guild.id", ondelete="CASCADE"), primary_key=True
    )
    name: Mapped[str] = mapped_column(String(64), default="Olisar")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    tone_notes: Mapped[str] = mapped_column(Text, default="")
    # What kind of community this is, and how thick to lay on its dialect. A key from
    # olisar/persona.py SERVER_TYPES ("" = unset) and 0-3; both feed the style block.
    server_type: Mapped[str] = mapped_column(String(32), default="")
    slang_density: Mapped[int] = mapped_column(Integer, default=DEFAULT_SLANG_DENSITY)
    # Desired profile bio text. Discord won't let a bot set this at runtime, so
    # the dashboard surfaces it as copy-paste for the Developer Portal.
    desired_bio: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    guild: Mapped[Guild] = relationship(back_populates="persona")


class ChannelAllowlist(Base):
    __tablename__ = "channel_allowlist"
    __table_args__ = (UniqueConstraint("guild_id", "channel_id", name="uq_channel_per_guild"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guild_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("guild.id", ondelete="CASCADE"), index=True
    )
    channel_id: Mapped[int] = mapped_column(BigInteger, index=True)
    mode: Mapped[ChannelMode] = mapped_column(Enum(ChannelMode), default=ChannelMode.both)
    # Rolling-summary bookkeeping (plan §"Rolling channel memory").
    unsummarized_tokens: Mapped[int] = mapped_column(Integer, default=0)
    last_summary_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    added_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChannelContextItem(Base):
    """A snapshot message from a context-only channel (mode ``resource`` or
    ``feed``). The context-channels worker keeps this in sync with Discord:
    resource channels hold a rolling reference snapshot; feed channels hold just
    the last few messages. Never summarized or embedded — injected verbatim as
    background context (and resource content also informs persona synthesis)."""

    __tablename__ = "channel_context_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, index=True)
    channel_name: Mapped[str] = mapped_column(String(128), default="")
    # Search leaves out authors who asked not to be found. None on a row from before this
    # column, until the worker's next refresh of the channel.
    author_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    author_name: Mapped[str] = mapped_column(String(128), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    # Discord message id + timestamp, so the worker can order + de-dupe.
    message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GuildChannelInfo(Base):
    """Lightweight roster of the guild's text channels, synced by the bot so the
    dashboard can offer a real channel picker (the API process has no gateway)."""

    __tablename__ = "guild_channel_info"

    channel_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # snowflake
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    category: Mapped[str] = mapped_column(String(128), default="")
    topic: Mapped[str] = mapped_column(String(1024), default="")  # channel topic/description
    index_enabled: Mapped[bool] = mapped_column(Boolean, default=True)  # in the all-channel search index?
    position: Mapped[int] = mapped_column(Integer, default=0)
    # "text" | "forum" | "thread". Forums are configurable in the dashboard; threads
    # are rostered only so the backfill can index them (hidden from the picker —
    # they inherit their parent's mode at runtime). parent_id is set for threads.
    kind: Mapped[str] = mapped_column(String(16), default="text")
    parent_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Oldest Discord message id the search backfill has reached in this channel
    # (NULL = not yet backfilled). The reindex worker pages history older than this.
    last_indexed_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Set once history is exhausted, so the backfill stops paging this channel.
    backfill_done: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class GuildRole(Base):
    """Roster of the guild's roles, synced by the bot so the dashboard's access
    picker can list real roles (the API process has no gateway). Mirrors
    GuildChannelInfo; @everyone is excluded by the sync."""

    __tablename__ = "guild_role"

    role_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # snowflake
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    color: Mapped[str] = mapped_column(String(16), default="")  # hex, e.g. #5865F2
    position: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


# ─── Conversation memory ───────────────────────────────────────────────────────


class Message(Base):
    __tablename__ = "message"
    __table_args__ = (
        # "The channel's newest N": every reply's history window and the proactive scan.
        # Walked newest-first it's N index steps; a channel_id-only index meant reading
        # the whole channel and sorting it. Also serves every channel_id-only lookup.
        Index("ix_message_channel_created", "channel_id", "created_at"),
        # Only the rows the glossary miner still has to read, so finding them costs what's
        # left to mine rather than the channel's whole history. The two flags are constant
        # here; they're in the key because SQLite plans without statistics, and three
        # equality matches are what make it prefer this over ix_message_channel_created.
        Index(
            "ix_message_unmined", "channel_id", "fact_mined", "author_is_bot", "created_at",
            sqlite_where=text("fact_mined = 0 AND author_is_bot = 0"),
        ),
        # What each background pass still has to do. A full index on the flag holds an entry
        # for every message ever stored and is rewritten twice as each one is worked through;
        # these hold only what's left.
        Index("ix_message_unembedded", "embedded", sqlite_where=text("embedded = 0")),
        Index(
            "ix_message_unsummarized", "channel_id", "summarized", "created_at",
            sqlite_where=text("summarized = 0"),
        ),
        Index("ix_message_to_mine", "fact_mined", sqlite_where=text("fact_mined = 0")),
        # One member's messages in one server: their newest (an impression) without a sort,
        # and the member portal's counts without opening the messages, since every column
        # those read is in the key. Also serves every author_id-only lookup.
        Index("ix_message_author_guild", "author_id", "guild_id", "created_at", "channel_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # local PK (= vec rowid)
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    channel_id: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)  # Discord id
    author_id: Mapped[int] = mapped_column(BigInteger)
    author_is_bot: Mapped[bool] = mapped_column(Boolean, default=False)
    # Display name as it read when the message was sent. Humans are named from their
    # profile and only fall back to this; its real job is bots, which have no profile.
    # Deliberately EMPTY for Olisar's own replies — a bot row with a name is another bot
    # in the room, a bot row without one is Olisar itself, and that is how every rendered
    # transcript tells "me" from "MEE6" without needing the gateway's user id.
    author_name: Mapped[str] = mapped_column(String(64), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    reply_to_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    embedded: Mapped[bool] = mapped_column(Boolean, default=False)
    # Set once this message has been folded into a channel_summary (prune-eligible).
    summarized: Mapped[bool] = mapped_column(Boolean, default=False)
    # Set once mined for guild glossary facts (independent of summarization).
    fact_mined: Mapped[bool] = mapped_column(Boolean, default=False)
    # Only on Olisar's own replies: how it was reached ("mention" | "name" | "reply" | "dm" |
    # "proactive"). Such a row's reply_to_message_id is the message it answered. NULL on
    # everyone else's rows, and on Olisar's from before this was recorded.
    trigger: Mapped[str | None] = mapped_column(String(16), nullable=True)


class ChannelSummary(Base):
    """Durable, distilled memory for a channel — see plan's rolling-summary flow."""

    __tablename__ = "channel_summary"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # = vec rowid
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, index=True)
    summary: Mapped[str] = mapped_column(Text)
    covers_from_msg: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    covers_to_msg: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    embedded: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


# ─── Per-user memory ───────────────────────────────────────────────────────────


class UserProfile(Base):
    __tablename__ = "user_profile"
    __table_args__ = (
        UniqueConstraint("user_id", "guild_id", name="uq_user_per_guild"),
        # Whose impression is due, checked for every server every 20 seconds. Also serves
        # lookups on guild_id alone.
        Index("ix_user_profile_impression_due", "guild_id", "messages_since_persona"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    guild_id: Mapped[int] = mapped_column(BigInteger)
    display_name: Mapped[str] = mapped_column(String(128), default="")
    # Resolved CDN URL, not a hash — same shape and same reason as Guild.icon: the
    # dashboard renders it directly and the bot is the only thing that can see it.
    avatar: Mapped[str] = mapped_column(String(256), default="")
    # Snapshot of the member's Discord roles, kept fresh by the members cog.
    # Stored as [{"id": "<snowflake-as-str>", "name": "..."}] — strings so JSON
    # consumers (the dashboard) don't lose precision on 64-bit ids.
    roles: Mapped[list] = mapped_column(JSON, default=list)
    memory_opt_out: Mapped[bool] = mapped_column(Boolean, default=False)
    # Per-user opt-out of DM storage + indexing, separate from memory_opt_out. Lives on
    # the guild-0 (DM) profile since DMs aren't tied to a guild; when set, the user's DMs
    # aren't stored, indexed, summarized, or mined. Toggled via /dm-indexing or the tool.
    dm_opt_out: Mapped[bool] = mapped_column(Boolean, default=False)
    # Opt out of the server-wide search index *only* — "keep talking to me, just don't make
    # my messages findable by everyone". memory_opt_out is the stronger flag and implies
    # this one; this gates record_search_message alone. Set from the member portal.
    search_opt_out: Mapped[bool] = mapped_column(Boolean, default=False)
    # Self-service temporary pause ("incognito"): while this is in the future the member is
    # neither stored nor indexed. Distinct from memory_opt_out, which is indefinite and must
    # be lifted by hand — this expires on its own, so a member can go quiet for an evening
    # without having to remember to turn recording back on.
    pause_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[dict] = mapped_column(JSON, default=dict)
    # A generated characterization of this user, synthesized from their message
    # history (Phase 2). Distinct from Olisar's own persona; lets Olisar tailor
    # how it talks to each person. Regenerated when `messages_since_persona`
    # crosses guild_config.user_persona_msg_threshold. Cleared on opt-out/forget.
    persona_summary: Mapped[str] = mapped_column(Text, default="")
    persona_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    messages_since_persona: Mapped[int] = mapped_column(Integer, default=0)
    # When they joined this server, as Discord reports it (``Member.joined_at``). Kept by the
    # members cog; NULL for a profile it hasn't synced since this column existed.
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class MemoryOptOut(Base):
    """Someone who asked Olisar to stop remembering them (``/forget-me stop_remembering``).

    ``UserProfile.memory_opt_out`` is per server, and a profile only exists where they've
    been seen, so the flag alone missed their first DM afterwards and every server the bot
    joined later. This row is the promise itself: a profile created from now on starts
    opted out (``olisar.memory.writer.upsert_profile``), and a writer with no profile to
    read asks here. A profile that exists still decides for its own server, so the member
    portal's per-server switch keeps working."""

    __tablename__ = "memory_opt_out"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserMemory(Base):
    __tablename__ = "user_memory"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # = vec rowid
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    kind: Mapped[UserMemoryKind] = mapped_column(Enum(UserMemoryKind), default=UserMemoryKind.fact)
    content: Mapped[str] = mapped_column(Text)
    salience: Mapped[float] = mapped_column(Float, default=0.5)
    # The server message the ``remember`` tool saved this from. Deliberately left empty for
    # one saved in a DM: those are stored under the home guild, so this is the only mark
    # that a fact came from a server channel (olisar/activity.py shows nothing else).
    source_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # For kind='event': when the thing happens / a follow-up should fire (drives the
    # auto-reminder created alongside the fact).
    event_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    embedded: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Reminder(Base):
    """A scheduled nudge — set by a member ('remind me in 2h…') or created
    automatically from a time-bound fact. A 30s dispatch loop fires the ones whose
    time has come (see bot/cogs/reminders.py)."""

    __tablename__ = "reminder"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, default=0)  # where it was set / posts
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    target: Mapped[str] = mapped_column(String(8), default="dm")  # "dm" | "channel"
    content: Mapped[str] = mapped_column(Text)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    source: Mapped[str] = mapped_column(String(16), default="user")  # "user" | "event_fact"
    fired: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FailureReport(Base):
    """One time Olisar drew a blank, parked so the person it happened to can report it.

    When a reply comes back as the blank fallback ("my mind just went blank there"), the
    bot writes a row here and puts a **Report this** link-button on the message. Opening it
    signs the clicker into the console — their own portal if they're an ordinary member,
    the admin console if they aren't — and hands the Feedback pane a bug report already
    filled in with their prompt and this moment's logs.

    Two fields, two owners, and they are not treated alike:

    * ``prompt`` is the member's own words, so this table is in ``MEMBER_DATA_TABLES``
      (olisar/memory/purge.py) — ``/forget-me`` deletes it and the portal's export lists it.
    * ``logs`` is the *bot's* operational record, snapshotted at the failure because the
      reason is in the lines around it and a report filed tomorrow with tomorrow's logs is
      worthless. It spans every member's activity, so it is never shown to the reporter or
      returned by the export — it only ever rides along with the feedback they submit,
      attached server-side. Same rule the Feedback pane already follows for live logs.

    Rows are short-lived: ``expires_at`` is a few days out and each write prunes what has
    aged out (see olisar/failures.py), so an unreported blank doesn't keep a prompt forever.
    """

    __tablename__ = "failure_report"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    # The DM sentinel 0 for a DM, matching every other per-member table — which is what
    # puts DM blanks inside the reach of /forget-me (see purge.active_memory_guild_ids).
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, default=0)
    # "mention" | "name" | "reply" | "dm" | "ask" — how they reached Olisar, so a report
    # says which path broke without the reporter having to remember.
    trigger: Mapped[str] = mapped_column(String(16), default="")
    prompt: Mapped[str] = mapped_column(Text, default="")
    logs: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


# ─── Server-wide search index ───────────────────────────────────────────────────


class SearchMessage(Base):
    """Every message from every channel — a flat, keyword-searchable index that
    powers the ``search_messages`` tool ("what's the server's X account?").

    Deliberately SEPARATE from the conversational ``message`` table: this captures
    all channels (including ``off`` ones), per the admin's explicit choice, and is
    used ONLY for on-demand search — never for recall, summaries, or personas, so
    that the channel-mode opt-in still governs ambient behaviour. A companion FTS5
    table ``search_message_fts`` (raw DDL in olisar/memory/vectors.py) keeps an
    inverted index in lockstep via triggers; its AFTER DELETE trigger is what keeps
    ``/forget-me`` consistent — see olisar/memory/purge.py.
    """

    __tablename__ = "search_message"
    __table_args__ = (
        # One channel over time: the messages around one, a day of it, everything in it.
        Index("ix_search_message_channel_history", "channel_id", "created_at"),
        # Per-channel counts (the Knowledge page) and a replay's totals read this index and
        # never the rows, which is most of their cost on a big server. created_at comes
        # before author_id so one channel's rows are also in time order. Serves every
        # guild_id-only lookup too.
        Index(
            "ix_search_message_guild_channel", "guild_id", "channel_id", "created_at", "author_id"
        ),
        # The server over time, for a replay.
        Index("ix_search_message_time", "guild_id", "created_at"),
        # One member's rows in one server, newest or oldest first (impressions, the export),
        # and their per-channel counts on the member portal, which group by the stored name.
        # Serves every author_id-only lookup too.
        Index(
            "ix_search_message_author_guild", "author_id", "guild_id", "created_at", "channel_name"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # = fts rowid
    guild_id: Mapped[int] = mapped_column(BigInteger)
    channel_id: Mapped[int] = mapped_column(BigInteger)
    channel_name: Mapped[str] = mapped_column(String(128), default="")
    message_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)  # Discord id
    author_id: Mapped[int] = mapped_column(BigInteger)
    author_name: Mapped[str] = mapped_column(String(128), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ImageBacklog(Base):
    """A post from before Olisar was watching whose images are still to be described.
    History is read much faster than images can be described, so the backfill notes these
    with the page they were on and the search_index cog works through them. A row whose
    message has left ``search_message`` is dropped."""

    __tablename__ = "image_backlog"

    message_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # Discord id
    channel_id: Mapped[int] = mapped_column(BigInteger)


# ─── Extensions ─────────────────────────────────────────────────────────────────


class ExtensionState(Base):
    """Enabled/disabled state (and future per-extension settings) for a bot
    extension — a togglable package of extra features. The catalog of extensions
    lives in code (olisar/extensions); this table only records which are on. A
    missing row means "use the extension's default_enabled". Read live by the
    pipeline, so a dashboard toggle takes effect on the next reply."""

    __tablename__ = "extension_state"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)  # reserved for per-ext config
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ExtensionPackage(Base):
    """An SDK extension: an operator-authored (or seeded built-in) package of
    TypeScript that runs in the sandbox. ``ExtensionState`` still records per-guild
    enable/settings; this table holds the catalog entry, code, manifest, and the
    operator-approved capability allowlist. The manifest doubles as the future
    marketplace bundle. Loaded live by olisar/extensions/user_registry (cached)."""

    __tablename__ = "extension_package"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)  # == manifest.id
    name: Mapped[str] = mapped_column(String(128), default="")
    version: Mapped[str] = mapped_column(String(32), default="1.0.0")
    kind: Mapped[str] = mapped_column(String(16), default="user")  # "user" | "builtin"
    category: Mapped[str] = mapped_column(String(64), default="General")
    description: Mapped[str] = mapped_column(Text, default="")
    manifest: Mapped[dict] = mapped_column(JSON, default=dict)  # declarative spec (schema v1)
    source_ts: Mapped[str] = mapped_column(Text, default="")  # editor content (the source of truth)
    compiled_js: Mapped[str] = mapped_column(Text, default="")  # server-transpiled JS (what runs)
    # Permission split: ``requested_permissions`` is what the manifest declares (author's
    # ask); ``permissions`` is what's actually granted and enforced at runtime. For a
    # locally-authored extension the operator trusts themselves, so granted == requested;
    # for an imported/marketplace bundle the installer grants a (possibly narrower) subset.
    permissions: Mapped[list] = mapped_column(JSON, default=list)  # GRANTED (effective) capabilities
    requested_permissions: Mapped[list] = mapped_column(JSON, default=list)  # manifest-declared
    author_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Provenance — where this package came from and how to verify it (marketplace/.olx).
    origin: Mapped[str] = mapped_column(String(16), default="local")  # local | imported | marketplace
    publisher_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    publisher_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(80), nullable=True)  # "sha256:<hex>" of canonical source
    # Signed-bundle provenance: the publisher's Ed25519 signature over content_hash, the
    # public key that verifies it, and whether verification passed when it was imported.
    signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    publisher_key: Mapped[str | None] = mapped_column(Text, nullable=True)  # signer's public key (b64)
    signature_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Where a marketplace install came from (JSON: registry/namespace/name/version), so a
    # future update check can compare against the registry's latest. None for local/file.
    marketplace_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    sdk_version: Mapped[str] = mapped_column(String(16), default="1")  # SDK surface the code targets
    # True once an operator has edited a built-in in the console, so the seeder stops
    # overwriting it on boot (ships updates only to untouched built-ins).
    user_modified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ExtensionVersion(Base):
    """A snapshot of an extension package, written before each save so the editor
    can show history and roll back."""

    __tablename__ = "extension_version"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[str] = mapped_column(String(32), default="")
    source_ts: Mapped[str] = mapped_column(Text, default="")
    compiled_js: Mapped[str] = mapped_column(Text, default="")
    manifest: Mapped[dict] = mapped_column(JSON, default=dict)
    saved_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExtensionKV(Base):
    """A small per-extension, per-guild key/value store exposed to sandboxed code as
    ``host.kv``. JSON values; the extension owns its namespace."""

    __tablename__ = "extension_kv"

    ext_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    k: Mapped[str] = mapped_column(String(128), primary_key=True)
    v: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON, default=None)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AppSecret(Base):
    """App-global API keys entered from the dashboard, which override the matching
    .env value when set (blank = fall back to .env). Single row (id=1); these aren't
    per-guild. Read live (with a short cache) by the Gemini / Cloudflare / UEX call
    sites so an operator can paste their own keys without editing .env or restarting."""

    __tablename__ = "app_secret"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    gemini_api_key: Mapped[str] = mapped_column(Text, default="")
    cloudflare_account_id: Mapped[str] = mapped_column(Text, default="")
    cloudflare_api_token: Mapped[str] = mapped_column(Text, default="")
    uex_api_key: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ToolPin(Base):
    """The 4-digit PIN that confirms a gated tool call in Discord. Single row (id=1),
    app-global: one bot, one PIN, however many servers it's in.

    Stored as a salted scrypt hash (see olisar/toolpin.py) and never returned by any
    endpoint — the console can ask whether a PIN is set and change it, not read it.
    ``timeout_sec`` is how long a prompt waits before the call is treated as denied."""

    __tablename__ = "tool_pin"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    pin_hash: Mapped[str] = mapped_column(Text, default="")  # "scrypt$n$r$p$salt$key", "" = unset
    timeout_sec: Mapped[int] = mapped_column(Integer, default=120)
    set_by: Mapped[str] = mapped_column(Text, default="")  # Discord id of the admin who set it
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ToolPinFailure(Base):
    """One wrong tool PIN entry, kept for ``olisar.toolpin.LOCK_WINDOW``. A prompt's own
    three tries reset with every new prompt, so these are what stop someone asking again
    for three more. Pruned as new ones land, and cleared when the PIN is changed."""

    __tablename__ = "tool_pin_failure"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)  # who typed it
    guild_id: Mapped[int] = mapped_column(BigInteger, default=0)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class SigningIdentity(Base):
    """This bot's Ed25519 publisher identity, used to sign the ``.olx`` bundles it
    exports. Single row (id=1), created lazily on first export. The private key never
    leaves the server and is deliberately NOT surfaced by any read endpoint; only the
    public key + fingerprint are shared (in exported bundles, so importers can verify)."""

    __tablename__ = "signing_identity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    algo: Mapped[str] = mapped_column(String(16), default="ed25519")
    private_key: Mapped[str] = mapped_column(Text, default="")  # raw private key, base64
    public_key: Mapped[str] = mapped_column(Text, default="")  # raw public key, base64
    fingerprint: Mapped[str] = mapped_column(String(80), default="")  # "sha256:<hex>" of public key
    # Marketplace publisher registration: the namespace (handle) this bot owns and the
    # bearer token the registry issued for publishing under it. None until registered.
    registry_handle: Mapped[str | None] = mapped_column(String(64), nullable=True)
    registry_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    registry_verified: Mapped[bool] = mapped_column(Boolean, default=False)  # Discord-verified on the registry
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AppConfig(Base):
    """App-global *deployment* config entered from the first-run setup wizard, which
    overrides the matching .env value when set. Single row (id=1). Lets the packaged
    desktop app be configured entirely from the UI — Discord credentials, the public
    URL, and the Tailscale Funnel — with no .env file. Read live via runtime_config;
    a developer's .env keeps working because every getter falls back to it."""

    __tablename__ = "app_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    discord_token: Mapped[str] = mapped_column(Text, default="")
    discord_client_id: Mapped[str] = mapped_column(Text, default="")
    discord_client_secret: Mapped[str] = mapped_column(Text, default="")
    target_guild_id: Mapped[int] = mapped_column(BigInteger, default=0)
    # Auto-generated on first run and persisted so it's stable across restarts
    # (regenerating would invalidate every signed session cookie).
    session_secret: Mapped[str] = mapped_column(Text, default="")
    # Set when running behind a tunnel; otherwise the loopback origin is used live.
    public_base_url: Mapped[str] = mapped_column(Text, default="")
    tunnel_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Remote access via Tailscale Funnel: tunnel_token = the Tailscale auth key;
    # tunnel_node = the chosen node name; tunnel_hostname = the resolved public
    # <node>.<tailnet>.ts.net host (used for the public URL + OAuth redirect).
    tunnel_hostname: Mapped[str] = mapped_column(Text, default="")
    tunnel_node: Mapped[str] = mapped_column(Text, default="")
    tunnel_token: Mapped[str] = mapped_column(Text, default="")
    # Desktop app: whether Olisar shows its system tray / menu-bar item. Read by the
    # Electron shell; ignored when running from source. Default on.
    show_in_menu_bar: Mapped[bool] = mapped_column(Boolean, default=True)
    # Marketplace policy: block publishing an extension whose AI risk score (0-100) is at
    # or above this. Operator-tunable; 70 is a balanced default.
    extension_risk_threshold: Mapped[int] = mapped_column(Integer, default=70)
    # Gemini billing, which only means anything on a key with billing on. A monthly budget
    # of 0 is none. At the budget, Olisar either stops ("stop") or keeps replying on the
    # cheapest model with no web search or images ("cheapest"). See olisar.gemini.spend.
    monthly_budget_usd: Mapped[float] = mapped_column(Float, default=0.0)
    budget_action: Mapped[str] = mapped_column(Text, default="cheapest")
    # Whether a billed key makes images on Gemini rather than Cloudflare (olisar/imaging.py).
    gemini_images: Mapped[bool] = mapped_column(Boolean, default=True)
    # Model routing (olisar/routing): pick a model for each reply on the servers set to
    # Automatic. One switch per tier, since the tier belongs to the key and can change under
    # the install: off by default on a free key, where it saves no money, and on by default
    # with billing on. Turning billing on or off brings back the operator's choice for that
    # tier rather than carrying the other one's over.
    routing_free: Mapped[bool] = mapped_column(Boolean, default=False)
    routing_paid: Mapped[bool] = mapped_column(Boolean, default=True)
    # Whether routing's deep tier asks Gemini 3.1 Pro first on a billed key. On by default:
    # in the reply path Pro answered hard questions in 8 to 14 seconds, where 3.8 Flash
    # thinking hard often ran web search two or three times first (2026-10-10).
    routing_pro: Mapped[bool] = mapped_column(Boolean, default=True)
    # Whether servers still on the seeded default model have been moved to Automatic, once
    # (scripts/init_db.migrate_to_auto). Not a setting.
    routing_migrated: Mapped[bool] = mapped_column(Boolean, default=False)
    # 'local' (bot runs here) or 'server' (bot runs on a server of the operator's; this
    # install is just the deploy + control tool — no local bot is started, no Discord
    # creds stored locally; they live in the VM's .env).
    hosting_mode: Mapped[str] = mapped_column(Text, default="local")
    # Server hosting: how to reach the operator's VM over SSH. The keypair is generated
    # by the app (the operator pastes the public key when creating the VM); the private
    # key never leaves this machine. Used to install/start/stop the container remotely.
    server_host: Mapped[str] = mapped_column(Text, default="")
    server_ssh_user: Mapped[str] = mapped_column(Text, default="ubuntu")
    server_ssh_port: Mapped[int] = mapped_column(Integer, default=22)
    server_ssh_pubkey: Mapped[str] = mapped_column(Text, default="")
    server_ssh_privkey: Mapped[str] = mapped_column(Text, default="")
    # The SSH host key each server presented the first time the app connected, one
    # ``host keytype base64`` line per server. Every later connection must present the same
    # key, or it's refused: the app sends a server the bot's secrets and whole database.
    server_known_hosts: Mapped[str] = mapped_column(Text, default="")
    # Which directory on the VM holds this bot's install: one VM can run several bots, each
    # its own compose project. Blank = ``~/olisar``, the only one there was before that.
    server_app_dir: Mapped[str] = mapped_column(Text, default="")
    # Which server that directory is on (``Target.key``), for a bot that has been reset: a
    # reset clears ``server_host``, and the same name on another server is another bot's.
    # Blank while the bot points at a server.
    server_app_dir_at: Mapped[str] = mapped_column(Text, default="")
    # The build of *this app* that last brought the VM up to a release (see
    # olisar.runtime.remote.autoupdate). Empty = never. Comparing it to the running build
    # is how a relaunch after a self-update is told apart from an ordinary one.
    server_synced_version: Mapped[str] = mapped_column(Text, default="")
    configured: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


# ─── Guild lore / glossary ─────────────────────────────────────────────────────


class GuildFact(Base):
    """Durable, server-specific lore distilled from conversations — abbreviation
    expansions, org/person relationships, codenames, in-joke meanings, and the
    like (e.g. "ICA" → "Ironclad Assault", "Griefernet is an enemy org run by
    Griefenfuhrer"). Distinct from per-user personas and the knowledge base: this
    is a compact glossary the bot always carries so it speaks the community's
    own dialect. Extracted during channel summarization (see olisar/memory/facts.py).
    """

    __tablename__ = "guild_fact"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    # The term / entity the fact is about (used as the dedup + display key).
    subject: Mapped[str] = mapped_column(String(128), default="", index=True)
    # A short, standalone factual statement about the subject.
    fact: Mapped[str] = mapped_column(Text)
    source_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Times this fact has been re-observed — used to rank the glossary by salience.
    mentions: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


# ─── Knowledge base ────────────────────────────────────────────────────────────


class KBSource(Base):
    __tablename__ = "kb_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    type: Mapped[KBSourceType] = mapped_column(Enum(KBSourceType))
    uri: Mapped[str] = mapped_column(Text)  # URL, or stored filename for docs
    title: Mapped[str] = mapped_column(String(256), default="")
    status: Mapped[KBStatus] = mapped_column(Enum(KBStatus), default=KBStatus.pending, index=True)
    crawl_depth: Mapped[int] = mapped_column(Integer, default=1)
    max_pages: Mapped[int] = mapped_column(Integer, default=50)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    added_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Every source is read from public addresses only, whoever added it: a server admin can
    # add one from the console or a slash command, and Olisar runs inside the operator's
    # network. The ingest worker applies that to all of them and doesn't read this column,
    # so rows from before, which may say False, get it too. Kept because older databases
    # have it as NOT NULL with no default.
    public_only: Mapped[bool] = mapped_column(Boolean, default=True)
    last_ingested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # ── Automatic re-reading ──────────────────────────────────────────────────
    # How often to read the source again, in hours; 0 = never (the default, and what every
    # source added before this existed gets from the ADD COLUMN migration). Deliberately
    # un-indexed: `_add_missing_columns` only adds columns, so an index declared here would
    # exist on a fresh install and be silently absent on an upgraded one. The table holds a
    # handful of rows per server, so the scan is free and the schemas stay identical.
    refresh_interval_hours: Mapped[int] = mapped_column(Integer, default=0)
    # When the next automatic read is due. Advanced when the source is *queued*, not when
    # the read finishes, so the cadence is the interval rather than interval-plus-crawl.
    next_refresh_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the last read *attempt* began — distinct from ``last_ingested_at``, which only
    # moves when content actually lands. A scheduled source that finds nothing changed still
    # advances this, which is how the console can say "checked an hour ago" about a source
    # whose content is a month old. Doubles as the clock for recovering an abandoned claim.
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    chunks: Mapped[list["KBChunk"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )


class KBChunk(Base):
    __tablename__ = "kb_chunk"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # = vec rowid
    source_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("kb_source.id", ondelete="CASCADE"), index=True
    )
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    ordinal: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    page_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    heading_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedded: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    source: Mapped[KBSource] = relationship(back_populates="chunks")


class KBPage(Base):
    """What the last read of a web source learned about one page besides its passages, so the
    next read can ask the site whether the page changed and skip parsing it when it hasn't."""

    __tablename__ = "kb_page"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("kb_source.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The same-site links on it, in page order. NULL when no crawl has looked for them.
    links: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    etag: Mapped[str | None] = mapped_column(Text, nullable=True)
    digest: Mapped[str] = mapped_column(String(64))  # SHA-256 of the HTML
    # The code that turned the page into passages (olisar.knowledge.ingest.READER). A page
    # read by another version is read again in full.
    reader: Mapped[str] = mapped_column(String(64))


# ─── Proactivity ───────────────────────────────────────────────────────────────


class ProactivityConfig(Base):
    __tablename__ = "proactivity_config"

    guild_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("guild.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    level: Mapped[ProactivityLevel] = mapped_column(
        Enum(ProactivityLevel), default=ProactivityLevel.low
    )
    channel_cooldown_sec: Mapped[int] = mapped_column(Integer, default=300)
    user_cooldown_sec: Mapped[int] = mapped_column(Integer, default=120)
    global_cooldown_sec: Mapped[int] = mapped_column(Integer, default=60)
    confidence_threshold: Mapped[float] = mapped_column(Float, default=0.7)
    max_per_hour: Mapped[int] = mapped_column(Integer, default=6)
    quiet_hours: Mapped[dict] = mapped_column(JSON, default=dict)  # {"start": 23, "end": 7}
    allowed_channels: Mapped[list] = mapped_column(JSON, default=list)  # [] = all allowlisted
    # Passive emoji reactions — a separate, much looser path than chiming in: skip
    # the classifier, react (emoji only, no reply) when a reaction fits. The model
    # picks the emoji and may decline; cooldown + hourly cap keep it sparse.
    reaction_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    reaction_threshold: Mapped[float] = mapped_column(Float, default=0.0)
    reaction_cooldown_sec: Mapped[int] = mapped_column(Integer, default=60)
    reaction_max_per_hour: Mapped[int] = mapped_column(Integer, default=6)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    guild: Mapped[Guild] = relationship(back_populates="proactivity")


class ProactivityState(Base):
    """Runtime cooldown / rate counters, keyed per channel."""

    __tablename__ = "proactivity_state"
    __table_args__ = (
        UniqueConstraint("guild_id", "channel_id", name="uq_proactive_state_channel"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, index=True)
    last_proactive_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    count_window: Mapped[dict] = mapped_column(JSON, default=dict)  # hourly counters


# ─── Admin auth + audit ──────────────────────────────────────────────────────


class AdminUser(Base):
    __tablename__ = "admin_user"

    discord_user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(128), default="")
    is_allowlisted: Mapped[bool] = mapped_column(Boolean, default=False)
    granted_via: Mapped[AdminGrant] = mapped_column(Enum(AdminGrant), default=AdminGrant.allowlist)
    # Guild ids where this user has Manage Server, captured at each login. Authorizes
    # which servers they can configure (allowlisted users get every guild the bot is in).
    managed_guild_ids: Mapped[list] = mapped_column(JSON, default=list)
    last_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Session(Base):
    __tablename__ = "session"

    sid: Mapped[str] = mapped_column(String(64), primary_key=True)
    admin_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admin_user.discord_user_id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    csrf_secret: Mapped[str] = mapped_column(String(64), default="")


class MemberUser(Base):
    """A non-admin member signed in to the member portal — someone in a server Olisar is in
    who has Manage Server nowhere, and so can see only their own data.

    Deliberately a *separate table* from :class:`AdminUser` rather than a discriminator
    column on it. ``require_admin`` treats every row in ``admin_user`` as trusted, and the
    schema migrator is forward-only ``create_all`` + ``ADD COLUMN`` (scripts/init_db.py) —
    it cannot rebuild a table to relax an FK later. Additive tables cost nothing and keep
    the two trust levels physically apart.
    """

    __tablename__ = "member_user"

    discord_user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(128), default="")
    avatar: Mapped[str] = mapped_column(String(256), default="")
    # Guild ids (strings — snowflakes exceed JS's safe-integer range) this user shares with
    # the bot, captured at login and narrowed by the live re-check on every request.
    guild_ids: Mapped[list] = mapped_column(JSON, default=list)
    last_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MemberSession(Base):
    """Session for a member-portal sign-in. Mirrors :class:`Session` but is keyed to
    ``member_user`` and carried by its own cookie, so a member's token can never be
    presented to ``require_admin`` — the two never share a namespace."""

    __tablename__ = "member_session"

    sid: Mapped[str] = mapped_column(String(64), primary_key=True)
    member_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("member_user.discord_user_id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Unlike the admin session's (currently unused) equivalent, this one is enforced: the
    # portal is the first surface that exposes mutating routes to every member of every
    # server, over a public Funnel URL. See api/auth/deps.py:_check_csrf.
    csrf_secret: Mapped[str] = mapped_column(String(64), default="")


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(64), default="system")  # admin id | "bot" | "system"
    action: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class BotActivity(Base):
    """Things Olisar did that leave no other row behind: the custom status it set itself
    (``kind="status"``) and the images it generated (``kind="image"``). Read by the server
    app's activity feed (olisar/activity.py), and at startup for the last status
    (bot/cogs/presence.py).

    Holds no member id. Who asked for an image is found through ``request_message_id``,
    the message it was answering, the same way as for Olisar's own replies — so once that
    member's messages are forgotten, nothing here points at them any more.
    """

    __tablename__ = "bot_activity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    # NULL when it didn't happen in a conversation (the status invented at startup), 0 for
    # a DM, otherwise the server.
    guild_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    request_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")  # the status, or the image prompt
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class GeminiUsage(Base):
    """Per-day, per-model request/token accounting for the rate limiter + dashboard.

    ``day`` is Google's quota day (midnight to midnight Pacific, see olisar.gemini.quota).
    Rows written before that change are keyed by the UTC date."""

    __tablename__ = "gemini_usage"
    __table_args__ = (UniqueConstraint("day", "model", name="uq_usage_day_model"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[datetime] = mapped_column(Date, index=True)
    model: Mapped[str] = mapped_column(String(64))
    request_count: Mapped[int] = mapped_column(Integer, default=0)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    # The same tokens split the way Google prices them: input (the prompt and any search
    # results) and output (the reply and the model's thinking). Rows from before the split
    # have 0 in both; see olisar.gemini.pricing.tokens_cost.
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    grounding_count: Mapped[int] = mapped_column(Integer, default=0)
    # The highest requests-in-any-60s window this model reached on this day — the day's
    # peak RPM, compared against the model's cap on the Usage dashboard — and when.
    peak_rpm: Mapped[int] = mapped_column(Integer, default=0)
    peak_rpm_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When Google refused this model for the rest of the day, and the daily limit it named
    # doing so. A model can be refused before Olisar's own count reaches its limit: the quota
    # is per Google Cloud project, and anything else on the project draws on it too.
    exhausted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Which API key was refused: a short one-way fingerprint (rate_limiter.key_id), never the
    # key. The quota belongs to the key's project, so another key's refusal doesn't apply.
    exhausted_key: Mapped[str | None] = mapped_column(String(16), nullable=True)
    quota_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)


class GeminiKeyTier(Base):
    """Whether a Gemini key's project has billing on, as Google last answered (see
    olisar.gemini.tier). Keyed by the key's one-way fingerprint, never the key."""

    __tablename__ = "gemini_key_tier"

    key_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    tier: Mapped[str] = mapped_column(String(8))  # "free" | "paid"
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GuildSearchUsage(Base):
    """Web searches per server per quota day, for each server's own search cap. The model
    rollup has no server, so the cap used to be measured against the whole install."""

    __tablename__ = "guild_search_usage"
    __table_args__ = (UniqueConstraint("day", "guild_id", name="uq_guild_search_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[datetime] = mapped_column(Date, index=True)
    guild_id: Mapped[int] = mapped_column(BigInteger)
    request_count: Mapped[int] = mapped_column(Integer, default=0)


class UsageHour(Base):
    """Requests and tokens per model per hour of Google's day. The Usage page compares today
    with the same time yesterday, which a daily total can't answer before the day is over."""

    __tablename__ = "usage_hour"
    __table_args__ = (UniqueConstraint("day", "hour", "model", name="uq_usage_hour"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[datetime] = mapped_column(Date, index=True)
    hour: Mapped[int] = mapped_column(Integer)
    model: Mapped[str] = mapped_column(String(64))
    request_count: Mapped[int] = mapped_column(Integer, default=0)
    token_count: Mapped[int] = mapped_column(Integer, default=0)


class UsageDay(Base):
    """A quota day's events that aren't per model: when every model in the chat chain had been
    refused for the day, so Olisar couldn't reply until the reset."""

    __tablename__ = "usage_day"

    day: Mapped[datetime] = mapped_column(Date, primary_key=True)
    chain_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UsageSource(Base):
    """Per-day request counts attributed to the *process* that made the call
    (conversation, summary, persona, glossary, embed, vision, grounding, …). Powers the
    Usage dashboard's "by process" breakdown — where the model quota is actually going."""

    __tablename__ = "usage_source"
    __table_args__ = (UniqueConstraint("day", "source", name="uq_usage_day_source"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[datetime] = mapped_column(Date, index=True)
    source: Mapped[str] = mapped_column(String(32))
    request_count: Mapped[int] = mapped_column(Integer, default=0)


class UsageRoute(Base):
    """Replies per day per model-routing tier (olisar/routing): how many, how many a light
    route handed up to standard mid-reply, how many asked for deep and got standard because
    a cap or the budget said no, and what they cost. ``standard_usd`` prices the same tokens
    on the standard tier's head model, which is what the Usage page compares the cost with.
    Never message text."""

    __tablename__ = "usage_route"
    __table_args__ = (UniqueConstraint("day", "tier", name="uq_usage_route_day_tier"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[datetime] = mapped_column(Date, index=True)
    tier: Mapped[str] = mapped_column(String(16))  # "light" | "standard" | "deep"
    replies: Mapped[int] = mapped_column(Integer, default=0)
    escalated: Mapped[int] = mapped_column(Integer, default=0)
    capped: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    standard_usd: Mapped[float] = mapped_column(Float, default=0.0)


class UsageMinutePeak(Base):
    """Per-day peak of the global tokens-in-any-60s window (peak TPM). Requests-per-minute
    is shown live from the in-memory limiter; tokens-per-minute isn't tracked there, so its
    daily peak is persisted here for the dashboard's TPM view."""

    __tablename__ = "usage_minute_peak"

    day: Mapped[datetime] = mapped_column(Date, primary_key=True)
    peak_tpm: Mapped[int] = mapped_column(Integer, default=0)


class ReplayRun(Base):
    """One memory replay of a server: a walk through its history, built by the bot from the
    search index and played fullscreen in the console (olisar/replay/).

    A run is advanced a step at a time by the bot (bot/cogs/replay.py) and keeps what each
    step found in ``state``, so a restart, a spent daily allowance or a failed request
    carries on from where it stopped rather than starting over. One runs at a time per
    server. ``report`` is the finished replay; it quotes members, so it's scrubbed when one
    of them is forgotten, redacted again each time it's served (olisar/replay/store.py), and
    deleted when the server's memory is cleared (olisar/memory/purge.py ``wipe_brain``).
    """

    __tablename__ = "replay_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    # queued | running | paused | failed | done
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    # The step it's on or will carry on from (olisar/replay/runner.py STEPS).
    step: Mapped[str] = mapped_column(String(16), default="gather")
    started_by: Mapped[int] = mapped_column(BigInteger, default=0)  # the admin's Discord id
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # The bot touches this while it works, so a run nobody is advancing shows as stopped.
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Paused runs carry on by themselves once this passes: midnight Pacific for a spent
    # daily allowance ("quota"), the first of the month for a spent budget ("budget").
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pause_reason: Mapped[str] = mapped_column(String(16), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    progress: Mapped[dict] = mapped_column(JSON, default=dict)
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    requests: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    # The answer to the replay's last question, kept for next year's.
    answer: Mapped[str] = mapped_column(String(240), default="")
    answer_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
